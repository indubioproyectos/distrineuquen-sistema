"""19.0.1.129.128: several carrier guides per parcel and «El envío lo paga el
cliente en destino» marked by the driver (models/encomienda.py,
models/reparto_sync.py, static/src/reparto/app3.js).

- One parcel, several guides (distri.parcel.guide): each with its photo and
  number, listed in the WhatsApp text, the order's message and the
  customer's page, each one downloadable; guide 1 is still the parcel's own
  photo and number. One total shipping cost, one expense.
- The old single «photo» payload (a cached page, the offline queue) still
  works, and the migration gives every parcel dispatched before its guide 1.
- The driver marks that the customer pays the shipping at destination: the
  order follows without administración's approval, no cost, no expense, a
  note on the order. Synthetic data."""
import importlib.util

from odoo import Command
from odoo.tests import HttpCase, tagged
from odoo.tools.misc import file_path

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.tests import receipt_images
from odoo.addons.distri_pedido.tests.common_pedido import PedidoAbiertoMixin
from odoo.addons.distri_pedido.tests.test_encomiendas import EncomiendaMixin, photo_url
from odoo.addons.distri_pedido.tests.test_reparto import _uuid

DRIVER_NOTE = "marcó que el envío lo paga el cliente en destino"


def _migration():
    path = file_path("distri_pedido/migrations/19.0.1.129.128/post-migrate.py")
    spec = importlib.util.spec_from_file_location("distri_v129_128_post_migrate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GuiasMixin(EncomiendaMixin):

    def _guide(self, number, photo=True, guide_uuid=None):
        guide = {"uuid": guide_uuid or _uuid(), "guide_number": number}
        if photo:
            guide["photo"] = photo_url(receipt_images.carrier_guide(number, 8500))
        return guide

    def _dispatch_guides(self, route, stop, guides, **kw):
        payload = {"visit_uuid": _uuid(), "stop_id": stop.id, "outcome": "dispatched",
                   "guide_number": "", "cost": 12000, "packages": 3, "comment": "",
                   "guides": guides}
        payload.update(kw)
        return self._sync([self._event(route, "parcel", payload)])


@tagged("post_install", "-at_install", "distri_encomiendas", "distri_v129_128")
class TestV129128EncomiendaGuias(GuiasMixin, AccountTestInvoicingCommon):

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
        ]})
        cls._setup_encomiendas()

    # ------------------------------------------------------------ several guides

    def test_several_guides_one_cost(self):
        order = self._parcel_order()
        route = self._route(order)
        stop = route.stop_ids
        res = self._dispatch_guides(route, stop, [self._guide("000123-4"), self._guide("000777-1")])
        self.assertEqual(res[0]["status"], "ok", res)
        parcel = stop.parcel_id
        self.assertEqual(parcel.guide_ids.mapped("guide_number"), ["000123-4", "000777-1"])
        self.assertTrue(all(parcel.guide_ids.mapped("photo")))
        # guide 1 is still the parcel's own photo and number
        self.assertEqual(parcel.guide_number, "000123-4")
        self.assertEqual(parcel.photo, parcel.guide_ids[0].photo)
        self.assertEqual(parcel.order_attachment_id, parcel.guide_ids[0].order_attachment_id)
        self.assertEqual(parcel.guide_numbers, "000123-4, 000777-1")
        # each guide is kept on the order and on the route
        files = parcel.guide_ids.order_attachment_id
        self.assertEqual(len(files), 2)
        self.assertEqual(set(files.mapped("res_model")), {"sale.order"})
        self.assertEqual(len(parcel.guide_ids.route_attachment_id), 2)
        # one total cost: a single expense
        self.assertEqual(parcel.cost, 12000)
        self.assertEqual(len(route.expense_ids), 1)
        self.assertEqual(parcel.expense_id.amount, 12000)
        self.assertIn("000123-4, 000777-1", parcel.expense_id.comment)
        # the customer's text and the order's message list both
        self.assertIn("Guías N° 000123-4, 000777-1.", parcel.message_text)
        self.assertIn("con estas guías", parcel.message_text)
        message = order.message_ids.filtered(lambda m: "Encomienda despachada" in (m.body or ""))
        self.assertEqual(len(message), 1)
        self.assertIn("000777-1", message.body)
        self.assertEqual(message.attachment_ids, files)
        # the app gets them back
        visit = stop._app_visit()
        self.assertEqual([g["guide_number"] for g in visit["guides"]], ["000123-4", "000777-1"])
        self.assertTrue(all(g["has_photo"] for g in visit["guides"]))
        res = self._sync([self._event(route, "close", {})])
        self.assertEqual(res[0]["status"], "ok", res)

    def test_resend_without_photos_and_removing_a_guide(self):
        order = self._parcel_order()
        route = self._route(order)
        stop = route.stop_ids
        first, second = self._guide("111"), self._guide("222")
        self._dispatch_guides(route, stop, [first, second])
        parcel = stop.parcel_id
        second_file = parcel.guide_ids[1].order_attachment_id
        # the phone resends the edit without the photos the server has
        res = self._dispatch_guides(route, stop, [
            dict(uuid=first["uuid"], guide_number="111"),
            dict(uuid=second["uuid"], guide_number="222-B")],
            visit_uuid=stop.visit_uuid, cost=13000)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(parcel.guide_ids.mapped("guide_number"), ["111", "222-B"])
        self.assertEqual(parcel.expense_id.amount, 13000)
        self.assertEqual(len(route.expense_ids), 1)
        # a new guide needs its photo
        res = self._dispatch_guides(route, stop, [
            dict(uuid=first["uuid"], guide_number="111"), dict(uuid=_uuid(), guide_number="333")],
            visit_uuid=stop.visit_uuid)
        self.assertEqual(res[0]["status"], "error")
        self.assertIn("Falta la foto de la guía 2", res[0]["error"])
        # the driver removes guide 2: its files go too
        res = self._dispatch_guides(route, stop, [dict(uuid=first["uuid"], guide_number="111")],
                                    visit_uuid=stop.visit_uuid)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(parcel.guide_ids.mapped("guide_number"), ["111"])
        self.assertFalse(second_file.exists())
        self.assertIn("Guía N° 111.", parcel.message_text)

    def test_old_single_photo_payload_still_works(self):
        order = self._parcel_order()
        route = self._route(order)
        stop = route.stop_ids
        res = self._dispatch(route, stop)
        self.assertEqual(res[0]["status"], "ok", res)
        parcel = stop.parcel_id
        self.assertEqual(len(parcel.guide_ids), 1)
        self.assertEqual(parcel.guide_ids.guide_number, "000123-4")
        self.assertTrue(parcel.guide_ids.photo)
        self.assertEqual(parcel.photo, parcel.guide_ids.photo)
        self.assertEqual(parcel.expense_id.amount, 8500)
        # resent from the old queue without the photo: guide 1 keeps it
        res = self._dispatch(route, stop, visit_uuid=stop.visit_uuid, photo="",
                             guide_number="000123-5")
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(len(parcel.guide_ids), 1)
        self.assertEqual(parcel.guide_ids.guide_number, "000123-5")
        self.assertEqual(parcel.guide_number, "000123-5")
        self.assertTrue(parcel.guide_ids.photo)
        # the number fixed on the parcel's form is guide 1's too
        parcel.guide_number = "000123-6"
        self.assertEqual(parcel.guide_ids.guide_number, "000123-6")

    def test_one_guide_photo_is_enough_to_close(self):
        order = self._parcel_order()
        route = self._route(order)
        self._dispatch_guides(route, route.stop_ids, [self._guide("1"), self._guide("2")])
        parcel = route.stop_ids.parcel_id
        parcel.guide_ids[0].photo = False
        parcel.sudo().photo = False
        res = self._sync([self._event(route, "close", {})])
        self.assertEqual(res[0]["status"], "ok", "one guide photo is enough to close")

    def test_migration_gives_old_parcels_their_guide_1(self):
        order = self._parcel_order()
        route = self._route(order)
        self._dispatch(route, route.stop_ids)
        parcel = route.stop_ids.parcel_id
        # a parcel dispatched before 19.0.1.129.128 had no guide lines
        parcel.guide_ids.with_context(distri_guide_sync=True).sudo().unlink()
        parcel.invalidate_recordset()
        self.assertFalse(parcel.guide_ids)
        migration = _migration()
        self.assertEqual(migration.crear_guias(self.env), 1)
        self.assertEqual(migration.crear_guias(self.env), 0, "idempotent")
        guide = parcel.guide_ids
        self.assertEqual(guide.guide_number, "000123-4")
        self.assertEqual(guide.uuid, "parcel-%s-1" % parcel.id)
        self.assertEqual(guide.photo, parcel.photo)
        self.assertEqual(guide.order_attachment_id, parcel.order_attachment_id)
        # and the phone's resend still finds it by its place
        res = self._dispatch_guides(route, route.stop_ids, [dict(uuid=_uuid(), guide_number="9")],
                                    visit_uuid=route.stop_ids.visit_uuid)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(parcel.guide_ids, guide)
        self.assertEqual(parcel.guide_number, "9")

    # ------------------------------------------------------------ customer pays at destination

    def test_driver_marks_customer_pays_at_destination(self):
        order = self._parcel_order()
        self.assertEqual(order.distri_envio_paga, "distri")
        route = self._route(order)
        stop = route.stop_ids
        self.assertFalse(route._app_payload()["stops"][0]["parcel"]["payer_by_driver"])
        res = self._dispatch_guides(route, stop, [self._guide("555")], cost=0, customer_pays=True)
        self.assertEqual(res[0]["status"], "ok", res)
        parcel = stop.parcel_id
        self.assertEqual(order.distri_envio_paga, "customer")
        self.assertEqual(parcel.payer, "customer")
        self.assertTrue(parcel.payer_by_driver)
        self.assertEqual(parcel.cost, 0)
        self.assertFalse(parcel.expense_id)
        self.assertFalse(route.expense_ids)
        self.assertIn("Envío a pagar en destino.", parcel.message_text)
        notes = order.message_ids.filtered(lambda m: DRIVER_NOTE in (m.body or ""))
        self.assertEqual(len(notes), 1)
        self.assertIn(self.driver.name, notes.body)
        self.assertTrue(notes.subtype_id.internal, "an internal note for administración")
        # the app keeps the switch on
        self.assertTrue(route._app_payload()["stops"][0]["parcel"]["payer_by_driver"])
        self.assertTrue(stop._app_visit()["customer_pays"])
        # the queue resending it posts no second note
        self._dispatch_guides(route, stop, [dict(uuid=parcel.guide_ids.uuid, guide_number="555")],
                              visit_uuid=stop.visit_uuid, cost=0, customer_pays=True)
        self.assertEqual(len(order.message_ids.filtered(lambda m: DRIVER_NOTE in (m.body or ""))), 1)
        # unmarked: Distrineuquén pays again and the cost is mandatory
        res = self._dispatch_guides(route, stop, [dict(uuid=parcel.guide_ids.uuid)],
                                    visit_uuid=stop.visit_uuid, cost=0, customer_pays=False)
        self.assertEqual(res[0]["status"], "error")
        self.assertIn("cuánto pagaste", res[0]["error"])
        res = self._dispatch_guides(route, stop, [dict(uuid=parcel.guide_ids.uuid)],
                                    visit_uuid=stop.visit_uuid, cost=7000, customer_pays=False)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(order.distri_envio_paga, "distri")
        self.assertFalse(parcel.payer_by_driver)
        self.assertEqual(parcel.expense_id.amount, 7000)

    def test_customer_pays_needs_no_admin_and_an_old_page_keeps_it(self):
        order = self._parcel_order()
        route = self._route(order)
        stop = route.stop_ids
        # the driver is not administración: the dispatch alone changes the order
        self.assertFalse(self.driver.has_group("distri_pedido.grupo_administracion"))
        self._dispatch_guides(route, stop, [self._guide("1")], cost=5000, customer_pays=True)
        parcel = stop.parcel_id
        self.assertEqual(parcel.cost, 0, "no cost when the customer pays")
        self.assertTrue(order.distri_envio_paga_manual)
        # an older cached page never sends the switch: the mark stays
        res = self._dispatch(route, stop, visit_uuid=stop.visit_uuid, photo="", cost=0)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertTrue(parcel.payer_by_driver)
        self.assertEqual(parcel.payer, "customer")
        self.assertFalse(route.expense_ids)

    def test_distri_pays_still_requires_the_cost(self):
        order = self._parcel_order()
        route = self._route(order)
        stop = route.stop_ids
        res = self._dispatch_guides(route, stop, [self._guide("1")], cost=0, customer_pays=False)
        self.assertEqual(res[0]["status"], "error")
        self.assertIn("cuánto pagaste", res[0]["error"])
        self.assertFalse(stop.parcel_id)
        self.assertEqual(stop.state, "pending")
        self.assertFalse(order.message_ids.filtered(lambda m: DRIVER_NOTE in (m.body or "")))


