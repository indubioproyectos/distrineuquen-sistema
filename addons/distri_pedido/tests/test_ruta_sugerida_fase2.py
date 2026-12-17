"""«Ruta sugerida», phase 2 (models/ruta_plan.py, controllers/recorrido.py):
the admin's order per route, the driver's screen reading it, plan vs real
and OSRM down. OSRM is always mocked. Synthetic data only.
"""
import re
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.models import ruta_plan as rp
from odoo.addons.distri_pedido.models import ruta_sugerida as rs
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar

from .test_v129_114_ruta_sugerida import DEPOT, TABLE, RutaMixin, _meters, down, fake_table

ROUTE = "odoo.addons.distri_pedido.models.ruta_sugerida.osrm_route"


def fake_route(calls=None):
    def route(base_url, points, timeout):
        if calls is not None:
            calls.append(list(points))
        meters = sum(_meters(a, b) for a, b in zip(points, points[1:])) * 1.3
        return list(points), meters, meters / 10.0
    return route


def route_down(base_url, points, timeout):
    raise rs.OsrmError("connection refused")


def utc(hour, minute):
    """A time of today in Argentina (UTC-3), as Odoo stores it."""
    return datetime.combine(today_ar(), datetime.min.time()) + timedelta(hours=hour + 3, minutes=minute)


@tagged("post_install", "-at_install", "distri_ruta_f2")
class TestRutaF2Pure(TransactionCase):

    def test_longest_kept(self):
        self.assertEqual(rp.longest_kept([]), set())
        self.assertEqual(rp.longest_kept([1, 2, 3]), {0, 1, 2})
        # visited 2nd, 1st, 3rd: one of the first two left the plan
        self.assertEqual(len(rp.longest_kept([2, 1, 3])), 2)
        self.assertEqual(rp.longest_kept([1, 4, 2, 3]), {0, 2, 3}, "only the 4th went early")

    def test_plan_order_and_insertion(self):
        points = [DEPOT, (DEPOT[0], DEPOT[1] + 0.01), (DEPOT[0], DEPOT[1] + 0.03),
                  (DEPOT[0], DEPOT[1] + 0.02), DEPOT]
        durations = fake_table()(None, points, 3)[0]
        self.assertEqual(rs.plan_order([3, 1, 2], durations), [2, 3, 1])
        # node 3 (between 1 and 2 on the line) was not in the saved plan
        self.assertEqual(rs.plan_order([1, 2, None], durations), [1, 3, 2])


