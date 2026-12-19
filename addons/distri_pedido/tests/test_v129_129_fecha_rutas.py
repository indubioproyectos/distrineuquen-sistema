"""19.0.1.129.129: changing the date of two or more routes at once.

A numbered route («Ruta N», 129.113) moved to another day drops its number
and takes the next one there. The number was dropped with the ORM's False,
which an Integer column stores as 0: two routes moved together both held
(company, date, 0) for a moment and the unique constraint (129.116) refused
the whole write. Now it is dropped as NULL."""
from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v110_planificacion import PlanningMixin


@tagged("post_install", "-at_install", "distri_v129_129", "distri_v129_129_fecha_rutas")
class TestV129129FechaRutas(PlanningMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_planning()

    def _top(self, day):
        """The last «Ruta N» of `day`: numbered, or counted by position."""
        routes = self.env["distri.route"].sudo().search(
            [("kind", "=", "route"), ("date", "=", day)])
        return max([len(routes)] + routes.mapped("day_number"))

    def test_two_routes_change_date_together(self):
        r1, r2, r3 = self._new_route(), self._new_route(), self._new_route()
        later = fields.Date.add(today_ar(), days=402)
        top = self._top(later)
        (r1 | r2 | r3).sudo().write({"date": later})
        self.assertEqual(set((r1 | r2 | r3).mapped("date")), {later})
        self.assertEqual(sorted((r1 | r2 | r3).mapped("day_number")),
                         [top + 1, top + 2, top + 3],
                         "each one takes its own next number, no gap for the others moving")
        for route in r1 | r2 | r3:
            self.assertTrue(route.name.startswith("Ruta %s · " % route.day_number))

    def test_routes_of_different_days_change_date_together(self):
        r1 = self._new_route()
        tomorrow = fields.Date.add(today_ar(), days=1)
        r2 = self._planner().planning_create(tomorrow, "1", None)
        later = fields.Date.add(today_ar(), days=403)
        top = self._top(later)
        (r1 | r2).sudo().write({"date": later})
        self.assertEqual(sorted((r1 | r2).mapped("day_number")), [top + 1, top + 2])

    def test_one_route_still_changes_date(self):
        r1, r2 = self._new_route(), self._new_route()
        later = fields.Date.add(today_ar(), days=404)
        top = self._top(later)
        r1.sudo().write({"date": later})
        self.assertEqual(r1.day_number, top + 1)
        self.assertEqual(r2.date, today_ar(), "the other route stays")
        self.assertTrue(r2.day_number)

    def test_same_date_keeps_the_number(self):
        r1, r2 = self._new_route(), self._new_route()
        numbers = (r1 | r2).mapped("day_number")
        (r1 | r2).sudo().write({"date": today_ar()})
        self.assertEqual((r1 | r2).mapped("day_number"), numbers)
