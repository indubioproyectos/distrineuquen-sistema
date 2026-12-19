"""19.0.1.129.126 (S01473, Chapelco 19/12): a «Venta en mostrador» is packed
and invoiced before the depot form is posted, and the packing triggered the
automatic pre-assignment, which put it on a route («Preasignación
automática: va en la Ruta N») and then the depot refused to deliver it.

`action_distri_counter_sale` marks the order `distri_venta_mostrador` in the
same transaction as the packing, and the automatic pre-assignment
(`_preassign_free`) skips it. The dispatcher may still drag it onto a route,
the «pendientes de mostrador» warning still lists it while it waits at the
depot, and a packed order of the same kind of customer is still placed."""
from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.distri_pedido.models import preasignacion as pre
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar

from . import test_v129_101_nueva_venta_barra as t101

DAYS = ("dia_lunes", "dia_martes", "dia_miercoles", "dia_jueves", "dia_viernes", "dia_sabado")


@tagged("post_install", "-at_install", "distri_v129_126", "distri_v129_126_venta_mostrador")
class TestV129126VentaMostrador(t101.V129101Case):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Route = cls.env["distri.route"].sudo()
        # the copy of production has routes of today: out of the way, one by
        # one (as PlanningMixin), so the zone routes are the test's
        far = fields.Date.add(today_ar(), days=400)
        for route in Route.search([
                ("kind", "=", "route"), "|", ("state", "=", "draft"),
                ("date", ">=", fields.Date.subtract(today_ar(), days=2))]):
            route.write({"date": far})
        params = cls.env["ir.config_parameter"].sudo()
        params.set_param(pre.PARAM_ON, "1")
        params.set_param(pre.PARAM_PAUSE, "0")
        # the copy of production may hold packed orders: they are not the test's
        Route._planning_depot_orders()[0].write({"distri_preassign_manual": True})
        # no town route takes anything, whatever weekday it runs
        cls.env["distri.zona"].sudo().search([]).filtered(
            lambda z: pre.plain(z.name) in ("centenario", "plottier", "senillosa")).write(
                {campo: False for campo in DAYS})
        depot, _eton = Route._preassign_depot_eton()
        # a Neuquén customer with a confirmed point 4 km from the depot
        cls.neuquen = cls.env["res.partner"].create({
            "name": "CHAPELCO V126", "street": "Belgrano 126", "city": "Neuquén",
            "distri_whatsapp": "2995126126",
            "partner_latitude": depot[0] + 0.03, "partner_longitude": depot[1] - 0.03})

    # ------------------------------------------------------------ helpers

    def _nq_quotation(self):
        return self.env["sale.order"].create({
            "partner_id": self.neuquen.id, "pricelist_id": self.pricelist.id,
            "user_id": self.vendedor.id,
            "order_line": [Command.create({
                "product_id": self.product_a.id, "product_uom_qty": 10,
                "price_unit": 100.0, "tax_ids": [Command.clear()]})],
        })

    def _counter_sale(self):
        order = self._nq_quotation()
        action = order.with_user(self.admin).action_distri_counter_sale()
        self.assertEqual(action["res_model"], "distri.depot.delivery")
        self.assertEqual((order.state, order.distri_armado), ("sale", "armado"))
        return order

    def _a_armar(self):
        """A normal order: confirmed, then packed by the packer."""
        order = self._nq_quotation()
        order.action_confirm()
        self.assertEqual(order.distri_tomar(), "")
        self.assertEqual(order.distri_terminar(2), "")
        return order

    def _on_route(self, order):
        """Its active stop on a delivery route (the depot delivery's own
        stop is on the day's «depot» route, not a route)."""
        return self.env["distri.route"]._planning_active_stops(order).filtered(
            lambda s: s.route_id.kind == "route")

    def _run(self):
        return self.env["distri.route"]._preassign_run()

    def _pendientes(self):
        return {r["name"]: r["kind"] for r in self.env["sale.order"]._distri_pendientes_mostrador()}

    # ------------------------------------------------------------ tests

    def test_the_mark(self):
        venta = self._counter_sale()
        self.assertTrue(venta.distri_venta_mostrador)
        self.assertFalse(self._a_armar().distri_venta_mostrador)
        self.assertFalse(venta.copy().distri_venta_mostrador)
        self.assertNotEqual(venta.distri_entrega, "retira", "the delivery choice is not touched")
        # «Cobrar»: an order already confirmed that nobody packed
        orden = self._nq_quotation()
        orden.action_confirm()
        orden.with_user(self.admin).action_distri_counter_sale()
        self.assertTrue(orden.distri_venta_mostrador)

    def test_the_preassignment_skips_a_counter_sale_and_places_the_others(self):
        venta = self._counter_sale()
        normal = self._a_armar()
        free, _held = self.env["distri.route"]._planning_depot_orders()
        self.assertIn(venta, free, "it stays in «Por asignar» for the dispatcher")
        self._run()
        self.assertFalse(self._on_route(venta), "the counter sale is never put on a route")
        stop = self._on_route(normal)
        self.assertTrue(stop, "a packed «A armar» order of the same customer is still placed")
        self.assertTrue(stop.distri_preassigned)
        self.assertIn(stop.route_id.distri_preassign_zone, ("a", "b"))
        # the mark is what keeps it out: without it the rule places it
        venta.sudo().distri_venta_mostrador = False
        self._run()
        self.assertTrue(self._on_route(venta))

    def test_pending_at_the_counter_until_delivered_at_the_depot(self):
        venta = self._counter_sale()
        self._run()
        self.assertEqual(self._pendientes().get(venta.name), "sin_entregar",
                         "an unpaid counter sale is still in «pendientes de mostrador»")
        action = venta.with_user(self.admin).action_distri_depot_delivery()
        self.env["distri.depot.delivery"].with_user(self.admin).with_context(
            action["context"]).create({"transfer": "no", "cash": 1000}).action_confirm()
        self.assertEqual(venta.distri_delivery_state, "delivered")
        self.assertFalse(self._on_route(venta))
        self.assertNotIn(venta.name, self._pendientes())

    def test_the_dispatcher_may_still_put_it_on_a_route(self):
        venta = self._counter_sale()
        self._run()
        Route = self.env["distri.route"].with_user(self.admin)
        route = Route.planning_create(today_ar(), "1", self.repartidor)
        Route.planning_move(venta.with_user(self.admin), route.with_user(self.admin), None)
        self.assertEqual(self._on_route(venta).route_id, route)
        self._run()
        self.assertEqual(self._on_route(venta).route_id, route, "the rule never moves it")

    def test_the_zone_button_skips_a_counter_sale(self):
        """19.0.1.129.127: «Asignar pedidos armados de las zonas»
        (action_assign_orders) does not take a counter sale either; a packed
        order of the same zone is taken, and the counter sale is still in
        «Por asignar» and may be dragged onto the route by hand."""
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        venta = self._counter_sale()
        normal = self._a_armar()
        zone = venta._distri_route_zone()
        self.assertTrue(zone, "the customer has a zone")
        self.assertEqual(normal._distri_route_zone(), zone)
        self.assertFalse(self._on_route(venta) | self._on_route(normal))
        Route = self.env["distri.route"].with_user(self.admin)
        route = Route.planning_create(today_ar(), "1", self.repartidor)
        route.sudo().zone_ids = zone
        route.with_user(self.admin).action_assign_orders()
        self.assertEqual(self._on_route(normal).route_id, route, "a packed order is taken")
        self.assertFalse(self._on_route(venta), "the counter sale is not taken")
        free, _held = self.env["distri.route"]._planning_depot_orders()
        self.assertIn(venta, free, "it is still in «Por asignar»")
        Route.planning_move(venta.with_user(self.admin), route, None)
        self.assertEqual(self._on_route(venta).route_id, route, "moved by hand")
