"""19.0.1.129.129: «Guías de encomiendas» (models/encomienda_guias.py,
views/encomienda_guias.xml), one row per carrier guide.

- «Enviar por WhatsApp» opens wa.me with the customer's number, every guide
  number of the parcel and the order's link to download them; all of the
  parcel's guides are marked sent (who, when), the parcel «Cliente avisado»,
  and the order gets an internal note.
- Without a WhatsApp: a clear refusal and «Marcar enviada».
- Only administración and gerencia send. The older «Avisar por WhatsApp»
  and the migration count as sent. Synthetic data."""
import importlib.util
from urllib.parse import unquote

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools.misc import file_path

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.tests.test_v129_128_encomienda_guias import GuiasMixin

SENT_NOTE = "enviada al cliente"


def _migration():
    path = file_path("distri_pedido/migrations/19.0.1.129.129/post-migrate.py")
    spec = importlib.util.spec_from_file_location("distri_v129_129_post_migrate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install", "distri_encomiendas", "distri_v129_129",
        "distri_v129_129_guias")
class TestV129129GuiasEncomiendas(GuiasMixin, AccountTestInvoicingCommon):

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
        ]})
        cls._setup_encomiendas()

    def _parcel(self, numbers=("000123-4", "000777-1"), partner=None):
        order = self._parcel_order(partner=partner)
        route = self._route(order)
        stop = route.stop_ids
        res = self._dispatch_guides(route, stop, [self._guide(n) for n in numbers])
        self.assertEqual(res[0]["status"], "ok", res)
        return stop.parcel_id

    def _notes(self, order):
        return order.message_ids.filtered(lambda m: SENT_NOTE in (m.body or ""))

    def test_send_by_whatsapp_lists_every_guide_and_the_order_link(self):
        parcel = self._parcel()
        order = parcel.order_id
        first, second = parcel.guide_ids
        self.assertEqual(second.partner_id, self.customer)
        self.assertEqual(second.dispatched_at, parcel.dispatched_at)
        self.assertTrue(second.wa_digits)
        self.assertFalse(first.wa_sent_at or second.wa_sent_at)
        action = second.action_send_whatsapp()
        self.assertEqual(action["type"], "ir.actions.act_url")
        prefix = "https://wa.me/%s?text=" % second.wa_digits
        self.assertTrue(action["url"].startswith(prefix), action["url"])
        text = unquote(action["url"][len(prefix):])
        self.assertIn("Guías N° 000123-4, 000777-1", text)
        self.assertIn("Descargá las guías desde tu pedido:", text)
        self.assertIn("/p/%s" % order.distri_link_token, text)
        # the whole parcel is sent, by whom and when
        for guide in parcel.guide_ids:
            self.assertTrue(guide.wa_sent_at)
            self.assertEqual(guide.wa_sent_by_id, self.env.user)
        self.assertTrue(parcel.notified)
        note = self._notes(order)
        self.assertEqual(len(note), 1)
        self.assertIn("000123-4, 000777-1", note.body)
        self.assertEqual(note.subtype_id, self.env.ref("mail.mt_note"), "an internal note")
        # «Sin enviar» no longer lists them; sending again is allowed and noted
        Guide = self.env["distri.parcel.guide"]
        self.assertFalse(Guide.search([("id", "in", parcel.guide_ids.ids),
                                       ("wa_sent_at", "=", False)]))
        first.action_send_whatsapp()
        self.assertEqual(len(self._notes(order)), 2)

    def test_one_guide_says_guia(self):
        parcel = self._parcel(numbers=("000555-2",))
        url = unquote(parcel.guide_ids.action_send_whatsapp()["url"])
        self.assertIn("Guía N° 000555-2", url)
        self.assertIn("Descargá la guía desde tu pedido:", url)

    def test_without_whatsapp_it_says_so_and_can_be_marked_sent(self):
        nobody = self.env["res.partner"].create({"name": "Z - KIOSCO SIN TELEFONO"})
        parcel = self._parcel(numbers=("000888-8",), partner=nobody)
        guide = parcel.guide_ids
        self.assertFalse(guide.wa_digits)
        with self.assertRaisesRegex(UserError, "no tiene WhatsApp cargado"):
            guide.action_send_whatsapp()
        self.assertFalse(guide.wa_sent_at)
        guide.action_mark_sent()
        self.assertTrue(guide.wa_sent_at)
        self.assertIn("por otro medio", self._notes(parcel.order_id).body)

    def test_only_administracion_sends(self):
        guide = self._parcel(numbers=("000999-9",)).guide_ids
        seller_guide = guide.with_user(self.seller)
        with self.assertRaisesRegex(UserError, "Solo administración"):
            seller_guide.action_send_whatsapp()
        with self.assertRaisesRegex(UserError, "Solo administración"):
            seller_guide.action_mark_sent()
        menu = self.env.ref("distri_pedido.menu_reparto_parcel_guides")
        self.assertEqual(menu.group_ids, self.env.ref("distri_pedido.grupo_administracion"))

    def test_older_notify_and_migration_count_as_sent(self):
        parcel = self._parcel(numbers=("000321-1",))
        parcel.action_notify_whatsapp()
        self.assertTrue(parcel.guide_ids.wa_sent_at)
        # a parcel notified before this version
        other = self._parcel(numbers=("000322-2",))
        other.sudo().write({"notified": True})
        self.env.flush_all()
        self.assertFalse(other.guide_ids.wa_sent_at)
        self.assertGreaterEqual(_migration().marcar_enviadas(self.env.cr), 1)
        other.guide_ids.invalidate_recordset()
        self.assertTrue(other.guide_ids.wa_sent_at)
        self.assertEqual(_migration().marcar_enviadas(self.env.cr), 0, "idempotent")

    def test_download_and_views(self):
        guide = self._parcel(numbers=("000444-4",)).guide_ids
        action = guide.action_download()
        self.assertIn("/web/content/distri.parcel.guide/%s/photo" % guide.id, action["url"])
        act = self.env.ref("distri_pedido.action_parcel_guide_send")
        Guide = self.env["distri.parcel.guide"]
        for view in act.view_ids:
            Guide.get_view(view.view_id.id, view.view_mode)
        Guide.get_view(act.search_view_id.id, "search")
        self.assertIn(guide, Guide.search([("partner_id", "=", self.customer.id),
                                           ("wa_sent_at", "=", False)]))

