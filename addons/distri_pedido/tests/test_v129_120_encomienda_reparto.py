"""19.0.1.129.120: «Pasar a reparto» / «Volver a encomienda» on the planning
board (models/encomienda_reparto.py, controllers/rutas.py).

Pins the «Ciudad de reparto» chip (Neuquén, Centenario, Plottier, Senillosa,
accents and case ignored), that only administración and gerencia may switch
(model and route), the round trip keeping the terminal data, that the
pre-assignment is triggered and places the order again as a delivery, and
the refusals (dispatched parcel, route that left)."""
import json
import math
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged

from odoo.addons.distri_pedido.models import preasignacion as pre
from odoo.addons.distri_pedido.models import preasignacion_regla as regla
from odoo.addons.distri_pedido.models.encomienda_reparto import delivery_city
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v110_planificacion import (
    CSRF_RE, FETCH, PlanningMixin,
)

P = dict(regla.DEFAULT_PARAMS)
DAYS = ("dia_lunes", "dia_martes", "dia_miercoles", "dia_jueves", "dia_viernes", "dia_sabado")


@tagged("post_install", "-at_install", "distri_v129_120", "distri_v129_120_encomienda")
class TestEncomiendaReparto(PlanningMixin, HttpCase):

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
        Zone.search([]).filtered(lambda z: pre.plain(z.name) in (
            "centenario", "plottier", "senillosa")).write({campo: False for campo in DAYS})
        cls.Route = cls.env["distri.route"]
        cls.depot, cls.eton = cls.Route._preassign_depot_eton()
        cls.n = 0

    # ------------------------------------------------------------ helpers

    @classmethod
    def _latlng(cls, proj):
        a = math.radians(P["angle"])
        x, y = proj * math.cos(a), proj * math.sin(a)
        return (cls.depot[0] + y / 110.57,
                cls.depot[1] + x / (111.32 * math.cos(math.radians(cls.depot[0]))))

    def _parcel(self, town="Neuquén", proj=4.0, localidad=None):
        """A packed order of today that the customer sent as a parcel
        («Soy del interior»), to the terminal of `localidad`."""
        TestEncomiendaReparto.n += 1
        lat, lng = self._latlng(proj)
        partner = self.env["res.partner"].create({
            "name": "CLIENTE ENC %s" % self.n, "street": "Calle %s" % self.n, "city": town,
            "partner_latitude": lat, "partner_longitude": lng})
        order = self._order(partner, self.product, qty=1, price=100)
        order.sudo().write({
            "distri_armado_fin": fields.Datetime.now(), "distri_bultos": 2,
            "distri_encomienda_pedida": True,
            "distri_encomienda_nombre": "Juana Pérez", "distri_encomienda_dni": "30111222",
            "distri_encomienda_localidad": localidad if localidad is not None else town})
        self.assertTrue(order.distri_encomienda)
        return order

    def _card(self, order):
        board = self.Route.with_user(self.admin)._planning_board()
        for group in board["groups"]:
            for card in group["orders"]:
                if card["id"] == order.id:
                    return card
        for column in board["columns"]:
            for stop in column["stops"]:
                if stop["order_id"] == order.id:
                    return stop
        return None

    def _stop(self, order):
        return self.Route._planning_active_stops(order)

    def _post(self, action, data):
        token = CSRF_RE.search(self.url_open("/rutas").text).group(1)
        data = dict(data, csrf_token=token, fecha=fields.Date.to_string(today_ar()))
        return self.url_open("/rutas/accion/%s" % action, data=data, headers=FETCH)

    # ------------------------------------------------------------ tests

    def test_delivery_cities_and_badge(self):
        for text in ("Neuquén", "NEUQUEN ", "nqn", "Centenario", "plottier", "SENILLOSA."):
            self.assertTrue(delivery_city(text), text)
        for text in ("Zapala", "Cutral Có", "Cipolletti", "General Roca", "", False):
            self.assertFalse(delivery_city(text), text)
        city = self._parcel("Neuquén", localidad="neuquen")
        plottier = self._parcel("Plottier", localidad="PLOTTIER")
        far = self._parcel("Zapala")
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        for order, badge in ((city, True), (plottier, True), (far, False)):
            card = self._card(order)
            self.assertTrue(card["to_delivery"], order.name)
            self.assertFalse(card["to_parcel"])
            self.assertEqual(card["city_parcel"], badge, order.name)
            self.assertEqual(("Ciudad de reparto", "warn") in card["chips"], badge, order.name)
            self.assertIn(("Encomienda", ""), card["chips"])
        # a delivery order offers nothing
        card = self._card(self.orders[0])
        self.assertFalse(card["to_delivery"] or card["to_parcel"] or card["city_parcel"])
        # the board's HTML: the chip and the button
        self.authenticate(self.admin.login, self.admin.login)
        html = self.url_open("/rutas").text
        self.assertIn('data-rt-reparto="%s"' % city.id, html)
        self.assertIn("Ciudad de reparto", html)

    def test_seller_is_refused(self):
        order = self._parcel()
        for user in (self.seller, self.packer, self.driver):
            with self.assertRaises(UserError):
                order.with_user(user).action_distri_encomienda_a_reparto()
            self.authenticate(user.login, user.login)
            res = self.url_open("/rutas/accion/reparto", data={
                "csrf_token": "x", "order_id": order.id}, headers=FETCH)
            self.assertIn(res.status_code, (400, 403), user.login)
        self.assertTrue(order.distri_encomienda)
        self.assertFalse(order.distri_encomienda_a_reparto)

    def test_round_trip_keeps_the_terminal_data(self):
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        order = self._parcel("Neuquén")
        carrier = self.env["distri.carrier"].create({"name": "Carrier Enc"})
        order.sudo().distri_carrier_id = carrier
        self.authenticate(self.admin.login, self.admin.login)
        res = self._post("reparto", {"order_id": order.id})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()["ok"])
        self.assertIn("pasó de encomienda a reparto", res.json()["message"])
        order.invalidate_recordset()
        self.assertFalse(order.distri_encomienda)
        self.assertFalse(order.distri_encomienda_pedida)
        self.assertFalse(order.distri_carrier_id)
        self.assertFalse(order.distri_envio_paga)
        self.assertTrue(order.distri_encomienda_a_reparto)
        self.assertEqual((order.distri_encomienda_nombre, order.distri_encomienda_dni,
                          order.distri_encomienda_localidad),
                         ("Juana Pérez", "30111222", "Neuquén"))
        self.assertIn("Pasado de encomienda a reparto por Denis Plan.", order.message_ids[0].body)
        # a later recompute of the rule keeps it a delivery
        order._distri_recompute_parcel_rule()
        self.assertFalse(order.distri_encomienda)
        card = self._card(order)
        self.assertFalse(card["to_delivery"])
        self.assertTrue(card["to_parcel"])
        self.assertIn(("Pasado de encomienda", "neutral"), card["chips"])
        with self.assertRaises(UserError):
            order.with_user(self.admin).action_distri_encomienda_a_reparto()
        # back
        res = self._post("encomienda", {"order_id": order.id})
        self.assertTrue(res.json()["ok"], res.text)
        order.invalidate_recordset()
        self.assertTrue(order.distri_encomienda)
        self.assertTrue(order.distri_encomienda_pedida)
        self.assertFalse(order.distri_encomienda_a_reparto)
        self.assertFalse(order.distri_encomienda_manual, "back on the rule: «Soy del interior»")
        self.assertIn("Vuelto a encomienda por Denis Plan.", order.message_ids[0].body)
        with self.assertRaises(UserError):
            order.with_user(self.admin).action_distri_reparto_a_encomienda()
        # gerencia may too
        order.with_user(self.manager).action_distri_encomienda_a_reparto()
        self.assertFalse(order.distri_encomienda)

    def test_preassignment_places_it_again_as_a_delivery(self):
        order = self._parcel("Neuquén", proj=4.0)
        self.Route._preassign_run()
        stop = self._stop(order)
        self.assertEqual(stop.route_id.distri_preassign_zone, "b", "a parcel rides to ETON")
        self.assertTrue(stop.distri_preassigned)
        lane_b = stop.route_id
        Route = type(self.env["distri.route"])
        with patch.object(Route, "_preassign_schedule", autospec=True) as schedule:
            order.with_user(self.admin).action_distri_encomienda_a_reparto()
            self.assertTrue(schedule.called, "triggered as when an order finishes packing")
        self.assertFalse(self._stop(order), "the automatic stop is released")
        self.assertIn("lo cambió entre encomienda y reparto", lane_b.message_ids[0].body)
        self.assertFalse(order.distri_preassign_manual)
        self.Route._preassign_run()
        stop = self._stop(order)
        self.assertEqual(stop.route_id.distri_preassign_zone, "a",
                         "now by the customer's own point, west of the line")
        # a stop the dispatcher chose stays where it is
        route = self._new_route(self.driver)
        self._move(order, route)
        order.with_user(self.admin).action_distri_reparto_a_encomienda()
        self.assertEqual(self._stop(order).route_id, route)
        self.assertTrue(order.distri_encomienda)
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        with patch.object(Route, "_preassign_schedule", autospec=True) as schedule:
            order.with_user(self.admin).action_distri_encomienda_a_reparto()
            self.assertFalse(schedule.called, "pre-assignment off: nothing to trigger")

    def test_refused_when_dispatched_or_the_route_left(self):
        self.env["ir.config_parameter"].sudo().set_param(pre.PARAM_ON, "0")
        dispatched = self._parcel()
        self.env.flush_all()
        self.env.cr.execute("UPDATE sale_order SET distri_parcel_dispatched = true WHERE id = %s",
                            (dispatched.id,))
        dispatched.invalidate_recordset(["distri_parcel_dispatched"])
        with self.assertRaisesRegex(UserError, "ya se despachó"):
            dispatched.with_user(self.admin).action_distri_encomienda_a_reparto()
        self.assertTrue(dispatched.distri_encomienda)
        gone = self._parcel()
        route = self._new_route(self.driver)
        self._move(gone, route)
        self._on_road(route)
        with self.assertRaisesRegex(UserError, "ya salió"):
            gone.with_user(self.admin).action_distri_encomienda_a_reparto()
        self.assertTrue(gone.distri_encomienda)
        self.assertNotIn("to_delivery", self._card(gone), "no button on a route that left")
        # the route answers with the reason and the board
        self.authenticate(self.admin.login, self.admin.login)
        res = self._post("reparto", {"order_id": gone.id})
        self.assertEqual(res.status_code, 400)
        body = json.loads(res.text)
        self.assertIn("ya salió", body["error"])
        self.assertIn("html", body)
        # not a parcel
        with self.assertRaisesRegex(UserError, "no es una encomienda"):
            self.orders[0].with_user(self.admin).action_distri_encomienda_a_reparto()
