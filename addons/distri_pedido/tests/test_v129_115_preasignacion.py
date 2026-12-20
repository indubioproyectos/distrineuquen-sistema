"""19.0.1.129.115: automatic pre-assignment of the Neuquén city routes
(models/preasignacion.py, models/preasignacion_regla.py; design
propuesta-rutas-2026-12-13/LEEME.md).

TestPreasignacionRegla pins the pure rule, and replays a synthetic day
against what the approved proposal's pub/regla.js answered for it
(tests/data/preasignacion_v129_115.json, generated with node). The other
class runs the rule on real orders and routes: the two zone routes, the
band, the Fiorino's limit and its next trip, the hysteresis, what is never
moved, «Pausa» / «Reanudar», «Plottier – Senillosa» and the parcels."""
import json
import math
import os
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, freeze_time, tagged

from odoo.addons.distri_pedido.models import preasignacion as pre
from odoo.addons.distri_pedido.models import preasignacion_regla as regla
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v110_planificacion import PlanningMixin

P = dict(regla.DEFAULT_PARAMS)
DAYS = ("dia_lunes", "dia_martes", "dia_miercoles", "dia_jueves", "dia_viernes", "dia_sabado")
# 19.0.1.129.130: TestPreasignacion runs on a Wednesday. On a Sunday no town
# delivers (distri.zona.reparte_el), so _delivers_today() could not make one
# deliver and the town tests failed. The next Wednesday after the real date,
# never today: a future day holds no route of the production copy. 12:00 in
# Argentina; the clock ticks (orders are sorted by when they were packed).
_WEDNESDAY = today_ar() + timedelta(days=(2 - today_ar().weekday()) % 7 or 7)
PINNED_NOW = "%s 15:00:00" % _WEDNESDAY.isoformat()


def item(i, proj=0.0, bultos=2, lane=None, kind="pending", parcel=False):
    return {"id": i, "proj": proj, "bultos": bultos, "lane": lane, "kind": kind, "parcel": parcel}


