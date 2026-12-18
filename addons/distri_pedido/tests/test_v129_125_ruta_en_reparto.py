"""19.0.1.129.125: the planning board's batch move with «Deshacer»
(models/planificacion.py planning_move_many / planning_undo), «Reabrir
carga» and «Sumar a la ruta en reparto» (models/ruta_en_reparto.py,
static/src/reparto/app3.js + app4.js)."""
import os
import re

from odoo import fields
from odoo.exceptions import UserError
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, tagged

from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v110_planificacion import CSRF_RE, FETCH, PlanningMixin


class CarrilesMixin(PlanningMixin):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_planning()

    def setUp(self):
        super().setUp()
        self.o1, self.o2, self.o3 = self.orders
        self.r1 = self._new_route(self.driver)
        self.r2 = self._new_route(self.other_driver)

    # ------------------------------------------------------------ helpers

    def _post(self, action, data):
        csrf = CSRF_RE.search(self.url_open("/rutas").text).group(1)
        data = dict(data, csrf_token=csrf, fecha=fields.Date.to_string(today_ar()))
        return self.url_open("/rutas/accion/%s" % action, data=data, headers=FETCH)

    def _many(self, orders, route=None, handoff=None, user=None):
        Route = self._planner(user)
        return Route.planning_move_many(orders.with_user(user or self.admin),
                                        route.with_user(user or self.admin) if route else None,
                                        handoff)

    def _control(self, route):
        """Every order ticked by the driver and the depot, then «Controlado»."""
        self._sync([self._event(route, "load", {"stop_id": s.id, "loaded": True})
                    for s in route.stop_ids], user=route.driver_id)
        route.stop_ids.with_user(self.admin).action_dispatch_check()
        route.with_user(self.admin).action_mark_controlled()

    def _route_of(self, order):
        return self._planner()._planning_source(order)

    def _lane(self, html, route):
        """The HTML of one route's lane."""
        start = html.index('data-route="%s"' % route.id)
        end = html.find('<section class="rt-lane', start)
        return html[start:end if end > 0 else len(html)]


