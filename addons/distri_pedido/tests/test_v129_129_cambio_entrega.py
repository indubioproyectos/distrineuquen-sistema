"""19.0.1.129.129: «Pasar a reparto» for a «Venta de mostrador» and for an
order «Retira en el depósito» (models/cambio_entrega.py), from Planificación.

After the switch the order is placed like any packed delivery order (the
automatic pre-assignment, the zone button, dragged by hand). Refused when
it was already delivered at the depot, charged on its invoice, on a route
that left, in a zone that picks up at the depot, or by a seller. Synthetic
data, on the 129.126 counter-sale setup."""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.models import preasignacion as pre
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v110_planificacion import CSRF_RE, FETCH

from . import test_v129_126_venta_mostrador as t126


class _CounterBase(t126.TestV129126VentaMostrador):
    """The 129.126 setup and helpers, without its tests."""


for _name in [n for n in dir(t126.TestV129126VentaMostrador)
              if n.startswith("test_") and callable(getattr(t126.TestV129126VentaMostrador, n))]:
    setattr(_CounterBase, _name, None)


@tagged("post_install", "-at_install", "distri_v129_129", "distri_v129_129_cambio_entrega")
class TestV129129CambioEntrega(_CounterBase):

    def _pickup_order(self):
        """A Neuquén order «Retira en el depósito», packed."""
        order = self._nq_quotation()
        order.distri_entrega = "retira"
        order.action_confirm()
        self.assertEqual(order.distri_tomar(), "")
        self.assertEqual(order.distri_terminar(2), "")
        return order

    def _free(self):
        return self.env["distri.route"]._planning_depot_orders()[0]

    def _notes(self, order, text):
        return order.message_ids.filtered(lambda m: text in (m.body or ""))

    # ------------------------------------------------------------ counter sale

    def test_counter_sale_to_delivery_is_placed_by_the_rule(self):
        venta = self._counter_sale()
        self._run()
        self.assertFalse(self._on_route(venta))
        venta.with_user(self.admin).action_distri_mostrador_a_reparto()
        self.assertFalse(venta.distri_venta_mostrador)
        self.assertTrue(self._notes(venta, "Pasado de venta de mostrador a reparto"))
        self._run()
        stop = self._on_route(venta)
        self.assertTrue(stop, "the pre-assignment places it like any packed order")
        self.assertTrue(stop.distri_preassigned)
        with self.assertRaisesRegex(UserError, "no es una venta de mostrador"):
            venta.with_user(self.admin).action_distri_mostrador_a_reparto()

    def test_counter_sale_to_delivery_is_taken_by_the_zone_button(self):
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        venta = self._counter_sale()
        Route = self.env["distri.route"].with_user(self.admin)
        route = Route.planning_create(today_ar(), "1", self.repartidor)
        route.sudo().zone_ids = venta._distri_route_zone()
        route.action_assign_orders()
        self.assertFalse(self._on_route(venta))
        venta.with_user(self.admin).action_distri_mostrador_a_reparto()
        route.action_assign_orders()
        self.assertEqual(self._on_route(venta).route_id, route)

    def test_counter_sale_delivered_at_the_depot_is_refused(self):
        venta = self._counter_sale()
        action = venta.with_user(self.admin).action_distri_depot_delivery()
        self.env["distri.depot.delivery"].with_user(self.admin).with_context(
            action["context"]).create({"transfer": "no", "cash": 1000}).action_confirm()
        with self.assertRaisesRegex(UserError, "ya se entregó"):
            venta.with_user(self.admin).action_distri_mostrador_a_reparto()
        self.assertTrue(venta.distri_venta_mostrador, "nothing changed")

    def test_counter_sale_charged_on_its_invoice_is_refused(self):
        venta = self._counter_sale()
        invoice = venta.invoice_ids.filtered(lambda m: m.state == "posted")
        self.assertTrue(invoice)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids).create(
            {"amount": 100.0})._create_payments()
        self.assertNotEqual(invoice.payment_state, "not_paid")
        with self.assertRaisesRegex(UserError, "ya tiene un cobro registrado"):
            venta.with_user(self.admin).action_distri_mostrador_a_reparto()
        self.assertTrue(venta.distri_venta_mostrador)

    def test_counter_sale_on_a_route_that_left_is_refused(self):
        venta = self._counter_sale()
        Route = self.env["distri.route"].with_user(self.admin)
        route = Route.planning_create(today_ar(), "1", self.repartidor)
        Route.planning_move(venta.with_user(self.admin), route.with_user(self.admin), None)
        route.sudo().write({"state": "on_route"})
        with self.assertRaisesRegex(UserError, "ya salió"):
            venta.with_user(self.admin).action_distri_mostrador_a_reparto()

    def test_only_administracion_and_gerencia(self):
        venta = self._counter_sale()
        with self.assertRaisesRegex(UserError, "Solo administración y gerencia"):
            venta.with_user(self.vendedor).action_distri_mostrador_a_reparto()
        pickup = self._pickup_order()
        with self.assertRaisesRegex(UserError, "Solo administración y gerencia"):
            pickup.with_user(self.vendedor).action_distri_retiro_a_reparto()

    # ------------------------------------------------------------ depot pickup

    def test_pickup_to_delivery_enters_the_planning(self):
        order = self._pickup_order()
        self.assertNotIn(order, self._free(), "«Retira en el depósito» is not on the board")
        board = self.env["distri.route"].with_user(self.admin)._planning_board()
        row = [p for p in board["pickup_orders"] if p["id"] == order.id]
        self.assertEqual(len(row), 1)
        self.assertTrue(row[0]["switch"])
        order.with_user(self.admin).action_distri_retiro_a_reparto()
        self.assertEqual(order.distri_entrega, "domicilio")
        self.assertFalse(order.distri_encomienda, "a Neuquén customer is a delivery")
        self.assertTrue(self._notes(order, "Pasado de «Retira en el depósito» a reparto"))
        self.assertIn(order, self._free(), "now in «Por asignar»")
        self._run()
        self.assertTrue(self._on_route(order), "and the pre-assignment places it")
        with self.assertRaisesRegex(UserError, "no es para retirar"):
            order.with_user(self.admin).action_distri_retiro_a_reparto()

    def test_pickup_zone_is_refused(self):
        zone = self.env["distri.zona"].create({"name": "Catriel V129", "retira_deposito": True})
        order = self._pickup_order()
        order.sudo().distri_zona_id = zone
        board = self.env["distri.route"].with_user(self.admin)._planning_board()
        row = [p for p in board["pickup_orders"] if p["id"] == order.id]
        self.assertFalse(row and row[0]["switch"], "no button for a pickup zone")
        with self.assertRaisesRegex(UserError, "retiran en el depósito"):
            order.with_user(self.admin).action_distri_retiro_a_reparto()
        self.assertEqual(order.distri_entrega, "retira")

    def test_pickup_delivered_at_the_depot_is_refused(self):
        order = self._pickup_order()
        action = order.with_user(self.admin).action_distri_depot_delivery()
        self.env["distri.depot.delivery"].with_user(self.admin).with_context(
            action["context"]).create({"transfer": "no", "cash": 1000}).action_confirm()
        with self.assertRaisesRegex(UserError, "ya se entregó"):
            order.with_user(self.admin).action_distri_retiro_a_reparto()
        self.assertEqual(order.distri_entrega, "retira")

    # ------------------------------------------------------------ the board

    def _post(self, action, data):
        token = CSRF_RE.search(self.url_open("/rutas").text).group(1)
        data = dict(data, csrf_token=token, fecha=fields.Date.to_string(today_ar()))
        return self.url_open("/rutas/accion/%s" % action, data=data, headers=FETCH)

    def test_board_buttons(self):
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        venta = self._counter_sale()
        pickup = self._pickup_order()
        self.authenticate(self.admin.login, self.admin.login)
        html = self.url_open("/rutas").text
        self.assertIn('data-rt-mostrador="%s"' % venta.id, html)
        self.assertIn('data-rt-retiro="%s"' % pickup.id, html)
        self.assertIn("Venta de mostrador", html)
        res = self._post("mostrador", {"order_id": venta.id})
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertIn("pasó de venta de mostrador a reparto", res.json()["message"])
        self.assertNotIn('data-rt-mostrador="%s"' % venta.id, res.json()["html"])
        res = self._post("retiro", {"order_id": pickup.id})
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertIn("pasó a reparto", res.json()["message"])
        self.assertNotIn('data-rt-retiro="%s"' % pickup.id, res.json()["html"])
        venta.invalidate_recordset()
        pickup.invalidate_recordset()
        self.assertFalse(venta.distri_venta_mostrador)
        self.assertEqual(pickup.distri_entrega, "domicilio")
        # a refusal comes back as the reason
        res = self._post("mostrador", {"order_id": venta.id})
        self.assertEqual(res.status_code, 400)
        self.assertIn("no es una venta de mostrador", res.json()["error"])