@tagged("post_install", "-at_install", "distri_ruta_f2")
class TestRutaF2(RutaMixin, AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product_a.invoice_policy = "order"
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_ruta(cls.product_a)
        cls.seller = new_test_user(
            cls.env, login="vendedor_f2", name="Vendedor F2",
            groups="base.group_user,distri_pedido.grupo_vendedor",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])

    def _view(self, route, table=None, line=None, **kw):
        Route = self.env.registry["distri.route"]
        with patch(TABLE, table or fake_table()), patch(ROUTE, line or fake_route()), \
                patch.object(Route, "_distri_ruta_now", lambda self: 10 * 60):
            return route._distri_plan_view(**kw)

    def _by_partner(self, route):
        return {s.partner_id: s for s in route.stop_ids}

    def test_seller_is_refused(self):
        route = self._route(self._orders(self.customers))
        as_seller = route.with_user(self.seller)
        with self.assertRaises(AccessError):
            as_seller._distri_plan_view()
        with self.assertRaises(AccessError):
            as_seller._distri_plan_save(route.stop_ids.ids)
        with self.assertRaises(AccessError):
            as_seller._distri_plan_clear()
        self.assertFalse(route.stop_ids.filtered("plan_position"))

    def test_view_map_list_and_missing(self):
        route = self._route(self._orders(self.customers | self.nowhere))
        calls = []
        data = self._view(route, line=fake_route(calls))
        self.assertTrue(data["ok"] and data["osrm"])
        self.assertEqual(data["source"], "sistema")
        self.assertEqual([p["name"] for p in data["places"]], [c._distri_app_name() for c in self.customers])
        self.assertEqual([p["n"] for p in data["places"]], [1, 2, 3])
        self.assertEqual(len(data["missing"]), 1, "the stop without a point is apart, not guessed")
        self.assertEqual(data["missing"][0]["name"], self.nowhere._distri_app_name())
        # the line goes from the depot through the stops and back
        self.assertEqual(calls[0][0], DEPOT)
        self.assertEqual(calls[0][-1], DEPOT)
        self.assertEqual(len(calls[0]), 5)
        self.assertTrue(data["line"])
        self.assertAlmostEqual(data["km"], round(2 * _meters(DEPOT, self._pt(2)) * 1.3 / 1000, 1), delta=0.11)
        self.assertEqual(data["total_min"], data["drive_min"] + 27)
        self.assertIn("km", data["km_text"])
        self.assertTrue(data["route"]["editable"])
        self.assertEqual(len(data["matrix"]["durations"]), 5)
        self.assertIsNone(data["real"])

    def _pt(self, k):
        loc = self.customers[k]._distri_location()
        return (loc["lat"], loc["lng"])

    def test_save_then_read_only_after_departure(self):
        route = self._route(self._orders(self.customers))
        by = self._by_partner(route)
        wanted = [by[self.customers[2]].id, by[self.customers[0]].id, by[self.customers[1]].id]
        sequences = route.stop_ids.sorted("id").mapped("sequence")
        # an order tried on screen is not saved
        tried = self._view(route, order=wanted)
        self.assertEqual([p["stop_ids"][0] for p in tried["places"]], wanted)
        self.assertTrue(tried["dirty"])
        self.assertFalse(route.stop_ids.filtered("plan_position"))
        before = len(route.message_ids)
        route._distri_plan_save(wanted)
        self.assertEqual([by[c].plan_position for c in self.customers], [2, 3, 1])
        self.assertEqual(route.plan_saved_by_id, self.env.user)
        self.assertEqual(route.stop_ids.sorted("id").mapped("sequence"), sequences,
                         "the driver's own list is never touched")
        self.assertGreater(len(route.message_ids), before)
        note = route.message_ids[0]
        self.assertIn("Orden de visita sugerido guardado", note.body)
        self.assertEqual(note.author_id, self.env.user.partner_id)
        data = self._view(route)
        self.assertEqual(data["source"], "guardado")
        self.assertEqual([p["stop_ids"][0] for p in data["places"]], wanted)
        # «Recalcular» shows OSRM's order again, unsaved
        again = self._view(route, recalc=True)
        self.assertEqual([p["stop_ids"][0] for p in again["places"]], [by[c].id for c in self.customers])
        self.assertTrue(again["dirty"])
        self.assertEqual([by[c].plan_position for c in self.customers], [2, 3, 1])
        # it left: read-only
        self._on_road(route)
        with self.assertRaises(UserError):
            route._distri_plan_save([by[c].id for c in self.customers])
        with self.assertRaises(UserError):
            route._distri_plan_clear()
        data = self._view(route, order=[by[c].id for c in self.customers], recalc=True)
        self.assertFalse(data["route"]["editable"])
        self.assertEqual([p["stop_ids"][0] for p in data["places"]], wanted, "an order asked after departure is ignored")
        self.assertEqual([by[c].plan_position for c in self.customers], [2, 3, 1])

    def test_clear_goes_back_to_automatic(self):
        route = self._route(self._orders(self.customers))
        route._distri_plan_save(list(reversed(route.stop_ids.ids)))
        self.assertTrue(route._distri_plan_clear())
        self.assertFalse(route.stop_ids.filtered("plan_position"))
        self.assertFalse(route.plan_saved_at)
        self.assertEqual(self._view(route)["source"], "sistema")

    def test_driver_screen_uses_the_admin_order(self):
        route = self._route(self._orders(self.customers))
        by = self._by_partner(route)
        auto = self._suggest(route)
        self.assertFalse(auto["planned"])
        self.assertEqual(auto["order"], [by[c].id for c in self.customers])
        wanted = [by[self.customers[2]].id, by[self.customers[0]].id, by[self.customers[1]].id]
        route._distri_plan_save(wanted)
        self._on_road(route)
        data = self._suggest(route)
        self.assertTrue(data["ok"] and data["planned"])
        self.assertEqual(data["order"], wanted)
        # mid-route: the visited stop drops out, the rest keep the admin's order
        data = self._suggest(route, pending_ids=wanted[1:])
        self.assertEqual(data["order"], wanted[1:])
        # an order added after the plan is inserted, the saved ones keep their order
        extra = self.env["res.partner"].create({"name": "KIOSCO RS CERCA", "street": "Calle cerca", "city": "Neuquén"})
        self.env["distri.ubicacion"].sudo().create({
            "partner_id": extra.id, "latitude": DEPOT[0], "longitude": DEPOT[1] + 0.005,
            "confianza": "alta", "fuente": "importacion:test"})
        route.sudo().write({"state": "draft"})
        route._add_orders(self._orders(extra))
        self._on_road(route)
        new = route.stop_ids.filtered(lambda s: s.partner_id == extra)
        self.assertFalse(new.plan_position)
        data = self._suggest(route)
        self.assertEqual(len(data["order"]), 4)
        self.assertIn(new.id, data["order"])
        self.assertEqual([i for i in data["order"] if i != new.id], wanted, "TRES, UNO, DOS as saved")

    def _gps(self, route, stop, kind, at, point=None):
        point = point or (0.0, 0.0)
        return self.env["distri.route.gps"].sudo().create({
            "route_id": route.id, "driver_id": route.driver_id.id, "stop_id": stop.id if stop else False,
            "kind": kind, "latitude": point[0], "longitude": point[1], "accuracy": 10,
            "device_time": at, "received_at": at, "missing": not point[0]})

    def test_plan_vs_real(self):
        route = self._route(self._orders(self.customers | self.nowhere))
        by = self._by_partner(route)
        route._distri_plan_save([by[c].id for c in self.customers] + [by[self.nowhere].id])
        route.sudo().write({"state": "on_route", "departed_at": utc(10, 0)})
        # visited DOS 10:10, UNO 10:20 (its «Llegué»; the close came later), TRES 10:31
        self._gps(route, None, "start", utc(10, 0), DEPOT)
        self._gps(route, by[self.customers[1]], "arrive", utc(10, 10), self._pt(1))
        self._gps(route, by[self.customers[0]], "close_visit", utc(10, 26), self._pt(0))
        self._gps(route, by[self.customers[0]], "arrive", utc(10, 20), self._pt(0))
        self._gps(route, by[self.customers[2]], "arrive", utc(10, 31), self._pt(2))
        calls = []
        running = self._view(route, line=fake_route(calls))
        real = running["real"]
        self.assertTrue(real["running"])
        self.assertEqual([v["name"] for v in real["visits"]],
                         [self.customers[k]._distri_app_name() for k in (1, 0, 2)])
        self.assertEqual([v["at"] for v in real["visits"]], ["10:10", "10:20", "10:31"])
        self.assertEqual([v["plan_n"] for v in real["visits"]], [2, 1, 3])
        self.assertEqual(real["out_count"], 1)
        self.assertEqual(sum(1 for v in real["visits"] if v["out"]), 1)
        self.assertEqual(real["started_at"], "10:00")
        self.assertEqual([p["name"] for p in real["pending"]], [], "the stop without a point is apart")
        self.assertEqual(real["track_points"], 4)
        self.assertTrue(real["line"])
        self.assertIsNotNone(real["km"])
        # finished: the stop without a point visited at 10:45, closed at 11:00
        by[self.nowhere].sudo().write({"state": "paid", "visit_captured_at": utc(10, 45)})
        route.sudo().write({"state": "closed", "closed_at": utc(11, 0)})
        done = self._view(route)["real"]
        self.assertFalse(done["running"])
        self.assertEqual(done["elapsed_min"], 60)
        self.assertEqual(done["ended_at"], "11:00")
        self.assertEqual(done["visits"][-1]["at"], "10:45")
        self.assertTrue(done["visits"][-1]["missing"])
        self.assertIsNone(done["visits"][-1]["plan_n"])
        self.assertEqual(done["out_count"], 1)

    def test_plan_vs_real_without_saved_plan(self):
        route = self._route(self._orders(self.customers))
        by = self._by_partner(route)
        route.sudo().write({"state": "on_route", "departed_at": utc(10, 0)})
        self._gps(route, by[self.customers[0]], "arrive", utc(10, 5), self._pt(0))
        data = self._view(route)
        self.assertEqual(data["source"], "sistema")
        self.assertEqual(data["real"]["visits"][0]["plan_n"], 1)
        self.assertEqual(data["real"]["out_count"], 0)
        self.assertEqual(len(data["real"]["pending"]), 2)
        self.assertEqual(data["places"][0]["eta"], "10:01", "the plan's clock starts at the departure")

    def test_osrm_down(self):
        route = self._route(self._orders(self.customers | self.nowhere))
        data = self._view(route, table=down, line=route_down)
        self.assertTrue(data["ok"])
        self.assertFalse(data["osrm"])
        self.assertEqual(data["notice"], rp.OSRM_DOWN)
        self.assertEqual(len(data["places"]), 3, "the list is still there")
        self.assertEqual(len(data["missing"]), 1)
        self.assertIsNone(data["line"])
        self.assertIsNone(data["km"])
        self.assertIsNone(data["matrix"])
        # a saved order still shows in its order
        by = self._by_partner(route)
        wanted = [by[self.customers[2]].id, by[self.customers[0]].id, by[self.customers[1]].id]
        route._distri_plan_save(wanted)
        data = self._view(route, table=down, line=route_down)
        self.assertEqual([p["stop_ids"][0] for p in data["places"]], wanted)
        # only the line failed: the km are there, the line is not
        data = self._view(route, line=route_down)
        self.assertTrue(data["osrm"])
        self.assertEqual(data["notice"], rp.LINE_DOWN)
        self.assertIsNone(data["line"])
        self.assertIsNotNone(data["km"])
        # the driver's screen keeps phase 1's answer
        self.assertEqual(self._suggest(route, table=down), {"ok": False, "error": rs.ERROR_OSRM})


