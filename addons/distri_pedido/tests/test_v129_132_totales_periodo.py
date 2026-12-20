"""19.0.1.129.132: the totals of «Mis ventas» count the whole period.

LIMIT caps only the cards drawn. Before, the totals were those of the last
LIMIT orders, so «Este mes» (800 orders) showed about the same as «Esta
semana» (300).
"""
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.models import mis_ventas

from .test_v129_18_mis_ventas import MisVentasDatos


@tagged("post_install", "-at_install", "distri_v129_132")
class TestMisVentasTotalesPeriodo(MisVentasDatos, TransactionCase):

    def test_totals_count_orders_past_the_limit(self):
        full = self.buscar(self.vendedor, periodo="todo")
        self.assertFalse(full["full"])
        self.patch(mis_ventas, "LIMIT", 2)
        capped = self.buscar(self.vendedor, periodo="todo")
        self.assertEqual(len(capped["rows"]), 2, "only LIMIT cards are drawn")
        self.assertTrue(capped["full"])
        self.assertEqual(capped["totales"], full["totales"],
                         "the totals are those of the whole period")
        self.assertEqual(capped["totales"]["n"], 4, "the cancelled one is not counted")
        self.assertEqual(capped["totales"]["importe"], "$ 2.000")
        self.assertEqual(capped["totales"]["cancelados"], 1)

    def test_search_totals_count_every_match(self):
        full = self.buscar(self.vendedor, periodo="semana", q="las lilas")
        self.patch(mis_ventas, "LIMIT", 1)
        capped = self.buscar(self.vendedor, periodo="semana", q="las lilas")
        self.assertEqual(len(capped["rows"]), 1)
        self.assertEqual(capped["totales"], full["totales"])
