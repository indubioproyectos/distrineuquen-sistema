"""19.0.1.129.105 («Ubicaciones», «Cómo llegar»): the customer's location in
its own table (models/ubicacion.py), one resolver for every screen, the
auto-confirmation by a good visit, the driver's «Tomar ubicación», the import
of the location map and what the driver app receives. Synthetic data only.
"""
import json
import os
import shutil
import subprocess
from unittest import SkipTest

from odoo import Command
from odoo.modules.module import get_module_path
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.models.reparto_gps import (
    PARAM_ACCURACY, PARAM_DISTANCE, PARAM_REQUIRED,
)

from .test_reparto import RepartoMixin

# a fictitious corner in Neuquén; the offsets are about 11 m per 0.0001° of
# latitude
HOME = (-38.951600, -68.059100)
DOOR = {"lat": -38.951650, "lng": -68.059150, "acc": 10, "at": "2026-12-03T13:10:00.000Z"}
LEAVE = {"lat": -38.951700, "lng": -68.059100, "acc": 12, "at": "2026-12-03T13:25:00.000Z"}
# 220 m from the door
ACROSS = {"lat": -38.953650, "lng": -68.059150, "acc": 10, "at": "2026-12-03T13:25:00.000Z"}
# 1 km from HOME
FAR_POINT = (-38.960600, -68.059100)


