"""19.0.1.129.125: «Planificación de rutas» in horizontal lanes
(views/rutas_app.xml, static/src/rutas/): every stop of every route on the
board, the lane data (keys 1–9, the vehicle's capacity), the route on the
road as a drop target, and the pure helpers of rutas.js in node."""
import json
import os
import shutil
import subprocess
from unittest import SkipTest

from odoo import fields
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, tagged

from odoo.addons.distri_pedido.models import preasignacion as pre
from odoo.addons.distri_pedido.tests.test_v129_125_ruta_en_reparto import CarrilesMixin


@tagged("post_install", "-at_install", "distri_v129_125")
class TestPlanificacionCarriles(CarrilesMixin, HttpCase):

    def test_board_renders_lanes_and_every_stop(self):
        self._many(self.orders, self.r1)
        board = self._planner()._planning_board()
        columns = {c["id"]: c for c in board["columns"]}
        self.assertEqual([c["id"] for c in board["lanes"]], [self.r1.id, self.r2.id])
        self.assertEqual((columns[self.r1.id]["key"], columns[self.r2.id]["key"]), (1, 2))
        self.assertEqual(columns[self.r1.id]["cap"], 0, "a vehicle of unknown capacity")
        self.authenticate(self.admin.login, self.admin.login)
        html = self.url_open("/rutas/tablero").json()["html"]
        self.assertIn("Por asignar", html)
        lane = self._lane(html, self.r1)
        self.assertEqual(lane.count('class="rt-card rt-stop'), 3, "every stop, never «+N»")
        for order in self.orders:
            self.assertIn(order.partner_id._distri_app_name(), lane)
        self.assertIn('data-key="1"', lane)
        self.assertIn('data-drop="%s"' % self.r1.id, lane)
        # the stop card: customer and address only; order and bultos in the tooltip
        self.assertNotRegex(lane, r'rt-card__sub">S\d')
        self.assertIn("Calle Plan 1", lane)
        empty = self._lane(html, self.r2)
        self.assertIn("Soltá pedidos acá", empty)
        # the Fiorino's limit: the capacity bar and «N de 84 bultos»
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_FIORINO, self.driver.login)
        cap = int(pre.preassign_params(self.env)["fiorino_ref"])
        column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[self.r1.id]
        self.assertEqual(column["cap"], cap)
        self.assertEqual(column["cap_pct"], min(100, round(column["parcel_count"] * 100 / cap)))
        html = self.url_open("/rutas/tablero").json()["html"]
        self.assertIn("de %s bultos" % cap, self._lane(html, self.r1))
        self.assertIn('data-cap="%s"' % cap, self._lane(html, self.r1))

    def test_detail_shows_order_amount_and_packer(self):
        """«Ver detalle»: the card carries order · bultos · armado por X ·
        amount and its labels, hidden until the toolbar button shows them."""
        self.o1.sudo().write({"distri_armador_id": self.admin.id,
                              "distri_armado_fin": fields.Datetime.now()})
        self._many(self.o1, self.r1)
        column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[self.r1.id]
        stop = [s for s in column["stops"] if s["order_id"] == self.o1.id][0]
        self.assertIn(self.o1.name, stop["meta_bits"])
        self.assertTrue([b for b in stop["meta_bits"] if b.startswith("armado") and " por " in b],
                        stop["meta_bits"])
        self.authenticate(self.admin.login, self.admin.login)
        html = self.url_open("/rutas/tablero").json()["html"]
        self.assertIn('data-rt-detail=""', html)
        lane = self._lane(html, self.r1)
        self.assertIn('class="rt-card__det dn-num"', lane)
        self.assertIn(self.o1.name, lane)

    def test_page_loads_the_kit_and_the_bars(self):
        self.authenticate(self.manager.login, self.manager.login)
        page = self.url_open("/rutas")
        self.assertEqual(page.status_code, 200)
        for needle in ('id="rt-selbar"', 'id="rt-undo"', 'class="rt-head"', "rutas.js", "rutas.css"):
            self.assertIn(needle, page.text)

    def test_route_on_the_road_is_a_lane_and_a_target(self):
        self._many(self.o1, self.r1)
        self._depart(self.r1)
        self.authenticate(self.admin.login, self.admin.login)
        res = self._post("mover_varios", {"order_ids": str(self.o3.id), "route_id": self.r1.id,
                                          "handoff": "confirmed"}).json()
        self.assertTrue(res["ok"], res)
        lane = self._lane(res["html"], self.r1)
        self.assertIn('data-road="1"', lane)
        self.assertIn('data-drop="%s"' % self.r1.id, lane)
        self.assertIn("En reparto", lane)
        self.assertIn("Sumado en reparto", lane, "the tooltip of the added stop")
        # folded under «Rutas en reparto», never among the open lanes
        board = self._planner()._planning_board()
        self.assertIn(self.r1.id, [c["id"] for c in board["road"]])
        self.assertNotIn(self.r1.id, [c["id"] for c in board["lanes"]])
        self.assertIn('data-rt-out="road"', res["html"])
        menu = self._lane(res["html"], self.r2)
        self.assertNotIn("Sumar a la", menu, "no stops on the empty route")
        html = self.url_open("/rutas/tablero").json()["html"]
        self.assertIn('data-road="1"', html)
        self.assertIn("(en reparto)", html, "the «Mover a…» menu of «Por asignar» offers it")

    # ------------------------------------------------------------ JS

    def test_js_in_node(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/rutas_v129_125.js"), root],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["fmt"], ["0", "84", "1.234", "1.234.567", "−1.500"])
        self.assertEqual(out["badgeRoute"], {"text": "Soltar: +14 bultos → 37 de 84", "full": False})
        self.assertEqual(out["badgeFull"], {"text": "Soltar: +30 bultos → 90 de 84", "full": True})
        self.assertEqual(out["badgeNoCap"]["text"], "Soltar: +1 bulto → 1 bulto")
        self.assertEqual(out["badgeRoad"]["text"], "Sumar en reparto: +4 bultos → 44 de 84")
        self.assertEqual(out["badgeDepot"]["text"], "Soltar: 2 pedidos vuelven a «Por asignar»")
        self.assertEqual(out["range"], ["2", "3", "4"])
        self.assertEqual(out["rangeNoAnchor"], ["2"])
        self.assertEqual(out["rangeGone"], [])
        self.assertEqual(out["ghost1"], {"title": "1 pedido · 1 bulto", "names": "Kiosco Uno"})
        self.assertEqual(out["ghost2"]["names"], "A y B")
        self.assertEqual(out["ghost3"], {"title": "3 pedidos · 14 bultos", "names": "A, B y 1 más"})
        self.assertEqual(out["edge"], [0, -30, -8, 0, 8, 30])
        self.assertEqual(out["wheel"], [100, 48, 900])
        self.assertEqual(out["keys"], ["11", None, None])