@tagged("post_install", "-at_install", "distri_encomiendas", "distri_v129_128")
class TestV129128GuiasCliente(PedidoAbiertoMixin, GuiasMixin, HttpCase):
    """The customer's page lists every guide and downloads each one."""

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_encomiendas()

    def test_page_lists_and_downloads_every_guide(self):
        order = self._parcel_order()
        order._portal_ensure_token()
        token = order.access_token
        route = self._route(order)
        self._dispatch_guides(route, route.stop_ids, [self._guide("000123-4"), self._guide("000777-1")])
        page = self.url_open("/pedido/%s" % token).text
        self.assertIn("Guías N° ", page)
        self.assertIn("000123-4, 000777-1", page)
        self.assertIn("Descargar guía 1", page)
        self.assertIn("Descargar guía 2", page)
        self.assertIn("/pedido/%s/guia?n=2" % token, page)
        one = self.url_open("/pedido/%s/guia" % token)
        two = self.url_open("/pedido/%s/guia?n=2" % token)
        self.assertEqual(one.status_code, 200)
        self.assertEqual(two.status_code, 200)
        self.assertNotEqual(one.content, two.content)
        self.assertIn("000777-1", two.headers.get("Content-Disposition"))
        for wrong in ("3", "0", "x"):
            self.assertEqual(self.url_open("/pedido/%s/guia?n=%s" % (token, wrong)).status_code, 404)