@tagged("post_install", "-at_install", "distri_v129_125")
class TestRutaEnReparto(CarrilesMixin, HttpCase):

    # ------------------------------------------------------------ batch

    def test_batch_move_reports_and_undoes(self):
        result = self._many(self.o1 | self.o2, self.r1)
        self.assertEqual(result["moved"], self.o1 | self.o2)
        self.assertEqual(sorted(result["undo"]), sorted([(self.o1.id, 0), (self.o2.id, 0)]))
        self.assertEqual(self._route_of(self.o1), self.r1)
        # one order ticked on the truck stays, the rest move, and it is said why
        self._sync([self._event(self.r1, "load", {"stop_id": self.o1.distri_stop_ids.id,
                                                   "loaded": True})])
        self.authenticate(self.admin.login, self.admin.login)
        res = self._post("mover_varios", {"order_ids": "%s,%s" % (self.o1.id, self.o2.id),
                                          "route_id": self.r2.id}).json()
        self.assertTrue(res["ok"], res)
        self.assertEqual(self._route_of(self.o2), self.r2)
        self.assertEqual(self._route_of(self.o1), self.r1)
        self.assertIn("arriba de la camioneta", res["message"])
        self.assertEqual(res["undo"], "%s:%s" % (self.o2.id, self.r1.id))
        # «Deshacer»: back where it was, with the same rules
        res = self._post("deshacer", {"moves": res["undo"]}).json()
        self.assertTrue(res["ok"], res)
        self.assertEqual(self._route_of(self.o2), self.r1)
        self.assertIn("volvió a donde estaba", res["message"])
        # back to the depot in one go
        res = self._post("mover_varios", {"order_ids": "%s" % self.o2.id, "route_id": "0"}).json()
        self.assertTrue(res["ok"], res)
        self.assertFalse(self._route_of(self.o2))
        self.assertEqual(res["undo"], "%s:%s" % (self.o2.id, self.r1.id))

    def test_batch_nothing_moved_is_an_error(self):
        self._many(self.o1, self.r1)
        self._sync([self._event(self.r1, "load", {"stop_id": self.o1.distri_stop_ids.id,
                                                   "loaded": True})])
        self.authenticate(self.admin.login, self.admin.login)
        res = self._post("mover_varios", {"order_ids": str(self.o1.id), "route_id": self.r2.id})
        self.assertEqual(res.status_code, 400)
        self.assertIn("arriba de la camioneta", res.json()["error"])
        self.assertIn("html", res.json(), "the board comes back to repaint")

    def test_undo_keeps_the_rules(self):
        self._many(self.o1, self.r1)
        result = self._many(self.o1, self.r2)
        self.assertEqual(result["undo"], [(self.o1.id, self.r1.id)])
        self._many(self.o2, self.r1)
        self._control(self.r1)
        back, failed = self._planner().planning_undo(result["undo"])
        self.assertFalse(back)
        self.assertIn("ya se controló", failed[0][1])
        self.assertEqual(self._route_of(self.o1), self.r2)

    def test_batch_follows_the_customer(self):
        """Same customer together (19.0.1.119.0): the other order follows, also
        in a batch, and «Deshacer» brings both back."""
        sibling = self._order(self.o1.partner_id, self.product, qty=1, price=100)
        result = self._many(self.o1, self.r1)
        self.assertEqual(result["moved"], self.o1 | sibling)
        self.assertEqual(result["followers"], sibling)
        self.assertEqual(self._route_of(sibling), self.r1)
        back, failed = self._planner().planning_undo(result["undo"])
        self.assertFalse(failed)
        self.assertEqual(back, self.o1 | sibling)
        self.assertFalse(self._route_of(sibling))

    def test_planners_only(self):
        for user in (self.seller, self.packer, self.driver):
            with self.assertRaises(UserError):
                self._planner(user).planning_move_many(self.o1, self.r1)
            with self.assertRaises(UserError):
                self._planner(user).planning_undo([(self.o1.id, 0)])
            self.authenticate(user.login, user.login)
            res = self.url_open("/rutas/accion/mover_varios", data={"csrf_token": "x"},
                                headers=FETCH)
            self.assertIn(res.status_code, (400, 403), user.login)

    # ------------------------------------------------------------ «Reabrir carga»

    def test_reopen_load(self):
        self._many(self.o1 | self.o2, self.r1)
        with self.assertRaisesRegex(UserError, "no está controlada"):
            self.r1.with_user(self.admin).planning_reopen_load("Falta uno")
        self._control(self.r1)
        controller = self.r1.departure_controlled_by_id
        with self.assertRaisesRegex(UserError, "ya se controló"):
            self._move(self.o3, self.r1)
        for user in (self.seller, self.driver, self.packer):
            with self.assertRaises(UserError):
                self.r1.with_user(user).planning_reopen_load("No")
        with self.assertRaisesRegex(UserError, "motivo"):
            self.r1.with_user(self.admin).planning_reopen_load("   ")
        column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[self.r1.id]
        self.assertTrue(column["can_reopen_load"])
        self.assertFalse(column["editable"])
        self.authenticate(self.manager.login, self.manager.login)
        res = self._post("reabrir_carga", {"route_id": self.r1.id,
                                           "motivo": "Falta el pedido de la tarde"}).json()
        self.assertTrue(res["ok"], res)
        self.assertIn("reabierta", res["message"])
        self.assertFalse(self.r1.departure_controlled_at)
        self.assertFalse(self.r1.departure_controlled_by_id)
        self.assertEqual(self.r1.load_reopened_by_id, self.manager)
        self.assertTrue(self.r1.load_reopened_at)
        self.assertEqual(self.r1.load_reopen_reason, "Falta el pedido de la tarde")
        self.assertEqual(self.r1.load_reopen_count, 1)
        # a tracking message may come after it: look for the note itself
        body = " ".join(self.r1.message_ids.filtered(lambda m: "Carga reabierta" in (m.body or "")).mapped("body"))
        self.assertIn("Falta el pedido de la tarde", body)
        self.assertIn(controller.name, body)
        # planning again: a new order goes on, and the depot controls again
        self._many(self.o3, self.r1)
        self.assertEqual(self._route_of(self.o3), self.r1)
        with self.assertRaisesRegex(UserError, "doble control"):
            self.r1.with_user(self.admin).action_mark_controlled()
        self._control(self.r1)
        self.assertTrue(self.r1.departure_controlled_at)
        # the driver's phone sees the load open again (it polls `controlled`)
        self.r1.with_user(self.admin).planning_reopen_load("Otra vez")
        self.assertEqual(self.r1.load_reopen_count, 2)
        self.authenticate(self.driver.login, self.driver.login)
        load = self.url_open("/reparto/api/load?id=%s" % self.r1.id).json()["route"]
        self.assertFalse(load["controlled"])

    def test_reopen_load_refused_once_departed(self):
        self._many(self.o1, self.r1)
        self._depart(self.r1)
        self.assertEqual(self.r1.state, "on_route")
        with self.assertRaisesRegex(UserError, "ya salió"):
            self.r1.with_user(self.admin).planning_reopen_load("Tarde")

    # ------------------------------------------------------------ on the road

    def test_add_on_road(self):
        self._many(self.o1, self.r1)
        self._depart(self.r1)
        with self.assertRaisesRegex(UserError, "confirmá que querés sumarle"):
            self._many(self.o2, self.r1)
        with self.assertRaises(UserError):
            self._planner(self.seller).planning_move_many(self.o2, self.r1, "confirmed")
        result = self._many(self.o2, self.r1, "confirmed")
        self.assertEqual(result["moved"], self.o2)
        self.assertEqual(result["undo"], [], "a stop added on the road is the driver's")
        stop = self.o2.distri_stop_ids
        self.assertEqual(stop.route_id, self.r1)
        self.assertEqual(stop.state, "pending")
        self.assertTrue(stop.added_on_road)
        self.assertEqual(stop.on_road_handoff, "confirmed")
        self.assertEqual(stop.added_on_road_by_id, self.admin)
        self.assertTrue(stop.added_on_road_at)
        self.assertEqual(stop.sequence, max(self.r1.stop_ids.mapped("sequence")), "at the end")
        self.assertTrue(self.r1.message_ids.filtered(lambda m: "en reparto" in (m.body or "")))
        column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[self.r1.id]
        self.assertTrue(column["on_road"])
        note = [s for s in column["stops"] if s["order_id"] == self.o2.id][0]["on_road_note"]
        self.assertIn("Sumado en reparto", note)
        # the driver's phone: the poll sees a new stop, the route brings it
        self.authenticate(self.driver.login, self.driver.login)
        load = self.url_open("/reparto/api/load?id=%s" % self.r1.id).json()["route"]
        self.assertIn(stop.id, [s["id"] for s in load["stops"]])
        route = self.url_open("/reparto/api/route?id=%s" % self.r1.id).json()["route"]
        payload = [s for s in route["stops"] if s["id"] == stop.id][0]
        self.assertEqual(payload["order"], self.o2.name)
        self.assertEqual(payload["added_note"],
                         "Se sumó a tu ruta: %s." % self.o2.partner_id._distri_app_name())
        # it is visited and collected like any stop and enters the settlement
        amount = stop.order_amount
        self.assertTrue(amount)
        res = self._sync([self._event(self.r1, "visit", self._visit(stop, cash=amount))])
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(stop.state, "paid")
        self.assertEqual(self.r1.cash_collected, amount)
        self.assertEqual(self.r1.cash_expected, amount)

    def test_add_on_road_http_needs_confirmation(self):
        self._many(self.o1, self.r1)
        self._depart(self.r1)
        self.authenticate(self.admin.login, self.admin.login)
        res = self._post("mover_varios", {"order_ids": str(self.o3.id), "route_id": self.r1.id})
        self.assertEqual(res.status_code, 400)
        self.assertIn("confirmá que querés sumarle", res.json()["error"])
        res = self._post("mover_varios", {"order_ids": str(self.o3.id), "route_id": self.r1.id,
                                          "handoff": "confirmed"}).json()
        self.assertTrue(res["ok"], res)
        self.assertIn("en reparto", res["message"])
        self.assertEqual(res["undo"], "")
        self.assertEqual(self.o3.distri_stop_ids.on_road_handoff, "confirmed")

    def test_add_on_road_keeps_the_rules(self):
        self._many(self.o1, self.r1)
        self._depart(self.r1)
        # held: never on a route
        self.o2.with_user(self.manager).distri_retener("Debe plata")
        result = self._many(self.o2, self.r1, "confirmed")
        self.assertFalse(result["moved"])
        self.assertIn("sin retener", result["failed"][0][1])
        self.assertFalse(self.o2.distri_stop_ids)
        # an order on a controlled route does not leave it
        self._many(self.o3, self.r2)
        self._control(self.r2)
        result = self._many(self.o3, self.r1, "confirmed")
        self.assertIn("ya se controló", result["failed"][0][1])
        # the same customer travels together, also on the road
        sibling = self._order(self.o1.partner_id, self.product, qty=1, price=100)
        result = self._many(sibling, self.r1, "confirmed")
        self.assertEqual(result["moved"], sibling)
        self.assertTrue(sibling.distri_stop_ids.added_on_road)

    def test_never_on_a_route_that_came_back(self):
        self._many(self.o1, self.r1)
        self._depart(self.r1)
        for state in ("closed", "settled"):
            self.r1.sudo().write({"state": state})
            with self.assertRaisesRegex(UserError, "ya volvió"):
                self._many(self.o2, self.r1, "confirmed")
            board = self._planner()._planning_board()
            self.assertNotIn(self.r1.id, [t["id"] for t in board["road_targets"]])
            self.assertIn(self.r1.id, [c["id"] for c in board["back"]])
        self.assertFalse(self.o2.distri_stop_ids)

    def test_driver_app_picks_up_new_stops(self):
        """app4.js hands the stops of its poll to app3.js, which downloads the
        route when one is new (the static files the phone caches)."""
        root = get_module_path("distri_pedido")
        with open(os.path.join(root, "static/src/reparto/app4.js"), encoding="utf-8") as f:
            app4 = f.read()
        with open(os.path.join(root, "static/src/reparto/app3.js"), encoding="utf-8") as f:
            app3 = f.read()
        self.assertIn("APP.onRouteStops(", app4)
        self.assertRegex(app3, r"onRouteStops: onRouteStops")
        self.assertTrue(re.search(r"function onRouteStops\(ids\)[\s\S]+?download\(false\)", app3))

    # ------------------------------------------------------------ off the road

    def _removed(self, route):
        return self.env["distri.route.removed.stop"].sudo().search([("route_id", "=", route.id)])

    def test_take_off_road_to_the_depot(self):
        sibling = self._order(self.o1.partner_id, self.product, qty=1, price=100)
        self._many(self.o1 | self.o2, self.r1)
        self.assertEqual(self._route_of(sibling), self.r1, "same customer together")
        self._depart(self.r1)
        stop = self.o1.distri_stop_ids
        # the board offers it: movable, with the menu
        column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[self.r1.id]
        self.assertTrue(all(s["movable"] for s in column["stops"]))
        # never without the confirmation, never by someone who does not plan
        with self.assertRaisesRegex(UserError, "confirmá que querés sacarle"):
            self._many(self.o1)
        with self.assertRaisesRegex(UserError, "confirmá que querés sacarle"):
            self._planner().planning_move(self.o1.with_user(self.admin))
        with self.assertRaises(UserError):
            self._planner(self.seller).planning_move_many(self.o1, None, "confirmed")
        result = self._many(self.o1, None, "confirmed")
        self.assertEqual(result["moved"], self.o1 | sibling, "the customer's other stop follows")
        self.assertEqual(result["undo"], [], "no «Deshacer» on the road")
        self.assertEqual(result["off_road"], self.r1)
        self.assertFalse(self.o1.distri_stop_ids.exists())
        self.assertFalse(self._route_of(self.o1))
        self.assertFalse(self._route_of(sibling))
        self.assertEqual(self.r1.stop_ids.order_id, self.o2)
        self.assertEqual(self.r1.stop_count, 1)
        # it is a free order again, on «Por asignar»
        free, _held = self._planner()._planning_depot_orders()
        self.assertIn(self.o1, free)
        # kept for the phone, told in the chatter
        removed = self._removed(self.r1).filtered(lambda r: r.order_id == self.o1)
        self.assertEqual(removed.stop_ref, stop.id)
        self.assertEqual(removed.user_id, self.admin)
        self.assertFalse(removed.to_route_id)
        body = " ".join(self.r1.message_ids.mapped("body"))
        self.assertIn("%s sale de la %s en reparto" % (self.o1.name, self.r1._planning_title()),
                      body)
        self.assertIn("Desaparece del celular", body)
        # the driver's phone: the poll and the route no longer have it
        self.authenticate(self.driver.login, self.driver.login)
        load = self.url_open("/reparto/api/load?id=%s" % self.r1.id).json()["route"]
        self.assertEqual([s["id"] for s in load["stops"]], self.r1.stop_ids.ids)
        route = self.url_open("/reparto/api/route?id=%s" % self.r1.id).json()["route"]
        self.assertNotIn(stop.id, [s["id"] for s in route["stops"]])
        # the route's cash only counts what is still on it
        other = self.o2.distri_stop_ids
        amount = other.order_amount
        res = self._sync([self._event(self.r1, "visit", self._visit(other, cash=amount))])
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(self.r1.cash_collected, amount)
        self.assertEqual(self.r1.cash_expected, amount)

    def test_take_off_road_to_another_route(self):
        self._many(self.o1, self.r1)
        self._many(self.o3, self.r2)
        self._depart(self.r1)
        self._depart(self.r2)
        # to a route also on the road: one confirmation for both ends
        self.authenticate(self.admin.login, self.admin.login)
        res = self._post("mover_varios", {"order_ids": str(self.o1.id), "route_id": self.r2.id})
        self.assertEqual(res.status_code, 400)
        self.assertIn("confirmá", res.json()["error"])
        res = self._post("mover_varios", {"order_ids": str(self.o1.id), "route_id": self.r2.id,
                                          "handoff": "confirmed"}).json()
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["undo"], "")
        self.assertIn("Salió de la %s en reparto" % self.r1._planning_title(), res["message"])
        self.assertEqual(self._route_of(self.o1), self.r2)
        self.assertTrue(self.o1.distri_stop_ids.added_on_road)
        self.assertFalse(self.r1.stop_ids)
        self.assertEqual(self._removed(self.r1).to_route_id, self.r2)
        # to a route at the depot (another trip of the same driver)
        trip2 = self._new_route(self.driver, trip="2")
        res = self._post("mover_varios", {"order_ids": str(self.o3.id), "route_id": trip2.id,
                                          "handoff": "confirmed"}).json()
        self.assertTrue(res["ok"], res)
        self.assertEqual(self._route_of(self.o3), trip2)
        self.assertFalse(self.o3.distri_stop_ids.added_on_road)
        self.assertEqual(self.r2.stop_ids.order_id, self.o1)
        # back to the depot from the board
        res = self._post("mover_varios", {"order_ids": str(self.o1.id), "route_id": "0",
                                          "handoff": "confirmed"}).json()
        self.assertTrue(res["ok"], res)
        self.assertIn("vuelve al depósito", res["message"])
        self.assertFalse(self._route_of(self.o1))

    def test_take_off_road_only_pending_stops(self):
        self._many(self.o1 | self.o2, self.r1)
        self._depart(self.r1)
        stop = self.o1.distri_stop_ids
        res = self._sync([self._event(self.r1, "visit",
                                      self._visit(stop, cash=stop.order_amount))])
        self.assertEqual(res[0]["status"], "ok", res)
        result = self._many(self.o1, None, "confirmed")
        self.assertFalse(result["moved"])
        self.assertIn("ya tiene la visita", result["failed"][0][1])
        self.assertEqual(self._route_of(self.o1), self.r1)
        column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[self.r1.id]
        movable = {s["order_id"]: s["movable"] for s in column["stops"]}
        self.assertFalse(movable[self.o1.id])
        self.assertTrue(movable[self.o2.id])
        # an undelivered visit stays fixed too
        res = self._sync([self._event(self.r1, "visit", self._visit(
            self.o2.distri_stop_ids, outcome="not_delivered", reason="Cerrado"))])
        self.assertEqual(res[0]["status"], "ok", res)
        result = self._many(self.o2, self.r2, "confirmed")
        self.assertFalse(result["moved"])
        self.assertEqual(self._route_of(self.o2), self.r1)

    def test_take_off_road_never_once_back(self):
        self._many(self.o1, self.r1)
        self._depart(self.r1)
        for state in ("closed", "settled"):
            self.r1.sudo().write({"state": state})
            result = self._many(self.o1, None, "confirmed")
            self.assertFalse(result["moved"])
            if state == "closed":
                self.assertIn("ya volvió", result["failed"][0][1])
            # a settled route holds no active stop: nothing to take off
            self.assertTrue(self.o1.distri_stop_ids.exists())
            self.assertEqual(self.o1.distri_stop_ids.route_id, self.r1)
            column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[self.r1.id]
            self.assertFalse(any(s["movable"] for s in column["stops"]))

    def test_offline_visit_of_a_removed_stop_is_never_lost(self):
        """The phone saved a visit offline, then the stop was taken off: its
        sync is rejected with the reason and the cash stays in «Cambios
        rechazados de la app», blocking the settlement until resolved."""
        self._many(self.o1 | self.o2, self.r1)
        self._depart(self.r1)
        stop = self.o1.distri_stop_ids
        stop_id, amount = stop.id, stop.order_amount
        visit = self._visit(stop, cash=amount)
        self._many(self.o1, None, "confirmed")
        # «Llegué» carries no money: only noted
        res = self._sync([self._event(self.r1, "arrive", {"stop_id": stop_id})])
        self.assertEqual(res[0]["status"], "ok", res)
        res = self._sync([self._event(self.r1, "visit", visit)])
        self.assertEqual(res[0]["status"], "error", res)
        self.assertFalse(res[0]["retry"])
        self.assertIn("se sacó de tu ruta", res[0]["error"])
        self.assertIn(self.o1.name, res[0]["error"])
        self.assertIn(self.o1.partner_id._distri_app_name(), res[0]["error"])
        rejection = self.env["distri.sync.rejection"].sudo().search([("route_id", "=", self.r1.id)])
        self.assertEqual(len(rejection), 1)
        self.assertEqual(rejection.state, "open")
        self.assertEqual(rejection.cash, amount)
        self.assertEqual(self.r1.rejection_open_count, 1)
        self.assertEqual(self.r1.cash_collected, 0, "never applied to the order")
        with self.assertRaisesRegex(UserError, "La app rechazó"):
            self.r1.sudo().action_settle()
        # the phone keeps it: the poll lists it open
        self.authenticate(self.driver.login, self.driver.login)
        load = self.url_open("/reparto/api/load?id=%s" % self.r1.id).json()["route"]
        self.assertIn("open", [r["state"] for r in load["rejections"]])

    def test_driver_app_drops_removed_stops(self):
        root = get_module_path("distri_pedido")
        with open(os.path.join(root, "static/src/reparto/app3.js"), encoding="utf-8") as f:
            app3 = f.read()
        self.assertIn("Se sacó de tu ruta: ", app3)
        self.assertRegex(app3, r"var removed = stops\(\)\.filter")
