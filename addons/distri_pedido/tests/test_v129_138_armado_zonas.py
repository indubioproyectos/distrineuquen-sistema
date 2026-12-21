"""19.0.1.129.138: «Armado» by zone of the day (controllers/armado.py
_grupos_del_dia, «Orden del día»; models/preasignacion.py
_preassign_forecast).

- Neuquén splits into «Centro» / «Oeste» / «Sin ubicación» by the
  pre-assignment: today's zone route the order is on (also moved there by
  hand), else the side of today's line (the base line without zone routes);
  parcels go to «Centro»; Plottier and Senillosa are one group;
- the default order (Thursday / Friday towns, the bigger of Centro / Oeste)
  and the order a packer saves for the day (validated, expires next day);
- only packers save it; the page writes nothing on GET;
- flag off, or the pre-assignment off / paused: the list of before.
Synthetic orders and points only."""
import json
import math
import os
import re
import shutil
import subprocess
from datetime import timedelta
from unittest import SkipTest
from unittest.mock import patch

from odoo import Command, fields
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, tagged

from odoo.addons.distri_pedido.controllers import armado as ctl
from odoo.addons.distri_pedido.controllers.armado import Armado
from odoo.addons.distri_pedido.models import preasignacion as pre
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v110_planificacion import PlanningMixin

FETCH = {"X-Distri-Fetch": "1"}
TOWN_DAYS = ("dia_lunes", "dia_martes", "dia_miercoles", "dia_jueves", "dia_viernes", "dia_sabado")


def weekday_near(day):
    """The next date (today or later) whose weekday is `day`."""
    today = today_ar()
    return today + timedelta(days=(day - today.weekday()) % 7)