@tagged("post_install", "-at_install", "distri_v129_115", "distri_v129_115_regla")
class TestPreasignacionRegla(TransactionCase):

    def test_matches_regla_js(self):
        """The Python port answers what regla.js answered, event by event:
        the line and the lane of every order (departures and parcels too)."""
        path = os.path.join(os.path.dirname(__file__), "data", "preasignacion_v129_115.json")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        orders = {o[0]: {"x": o[1], "y": o[2], "bultos": o[3], "parcel": bool(o[4]),
                         "usable": bool(o[5])} for o in data["orders"]}
        fiorino = next(k.lower() for k, v in data["drivers"].items() if v == "fiorino")
        lane, gone, pending, line = {}, set(), [], None
        for k, event in enumerate(data["events"]):
            if isinstance(event, str):
                left = event.split(":")[1].lower()
                gone |= {i for i, ln in lane.items() if ln == left}
                pending = [i for i in pending if i not in gone]
            else:
                if orders[event]["usable"]:
                    pending.append(event)
                else:
                    lane[event] = "S"
                items = [item(i, bultos=orders[i]["bultos"], lane=ln, kind="gone",
                              parcel=orders[i]["parcel"])
                         for i, ln in lane.items() if i in gone and ln in regla.LANES]
                items += [item(i, regla.projection(orders[i]["x"], orders[i]["y"], P["angle"]),
                               orders[i]["bultos"], lane.get(i), parcel=orders[i]["parcel"])
                          for i in pending]
                line, assign = regla.recompute(P, items, line, fiorino)
                lane.update({i: assign[i] for i in pending})
            want_line, want_lanes = data["expected"][k]
            got = "".join(lane.get(i, "-").upper() if lane.get(i) in regla.LANES
                          else lane.get(i, "-") for i in range(1, len(orders) + 1))
            self.assertEqual((line, got), (want_line, want_lanes), "event %s (%s)" % (k, event))
        self.assertGreater(len({e[0] for e in data["expected"]}), 2, "the line moved during the day")

    def test_side_of_the_line(self):
        params = dict(P, band=0.0)
        t, assign = regla.recompute(params, [item(1, 3.0), item(2, -3.0)])
        self.assertEqual(t, -1.0)
        self.assertEqual(assign, {1: "a", 2: "b"}, "a: west and north (>= t), b: centre and east")

    def test_band_balances_the_load(self):
        items = [item(i, p) for i, p in enumerate((0.0, 0.3, 0.6, 0.9), start=1)]
        t, assign = regla.recompute(P, items)
        self.assertEqual(t, 0.5, "the line moved inside the band until the routes are even")
        self.assertEqual(assign, {1: "b", 2: "b", 3: "a", 4: "a"})
        t, assign = regla.recompute(dict(P, band=0.0), items)
        self.assertEqual(set(assign.values()), {"a"}, "without the band all of them are west")

    def test_fiorino_limit(self):
        heavy = [item(i, -5.0 - i * 0.5, bultos=20) for i in range(1, 6)]
        _t, assign = regla.recompute(P, heavy, None, "b")
        on_fiorino = sum(i["bultos"] for i in heavy if assign[i["id"]] == "b")
        self.assertLessEqual(on_fiorino, P["fiorino_ref"])
        moved = [i["id"] for i in heavy if assign[i["id"]] == "a"]
        self.assertTrue(moved)
        # the ones that leave the Fiorino are the closest to the line
        self.assertEqual(moved, list(range(1, len(moved) + 1)))
        # a trip that already left does not count for the open trip
        gone = [item(10 + i, bultos=40, lane="b", kind="gone") for i in range(3)]
        assign = regla.try_line(P, gone + heavy[:4], -1.0, "b")
        self.assertEqual({assign[i["id"]] for i in heavy[:4]}, {"b"})
        # without a Fiorino there is no limit
        assign = regla.try_line(P, heavy, -1.0, None)
        self.assertEqual({assign[i["id"]] for i in heavy}, {"b"})

    def test_hysteresis(self):
        items = [item(1, 2.5), item(2, 2.0), item(3, -3.0), item(4, -3.5)]
        t, assign = regla.recompute(P, items)
        # one small order more: the gap barely changes, the line stays
        items2 = [dict(i, lane=assign[i["id"]]) for i in items] + [item(5, 3.5, bultos=1)]
        t2, assign2 = regla.recompute(P, items2, t)
        self.assertEqual(t2, t)
        self.assertEqual({i: assign2[i] for i in assign}, assign)
        # an order within 1 km of the line keeps its lane even if the line passes it
        near = [item(1, 0.4, lane="b"), item(2, 3.0), item(3, -3.0)]
        assign = regla.try_line(P, near, 0.0)
        self.assertEqual(assign[1], "b")
        assign = regla.try_line(dict(P, deadband=0.0), near, 0.0)
        self.assertEqual(assign[1], "a")

    def test_parcels_are_one_stop(self):
        items = [item(1, parcel=True, bultos=1), item(2, parcel=True, bultos=1), item(3)]
        self.assertEqual(regla.loads(items, {1: "b", 2: "b", 3: "a"}),
                         {"a": [1, 2], "b": [1, 2]})


