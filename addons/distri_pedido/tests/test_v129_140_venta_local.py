"""19.0.1.129.140 «Venta en el local» (models/venta_local.py): a seller and
cashier with the new group sells at the counter from «Nueva venta», delivers
only his own counter sales and gets the cash in his own caja. Everything is
posted as the screens send it. Synthetic data only."""
import json

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.models.caja_contabilidad import PARAM_JOURNAL
from odoo.addons.distri_pedido.models.nueva_venta import salidas_de
from odoo.addons.distri_pedido.models.venta_local import (
    GRUPO_VENTA_LOCAL, NO_ES_TUYA, SIN_CAJA, SOLO_PRESUPUESTO, vende_en_local)

from . import test_v129_30_nueva_venta as t130

VENDE = "distri_pedido.grupo_vendedor,distri_pedido.grupo_cajero"
TOTAL = 2 * 36000 + 3 * 15000


@tagged("post_install", "-at_install", "distri_v129_140")
class TestV129140VentaLocal(t130.TestV12930NuevaVenta):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param(
            PARAM_JOURNAL, cls.company_data["default_journal_cash"].code)

        def user(login, groups):
            return new_test_user(
                cls.env, login=login, name=login, groups="base.group_user," + groups,
                company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])

        cls.local = user("local_v140", VENDE + "," + GRUPO_VENTA_LOCAL)
        cls.local2 = user("local2_v140", VENDE + "," + GRUPO_VENTA_LOCAL)
        cls.sin_grupo = user("singrupo_v140", VENDE)
        cls.sin_cajero = user("sincajero_v140",
                              "distri_pedido.grupo_vendedor," + GRUPO_VENTA_LOCAL)
        cls.denis = user("denis_v140",
                         "distri_pedido.grupo_administracion,distri_pedido.grupo_cajero")
        # another seller's customer, as in production
        cls.cliente.user_id = cls.vendedor

    def setUp(self):
        super().setUp()
        self._flag()
        self.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "1")

    # ------------------------------------------------------------ helpers

    def _abrir(self, user, fondo="0"):
        return self.env["distri.caja"].with_user(user).open_session(fondo).sudo()

    def _vender(self, user=None):
        self._login(user or self.local)
        order, url = self._order_of(self._post("mostrador"))
        return order.sudo(), url

    def _token(self):
        return t130.CSRF_RE.search(self.url_open("/nueva-venta").text).group(1)

    def _entregar(self, order, **data):
        values = {"csrf_token": self._token(), "mostrador": "1", "nv": "1", "bultos": "1",
                  "transferencia": "no", "efectivo": str(TOTAL), "modo_efectivo": "order"}
        values.update(data)
        res = self.url_open("/deposito/entrega/%s" % order.id, data=values,
                            headers=t130.FETCH, allow_redirects=False)
        self.env.invalidate_all()
        return res

    # ------------------------------------------------------------ allowed

    def test_sells_delivers_and_the_cash_is_in_his_own_caja(self):
        mia, otra = self._abrir(self.local), self._abrir(self.denis)
        order, url = self._vender()
        self.assertEqual(url, "/deposito/entrega/%s?mostrador=1&nv=1" % order.id)
        self.assertEqual((order.state, order.distri_armado), ("sale", "armado"))
        self.assertEqual(order.amount_total, TOTAL)
        self.assertEqual(order.user_id, self.local)
        self.assertEqual(order.distri_armador_id, self.local)
        self.assertEqual(order.distri_mostrador_user_id, self.local)
        self.assertEqual(order.invoice_ids.state, "posted")
        self.assertEqual(set(order.picking_ids.mapped("state")), {"done"})
        page = self.url_open(url)
        self.assertEqual(page.status_code, 200, page.text[:300])
        self.assertIn('id="dp-entrega"', page.text)
        self.assertNotIn('href="/deposito"', page.text)
        hecho = self.url_open("/nueva-venta/hecho/%s?mostrador=1" % order.id)
        self.assertIn("/deposito/entrega/%s" % order.id, hecho.text)

        res = self._entregar(order)
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertEqual(res.json()["url"], "/nueva-venta/hecho/%s?mostrador=1" % order.id)
        self.assertEqual(order.distri_delivery_state, "delivered")
        self.assertEqual(order.invoice_ids.amount_residual, 0)
        # read straight from the table: nobody opened /caja yet
        self.assertEqual(mia.movement_ids.mapped("amount"), [TOTAL])
        self.assertEqual(mia.movement_ids.kind, "cobro")
        self.assertFalse(otra.movement_ids)
        self.assertEqual(order.distri_stop_ids.route_id.driver_id, self.local)
        # another cashier is not offered that money
        _routes, boxes = self.env["distri.caja"].with_user(self.denis).pending_receptions()
        self.assertNotIn(order.distri_stop_ids.route_id, boxes)

    def test_opens_and_closes_only_his_own_caja(self):
        mia, otra = self._abrir(self.local), self._abrir(self.denis)
        order, _url = self._vender()
        self._entregar(order)
        with self.assertRaises(AccessError):
            otra.with_user(self.local).close_session({}, other="0")
        with self.assertRaises(AccessError):
            otra.with_user(self.local).read(["expected"])
        mia.with_user(self.local).close_session({}, other=str(TOTAL))
        self.assertEqual((mia.state, mia.difference), ("closed", 0))
        self.assertEqual(order.distri_stop_ids.route_id.state, "settled")
        self.assertEqual(otra.state, "open")

    def test_from_the_autosaved_draft_of_the_screen(self):
        """What the screens really do: the cart is a draft before the sale."""
        mia = self._abrir(self.local)
        self._login(self.local)
        datos = {"cliente": {"id": self.cliente.id}, "renglones": self._cart(),
                 "salida": "mostrador", "campos": {}, "extras": {}, "encomienda": False,
                 "pago_destino": False, "lista": ""}
        res = self.url_open("/nueva-venta/borrador", data={
            "csrf_token": self._token(), "datos": json.dumps(datos)}, headers=t130.FETCH)
        self.assertEqual(res.status_code, 200, res.text[:300])
        borrador = self.env["sale.order"].browse(res.json()["id"]).sudo()
        order, _url = self._order_of(self._post("mostrador", borrador_id=str(borrador.id)))
        self.assertEqual(order, borrador, "the same record goes on")
        self.assertEqual((borrador.amount_total, borrador.user_id), (TOTAL, self.local))
        self.assertEqual(self._entregar(borrador).status_code, 200)
        self.assertEqual(mia.movement_ids.mapped("amount"), [TOTAL])

    def test_the_pc_layout_delivers_too(self):
        self._abrir(self.local)
        order, _url = self._vender()
        res = self.url_open("/nueva-venta/planilla/venta/%s" % order.id)
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertIn('"pedido": %s' % float(TOTAL), res.text)

    def test_transfer_sent_later_stays_at_his_name(self):
        self._abrir(self.local)
        order, _url = self._vender()
        res = self._entregar(order, efectivo="0", transferencia="yes",
                             importe_transf=str(TOTAL), comprobante="despues")
        self.assertEqual(res.status_code, 200, res.text[:300])
        page = self.url_open("/deposito/reclamar")
        self.assertEqual(page.status_code, 200)
        self.assertIn(order.name, page.text)

    # ------------------------------------------------------------ his limits

    def test_exits_and_screens(self):
        self.assertEqual(salidas_de(self.local), ["armar", "mostrador", "presupuesto"])
        self.assertEqual(salidas_de(self.sin_grupo), ["armar", "presupuesto"])
        self.assertEqual(salidas_de(self.sin_cajero), ["armar", "presupuesto"])
        self.assertEqual(len(salidas_de(self.admin)), 4)
        self.assertFalse(vende_en_local(self.denis), "administración keeps its own rules")
        for group in ("account.group_account_invoice", "account.group_account_readonly",
                      "distri_pedido.grupo_administracion", "distri_pedido.grupo_armador"):
            self.assertFalse(self.local.has_group(group), group)
        self._login(self.local)
        for url in ("/deposito", "/deposito/mostrador", "/deposito/caja"):
            self.assertEqual(self.url_open(url).status_code, 403, url)

    def test_no_caja_no_sale(self):
        self._login(self.local)
        before = self.env["sale.order"].search_count([("partner_id", "=", self.cliente.id)])
        res = self._post("mostrador")
        self.assertEqual(res.status_code, 400)
        self.assertIn(SIN_CAJA, res.json()["error"])
        self.assertEqual(before, self.env["sale.order"].search_count(
            [("partner_id", "=", self.cliente.id)]), "nothing is left behind")

    def test_no_ya_entregado_nor_prices(self):
        self._abrir(self.local)
        self._login(self.local)
        self.assertEqual(self._post("entregado", fecha="2026-12-01", motivo="x").status_code, 403)
        cart = self._cart()
        cart[0]["precio"] = 1
        self.assertEqual(self._post("mostrador", cart=cart).status_code, 403)

    def test_a_price_written_on_the_quotation_is_not_sold(self):
        self._abrir(self.local)
        order = self.env["sale.order"].with_user(self.local)._distri_nueva_venta_presupuesto(
            self.cliente.with_user(self.local), [(self.p1.with_user(self.local), 1)])
        order.order_line.write({"price_unit": 1, "distri_precio_manual": True})
        order.action_distri_counter_sale()
        self.assertEqual(order.sudo().amount_total, 36000)

    def test_only_his_own_quotations(self):
        self._abrir(self.local)
        ajeno = self.env["sale.order"].with_user(self.admin)._distri_nueva_venta_presupuesto(
            self.cliente, [(self.p1, 1)])
        ajeno.sudo().user_id = self.local
        with self.assertRaisesRegex(UserError, NO_ES_TUYA):
            ajeno.with_user(self.local).action_distri_counter_sale()
        propio = self.env["sale.order"].with_user(self.local)._distri_nueva_venta_presupuesto(
            self.cliente.with_user(self.local), [(self.p1.with_user(self.local), 1)])
        propio.sudo().action_confirm()
        with self.assertRaisesRegex(UserError, SOLO_PRESUPUESTO):
            propio.action_distri_counter_sale()

    def test_delivers_only_his_own_counter_sale(self):
        self._abrir(self.local)
        self._abrir(self.local2)
        order, _url = self._vender(self.local2)
        order.user_id = self.local  # he reads it, and it is still not his
        self._login(self.local)
        self.assertEqual(self.url_open("/deposito/entrega/%s" % order.id).status_code, 403)
        self.assertEqual(self._entregar(order).status_code, 403)
        self.assertNotEqual(order.distri_delivery_state, "delivered")
        with self.assertRaisesRegex(UserError, NO_ES_TUYA):
            order.with_user(self.local).action_distri_depot_delivery()
        with self.assertRaises(AccessError):
            order.with_user(self.local).write({"distri_mostrador_user_id": self.local.id})
        with self.assertRaises(AccessError):
            self.env["distri.depot.delivery"].with_user(self.local).create(
                {"order_id": order.id})

    def test_never_receives_another_cashiers_box(self):
        self._abrir(self.local)
        box = self.env["distri.route"].with_user(self.denis)._depot_route_for().sudo()
        caja = self.env["distri.caja"].with_user(self.local)
        self.assertNotIn(box, caja.pending_receptions()[1])
        with self.assertRaisesRegex(UserError, "otro cajero"):
            caja.current_for().with_user(self.local).receive_route(box, "0")
        self._login(self.local)
        self.assertEqual(self.url_open("/caja/rendicion/%s" % box.id).status_code, 404)
        # a cashier without the group: as before
        self.assertIn(box, self.env["distri.caja"].with_user(
            self.sin_grupo).pending_receptions()[1])

    # ------------------------------------------------------------ without the group

    def test_without_the_group_every_post_is_refused(self):
        self._abrir(self.local)
        self._abrir(self.sin_grupo)
        order, _url = self._vender()
        for user in (self.sin_grupo, self.vendedor, self.sin_cajero):
            order.user_id = user
            self._login(user)
            self.assertEqual(self._post("mostrador").status_code, 403, user.login)
            self.assertEqual(self._entregar(order).status_code, 403, user.login)
            for url in ("/deposito/mostrador/%s", "/pedidos/%s/cobrar"):
                res = self.url_open(url % order.id, data={"csrf_token": self._token()},
                                    allow_redirects=False)
                self.assertEqual(res.status_code, 403, "%s %s" % (user.login, url))
            with self.assertRaises(UserError):
                order.with_user(user).action_distri_counter_sale()
        self.assertNotEqual(order.distri_delivery_state, "delivered")

    def test_administracion_as_before(self):
        order, _url = self._vender(self.admin)
        res = self._entregar(order)
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertEqual(order.distri_delivery_state, "delivered")


# the inherited cases already run in their own module
for _name in [n for n, f in vars(t130.TestV12930NuevaVenta).items()
              if n.startswith("test_") and callable(f)]:
    setattr(TestV129140VentaLocal, _name, None)
