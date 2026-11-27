"""19.0.1.129.60 (pasar-pedido slice S0): the route's trip is an Integer
(models/reparto.py), with no upper limit.

- trip is a positive integer, default 1; 0 and negatives are refused;
- «Nueva ruta» takes a number typed by hand («3») or sent as text by the
  page, and refuses anything else;
- the route name and the planning title still read «Viaje N»;
- «Nuevo viaje» offers trip + 1, also past 2, and sorting is numeric (10
  after 2);
- the phone payload keeps the key «trip»;
- the pre-migrate converts the old text values, is safe with NULL and empty
  values and a second run changes nothing.
Synthetic data only.
"""
import importlib
import importlib.util
import os
import re

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v110_planificacion import PlanningMixin


@tagged("post_install", "-at_install", "distri_trip_int")
class TestTripInteger(PlanningMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_planning()

    def test_trip_is_a_positive_integer_defaulting_to_one(self):
        field = self.env["distri.route"]._fields["trip"]
        self.assertEqual(field.type, "integer")
        route = self.env["distri.route"].create({"kind": "route", "driver_id": self.driver.id})
        self.assertEqual(route.trip, 1)
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.cr.savepoint():
            route.write({"trip": 0})
            route.flush_recordset()

    def test_planning_create_coerces_and_validates(self):
        for given, expected in ((1, 1), ("2", 2), (" 3 ", 3), (12, 12), (None, 1)):
            route = self._planner().planning_create(today_ar(), given)
            self.assertEqual(route.trip, expected, given)
        for bad in (0, -1, "0", "-2", "x", "", "1.5", True):
            with self.assertRaises(UserError, msg=repr(bad)):
                self._planner().planning_create(today_ar(), bad)

    def test_names_still_read_viaje_n(self):
        route = self._new_route(self.driver, trip=3)
        self.assertEqual(route._planning_title(), "Ruta 1 · Viaje 3")
        self.assertTrue(route.name.endswith("· Viaje 3"), route.name)

    def test_next_trip_has_no_limit_and_is_an_integer(self):
        first = self._new_route(self.driver, trip=9)
        self._move(self.orders[0], first)
        first.sudo().write({"state": "on_route"})
        column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[first.id]
        self.assertEqual(column["trip"], 9)
        self.assertEqual(column["next_trip"], 10)

    def test_next_trip_hidden_when_the_driver_already_has_it(self):
        first = self._new_route(self.driver, trip=2)
        self._move(self.orders[0], first)
        first.sudo().write({"state": "on_route"})
        self._new_route(self.driver, trip=3)
        column = {c["id"]: c for c in self._planner()._planning_board()["columns"]}[first.id]
        self.assertIsNone(column["next_trip"])

    def test_ordering_is_numeric(self):
        ten = self._new_route(self.driver, trip=10)
        two = self._new_route(self.other_driver, trip=2)
        routes = self.env["distri.route"].search(
            [("id", "in", (ten | two).ids)], order="date, trip, id")
        self.assertEqual(routes.ids, [two.id, ten.id])

    def test_new_route_form_posts_a_number(self):
        self.authenticate(self.admin.login, self.admin.login)
        page = self.url_open("/rutas").text
        self.assertRegex(page, r'<input[^>]*id="rt-new-trip"[^>]*type="number"|'
                               r'<input[^>]*type="number"[^>]*id="rt-new-trip"')
        csrf = re.search(r'name="csrf_token"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="csrf_token"',
                         page)
        token = csrf.group(1) or csrf.group(2)
        res = self.url_open("/rutas/accion/nueva", data={
            "trip": "4", "driver_id": "", "csrf_token": token,
            "fecha": fields.Date.to_string(today_ar())},
            headers={"X-Requested-With": "fetch"}).json()
        self.assertTrue(res["ok"], res)
        self.assertIn("Viaje 4", res["message"])

    def test_phone_payload_keeps_trip_key(self):
        route = self._new_route(self.driver, trip=2)
        # the phone only prints it («Viaje 2», app*.js h()), a number is fine
        self.assertEqual(route._app_payload()["trip"], 2)

    def test_pre_migrate_converts_text_and_is_idempotent(self):
        migration = self._load_pre_migrate()
        cr = self.cr
        cr.execute("SAVEPOINT trip_mig")
        cr.execute("SELECT data_type FROM information_schema.columns "
                   "WHERE table_name = 'distri_route' AND column_name = 'trip'")
        self.assertEqual(cr.fetchone()[0], "integer")  # already integer: skip
        migration.migrate(cr, "19.0.1.129.59")  # no-op, must not raise
        cr.execute("SELECT data_type FROM information_schema.columns "
                   "WHERE table_name = 'distri_route' AND column_name = 'trip'")
        self.assertEqual(cr.fetchone()[0], "integer")
        # simulate the old schema: text column with text, NULL, empty and junk
        cr.execute("SELECT 1")
        cr.execute("ALTER TABLE distri_route DROP CONSTRAINT IF EXISTS distri_route_trip_positive")
        cr.execute("ALTER TABLE distri_route ALTER COLUMN trip DROP NOT NULL")
        cr.execute("ALTER TABLE distri_route ALTER COLUMN trip DROP DEFAULT")
        cr.execute("ALTER TABLE distri_route ALTER COLUMN trip TYPE varchar USING trip::varchar")
        a = self._new_route(self.driver).id
        b = self._new_route(self.driver).id
        c = self._new_route(self.driver).id
        d = self._new_route(self.driver).id
        for rid, value in ((a, "2"), (b, None), (c, ""), (d, " 1 ")):
            cr.execute("UPDATE distri_route SET trip = %s WHERE id = %s", (value, rid))
        migration.migrate(cr, "19.0.1.129.59")
        cr.execute("SELECT data_type FROM information_schema.columns "
                   "WHERE table_name = 'distri_route' AND column_name = 'trip'")
        self.assertEqual(cr.fetchone()[0], "integer")
        cr.execute("SELECT id, trip FROM distri_route WHERE id IN %s", ((a, b, c, d),))
        self.assertEqual(dict(cr.fetchall()), {a: 2, b: 1, c: 1, d: 1})
        migration.migrate(cr, "19.0.1.129.59")  # second run: nothing changes
        cr.execute("SELECT id, trip FROM distri_route WHERE id IN %s", ((a, b, c, d),))
        self.assertEqual(dict(cr.fetchall()), {a: 2, b: 1, c: 1, d: 1})
        cr.execute("ROLLBACK TO SAVEPOINT trip_mig")

    @staticmethod
    def _load_pre_migrate():
        from odoo.modules.module import get_module_path
        path = os.path.join(get_module_path("distri_pedido"), "migrations", "19.0.1.129.60",
                            "pre-migrate.py")
        spec = importlib.util.spec_from_file_location("distri_trip_pre_migrate", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