@freeze_time(PINNED_NOW, tick=True)
@tagged("post_install", "-at_install", "distri_v129_115", "distri_v129_115_preasignacion")
class TestPreasignacion(PlanningMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_planning()
        params = cls.env["ir.config_parameter"].sudo()
        params.set_param(pre.PARAM_ON, "1")
        params.set_param(pre.PARAM_PAUSE, "0")
        params.set_param(pre.PARAM_FIORINO, cls.other_driver.login)
        # the copy of production may hold packed orders: they are not the test's
        cls.env["distri.route"]._planning_depot_orders()[0].write({"distri_preassign_manual": True})
        cls.orders.write({"distri_preassign_manual": True})
        Zone = cls.env["distri.zona"].sudo()
        cls.city = cls.env.ref("distri_pedido.zona_neuquen")
        if not Zone.zona_de_ciudad("Senillosa"):
            Zone.create({"name": "Senillosa"})
        cls.towns = Zone.search([]).filtered(
            lambda z: pre.plain(z.name) in ("centenario", "plottier", "senillosa"))
        # no town delivers unless a test says so (whatever weekday it runs)
        cls.towns.write({campo: False for campo in DAYS})
        cls.Route = cls.env["distri.route"]
        cls.depot, cls.eton = cls.Route._preassign_depot_eton()
        cls.n = 0

    # ------------------------------------------------------------ helpers

    @classmethod
    def _latlng(cls, proj, along=0.0):
        """A point at `proj` km on the line's normal (and `along` km on it)."""
        a = math.radians(P["angle"])
        x = proj * math.cos(a) - along * math.sin(a)
        y = proj * math.sin(a) + along * math.cos(a)
        return (cls.depot[0] + y / 110.57,
                cls.depot[1] + x / (111.32 * math.cos(math.radians(cls.depot[0]))))

    def _packed(self, proj=None, bultos=2, city="Neuquén", partner=None, point=True):
        TestPreasignacion.n += 1
        if not partner:
            vals = {"name": "CLIENTE PRE %s" % self.n, "street": "Calle %s" % self.n, "city": city}
            if point and proj is not None:
                lat, lng = self._latlng(proj, along=(self.n % 5) * 0.3)
                vals.update(partner_latitude=lat, partner_longitude=lng)
            partner = self.env["res.partner"].create(vals)
        order = self._order(partner, self.product, qty=1, price=100)
        order.sudo().write({"distri_armado_fin": fields.Datetime.now(), "distri_bultos": bultos})
        return order

    def _run(self):
        return self.Route._preassign_run()

    def _delivers_today(self, *names):
        """Today is a delivery day of these towns (all six weekdays on)."""
        zones = self.towns.filtered(lambda z: pre.plain(z.name) in names)
        self.assertEqual(len(zones), len(names))
        zones.write({campo: True for campo in DAYS})

    def _stop(self, order):
        return self.Route._planning_active_stops(order)

    def _lane(self, order):
        stop = self._stop(order)
        return stop.route_id.distri_preassign_zone or ("manual" if stop else "depot")

    def _lanes(self):
        return self.Route._preassign_lane_routes(today_ar(), self.env.company)

    # ------------------------------------------------------------ tests

    def test_west_and_east_fall_into_two_zone_routes(self):
        west, east = self._packed(4.0), self._packed(-5.0)
        self.assertEqual(self._run(), 2)
        self.assertEqual((self._lane(west), self._lane(east)), ("a", "b"))
        lanes = self._lanes()
        self.assertEqual((len(lanes["a"]), len(lanes["b"])), (1, 1))
        self.assertFalse(lanes["a"].driver_id, "the dispatcher picks the drivers")
        self.assertTrue(self._stop(west).distri_preassigned)
        self.assertIn("Preasignación automática", west.message_ids[0].body)
        board = self.Route._planning_board()
        col = next(c for c in board["columns"] if c["id"] == lanes["a"].id)
        self.assertEqual(col["zone_label"], "Zona A · oeste y norte")
        self.assertEqual(col["auto_count"], 1)
        self.assertTrue(col["stops"][0]["auto"])
        self.assertEqual(board["preassign"], {"on": True, "paused": False, "today": True})
        # a second recompute with nothing new changes nothing
        self.assertEqual(self._run(), 0)

    def test_band_balances_and_other_orders_wait(self):
        orders = [self._packed(p) for p in (0.0, 0.3, 0.6, 0.9)]
        town = self._packed(0.5, city="Centenario")
        nowhere = self._packed(0.5, point=False)
        self._run()
        self.assertEqual(sorted(self._lane(o) for o in orders), ["a", "a", "b", "b"],
                         "all four are west of the base line: the band evens the routes")
        self.assertEqual((self._lane(town), self._lane(nowhere)), ("depot", "depot"),
                         "other towns and orders without a usable point wait in the depot")

    def test_fiorino_limit_overflow_and_next_trip(self):
        west, east = self._packed(4.0), self._packed(-5.0)
        self._run()
        lanes = self._lanes()
        lanes["b"].driver_id = self.other_driver  # the Fiorino's driver
        lanes["a"].driver_id = self.driver
        heavy = [self._packed(-5.0 - i * 0.4, bultos=20) for i in range(5)]
        self._run()
        on_b = [o for o in heavy + [east] if self._lane(o) == "b"]
        self.assertLessEqual(sum(o.distri_bultos for o in on_b), 84)
        self.assertTrue([o for o in heavy if self._lane(o) == "a"],
                        "the Fiorino is full: the rest goes to the other zone")
        # the Fiorino leaves: its orders never move again, and the zone's next
        # orders go on a new route (the next trip, same driver)
        first = lanes["b"]
        kept = first.stop_ids.order_id
        self._on_road(first)
        later = self._packed(-6.0)
        self._run()
        self.assertEqual(first.stop_ids.order_id, kept)
        new = self._stop(later).route_id
        self.assertNotEqual(new, first)
        self.assertEqual((new.distri_preassign_zone, new.trip, new.driver_id),
                         ("b", "2", self.other_driver))
        self.assertEqual(self._lane(west), "a")

    def test_hysteresis_no_flip_on_a_small_change(self):
        orders = [self._packed(p) for p in (2.5, 2.0, -3.0, -3.5)]
        self._run()
        before = {o.id: self._lane(o) for o in orders}
        line = self._lanes()["a"].distri_preassign_line
        self._packed(3.5, bultos=1)
        self._run()
        self.assertEqual({o.id: self._lane(o) for o in orders}, before)
        self.assertEqual(self._lanes()["a"].distri_preassign_line, line)

    def test_manual_moves_are_never_undone(self):
        a1, b1 = self._packed(4.0), self._packed(-5.0)
        self._run()
        lanes = self._lanes()
        # the dispatcher moves a west order to the east route, and an east one
        # back to the depot
        self._move(a1, lanes["b"])
        self._move(b1)
        self.assertTrue(a1.distri_preassign_manual)
        self.assertFalse(self._stop(a1).distri_preassigned)
        for p in (-5.5, -6.0, 3.0):
            self._packed(p)
        self._run()
        self.assertEqual(self._stop(a1).route_id, lanes["b"])
        self.assertEqual(self._lane(b1), "depot")
        # «Dejar fijo»: the route's pre-assigned orders stay
        auto = lanes["b"].stop_ids.filtered("distri_preassigned")
        self.assertTrue(auto)
        lanes["b"].with_user(self.admin).planning_preassign_fix()
        self.assertFalse(lanes["b"].stop_ids.filtered("distri_preassigned"))
        self.assertTrue(all(auto.order_id.mapped("distri_preassign_manual")))

    def test_departed_and_loaded_orders_never_move(self):
        orders = [self._packed(p) for p in (2.5, 2.0, -3.0)]
        self._run()
        lanes = self._lanes()
        loaded = self._stop(orders[2])
        loaded.sudo().write({"loaded": True})
        self._on_road(lanes["a"])
        kept_a = lanes["a"].stop_ids.order_id
        # a burst of east orders would pull the line west
        for p in (-1.2, -1.4, -1.6, -1.8, -2.0, -2.2):
            self._packed(p)
        self._run()
        self.assertEqual(lanes["a"].stop_ids.order_id, kept_a)
        self.assertEqual(self._stop(orders[2]), loaded, "ticked on the truck: it stays")
        self.assertEqual(len(self._lanes()["a"]), 2, "the west zone's next trip is a new route")

    def test_pause_and_resume(self):
        first = self._packed(4.0)
        self._run()
        route = self._stop(first).route_id
        Planner = self._planner()
        Planner.planning_preassign_pause(True)
        self.assertEqual(self.env["ir.config_parameter"].sudo().get_param(pre.PARAM_PAUSE), "1")
        waiting = [self._packed(-5.0), self._packed(-5.5)]
        self.assertIsNone(self._run(), "paused: nothing is recomputed")
        self.assertEqual([self._lane(o) for o in waiting], ["depot", "depot"])
        self.assertEqual(self._stop(first).route_id, route)
        board = self.Route._planning_board()
        self.assertTrue(board["preassign"]["paused"])
        self.assertEqual(Planner.planning_preassign_pause(False), 2, "«Reanudar» recomputes")
        self.assertEqual([self._lane(o) for o in waiting], ["b", "b"])

    def test_centenario_falls_into_its_route(self):
        self._delivers_today("centenario")
        order = self._packed(None, city="Centenario", point=False)  # no point needed
        west = self._packed(4.0)
        self._run()
        route = self._stop(order).route_id
        self.assertEqual((route.distri_preassign_zone, self._stop(order).distri_preassigned),
                         ("centenario", True))
        self.assertEqual(self._lane(west), "a")
        self.assertNotIn(route, self._lanes()["a"] | self._lanes()["b"],
                         "a town route never counts for the Neuquén zones")
        col = next(c for c in self.Route._planning_board()["columns"] if c["id"] == route.id)
        self.assertEqual((col["zone_label"], col["auto_count"]), ("Centenario", 1))
        # a second order goes to the same route
        other = self._packed(None, city="Centenario", point=False)
        self._run()
        self.assertEqual(self._stop(other).route_id, route)

    def test_plottier_and_senillosa_share_a_route(self):
        self._delivers_today("senillosa")  # either town delivering is enough
        plottier = self._packed(5.0, city="Plottier", bultos=3)
        senillosa = self._packed(5.5, city="Senillosa", bultos=4)
        self._run()
        route = self._stop(plottier).route_id
        self.assertEqual(route.distri_preassign_zone, "plottier_senillosa")
        self.assertEqual(self._stop(senillosa).route_id, route)
        groups = self.Route._planning_board()["groups"]
        self.assertFalse([g for g in groups if g["id"] == "plottier-senillosa"],
                         "the depot block of the first 129.115 draft is gone")

    def test_town_route_next_trip_and_fiorino(self):
        self._delivers_today("centenario")
        first = self._packed(None, city="Centenario", point=False, bultos=30)
        self._run()
        route = self._stop(first).route_id
        route.driver_id = self.other_driver  # in the Fiorino list
        second = self._packed(None, city="Centenario", point=False, bultos=40)
        self._run()
        self.assertEqual(self._stop(second).route_id, route, "70 bultos: it fits")
        third = self._packed(None, city="Centenario", point=False, bultos=20)
        self._run()
        trip2 = self._stop(third).route_id
        self.assertNotEqual(trip2, route, "over 84: the town's next trip")
        self.assertEqual((trip2.distri_preassign_zone, trip2.trip, trip2.driver_id),
                         ("centenario", "2", self.other_driver))
        self.assertFalse(self._lanes()["a"] | self._lanes()["b"], "never a Neuquén zone")
        # the first trip leaves: never touched again; trip 2 keeps filling
        self._on_road(route)
        fourth = self._packed(None, city="Centenario", point=False, bultos=2)
        self._run()
        self.assertEqual(self._stop(fourth).route_id, trip2)
        self.assertEqual(route.stop_ids.order_id, first | second)
        # trip 2 leaves too: a new route, still with the driver (19.0.1.129.116;
        # TRIPS has no «3», the trip stays «2» internally)
        self._on_road(trip2)
        fifth = self._packed(None, city="Centenario", point=False)
        self._run()
        trip3 = self._stop(fifth).route_id
        self.assertNotIn(trip3, route | trip2)
        self.assertEqual((trip3.distri_preassign_zone, trip3.trip, trip3.driver_id),
                         ("centenario", "2", self.other_driver))
        self.assertEqual(trip3._planning_twin_warning(), "",
                         "the zone's own earlier trips are no «Ojo» twins")

    def test_town_departed_route_gets_a_new_trip(self):
        self._delivers_today("plottier")
        first = self._packed(None, city="Plottier", point=False)
        self._run()
        route = self._stop(first).route_id
        route.driver_id = self.driver
        self._on_road(route)
        later = self._packed(None, city="Senillosa", point=False)
        self._run()
        new = self._stop(later).route_id
        self.assertNotEqual(new, route)
        self.assertEqual((new.distri_preassign_zone, new.trip, new.driver_id),
                         ("plottier_senillosa", "2", self.driver))

    def test_town_pause_and_manual_pin(self):
        self._delivers_today("centenario")
        Planner = self._planner()
        Planner.planning_preassign_pause(True)
        waiting = self._packed(None, city="Centenario", point=False)
        self.assertIsNone(self._run())
        self.assertEqual(self._lane(waiting), "depot")
        Planner.planning_preassign_pause(False)
        route = self._stop(waiting).route_id
        self.assertEqual(route.distri_preassign_zone, "centenario")
        # the dispatcher takes it back to the depot, and drags a Neuquén order
        # «on the way» into the town route: both stay
        self._move(waiting)
        on_the_way = self._packed(4.0)
        self._move(on_the_way, route)
        for _i in range(2):
            self._packed(-5.0)
        self._run()
        self.assertEqual(self._lane(waiting), "depot")
        self.assertEqual(self._stop(on_the_way).route_id, route)
        self.assertFalse(self._stop(on_the_way).distri_preassigned)
        self.assertEqual(sum(len(r.stop_ids) for r in self._lanes()["b"]), 2)

    def test_town_weekday_gating_and_board_trigger(self):
        Route = type(self.env["distri.route"])
        order = self._packed(None, city="Centenario", point=False)
        self._run()
        self.assertEqual(self._lane(order), "depot", "Centenario does not deliver today")
        with patch.object(Route, "_preassign_schedule", autospec=True) as schedule:
            self.Route._planning_board()
            self.assertFalse(schedule.called)
            self._delivers_today("centenario")
            self.Route._planning_board()
            self.assertTrue(schedule.called, "a delivery day: the board recomputes")
            schedule.reset_mock()
            self.Route._planning_board(fields.Date.add(today_ar(), days=1))
            self.assertFalse(schedule.called, "only the board of today")
        self._run()
        self.assertEqual(self._lane(order), "centenario")

    def test_town_orders_packed_earlier_in_the_week(self):
        self._delivers_today("plottier", "senillosa")
        earlier = self._packed(None, city="Plottier", point=False)
        old_city = self._packed(4.0)
        back = self._packed(None, city="Senillosa", point=False)
        three_days = fields.Datetime.subtract(fields.Datetime.now(), days=3)
        (earlier | old_city | back).sudo().write({"distri_armado_fin": three_days})
        # «back» came back from a route: it stays with the dispatcher
        trip = self._route(back, on_road=True)
        trip.stop_ids.sudo().write({"state": "not_delivered", "unloaded": True})
        self._run()
        self.assertEqual(self._lane(earlier), "plottier_senillosa",
                         "a town order packed earlier falls on the delivery day")
        self.assertEqual(self._lane(old_city), "depot", "Neuquén: only orders packed today")
        self.assertFalse(self._stop(back), "a returned order is never auto-assigned")
        # without the feature the board is the one of 129.114
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        self.assertFalse(self.Route._planning_board()["preassign"]["on"])

    def test_parcels_go_to_the_terminal(self):
        far = self._packed(None, city="Zapala", point=False)
        far.sudo().write({"distri_encomienda": True})
        other = self._packed(None, city="Cutral Có", point=False)
        other.sudo().write({"distri_encomienda": True})
        self._run()
        eton_proj = regla.projection(*regla.km_xy(self.eton[0], self.eton[1], self.depot), P["angle"])
        self.assertLess(eton_proj, -1.0, "the ETON terminal is east of the base line")
        self.assertEqual((self._lane(far), self._lane(other)), ("b", "b"))
        self.assertEqual(len(self._lanes()["b"].stop_ids), 2)

    def test_off_and_trigger(self):
        Route = type(self.env["distri.route"])
        with patch.object(Route, "_preassign_schedule", autospec=True) as schedule:
            order = self._packed(4.0)
            self.assertTrue(schedule.called, "a finished order schedules a recompute")
            self.assertEqual(schedule.call_args[0][1], order.company_id.ids)
            schedule.reset_mock()
            order.sudo().write({"distri_armado": "armado"})
            self.assertFalse(schedule.called, "only the transition to «armado»")
            self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
            self._packed(-5.0)
            self.assertFalse(schedule.called, "off: nothing is scheduled")
        self.assertIsNone(self._run())
        self.assertEqual(self._lane(order), "depot")

    # ------------------------------------------------- 19.0.1.129.116: the cron

    def _cron(self):
        return self.env.ref(pre.CRON_XMLID)

    def _triggers(self):
        return self.env["ir.cron.trigger"].sudo().search([("cron_id", "=", self._cron().id)])

    def _finish_packing(self, order, bultos=3):
        """«Terminar armado» by the packer, the real path."""
        order.sudo().write({"distri_armado": "en_armado", "distri_armador_id": self.packer.id})
        self.assertEqual(order.with_user(self.packer).distri_terminar(bultos), "")

    def _run_cron(self):
        """The cron's own code, with its own cursor (the test's, in test mode)."""
        self.env.flush_all()
        self.registry_enter_test_mode()
        self.Route._cron_preassign()
        self.env.invalidate_all()

    def test_finishing_a_packing_triggers_the_cron_and_the_cron_places_it(self):
        cron = self._cron()
        self.assertTrue(cron.active)
        self.assertEqual((cron.code.strip(), cron.interval_number, cron.interval_type),
                         ("model._cron_preassign()", 5, "minutes"))
        order = self._packed(4.0)
        order.sudo().write({"distri_armado": "pendiente"})
        self._triggers().unlink()
        self.env.cr.precommit.data.pop("distri_preassign_triggered", None)
        Route = type(self.env["distri.route"])
        with patch.object(Route, "_preassign_run", autospec=True) as run:
            self._finish_packing(order)
            self.assertFalse(run.called, "the packer's request never recomputes")
        self.assertEqual(len(self._triggers()), 1, "it only asks the cron worker")
        self.assertEqual(self._lane(order), "depot")
        self._run_cron()
        self.assertEqual(self._lane(order), "a", "the cron created the zone route and placed it")
        self.assertTrue(self._stop(order).distri_preassigned)

    def test_a_failing_recompute_leaves_the_packing_saved(self):
        order = self._packed(4.0)
        order.sudo().write({"distri_armado": "pendiente"})
        Route = type(self.env["distri.route"])
        with patch.object(Route, "_preassign_run", autospec=True,
                          side_effect=RuntimeError("boom")) as run:
            self._finish_packing(order, bultos=4)
            with self.assertLogs(pre._logger.name, "ERROR"):
                self._run_cron()  # logged, never raised
            self.assertTrue(run.called)
        self.assertEqual((order.distri_armado, order.distri_bultos), ("armado", 4))
        self.assertEqual(self._lane(order), "depot")
        # the next run (safety net) places it
        self.Route._cron_preassign()
        self.env.invalidate_all()
        self.assertEqual(self._lane(order), "a")

    def test_cron_retries_a_concurrency_failure(self):
        order = self._packed(-5.0)
        Route = type(self.env["distri.route"])
        real = Route._preassign_run
        calls = []

        def flaky(self, locked=False):
            calls.append(locked)
            if len(calls) == 1:
                raise pre.pg_errors.SerializationFailure()
            return real(self, locked=locked)
        with patch.object(Route, "_preassign_run", flaky), patch.object(pre.time, "sleep"):
            self._run_cron()
        self.assertGreaterEqual(len(calls), 2, "refused once, then a fresh attempt")
        self.assertEqual(self._lane(order), "b")

    def test_cron_does_nothing_off_or_paused(self):
        order = self._packed(4.0)
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(pre.PARAM_PAUSE, "1")
        self._run_cron()
        self.assertEqual(self._lane(order), "depot")
        params.set_param(pre.PARAM_PAUSE, "0")
        params.set_param(pre.PARAM_ON, "0")
        self.Route._cron_preassign()
        self.env.invalidate_all()
        self.assertEqual(self._lane(order), "depot")
        params.set_param(pre.PARAM_ON, "1")
        self.Route._cron_preassign()
        self.env.invalidate_all()
        self.assertEqual(self._lane(order), "a", "the safety net places what no event did")

    # ------------------------------------- 19.0.1.129.116: customers vs the Fiorino

    def _fiorino_east_with(self, *bultos):
        """Zone B driven by the Fiorino, holding fixed orders of `bultos`."""
        self._packed(4.0)
        fixed = [self._packed(-5.0 - i * 0.2, bultos=b) for i, b in enumerate(bultos)]
        self._run()
        lanes = self._lanes()
        lanes["a"].driver_id = self.driver
        lanes["b"].driver_id = self.other_driver  # in the Fiorino list
        self.assertEqual([self._lane(o) for o in fixed], ["b"] * len(fixed))
        lanes["b"].with_user(self.admin).planning_preassign_fix()
        return lanes, fixed

    def _fiorino_load(self, lanes):
        return sum(lanes["b"].stop_ids.order_id.mapped("distri_bultos"))

    def test_customer_group_over_the_fiorino_goes_whole_to_the_other_zone(self):
        lanes, _fixed = self._fiorino_east_with(40, 40)
        # the rule alone sends the one closest to the line (second) away and
        # keeps the oldest (first): keeping them together must not pass 84
        first = self._packed(-5.4, bultos=3)
        second = self._packed(-5.1, bultos=3, partner=first.partner_id)
        self._run()
        self.assertEqual((self._lane(first), self._lane(second)), ("a", "a"),
                         "86 bultos do not fit: the customer's two orders go together")
        self.assertLessEqual(self._fiorino_load(lanes), 84)

    def test_customer_fixed_on_the_fiorino_keeps_its_orders_together(self):
        # owner, 14/12: together always wins; the board shows the excess
        lanes, fixed = self._fiorino_east_with(40, 40)
        col = lambda: next(c for c in self.Route._planning_board()["columns"]
                           if c["id"] == lanes["b"].id)
        self.assertEqual(col()["fiorino_over"], "", "80 bultos: within the limit")
        again = self._packed(-5.0, bultos=10, partner=fixed[0].partner_id)
        self._run()
        self.assertEqual(self._lane(again), "b", "it joins the customer's fixed order")
        self.assertEqual(self._stop(fixed[0]).route_id, lanes["b"], "a fixed order never moves")
        self.assertEqual(self._fiorino_load(lanes), 90)
        self.assertEqual(col()["fiorino_over"], "Fiorino: 90 bultos, pasa el tope de 84")
        # another customer's new order, with nothing fixed there, goes away
        other = self._packed(-5.2, bultos=2)
        self._run()
        self.assertEqual(self._lane(other), "a")
        self.assertEqual(self._lane(again), "b")
        # not the Fiorino: no warning whatever the load
        lanes["b"].driver_id = self.driver
        self.assertEqual(col()["fiorino_over"], "")

    def test_third_trip_of_a_zone_keeps_the_driver(self):
        self._packed(-5.0)
        self._run()
        first = self._lanes()["b"]
        first.driver_id = self.driver
        for _trip in range(2):
            self._on_road(self._lanes()["b"][-1:])
            self._packed(-5.5)
            self._run()
        trips = self._lanes()["b"]
        self.assertEqual(len(trips), 3)
        self.assertEqual(trips.mapped("trip"), ["1", "2", "2"])
        self.assertEqual(trips.driver_id, self.driver, "every next trip keeps the driver")

    # ------------------------------------------- 19.0.1.129.116: route creation

    def test_zone_route_gets_the_stop_zone_and_no_empty_route(self):
        order = self._packed(4.0)
        Route = type(self.env["distri.route"])
        with patch.object(Route, "_planning_can_take", autospec=True, return_value=False):
            self.assertEqual(self._run(), 0)
        self.assertEqual(self._lane(order), "depot")
        lanes = self._lanes()
        self.assertFalse(lanes["a"] | lanes["b"], "a refused order leaves no empty zone route")
        self._run()
        route = self._stop(order).route_id
        self.assertEqual(route.distri_preassign_zone, "a")
        self.assertIn(order._distri_route_zone(), route.zone_ids,
                      "the stop's zone is on the route, as a move on the board does")

    def test_moving_between_zones_respects_the_route_rules(self):
        order = self._packed(4.0)
        self._run()
        stop = self._stop(order)
        self.assertEqual(stop.route_id.distri_preassign_zone, "a")
        Route = type(self.env["distri.route"])

        def to_b(params, items, line=None, fiorino=None):
            return 0.0, {i["id"]: "b" for i in items if i["kind"] == "pending"}
        with patch.object(pre.regla, "recompute", to_b):
            with patch.object(Route, "_planning_can_take", autospec=True, return_value=False):
                self.assertEqual(self._run(), 0)
            self.assertEqual(self._stop(order), stop, "refused: it stays on its stop")
            self.assertFalse(self._lanes()["b"], "and no empty zone B route is left")
            self.assertEqual(self._run(), 1)
        self.assertEqual(self._lane(order), "b")

    # ------------------------------------------ 19.0.1.129.116: «Ruta N» is unique

    def test_day_number_never_repeats(self):
        r1, r2 = self._new_route(), self._new_route()
        self.assertEqual(r2.day_number, r1.day_number + 1)
        # another transaction took that number at the same time: invisible to
        # this one's snapshot, refused by the unique constraint, next number
        Route = type(self.env["distri.route"])
        with patch.object(Route, "_planning_next_number", autospec=True,
                          return_value=r2.day_number):
            r3 = self._new_route()
        self.assertEqual(r3.day_number, r2.day_number + 1)
        self.assertTrue(r3.name.startswith("Ruta %s · " % r3.day_number))
        # a route moved to another day takes that day's next number
        later = fields.Date.add(today_ar(), days=401)
        taken = self.env["distri.route"].sudo().search(
            [("kind", "=", "route"), ("date", "=", later)]).mapped("day_number")
        r1.sudo().write({"date": later})
        self.assertEqual(r1.day_number, max(taken + [0]) + 1)
        self.assertTrue(r1.name.startswith("Ruta %s · " % r1.day_number))
