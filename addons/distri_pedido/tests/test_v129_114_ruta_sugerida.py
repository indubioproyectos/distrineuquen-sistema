"""19.0.1.129.114 («Ruta sugerida», phase 1): the solver (models/ruta_sugerida.py),
what the driver app receives and the endpoint. OSRM is always mocked: the
tests never call a real server. Synthetic data only.
"""
import http.client
import json
import math
import os
import random
import shutil
import subprocess
import time
import urllib.error
from unittest import SkipTest
from unittest.mock import patch

from odoo import Command, fields
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.models import ruta_sugerida as rs

from .test_reparto import RepartoMixin

JSON = {"Content-Type": "application/json"}
TABLE = "odoo.addons.distri_pedido.models.ruta_sugerida.osrm_table"
DEPOT = rs.DEFAULT_DEPOT
# fictitious points east of the depot, on the depot's latitude (≈ 870 m apart)
EAST = [(DEPOT[0], DEPOT[1] + 0.01 * k) for k in (1, 2, 3)]


def _meters(a, b):
    lat = math.radians((a[0] + b[0]) / 2)
    dx = (b[1] - a[1]) * 111320 * math.cos(lat)
    dy = (b[0] - a[0]) * 110540
    return math.hypot(dx, dy)


def fake_table(calls=None):
    """An OSRM stand-in: straight line at 10 m/s, 1,3× longer by street."""
    def table(base_url, points, timeout):
        if calls is not None:
            calls.append({"url": base_url, "points": list(points), "timeout": timeout})
        durations = [[_meters(a, b) / 10.0 for b in points] for a in points]
        distances = [[_meters(a, b) * 1.3 for b in points] for a in points]
        return durations, distances
    return table


def down(base_url, points, timeout):
    raise rs.OsrmError("connection refused")