@tagged("post_install", "-at_install", "distri_ruta_f2")
class TestRutaF2Http(RutaMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        product = cls.env["product.product"].create({
            "name": "Producto ruta f2", "list_price": 100, "type": "consu",
            "taxes_id": [Command.clear()]})
        cls._setup_ruta(product)
        company = [Command.set(cls.env.company.ids)]
        cls.planner = new_test_user(
            cls.env, login="admin_f2", name="Administración F2",
            groups="base.group_user,distri_pedido.grupo_administracion",
            company_id=cls.env.company.id, company_ids=company)
        cls.seller = new_test_user(
            cls.env, login="vendedor_f2h", name="Vendedor F2",
            groups="base.group_user,distri_pedido.grupo_vendedor",
            company_id=cls.env.company.id, company_ids=company)

    def test_page_and_data(self):
        route = self._route(self._orders(self.customers))
        url = "/rutas/recorrido/%s" % route.id
        self.authenticate(self.seller.login, self.seller.login)
        self.assertEqual(self.url_open(url).status_code, 403)
        self.authenticate(self.planner.login, self.planner.login)
        res = self.url_open(url)
        self.assertEqual(res.status_code, 200)
        self.assertIn("recorrido.js?v=", res.text)
        self.assertIn("leaflet.js?v=", res.text)
        self.assertIn('data-editable="1"', res.text)
        token = re.search(r'name="csrf-token" content="([^"]+)"', res.text).group(1)
        with patch(TABLE, fake_table()), patch(ROUTE, fake_route()):
            data = self.url_open(url + "/datos", data={"csrf_token": token}).json()
            self.assertTrue(data["ok"])
            self.assertEqual(len(data["places"]), 3)
            order = ",".join(str(i) for i in reversed(route.stop_ids.ids))
            saved = self.url_open(url + "/guardar", data={"csrf_token": token, "orden": order}).json()
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["source"], "guardado")
        self.assertTrue(route.stop_ids.filtered("plan_position"))
        # the board links each route with orders to its map
        board = self.url_open("/rutas?fecha=%s" % fields.Date.to_string(route.date)).text
        self.assertIn(url, board)
        self._on_road(route)
        with patch(TABLE, fake_table()), patch(ROUTE, fake_route()):
            res = self.url_open(url + "/guardar", data={"csrf_token": token, "orden": order})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"], rp.LEFT)
