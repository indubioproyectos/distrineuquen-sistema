"""19.0.1.129.136: «Mis ventas» without the per-invoice queries.

The totals of the period need only the invoiced and residual amounts
(`_importes`), not the payment label, whose «saldo a favor» part read every
invoice's reconciliations; the cards of the page read their invoices in one
go (`_precargar`). Same result, far fewer queries.
"""
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.models import mis_ventas

from .test_v129_18_mis_ventas import MisVentasDatos


@tagged("post_install", "-at_install", "distri_v129_136")
class TestMisVentasRapido(MisVentasDatos, TransactionCase):

    def test_totals_never_build_the_payment_label(self):
        self.patch(mis_ventas, "LIMIT", 1)
        calls = []
        real = mis_ventas._pago

        def spy(order):
            calls.append(order.id)
            return real(order)

        self.patch(mis_ventas, "_pago", spy)
        res = self.buscar(self.vendedor, periodo="todo")
        self.assertLessEqual(len(calls), len(res["rows"]),
                             "only the cards drawn build the label")

    def test_amounts_match_the_payment(self):
        orders = self.env["sale.order"].sudo().search([("user_id", "=", self.vendedor.id)])
        self.assertTrue(orders)
        for order in orders:
            self.assertEqual(mis_ventas._importes(order), mis_ventas._pago(order)[2:])

    def test_preload_changes_nothing(self):
        plain = self.buscar(self.vendedor, periodo="todo")
        self.patch(mis_ventas, "_precargar", lambda orders: None)
        self.assertEqual(self.buscar(self.vendedor, periodo="todo"), plain)