@tagged("post_install", "-at_install", "distri_v129_114")
class TestV129114Solver(TransactionCase):
    """The pure part: no database, no OSRM."""

    def test_parse_hours_and_open(self):
        self.assertEqual(rs.parse_hours("10:00-15:00;18:00-23:00"), [(600, 900), (1080, 1380)])
        self.assertEqual(rs.parse_hours("8:30-12:00; x ;bad-worse"), [(510, 720)])
        self.assertEqual(rs.parse_hours(""), [])
        self.assertEqual(rs.parse_hours(False), [])
        w = rs.parse_hours("10:00-15:00;18:00-23:00")
        self.assertTrue(rs.is_open(w, 14 * 60 + 59))
        self.assertFalse(rs.is_open(w, 15 * 60))      # the siesta
        self.assertFalse(rs.is_open(w, 17 * 60 + 59))
        self.assertTrue(rs.is_open(w, 18 * 60))
        self.assertTrue(rs.is_open([], 3 * 60), "no hours: never closed")

    def test_line_is_deterministic(self):
        """Stops on a line from the depot: out in order (and back)."""
        points = [DEPOT] + [EAST[2], EAST[0], EAST[1]] + [DEPOT]
        durations = fake_table()(None, points, 3)[0]
        windows = [[]] * len(points)
        order = rs.solve(durations, windows, 600, 540, 900)
        self.assertEqual(order, [2, 3, 1])
        self.assertEqual(rs.solve(durations, windows, 600, 540, 900), order, "same input, same answer")

    def test_siesta_is_a_preference(self):
        """Stop 2 closes at 15:00. The shortest tour reaches it at 15:04; the
        other one costs 10 min more of driving. With the 15 min penalty the
        siesta wins; with 5 min, the shorter drive wins."""
        m = 60
        durations = [
            [0, 5 * m, 20 * m, 0],
            [5 * m, 0, 15 * m, 5 * m],
            [20 * m, 15 * m, 0, 10 * m],
            [0, 5 * m, 20 * m, 0],
        ]
        windows = [[], [], rs.parse_hours("10:00-15:00;18:00-23:00"), []]
        start = 14 * 60 + 35
        self.assertEqual(rs.solve(durations, windows, start, 9 * m, 0), [1, 2])
        self.assertEqual(rs.solve(durations, windows, start, 9 * m, 15 * m), [2, 1])
        self.assertEqual(rs.solve(durations, windows, start, 9 * m, 5 * m), [1, 2])
        self.assertEqual(rs.evaluate([1, 2], durations, windows, start, 9 * m, 15 * m, 3)[2], 1)
        self.assertEqual(rs.evaluate([2, 1], durations, windows, start, 9 * m, 15 * m, 3)[2], 0)

    def test_35_stops_fast_and_better_than_nearest_neighbour(self):
        rnd = random.Random(114)
        points = [DEPOT] + [(DEPOT[0] + rnd.uniform(-0.04, 0.04), DEPOT[1] + rnd.uniform(-0.01, 0.08))
                            for _ in range(35)] + [DEPOT]
        durations = fake_table()(None, points, 3)[0]
        windows = [[]] + [rs.parse_hours("10:00-15:00;18:00-23:00") if i % 4 == 0 else []
                          for i in range(35)] + [[]]
        began = time.monotonic()
        order = rs.solve(durations, windows, 10 * 60, 540, 900)
        self.assertLess(time.monotonic() - began, 1.0)
        self.assertEqual(sorted(order), list(range(1, 36)))
        # the nearest neighbour alone (the solver's first step)
        left, nn, cur = set(range(1, 36)), [], 0
        while left:
            cur = min(left, key=lambda i: (durations[cur][i], i))
            nn.append(cur)
            left.remove(cur)
        cost = lambda o: rs.evaluate(o, durations, windows, 600, 540, 900, 36)[0]
        self.assertLessEqual(cost(order), cost(nn))

    def test_osrm_table_errors(self):
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("refused")):
            with self.assertRaises(rs.OsrmError):
                rs.osrm_table("http://osrm:5000", [DEPOT, EAST[0]], 3)
        # 19.0.1.129.116: OSRM restarting in the middle of its answer
        with patch("urllib.request.urlopen", side_effect=http.client.IncompleteRead(b"{")):
            with self.assertRaises(rs.OsrmError):
                rs.osrm_table("http://osrm:5000", [DEPOT, EAST[0]], 3)

        class Answer:
            def __init__(self, data):
                self.data = data

            def read(self):
                return json.dumps(self.data).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with patch("urllib.request.urlopen", return_value=Answer({"code": "NoTable"})):
            with self.assertRaises(rs.OsrmError):
                rs.osrm_table("http://osrm:5000", [DEPOT, EAST[0]], 3)
        good = {"code": "Ok", "durations": [[0, 60], [61, 0]], "distances": [[0, 900], [910, 0]]}
        with patch("urllib.request.urlopen", return_value=Answer(good)) as opened:
            self.assertEqual(rs.osrm_table("http://osrm:5000/", [DEPOT, EAST[0]], 3),
                             (good["durations"], good["distances"]))
        url = opened.call_args[0][0]
        self.assertTrue(url.startswith("http://osrm:5000/table/v1/driving/%.6f,%.6f;" % (DEPOT[1], DEPOT[0])), url)
        self.assertTrue(url.endswith("?annotations=duration,distance"), url)
        self.assertEqual(opened.call_args[1]["timeout"], 3)

    def test_links(self):
        self.assertEqual(rs.maps_directions_url([]), "")
        url = rs.maps_directions_url([(-38.1, -68.1), (-38.2, -68.2), (-38.3, -68.3), (-38.4, -68.4), (-38.5, -68.5)])
        self.assertEqual(url, "https://www.google.com/maps/dir/?api=1&travelmode=driving&destination=-38.400000,"
                              "-68.400000&waypoints=-38.100000,-68.100000%7C-38.200000,-68.200000%7C"
                              "-38.300000,-68.300000")


    # ------------------------------------------------------------ app (node)

    def test_app_in_node(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/ruta_sugerida_v129_114.js"), root],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertTrue(out["flagOffSame"], "without Reparto v2 nothing changes")
        # the list stays the driver's: same order, still draggable, plus the card
        self.assertTrue(out["card"])
        self.assertTrue(out["listStillDraggable"])
        self.assertTrue(out["listOrderUntouched"])
        self.assertTrue(out["loading"])
        self.assertTrue(out["askedOnce"])
        self.assertTrue(out["askedPending"])
        self.assertTrue(all(out["screen"].values()), out["screen"])
        self.assertTrue(out["loadReversed"], "«Cargar en este orden» is the route reversed")
        self.assertTrue(out["notAppliedYet"], "nothing changes until he taps «Usar este orden»")
        self.assertEqual(out["usedOrder"], "803,801,804,802")
        self.assertEqual(out["usedPosted"], "803,801,804,802", "through app5.js's /reparto/api/order")
        self.assertTrue(out["usedBanner"])
        self.assertTrue(out["notRefetchedByReorder"])
        self.assertTrue(out["listUndo"])
        self.assertEqual(out["undoneOrder"], "801,802,803,804")
        self.assertEqual(out["undonePosted"], "801,802,803,804")
        self.assertTrue(out["failMessage"])
        self.assertTrue(out["failListSame"])
        self.assertTrue(out["networkFail"])
        self.assertTrue(out["offlineCard"])
        self.assertTrue(out["offlineScreen"])
        self.assertTrue(out["offlineNoCall"])
        self.assertTrue(out["beforeCard"])
        self.assertTrue(out["beforeNoUse"])


class RutaMixin(RepartoMixin):

    @classmethod
    def _setup_ruta(cls, product):
        cls._setup_reparto()
        cls.product_r = product
        cls.customers = cls.env["res.partner"].create([
            {"name": "KIOSCO RS %s" % n, "street": "Calle %s" % n, "city": "Neuquén"} for n in ("UNO", "DOS", "TRES")
        ])
        Ubicacion = cls.env["distri.ubicacion"].sudo()
        for partner, point in zip(cls.customers, EAST):
            Ubicacion.create({"partner_id": partner.id, "latitude": point[0], "longitude": point[1],
                              "confianza": "alta", "fuente": "importacion:test"})
        cls.nowhere = cls.env["res.partner"].create({"name": "KIOSCO RS SIN PUNTO", "street": "Sin número",
                                                     "city": "Neuquén", "partner_latitude": 0.0,
                                                     "partner_longitude": 0.0})
        cls.zapala = cls.env["res.partner"].create([
            {"name": "Z - ALMACEN RS %s" % n, "city": "Zapala"} for n in ("A", "B")])

    def _orders(self, partners, parcel=False):
        orders = self.env["sale.order"]
        for partner in partners:
            order = self._order(partner, self.product_r, qty=1)
            if parcel:
                order.sudo().write({"distri_encomienda": True})
            orders |= order
        return orders

    def _suggest(self, route, at=10 * 60, table=None, **kw):
        Route = self.env.registry["distri.route"]
        with patch(TABLE, table or fake_table()), \
                patch.object(Route, "_distri_ruta_now", lambda self: at):
            return route._distri_suggested_route(**kw)


@tagged("post_install", "-at_install", "distri_v129_114")
class TestV129114RutaSugerida(RutaMixin, AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product_a.invoice_policy = "order"
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_ruta(cls.product_a)

    def _by_partner(self, route):
        return {s.partner_id: s for s in route.stop_ids}

    def test_order_km_minutes_and_load_order(self):
        # added in the «wrong» order: TRES, UNO, DOS
        route = self._route(self._orders(self.customers[2] | self.customers[0] | self.customers[1]))
        before = route.stop_ids.sorted(lambda s: (s.sequence, s.id)).mapped("sequence")
        calls = []
        data = self._suggest(route, table=fake_table(calls))
        self.assertTrue(data["ok"])
        by = self._by_partner(route)
        self.assertEqual(data["order"], [by[c].id for c in self.customers], "UNO, DOS, TRES from the depot")
        self.assertEqual([r["name"] for r in data["stops"]], [c._distri_app_name() for c in self.customers])
        self.assertEqual(data["stops"][0]["address"], "Calle UNO, Neuquén")
        self.assertEqual(data["origin"], "Sale del depósito")
        # out ≈ 2,6 km by line, and back: ×1,3 by «street»
        self.assertAlmostEqual(data["km"], round(2 * _meters(DEPOT, EAST[2]) * 1.3 / 1000, 1), delta=0.11)
        self.assertEqual(data["minutes"], round(2 * _meters(DEPOT, EAST[2]) / 10 / 60))
        self.assertEqual(data["service_min"], 9)
        self.assertEqual(data["total_minutes"], data["minutes"] + 27)
        self.assertEqual(data["missing"], [])
        self.assertTrue(data["maps_url"].startswith("https://www.google.com/maps/dir/?api=1"))
        # the depot starts and ends the tour, with the default OSRM URL and a short timeout
        self.assertEqual(calls[0]["points"][0], DEPOT)
        self.assertEqual(calls[0]["points"][-1], DEPOT)
        self.assertEqual(calls[0]["url"], "http://osrm:5000")
        self.assertLessEqual(calls[0]["timeout"], 3)
        # read-only: the driver's order did not move
        self.assertEqual(route.stop_ids.sorted(lambda s: (s.sequence, s.id)).mapped("sequence"), before)

    def test_parcels_are_one_stop_at_eton(self):
        route = self._route(self._orders(self.zapala, parcel=True) | self._orders(self.customers[0]))
        calls = []
        data = self._suggest(route, table=fake_table(calls))
        self.assertEqual(len(data["stops"]), 2)
        eton = [r for r in data["stops"] if r["eton"]]
        self.assertEqual(len(eton), 1)
        parcels = route.stop_ids.filtered("is_parcel")
        self.assertEqual(sorted(eton[0]["stop_ids"]), sorted(parcels.ids))
        self.assertEqual(eton[0]["orders"], 2)
        self.assertEqual(eton[0]["name"], "Terminal ETON · encomiendas")
        self.assertIn(rs.DEFAULT_ETON, calls[0]["points"])
        # the terminal is a parameter
        self.env["ir.config_parameter"].sudo().set_param(rs.PARAM_ETON, "-38.96,-68.10")
        calls = []
        self._suggest(route, table=fake_table(calls))
        self.assertIn((-38.96, -68.10), calls[0]["points"])

    def test_missing_points_go_last(self):
        route = self._route(self._orders(self.nowhere | self.customers[1] | self.customers[0]))
        data = self._suggest(route)
        stop = self._by_partner(route)[self.nowhere]
        self.assertEqual(data["order"][-1], stop.id)
        self.assertEqual([r["stop_ids"] for r in data["missing"]], [[stop.id]])
        self.assertTrue(data["missing"][0]["missing"])
        self.assertEqual(len(data["stops"]), 2)
        # nothing with a point: no OSRM call at all
        route2 = self._route(self._orders(self.nowhere))
        data = self._suggest(route2, table=down)
        self.assertTrue(data["ok"])
        self.assertEqual((data["stops"], data["order"]), ([], route2.stop_ids.ids))

    def test_osrm_down_degrades(self):
        route = self._route(self._orders(self.customers))
        before = route.stop_ids.mapped("sequence")
        data = self._suggest(route, table=down)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], rs.ERROR_OSRM)
        self.assertEqual(route.stop_ids.mapped("sequence"), before)
        # and the app payload is the same as ever
        self.assertTrue(route._app_payload()["stops"])

    def test_siesta_mark_and_parameters(self):
        """TRES closes at 10:05. Out and back on a line costs the same driving
        either way, so the default penalty puts TRES first (open, 10:04);
        without a penalty the nearest-first order stays and TRES is marked."""
        self.customers[2].distri_delivery_hours = "08:00-10:05;18:00-23:00"
        route = self._route(self._orders(self.customers))
        by = self._by_partner(route)
        data = self._suggest(route, at=10 * 60)
        self.assertEqual(data["stops"][0]["stop_ids"], by[self.customers[2]].ids)
        self.assertEqual(data["closed"], 0)
        self.assertEqual(data["stops"][0]["hours"], "08:00-10:05;18:00-23:00")
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(rs.PARAM_PENALTY, "0")
        data = self._suggest(route, at=10 * 60)
        self.assertEqual(data["order"], [by[c].id for c in self.customers])
        self.assertEqual(data["closed"], 1)
        self.assertTrue(data["stops"][-1]["closed"])
        self.assertEqual(data["stops"][-1]["closed_text"], "Llega con el local cerrado (abre 18:00)")
        self.assertEqual(data["penalty_min"], 0)
        params.set_param(rs.PARAM_SERVICE, "5")
        self.assertEqual(self._suggest(route)["service_min"], 5)

    def test_only_pending_and_mid_route_origin(self):
        route = self._route(self._orders(self.customers), on_road=True)
        by = self._by_partner(route)
        uno = by[self.customers[0]]
        uno.sudo().write({"state": "paid", "visit_captured_at": fields.Datetime.now()})
        calls = []
        data = self._suggest(route, table=fake_table(calls))
        self.assertNotIn(uno.id, data["order"])
        self.assertEqual(len(data["order"]), 2)
        # from the last visited stop (the resolver rounds to 6 decimals)
        self.assertEqual(calls[0]["points"][0], (round(EAST[0][0], 6), round(EAST[0][1], 6)))
        self.assertIn("última visita", data["origin"])
        # a fresh GPS point of the route wins
        here = (-38.9600, -68.0900)
        self.env["distri.route.gps"].sudo().create({
            "route_id": route.id, "kind": "close_visit", "latitude": here[0], "longitude": here[1],
            "accuracy": 15, "device_time": fields.Datetime.now()})
        calls = []
        data = self._suggest(route, table=fake_table(calls))
        self.assertEqual(calls[0]["points"][0], here)
        self.assertEqual(data["origin"], "Desde tu última ubicación")
        # the phone is ahead of the server: DOS is done there
        dos = by[self.customers[1]]
        data = self._suggest(route, pending_ids=[by[self.customers[2]].id], last_done_id=dos.id)
        self.assertEqual(data["order"], [by[self.customers[2]].id])

    def test_depot_param_and_company_point(self):
        route = self._route(self._orders(self.customers[0]))
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(rs.PARAM_DEPOT, "-38.90,-68.05")
        calls = []
        self._suggest(route, table=fake_table(calls))
        self.assertEqual((calls[0]["points"][0], calls[0]["points"][-1]), ((-38.90, -68.05), (-38.90, -68.05)))
        self.env.company.partner_id.write({"partner_latitude": -38.91, "partner_longitude": -68.04})
        calls = []
        self._suggest(route, table=fake_table(calls))
        self.assertEqual(calls[0]["points"][0], (-38.91, -68.04), "the company's own point wins")
        params.set_param(rs.PARAM_OSRM_URL, "http://otro:5000")
        calls = []
        self._suggest(route, table=fake_table(calls))
        self.assertEqual(calls[0]["url"], "http://otro:5000")

    def test_closed_route_refused_and_no_waze_in_payload(self):
        route = self._route(self._orders(self.customers[0]))
        stop = route._app_payload()["stops"][0]
        # 19.0.1.129.115: Google Maps is the only navigation app
        self.assertNotIn("waze", stop["location"])
        route.sudo().state = "closed"
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            self._suggest(route)


