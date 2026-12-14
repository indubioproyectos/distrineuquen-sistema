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
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.models import preasignacion as pre
from odoo.addons.distri_pedido.models import preasignacion_regla as regla
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v110_planificacion import PlanningMixin

P = dict(regla.DEFAULT_PARAMS)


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

    def test_plottier_senillosa_block(self):
        plottier = self._packed(5.0, city="Plottier", bultos=3)
        senillosa = self._packed(5.5, city="Senillosa", bultos=4)
        self._run()
        self.assertEqual((self._lane(plottier), self._lane(senillosa)), ("depot", "depot"),
                         "the rule never places the block")
        groups = self.Route._planning_board()["groups"]
        block = next(g for g in groups if g["id"] == pre.BLOCK_ID)
        self.assertEqual(block["name"], "Plottier – Senillosa")
        # (the copy of production may hold other packed orders of those towns)
        self.assertLessEqual({plottier.id, senillosa.id}, {c["id"] for c in block["orders"]})
        self.assertEqual(block["parcels"], sum(c["parcels"] for c in block["orders"]))
        ids = {int(x) for x in block["order_ids"].split(",")}
        self.assertLessEqual({plottier.id, senillosa.id}, ids)
        self.assertFalse([g for g in groups if pre.plain(g["name"]) in pre.TOGETHER])
        route = self._new_route()
        moved, refused = self._planner().planning_move_block(plottier | senillosa, route)
        self.assertEqual((moved, refused), (plottier | senillosa, []))
        self.assertEqual(route.stop_ids.order_id, plottier | senillosa)
        # without the feature the board is the one of 129.114
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        board = self.Route._planning_board()
        self.assertFalse(board["preassign"]["on"])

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
