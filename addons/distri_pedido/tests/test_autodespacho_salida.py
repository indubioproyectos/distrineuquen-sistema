"""A route whose driver may self-dispatch (administración or gerencia,
models/despacho.py `can_self_dispatch`) leaves without «Control de carga»:
the departure ticks every order for him and controls the route. Ordinary
drivers keep the double control."""
from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.models.despacho import SKIP_DISPATCH_NOTE
from odoo.addons.distri_pedido.tests.test_reparto import RepartoMixin


@tagged("post_install", "-at_install", "distri_autodespacho")
class TestSkipDispatch(RepartoMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_reparto()
        company = cls.env.company

        def user(login, name, groups):
            return new_test_user(cls.env, login=login, name=name, groups=groups,
                                 company_id=company.id, company_ids=[Command.set(company.ids)])

        cls.boss = user("jefe_autodespacho", "Jefe Autodespacho",
                        "base.group_user,distri_pedido.grupo_gerencia")
        cls.dispatcher = user("despacho_autodespacho", "Despacho Autodespacho",
                              "base.group_user,distri_pedido.grupo_administracion")
        cls.product = cls.env["product.product"].create({
            "name": "Producto salida sin control", "list_price": 100, "type": "consu",
            "taxes_id": [Command.clear()]})
        cls.customers = cls.env["res.partner"].create([
            {"name": "KIOSCO AUTODESPACHO %s" % n, "street": "Calle %s" % n, "city": "Neuquén"}
            for n in (1, 2, 3)])

    def _new_route(self, driver):
        orders = self.env["sale.order"]
        for customer in self.customers:
            orders |= self._order(customer, self.product, qty=1)
        route = self._route(orders, driver=driver, on_road=False)
        self.assertEqual(route.state, "draft")
        return route

    def _depart(self, route):
        return self._sync([self._event(route, "depart", {})], user=route.driver_id)

    def _skip_notes(self, route):
        body = SKIP_DISPATCH_NOTE % route.driver_id.name
        return route.message_ids.filtered(lambda m: body in (m.body or ""))

    def test_self_dispatch_driver_departs_with_no_ticks(self):
        route = self._new_route(self.boss)
        res = self._depart(route)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(route.state, "on_route")
        stops = route.stop_ids
        self.assertTrue(all(stops.mapped("loaded")))
        # loads marked in route order; 19.0.1.129.116: no real loading, so
        # it leaves in the route's order («Sale con el orden de la ruta»)
        self.assertEqual(stops.sorted(lambda s: (s.sequence, s.id)).mapped("load_sequence"), [1, 2, 3])
        self.assertTrue(any("orden de la ruta" in (m.body or "") for m in route.message_ids))
        self.assertTrue(all(stops.mapped("dispatch_checked")))
        self.assertEqual(stops.dispatch_checked_by_id, self.boss)
        self.assertTrue(all(stops.mapped("dispatch_checked_at")))
        self.assertTrue(route.departure_controlled_at)
        self.assertEqual(route.departure_controlled_by_id, self.boss)
        self.assertFalse(route.dispatch_missing)
        self.assertEqual(len(self._skip_notes(route)), 1)
        # the same «Salir a repartir» again: nothing more
        res = self._depart(route)
        self.assertEqual(len(self._skip_notes(route)), 1)

    def test_his_own_ticks_keep_their_place(self):
        route = self._new_route(self.boss)
        first, second, third = route.stop_ids.sorted(lambda s: (s.sequence, s.id))
        visits = route.stop_ids.sorted(lambda s: (s.sequence, s.id)).ids
        self._sync([self._event(route, "load", {"stop_id": third.id, "loaded": True})],
                   user=self.boss)
        self.assertEqual(third.load_sequence, 1)
        res = self._depart(route)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual((third.load_sequence, first.load_sequence, second.load_sequence),
                         (1, 2, 3))
        self.assertEqual(route.stop_ids.sorted(lambda s: (s.sequence, s.id)).ids, visits,
                         "filled for him: the visits keep the route's order")

    def test_fully_ticked_self_dispatch_still_reverses_the_load(self):
        route = self._new_route(self.boss)
        first, second, third = route.stop_ids.sorted(lambda s: (s.sequence, s.id))
        self._sync([self._event(route, "load", {"stop_id": s.id, "loaded": True})
                    for s in (first, second, third)], user=self.boss)
        route.stop_ids.with_user(self.boss).sudo(False).action_dispatch_check()
        self._depart(route)
        self.assertEqual(route.stop_ids.sorted(lambda s: (s.sequence, s.id)).ids,
                         [third.id, second.id, first.id], "a real load: reverse of the loading")

    def test_fully_ticked_by_hand_is_not_a_departure_without_control(self):
        route = self._new_route(self.boss)
        self._sync([self._event(route, "load", {"stop_id": s.id, "loaded": True})
                    for s in route.stop_ids], user=self.boss)
        route.stop_ids.with_user(self.boss).sudo(False).action_dispatch_check()
        res = self._depart(route)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(route.state, "on_route")
        self.assertFalse(self._skip_notes(route))

    def test_left_at_depot_stays(self):
        route = self._new_route(self.boss)
        stop = route.stop_ids[:1]
        order = stop.order_id
        left = stop.with_user(self.dispatcher).sudo(False).action_leave_at_depot("No entra")
        res = self._depart(route)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertTrue(left.exists())
        self.assertNotIn(order, route.stop_ids.order_id)
        self.assertEqual(len(route.stop_ids), 2)
        self.assertTrue(all(route.stop_ids.mapped("dispatch_checked")))

    def test_ordinary_driver_still_needs_the_control(self):
        route = self._new_route(self.driver)
        res = self._depart(route)
        self.assertEqual(res[0]["status"], "error")
        self.assertIn("Todavía no podés salir", res[0]["error"])
        self.assertEqual(route.state, "draft")
        self.assertFalse(any(route.stop_ids.mapped("loaded")))
        self.assertFalse(any(route.stop_ids.mapped("dispatch_checked")))
        self.assertFalse(route.departure_controlled_at)
        self.assertFalse(self._skip_notes(route))

    def test_controlled_on_despacho_fills_the_ticks(self):
        route = self._new_route(self.boss)
        route.with_user(self.dispatcher).sudo(False).action_mark_controlled()
        self.assertEqual(route.departure_controlled_by_id, self.dispatcher)
        self.assertTrue(all(route.stop_ids.mapped("loaded")))
        self.assertEqual(route.stop_ids.dispatch_checked_by_id, self.dispatcher,
                         "19.0.1.129.116: who controlled, not the driver")
        self.assertEqual(len(self._skip_notes(route)), 1)
        res = self._depart(route)
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(route.departure_controlled_by_id, self.dispatcher, "kept")

    def test_payloads_carry_the_flag(self):
        mine, plain = self._new_route(self.boss), self._new_route(self.driver)
        self.assertTrue(mine._app_payload()["skip_dispatch"])
        self.assertFalse(plain._app_payload()["skip_dispatch"])
        self.assertTrue(mine._load_status_payload()["skip_dispatch"])
        self.assertFalse(plain._load_status_payload()["skip_dispatch"])
        self.assertTrue(mine.with_user(self.dispatcher)._despacho_card()["skip_dispatch"])
        self.assertTrue(mine.with_user(self.dispatcher)._despacho_payload()["skip_dispatch"])
        self.assertFalse(plain.with_user(self.dispatcher)._despacho_card()["skip_dispatch"])

    def test_app_and_board_show_it(self):
        """The phone branches on the flag; /despacho labels the route."""
        import os
        base = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "src")
        with open(os.path.join(base, "reparto", "app3.js"), encoding="utf-8") as f:
            app = f.read()
        self.assertIn("S.route.skip_dispatch", app)
        self.assertIn("Iniciar ruta", app)
        with open(os.path.join(base, "despacho", "despacho.js"), encoding="utf-8") as f:
            self.assertIn("SIN CONTROL: AUTODESPACHO", f.read())