@tagged("post_install", "-at_install", "distri_v129_114")
class TestV129114Http(RutaMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        product = cls.env["product.product"].create({
            "name": "Producto v129.114", "list_price": 100, "type": "consu",
            "taxes_id": [Command.clear()]})
        cls._setup_ruta(product)

    def _post(self, body, headers=JSON):
        return self.url_open("/reparto/api/ruta_sugerida", data=json.dumps(body) if headers else body,
                             headers=headers)

    def test_endpoint(self):
        route = self._route(self._orders(self.customers))
        self.authenticate(self.driver.login, self.driver.login)
        with patch(TABLE, fake_table()):
            res = self._post({"route_id": route.id, "pending_ids": route.stop_ids.ids})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["ok"])
        self.assertEqual(sorted(data["order"]), sorted(route.stop_ids.ids))
        with patch(TABLE, down):
            data = self._post({"route_id": route.id}).json()
        self.assertEqual((data["ok"], data["error"]), (False, rs.ERROR_OSRM))
        self.assertEqual(self._post("x=1", headers=None).status_code, 415)
        self.assertEqual(self._post({"route_id": route.id, "pending_ids": "x"}).status_code, 400)
        self.authenticate(self.other_driver.login, self.other_driver.login)
        self.assertEqual(self._post({"route_id": route.id}).status_code, 404)

    def test_page_loads_app6(self):
        self.authenticate(self.driver.login, self.driver.login)
        page = self.url_open("/reparto").text
        self.assertIn("app6.js?v=", page)
        self.assertLess(page.index("app5.js?v="), page.index("app6.js?v="))