@tagged("post_install", "-at_install", "distri_v129_138")
class TestV129138ArmadoZonas(PlanningMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_planning()
        params = cls.env["ir.config_parameter"].sudo()
        params.set_param(pre.PARAM_ON, "1")
        params.set_param(pre.PARAM_PAUSE, "0")
        params.set_param(ctl.PARAM_ZONAS, "1")
        params.set_param(ctl.PARAM_ORDEN_DIA, "")
        Zone = cls.env["distri.zona"].sudo()
        for name in ("Centenario", "Plottier", "Senillosa"):
            if not Zone.zona_de_ciudad(name):
                Zone.create({"name": name})
        cls.Route = cls.env["distri.route"].sudo()
        cls.params = pre.preassign_params(cls.env)
        cls.depot, cls.eton = cls.Route._preassign_depot_eton()
        cls.pricelist = cls.env["product.pricelist"].create({
            "name": "Lista V138", "company_id": cls.env.company.id,
            "currency_id": cls.env.company.currency_id.id})
        cls.n = 0

    # ------------------------------------------------------------ helpers

    @classmethod
    def _latlng(cls, proj):
        """A point at `proj` km on the normal of the pre-assignment line."""
        a = math.radians(cls.params["angle"])
        x, y = proj * math.cos(a), proj * math.sin(a)
        return (cls.depot[0] + y / 110.57,
                cls.depot[1] + x / (111.32 * math.cos(math.radians(cls.depot[0]))))

    def _partner(self, proj=None, city="Neuquén"):
        TestV129138ArmadoZonas.n += 1
        vals = {"name": "CLIENTE V138 %s" % self.n, "street": "Calle %s" % self.n, "city": city}
        if proj is not None:
            lat, lng = self._latlng(self.params["base_t"] + proj)
            vals.update(partner_latitude=lat, partner_longitude=lng)
        return self.env["res.partner"].create(vals)

    def _pending(self, proj=None, city="Neuquén", partner=None):
        """A confirmed order still to pack; `proj`: km from the BASE line
        (> 0 west / «Oeste», < 0 east / «Centro»), None: no point."""
        order = self.env["sale.order"].create({
            "partner_id": (partner or self._partner(proj, city)).id,
            "pricelist_id": self.pricelist.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": 1,
                                           "price_unit": 10, "tax_ids": [Command.clear()]})]})
        order.action_confirm()
        return order

    def _packed(self, proj=None, city="Neuquén"):
        order = self._pending(proj, city)
        order.sudo().write({"distri_armado": "armado", "distri_bultos": 2,
                            "distri_armado_fin": fields.Datetime.now()})
        return order

    def _zone_route(self, lane):
        return self.Route._preassign_new_route(lane, today_ar(), False)

    def _groups(self, orders, day=None):
        with patch.object(Armado, "_hoy", lambda self: day or today_ar()):
            return Armado()._armar_grupos(orders)

    def _by_zone(self, groups):
        return {g.get("zona") or g["nombre"]: [p.id for p in g["pedidos"]] for g in groups}

    def _set(self, key, value):
        self.env["ir.config_parameter"].sudo().set_param(key, value)

    def _ledger(self):
        return self.env["distri.promised.transfer"]._distri_ledger_fingerprint()

    def _page(self, user=None):
        user = user or self.packer
        self.authenticate(user.login, user.login)
        return self.url_open("/armado")

    def _csrf(self, html):
        return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)

    def _zone_of(self, html, order):
        for section in html.split('<section class="arm-zona')[1:]:
            if 'href="/armado/pedido/%s"' % order.id in section:
                found = re.match(r'[^>]*data-arm-zona="([^"]+)"', section)
                return found.group(1) if found else None
        return "missing"

    def _post(self, csrf, fetch=True, **data):
        data["csrf_token"] = csrf
        return self.url_open("/armado/orden-dia", data=data, headers=FETCH if fetch else None,
                             allow_redirects=False)

    # ------------------------------------------------------------ forecast

    def test_forecast_route_line_and_points(self):
        west, east, nowhere = self._pending(2.0), self._pending(-2.0), self._pending()
        doubtful = self._pending()
        self.env["distri.ubicacion"].create({
            "partner_id": doubtful.partner_id.id, "confianza": "baja",
            "latitude": self._latlng(5.0)[0], "longitude": self._latlng(5.0)[1]})
        to_confirm = self._pending()
        lat, lng = self._latlng(self.params["base_t"] + 3.0)
        self.env["distri.ubicacion"].create({
            "partner_id": to_confirm.partner_id.id, "confianza": "media",
            "latitude": lat, "longitude": lng})
        parcel = self._pending()
        parcel.distri_encomienda = True
        town = self._pending(2.0, city="Centenario")
        orders = west | east | nowhere | doubtful | to_confirm | parcel | town
        forecast = self.Route._preassign_forecast(orders)
        self.assertEqual(
            {o.id: forecast.get(o.id, "out") for o in orders},
            {west.id: "a", east.id: "b", nowhere.id: None, doubtful.id: None,
             to_confirm.id: "a", parcel.id: forecast[parcel.id], town.id: "out"},
            "base line: west «a», east «b»; no usable point: None; other towns: left out")
        self.assertIn(forecast[parcel.id], ("a", "b"), "a parcel has the terminal's point")

        # today's line moved 3 km west: the west order (2 km) is now east
        route_a = self._zone_route("a")
        route_a.distri_preassign_line = "%s" % (self.params["base_t"] + 3.0)
        self.assertEqual(self.Route._preassign_forecast(west)[west.id], "b")

        # on today's zone route: that route's zone, whatever its point says
        routed, moved = self._packed(5.0), self._packed(-5.0)
        route_b = self._zone_route("b")
        route_b._add_orders(routed)
        # the dispatcher moves an east order to the west route by hand
        self._move(moved, route_a)
        self.assertTrue(moved.distri_preassign_manual)
        forecast = self.Route._preassign_forecast(routed | moved)
        self.assertEqual((forecast[routed.id], forecast[moved.id]), ("b", "a"))

    def test_location_points_match_the_resolver(self):
        company = self._partner(1.0)
        person = self.env["res.partner"].create({"name": "Persona V138", "parent_id": company.id})
        shop = self.env["res.partner"].create({"name": "Sucursal V138", "parent_id": company.id,
                                               "type": "delivery"})
        nothing = self._partner()
        own = self._partner()
        self.env["distri.ubicacion"].create({"partner_id": own.id, "confianza": "media",
                                             "latitude": -38.95, "longitude": -68.06})
        partners = company | person | shop | nothing | own
        points = partners._distri_location_points()
        for partner in partners:
            loc = partner._distri_location()
            self.assertEqual(points[partner.id], (loc["lat"], loc["lng"], loc["estado"]),
                             partner.name)

    # ------------------------------------------------------------ groups

    def test_groups_and_the_default_order(self):
        centro = self._pending(-2.0) | self._pending(-3.0)
        oeste = self._pending(2.0)
        nowhere = self._pending()
        parcel = self._pending()
        parcel.distri_encomienda = True
        centenario = self._pending(city="Centenario")
        plottier, senillosa = self._pending(city="Plottier"), self._pending(city="Senillosa")
        other = self._pending(city=self.zone_a.name)
        orders = centro | oeste | nowhere | parcel | centenario | plottier | senillosa | other

        monday = weekday_near(0)
        groups, panel = self._groups(orders, monday)
        self.assertEqual([g.get("zona") for g in groups],
                         ["centro", "oeste", "centenario", "plottier_senillosa", "sin_ubicacion",
                          None], "the other cities after the five")
        by_zone = self._by_zone(groups)
        self.assertEqual(set(by_zone["centro"]), set((centro | parcel).ids), "parcels in Centro")
        self.assertEqual(by_zone["oeste"], oeste.ids)
        self.assertEqual(by_zone["sin_ubicacion"], nowhere.ids)
        self.assertEqual(set(by_zone["plottier_senillosa"]), set((plottier | senillosa).ids))
        self.assertEqual(by_zone[self.zone_a.name], other.ids)
        self.assertEqual(groups[0]["nombre"], "Centro")
        self.assertEqual(groups[3]["nombre"], "Plottier – Senillosa")
        self.assertEqual([(z["key"], z["n"]) for z in panel],
                         [("centro", 3), ("oeste", 1), ("centenario", 1),
                          ("plottier_senillosa", 2), ("sin_ubicacion", 1)])

        thursday = [g.get("zona") for g in self._groups(orders, weekday_near(3))[0]]
        self.assertEqual(thursday[:2], ["plottier_senillosa", "centro"])
        friday = [g.get("zona") for g in self._groups(orders, weekday_near(4))[0]]
        self.assertEqual(friday[:3], ["centenario", "centro", "oeste"])

        # Oeste with more to pack goes first; an order already packed does not count
        more = self._pending(2.5) | self._pending(3.0) | self._pending(3.5)
        packed = self._pending(-1.5)
        packed.sudo().write({"distri_armado": "armado", "distri_bultos": 1,
                             "distri_armado_fin": fields.Datetime.now()})
        zones = [g.get("zona") for g in self._groups(orders | more | packed, monday)[0]]
        self.assertEqual(zones[:2], ["oeste", "centro"])
        # inside a group: en armado, para armar, armado
        centro_group = next(g for g in self._groups(orders | packed, monday)[0]
                            if g.get("zona") == "centro")
        self.assertEqual(centro_group["pedidos"][-1], packed)

    def test_default_order_rule(self):
        rule = ctl.orden_por_defecto
        self.assertEqual(rule(0, {"centro": 2, "oeste": 2}),
                         ["centro", "oeste", "centenario", "plottier_senillosa", "sin_ubicacion"])
        self.assertEqual(rule(1, {"centro": 1, "oeste": 4}),
                         ["oeste", "centro", "centenario", "plottier_senillosa", "sin_ubicacion"])
        self.assertEqual(rule(3, {}),
                         ["plottier_senillosa", "centro", "oeste", "centenario", "sin_ubicacion"])
        self.assertEqual(rule(4, {"oeste": 1}),
                         ["centenario", "oeste", "centro", "plottier_senillosa", "sin_ubicacion"])
        # nothing to pack yet: no groups, the panel is there all the same
        groups, panel = self._groups(self.env["sale.order"], weekday_near(0))
        self.assertEqual(groups, [])
        self.assertEqual([(z["key"], z["n"]) for z in panel], [(k, 0) for k in rule(0, {})])

    def test_preassignment_off_or_paused_is_one_neuquen_group(self):
        orders = self._pending(-2.0) | self._pending(2.0) | self._pending()
        neuquen = self.env.ref("distri_pedido.zona_neuquen")
        for key, value in ((pre.PARAM_PAUSE, "1"), (pre.PARAM_ON, "0"), (ctl.PARAM_ZONAS, "0")):
            self._set(pre.PARAM_ON, "1")
            self._set(pre.PARAM_PAUSE, "0")
            self._set(ctl.PARAM_ZONAS, "1")
            self._set(key, value)
            groups, panel = self._groups(orders)
            self.assertIsNone(panel, key)
            self.assertEqual(len(groups), 1, key)
            self.assertEqual(groups[0]["nombre"], neuquen.name, key)
            self.assertNotIn("zona", groups[0], key)
            self.assertEqual(groups, Armado()._grupos_por_ciudad(orders), key)

    def test_next_order_same_group_then_the_following(self):
        done, west2 = self._packed(2.0), self._pending(3.0)
        east = self._pending(-2.0)
        orders = done | west2 | east
        with patch.object(Armado, "_pedidos_del_dia", lambda self: orders), \
                patch.object(Armado, "_hoy", lambda self: weekday_near(0)):
            self.assertEqual(Armado()._siguiente(done), west2, "same group (Oeste) first")
            west2.sudo().write({"distri_armado": "armado", "distri_bultos": 1,
                                "distri_armado_fin": fields.Datetime.now()})
            self.assertEqual(Armado()._siguiente(done), east, "then the next group")

    # ------------------------------------------------------------ page

    def test_page_panel_saved_order_and_expiry(self):
        centro, oeste, nowhere = self._pending(-2.0), self._pending(2.0), self._pending()
        town = self._pending(city="Senillosa")
        routes = self.Route.search_count([])
        before = self._ledger()
        res = self._page()
        self.assertEqual(res.status_code, 200)
        html = res.text
        self.assertEqual(self._ledger(), before, "the page writes nothing")
        self.assertEqual(self.Route.search_count([]), routes)
        self.assertFalse(self.env["ir.config_parameter"].sudo().get_param(ctl.PARAM_ORDEN_DIA))
        self.assertIn('id="orden-dia"', html)
        self.assertIn("data-arm-orden-abrir", html)
        self.assertIn("Orden del día", html)
        self.assertEqual([self._zone_of(html, o) for o in (centro, oeste, nowhere, town)],
                         ["centro", "oeste", "sin_ubicacion", "plottier_senillosa"])
        csrf = self._csrf(html)

        saved = ["sin_ubicacion", "plottier_senillosa", "oeste", "centenario", "centro"]
        res = self._post(csrf, orden=",".join(saved))
        self.assertEqual(res.json(), {"ok": True, "orden": saved})
        data = json.loads(self.env["ir.config_parameter"].sudo().get_param(ctl.PARAM_ORDEN_DIA))
        self.assertEqual((data["fecha"], data["orden"], data["uid"]),
                         (today_ar().isoformat(), saved, self.packer.id))
        html = self.url_open("/armado").text
        shown = re.findall(r'<section class="arm-zona[^"]*" data-arm-zona="([^"]+)"', html)
        self.assertEqual(shown, [k for k in saved if k in shown])
        self.assertEqual(re.findall(r'data-key="([a-z_]+)" data-n=', html), saved)

        # invalid lists change nothing
        raw = self.env["ir.config_parameter"].sudo().get_param(ctl.PARAM_ORDEN_DIA)
        for bad in ("centro,centro,oeste,centenario,sin_ubicacion", "centro,oeste,centenario",
                    "centro,oeste,centenario,plottier_senillosa,sin_ubicacion,zapala",
                    "centro,oeste,centenario,plottier_senillosa,zapala", ""):
            res = self._post(csrf, orden=bad)
            self.assertEqual(res.status_code, 422, bad)
            self.assertFalse(res.json()["ok"])
        res = self._post(csrf, fetch=False, orden="x")
        self.assertEqual(res.status_code, 303)
        self.assertIn("error_orden=", res.headers["Location"])
        self.assertEqual(self.env["ir.config_parameter"].sudo().get_param(ctl.PARAM_ORDEN_DIA), raw)

        # without JavaScript ▲▼ saves at once and comes back to the panel
        res = self._post(csrf, fetch=False, orden=",".join(saved), mover="centro:arriba")
        self.assertEqual(res.status_code, 303)
        self.assertTrue(res.headers["Location"].endswith("/armado#orden-dia"))
        self.assertEqual(ctl.orden_guardado(self.env, today_ar()),
                         ["sin_ubicacion", "plottier_senillosa", "oeste", "centro", "centenario"])

        # it only counts on its own day
        tomorrow = today_ar() + timedelta(days=1)
        self.assertIsNone(ctl.orden_guardado(self.env, tomorrow))
        with patch.object(Armado, "_hoy", lambda self: tomorrow):
            html = self.url_open("/armado").text
        marks = re.findall(r'data-key="([a-z_]+)" data-n="(\d+)"', html)
        default = ctl.orden_por_defecto(tomorrow.weekday(), {k: int(n) for k, n in marks})
        self.assertEqual([k for k, _n in marks], default, "the saved order expired")

        # «Volver al orden automático»
        res = self._post(csrf, automatico="1")
        self.assertEqual(res.json(), {"ok": True, "orden": None})
        self.assertIsNone(ctl.orden_guardado(self.env, today_ar()))

    def test_only_packers_save_the_order(self):
        self._pending(-2.0)
        valid = ",".join(ctl.ZONAS_DIA)
        self.authenticate(self.seller.login, self.seller.login)
        self.assertEqual(self.url_open("/armado").status_code, 403)
        # a page of the seller's own gives the session's token
        token = self._csrf(self.url_open("/tablero").text)
        res = self._post(token, orden=valid)
        self.assertEqual(res.status_code, 403)
        self.assertFalse(res.json()["ok"])
        res = self._post(token, fetch=False, orden=valid)
        self.assertEqual(res.status_code, 403)
        self.assertFalse(self.env["ir.config_parameter"].sudo().get_param(ctl.PARAM_ORDEN_DIA))

    def test_flag_off_renders_as_before(self):
        order = self._pending(-2.0)
        self._set(ctl.PARAM_ZONAS, "0")
        html = self._page().text
        for marker in ("data-arm-zona", "orden-dia", "Orden del día", "data-arm-orden",
                       "arm-orden"):
            self.assertNotIn(marker, html)
        neuquen = self.env.ref("distri_pedido.zona_neuquen")
        section = next(s for s in html.split('<section class="arm-zona')[1:]
                       if 'href="/armado/pedido/%s"' % order.id in s)
        self.assertIn("<span>%s</span>" % neuquen.name, section)
        csrf = self._csrf(html)
        res = self._post(csrf, orden=",".join(ctl.ZONAS_DIA))
        self.assertEqual(res.status_code, 404)
        self.assertFalse(self.env["ir.config_parameter"].sudo().get_param(ctl.PARAM_ORDEN_DIA))

    # ------------------------------------------------------------ JS

    def test_js_in_node(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/armado_v129_138.js"), root],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        keys = list(ctl.ZONAS_DIA)
        self.assertEqual(out["arriba"], ["oeste", "centro"] + keys[2:])
        self.assertEqual(out["abajo"], ["oeste", "centro"] + keys[2:])
        self.assertEqual(out["primeroArriba"], keys)
        self.assertEqual(out["ultimoAbajo"], keys)
        self.assertEqual(out["desconocido"], keys)
        self.assertEqual(out["original"], keys, "the input list is never changed")
        self.assertEqual(out["posiciones"], [0, 1, 2, 3])
        # the same as the server's mover_zona
        self.assertEqual(ctl.mover_zona(keys, "oeste", -1), out["arriba"])
        self.assertEqual(ctl.mover_zona(keys, "centro", -1), keys)