@tagged("post_install", "-at_install", "distri_v129_105")
class TestV129105Ubicaciones(RepartoMixin, AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product_a.invoice_policy = "order"
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_reparto()
        params = cls.env["ir.config_parameter"].sudo()
        params.set_param(PARAM_REQUIRED, "1")
        params.set_param(PARAM_ACCURACY, "100")
        params.set_param(PARAM_DISTANCE, "300")
        cls.partner = cls.partner_a
        cls.partner.write({"street": "Calle Falsa 123", "city": "Neuquén",
                           "partner_latitude": 0.0, "partner_longitude": 0.0})
        cls.Ubicacion = cls.env["distri.ubicacion"].sudo()

    def _set(self, partner, lat, lng, confianza, fuente="importacion:test"):
        rec = self.Ubicacion.search([("partner_id", "=", partner.id)])
        vals = {"latitude": lat, "longitude": lng, "confianza": confianza, "fuente": fuente}
        if rec:
            rec.write(vals)
            return rec
        return self.Ubicacion.create(dict(vals, partner_id=partner.id))

    def _route_on_way(self):
        order = self._order(self.partner, self.product_a)
        route = self._route(order)
        self._depart(route, gps={"lat": HOME[0], "lng": HOME[1], "acc": 15,
                                 "at": "2026-12-03T12:00:00.000Z"})
        return route

    def _visit_with(self, arrive, close, **visit):
        route = self._route_on_way()
        stop = route.stop_ids
        res = self._sync([
            self._event(route, "arrive", {"stop_id": stop.id, "gps": arrive}),
            self._event(route, "visit", self._visit(stop, **dict({"cash": 1000, "gps": close}, **visit))),
        ])
        self.assertEqual([r["status"] for r in res], ["ok", "ok"], res)
        return route

    def _loc(self):
        self.env.invalidate_all()
        return self.partner._distri_location()

    # ------------------------------------------------------------ resolver

    def test_resolver_states_and_links(self):
        loc = self._loc()
        self.assertEqual((loc["estado"], loc["has_point"], loc["nav_url"], loc["map_url"]),
                         ("sin_ubicacion", False, "", ""))
        self.assertEqual(loc["rotulo"], "Sin ubicación")
        self.assertEqual(loc["search_url"],
                         "https://www.google.com/maps/search/?api=1&query=Calle%20Falsa%20123%2C%20Neuqu%C3%A9n")
        cases = {"alta": ("confirmada", "Ubicación confirmada"),
                 "media": ("a_confirmar", "Ubicación a confirmar"),
                 "baja": ("dudosa", "Ubicación dudosa")}
        for confianza, (estado, rotulo) in cases.items():
            rec = self._set(self.partner, HOME[0], HOME[1], confianza)
            self.assertEqual(rec.estado, estado)
            loc = self._loc()
            self.assertEqual((loc["estado"], loc["rotulo"], loc["confianza"]), (estado, rotulo, confianza))
            self.assertEqual(loc["nav_url"], "https://www.google.com/maps/dir/?api=1&destination="
                                             "-38.951600,-68.059100&travelmode=driving&dir_action=navigate")
            self.assertEqual(loc["map_url"], "https://www.google.com/maps/search/?api=1&query="
                                             "-38.951600,-68.059100")
        # «a elegir», or a point at 0/0, is no location: «Sin ubicación»
        rec = self._set(self.partner, 0.0, 0.0, "a_elegir")
        self.assertEqual(rec.estado, "sin_ubicacion")
        self.assertEqual(self._loc()["estado"], "sin_ubicacion")
        rec.write({"confianza": "alta"})
        self.assertEqual(self._loc()["estado"], "sin_ubicacion")
        rec.unlink()
        # a point typed on the contact before 129.105 counts as confirmed
        self.partner.write({"partner_latitude": HOME[0], "partner_longitude": HOME[1]})
        loc = self._loc()
        self.assertEqual((loc["estado"], loc["fuente"]), ("confirmada", "contacto"))
        # ... until the contact has an «Ubicación» of its own, which wins
        self._set(self.partner, FAR_POINT[0], FAR_POINT[1], "media")
        loc = self._loc()
        self.assertEqual((loc["estado"], loc["lat"]), ("a_confirmar", FAR_POINT[0]))

    def test_child_contact_borrows_but_a_shop_does_not(self):
        self._set(self.partner, HOME[0], HOME[1], "alta")
        person = self.env["res.partner"].create({"name": "Encargado", "parent_id": self.partner.id,
                                                 "type": "contact"})
        shop = self.env["res.partner"].create({"name": "Local 2", "parent_id": self.partner.id,
                                               "type": "delivery", "street": "Otra 9"})
        self.assertEqual(person._distri_location()["estado"], "confirmada")
        self.assertEqual(shop._distri_location()["estado"], "sin_ubicacion")
        self._set(shop, FAR_POINT[0], FAR_POINT[1], "media")
        self.assertEqual(shop._distri_location()["lat"], FAR_POINT[0])

    def test_card_row_markup(self):
        self._set(self.partner, HOME[0], HOME[1], "media")
        card = self.partner._distri_location_card()
        html = str(self.env["ir.qweb"]._render("distri_pedido.ubicacion_fila",
                                                {"ub": card, "dn": {"icons": "/i.svg"}}))
        self.assertIn("Ubicación a confirmar", html)
        self.assertIn("Ver en el mapa", html)
        self.assertIn("Cómo llegar", html)
        self.assertIn("maps/dir/?api=1&amp;destination=-38.951600,-68.059100", html)
        self.assertIn('target="_blank"', html)
        self.Ubicacion.search([("partner_id", "=", self.partner.id)]).unlink()
        html = str(self.env["ir.qweb"]._render("distri_pedido.ubicacion_fila", {
            "ub": self.partner._distri_location_card(), "dn": {"icons": "/i.svg"}}))
        self.assertIn("Sin ubicación", html)
        self.assertNotIn("Cómo llegar", html)
        self.assertIn("Buscar la dirección en Maps", html)

    # ------------------------------------------------------------ far flag

    def test_far_only_against_a_confirmed_location(self):
        self._set(self.partner, FAR_POINT[0], FAR_POINT[1], "media")
        route = self._visit_with(DOOR, LEAVE)
        arrive = route.gps_point_ids.filtered(lambda p: p.kind == "arrive")
        # approximate: the distance is kept, never «far»
        self.assertGreater(arrive.distance_m, 900)
        self.assertFalse(arrive.far)
        self._set(self.partner, FAR_POINT[0], FAR_POINT[1], "alta", fuente="administracion")
        route = self._visit_with(DOOR, LEAVE)
        arrive = route.gps_point_ids.filtered(lambda p: p.kind == "arrive")
        self.assertTrue(arrive.far)

    # ------------------------------------------------------------ auto-confirm

    def test_one_good_visit_confirms_the_location(self):
        self._set(self.partner, FAR_POINT[0], FAR_POINT[1], "media")
        self._visit_with(DOOR, LEAVE)
        loc = self._loc()
        self.assertEqual(loc["estado"], "confirmada")
        self.assertEqual((loc["lat"], loc["lng"]), (DOOR["lat"], DOOR["lng"]))
        rec = self.Ubicacion.search([("partner_id", "=", self.partner.id)])
        self.assertEqual((rec.fuente, rec.user_id), ("visita", self.driver))
        self.assertTrue(rec.message_ids.filtered(lambda m: "Confirmada por una visita" in (m.body or "")))
        # the contact's own fields are never written
        self.assertEqual((self.partner.partner_latitude, self.partner.partner_longitude), (0.0, 0.0))

    def test_a_customer_without_location_gets_one_from_a_good_visit(self):
        self._visit_with(DOOR, LEAVE)
        self.assertEqual(self._loc()["estado"], "confirmada")

    def test_bad_visits_confirm_nothing(self):
        self._set(self.partner, FAR_POINT[0], FAR_POINT[1], "media")
        # arrival and close 220 m apart (marked away from the door)
        self._visit_with(DOOR, ACROSS)
        self.assertEqual(self._loc()["estado"], "a_confirmar")
        # accuracy ±60 m: not «low» for the route (100) but not good enough
        self._visit_with(dict(DOOR, acc=60), LEAVE)
        self.assertEqual(self._loc()["estado"], "a_confirmar")
        # no position on the close
        self._visit_with(DOOR, {"error": "denied"})
        self.assertEqual(self._loc()["estado"], "a_confirmar")
        # not delivered: the visit says nothing about the door
        self._visit_with(DOOR, LEAVE, outcome="not_delivered", reason="Cerrado", cash=0)
        self.assertEqual(self._loc()["estado"], "a_confirmar")
        self.assertEqual(self._loc()["lat"], FAR_POINT[0])

    def test_a_good_visit_never_moves_a_confirmed_location(self):
        self._set(self.partner, FAR_POINT[0], FAR_POINT[1], "alta", fuente="chofer")
        self._visit_with(DOOR, LEAVE)
        loc = self._loc()
        self.assertEqual((loc["estado"], loc["lat"], loc["fuente"]), ("confirmada", FAR_POINT[0], "chofer"))

    # ------------------------------------------------------------ manual

    def test_driver_take_location_confirms_it(self):
        self._set(self.partner, FAR_POINT[0], FAR_POINT[1], "media")
        route = self._route_on_way()
        stop = route.stop_ids
        res = self._sync([self._event(route, "customer", {
            "partner_id": stop.shipping_partner_id.id, "location": "gps",
            "lat": DOOR["lat"], "lng": DOOR["lng"], "note": "portón verde"})])
        self.assertEqual(res[0]["status"], "ok", res)
        loc = self._loc()
        self.assertEqual((loc["estado"], loc["lat"], loc["fuente"], loc["por"]),
                         ("confirmada", DOOR["lat"], "chofer", self.driver.name))
        self.assertEqual(self.partner.distri_driver_note, "portón verde")
        self.assertEqual(self.partner.partner_latitude, 0.0)
        # «Confirmar ubicación» of the approximate point shown
        self._set(self.partner, FAR_POINT[0], FAR_POINT[1], "media")
        self._sync([self._event(route, "customer", {
            "partner_id": stop.shipping_partner_id.id, "location": "confirm",
            "lat": FAR_POINT[0], "lng": FAR_POINT[1]})])
        self.assertEqual(self._loc()["estado"], "confirmada")

    def test_office_save_from_a_visit_point(self):
        route = self._visit_with(dict(DOOR, acc=60), LEAVE)
        good = route.gps_point_ids.filtered(lambda p: p.kind == "close_visit")
        self.assertEqual(self._loc()["estado"], "sin_ubicacion")
        good.action_save_customer_location()
        loc = self._loc()
        self.assertEqual((loc["estado"], loc["lat"], loc["fuente"]), ("confirmada", LEAVE["lat"],
                                                                       "administracion"))
        self.assertEqual(self.partner.partner_latitude, 0.0)

    def test_seller_and_customer_pins_never_replace_a_location(self):
        rec = self.Ubicacion._distri_set(self.partner, HOME[0], HOME[1], "media", "cliente",
                                         only_if_better=True)
        self.assertTrue(rec)
        # the same rank, or a lower one: nothing written
        self.assertFalse(self.Ubicacion._distri_set(self.partner, FAR_POINT[0], FAR_POINT[1], "media",
                                                    "nueva_venta", only_if_better=True))
        self.assertEqual(self._loc()["lat"], HOME[0])

    # ------------------------------------------------------------ import

    def test_import_is_idempotent(self):
        other = self.partner_b
        third = self.env["res.partner"].create({"name": "Sin punto"})
        confirmed = self.env["res.partner"].create({"name": "Confirmado por chofer"})
        self._set(confirmed, HOME[0], HOME[1], "alta", fuente="chofer")
        rows = [
            {"id": self.partner.id, "lat": HOME[0], "lng": HOME[1], "confianza": "alta",
             "fuente": "gps_confirmado"},
            {"id": other.id, "lat": FAR_POINT[0], "lng": FAR_POINT[1], "confianza": "media",
             "fuente": "esquina"},
            {"id": third.id, "lat": None, "lng": None, "confianza": "baja", "fuente": "direccion_erp"},
            {"id": confirmed.id, "lat": FAR_POINT[0], "lng": FAR_POINT[1], "confianza": "media",
             "fuente": "esquina"},
            {"id": 999999999, "lat": HOME[0], "lng": HOME[1], "confianza": "alta", "fuente": "x"},
        ]
        first = self.Ubicacion._distri_import_rows(rows)
        self.assertEqual(first, {"created": 3, "updated": 0, "same": 0, "kept": 1, "unknown": 1})
        count = self.Ubicacion.search_count([])
        again = self.Ubicacion._distri_import_rows(rows)
        self.assertEqual(again, {"created": 0, "updated": 0, "same": 3, "kept": 1, "unknown": 1})
        self.assertEqual(self.Ubicacion.search_count([]), count)
        self.assertEqual(self.partner._distri_location()["estado"], "confirmada")
        self.assertEqual(other._distri_location()["estado"], "a_confirmar")
        self.assertEqual(third._distri_location()["estado"], "sin_ubicacion")
        self.assertEqual(self.Ubicacion.search([("partner_id", "=", third.id)]).confianza, "a_elegir")
        # the confirmed one is not replaced by the file
        self.assertEqual(confirmed._distri_location()["lat"], HOME[0])
        # a changed row updates its location (only rows of the import)
        rows[1]["confianza"] = "alta"
        third_run = self.Ubicacion._distri_import_rows(rows)
        self.assertEqual(third_run["updated"], 1)
        self.assertEqual(other._distri_location()["estado"], "confirmada")
        # a location confirmed afterwards by a visit is kept by a new import
        self.Ubicacion._distri_set(other, HOME[0], HOME[1], "alta", "visita")
        self.assertEqual(self.Ubicacion._distri_import_rows(rows)["kept"], 2)

    def test_import_script_reads_the_map_file(self):
        path = os.path.join(get_module_path("distri_pedido"), "..", "..", "scripts", "ubicaciones",
                            "importar_clientes.py")
        if not os.path.isfile(path):
            raise SkipTest("scripts/ubicaciones is not mounted with the addons")
        self.assertIn("_distri_import_rows", open(path, encoding="utf-8").read())

    # ------------------------------------------------------------ driver app

    def _payload_stop(self, route):
        self.env.invalidate_all()
        return route.with_user(route.driver_id).sudo()._app_payload()["stops"][0]

    def test_payload_to_the_driver_app(self):
        order = self._order(self.partner, self.product_a)
        route = self._route(order)
        data = self._payload_stop(route)
        self.assertEqual(data["location"], {
            # 19.0.1.129.114: "waze" next to "nav"
            "estado": "sin_ubicacion", "lat": None, "lng": None, "nav": "", "waze": "", "map": "",
            "search": "https://www.google.com/maps/search/?api=1&query=Calle%20Falsa%20123%2C%20Neuqu%C3%A9n"})
        self.assertIsNone(data["customer"]["lat"])
        self._set(self.partner, HOME[0], HOME[1], "media")
        data = self._payload_stop(route)
        self.assertEqual(data["location"]["estado"], "a_confirmar")
        self.assertEqual(data["location"]["nav"], "https://www.google.com/maps/dir/?api=1&destination="
                                                  "-38.951600,-68.059100&travelmode=driving&dir_action=navigate")
        self.assertEqual(data["location"]["map"], "https://www.google.com/maps/search/?api=1&query="
                                                  "-38.951600,-68.059100")
        self.assertEqual((data["customer"]["lat"], data["customer"]["lng"]), HOME)

    def test_driver_app_list_stop_and_drafts(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("Node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/reparto_v129_105.js"), root],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        # the list: no stop numbers, one «Cómo llegar» per row by state, the
        # row is a <div> with two links (no link inside a link)
        self.assertFalse(out["list"]["numbers"])
        self.assertEqual(out["list"]["nav"], {"801": "confirmada", "802": "a_confirmar",
                                              "803": "dudosa", "804": "sin_ubicacion"})
        self.assertTrue(out["list"]["divRows"])
        self.assertFalse(out["list"]["nestedLinks"])
        self.assertTrue(out["list"]["approxMark"])
        self.assertTrue(out["list"]["disabledNoLink"])
        self.assertTrue(out["list"]["legend"])
        self.assertTrue(out["list"]["header"])
        self.assertEqual(out["list"]["navHref"],
                         "https://www.google.com/maps/dir/?api=1&destination=-38.951600,-68.059100"
                         "&travelmode=driving&dir_action=navigate")
        # inside the stop
        self.assertEqual(out["stop"]["confirmed"], [True, True, False])
        self.assertEqual(out["stop"]["approx"], [True, True, True])
        self.assertTrue(out["stop"]["none"])
        self.assertFalse(out["stop"]["far"])
        # tapping «Cómo llegar» sends nothing
        self.assertEqual(out["tapNav"], 0)
        # the visit being typed survives the app being killed
        self.assertEqual(out["draft"]["kept"], True)
        self.assertEqual(out["draft"]["restored"], {"cash": 300, "pay": "cash",
                                                    "visit_uuid": True})
        self.assertEqual(out["draft"]["afterSave"], False)
        self.assertEqual(out["draft"]["oneVisit"], 1)
        # opened again from the icon: back to the stop it was on
        self.assertEqual(out["resume"], "#visita/802")
