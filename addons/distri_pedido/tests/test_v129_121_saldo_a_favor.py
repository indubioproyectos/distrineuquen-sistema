"""19.0.1.129.121: «Pagada con saldo a favor» (models/saldo_a_favor.py). An
invoice paid by credit the customer already had («Aplicar a cuenta»,
19.0.1.129.96) says so wherever it reads paid; one paid with money reads as
before. Synthetic data only.
"""
from odoo.tests import tagged

from odoo.addons.distri_pedido.controllers.fichas import estado_pago
from odoo.addons.distri_pedido.models.mis_ventas import _pago
from odoo.addons.distri_pedido.tests.test_vf_s4 import VfS4Common

TAGS = ("post_install", "-at_install", "distri_v129_121")


@tagged(*TAGS)
class TestV129121SaldoAFavor(VfS4Common):

    def setUp(self):
        super().setUp()
        self._flag()

    def _flagged(self, order):
        self.env.invalidate_all()
        return order.invoice_ids._distri_partials_saldo_a_favor()

    def _labels(self, order):
        """(Mis ventas, /pedidos and /facturas) labels of the order."""
        self.env.invalidate_all()
        return _pago(order)[0], estado_pago(order.invoice_ids)[0]

    def test_paid_by_credit_says_so(self):
        self._pago(20000)
        order = self._packed()
        self.assertEqual(self._owed(order), [0])
        self.assertEqual(self._labels(order), ("Pagado con saldo a favor",
                                               "Pagada con saldo a favor"))
        self.assertEqual(order._distri_saldo_a_favor(), 12500)
        rows = order.invoice_ids._distri_factura_values(with_payments=True)["payments"]
        self.assertTrue(rows and all(r[0].startswith("Pagado con saldo a favor el ") for r in rows),
                        rows)
        bodies = " ".join(str(b) for b in order.message_ids.mapped("body"))
        self.assertIn("Pagada con saldo a favor", bodies)
        self.assertIn(order.invoice_ids.name, bodies)

    def test_paid_with_money_reads_as_before(self):
        order, _payment = self._paid(cash=12500)
        self.assertFalse(self._flagged(order))
        self.assertEqual(self._labels(order), ("Pagado", "Pagada"))
        rows = order.invoice_ids._distri_factura_values(with_payments=True)["payments"]
        self.assertTrue(rows and all(r[0].startswith("Pagado el ") for r in rows), rows)
        bodies = " ".join(str(b) for b in order.message_ids.mapped("body"))
        self.assertNotIn("saldo a favor", bodies)

    def test_part_credit_part_money_shows_the_amount(self):
        self._pago(5000)
        order, _payment = self._paid(cash=7500)
        self.assertEqual(self._owed(order), [0])
        self.assertEqual(self._labels(order), ("Pagado · $ 5.000 con saldo a favor",
                                               "Pagada · $ 5.000 con saldo a favor"))

    def test_part_credit_still_owing(self):
        self._pago(5000)
        order = self._packed()
        self.assertEqual(self._owed(order), [7500])
        self.assertEqual(self._labels(order), (
            "Pago parcial · falta $ 7.500 · $ 5.000 con saldo a favor",
            "Pago parcial · $ 5.000 con saldo a favor"))

    def test_the_writer_keeps_the_mark(self):
        self._pago(3000)
        order, _own = self._paid(cash=9500)
        self.assertEqual(order._distri_saldo_a_favor(), 3000)
        self._edit(order, [{"line_id": order.order_line[0].id, "cantidad": 8}])
        self.env.invalidate_all()
        self.assertEqual(self._owed(order), [0])
        self.assertEqual(order._distri_saldo_a_favor(), 3000)
        self.assertEqual(self._labels(order)[0], "Pagado · $ 3.000 con saldo a favor")

    def test_data_before_the_mark_is_flagged_from_the_chatter(self):
        self._pago(12500)
        credit = self._packed()
        money, _payment = self._paid(cash=12500)
        self._flagged(credit).write({"distri_saldo_a_favor": False})
        self.assertEqual(self._labels(credit)[0], "Pagado")
        # the golden copy may hold more of them: at least this one
        self.assertGreaterEqual(self.env["account.move"]._distri_marcar_saldo_a_favor(), 1)
        self.assertEqual(self._labels(credit)[0], "Pagado con saldo a favor")
        self.assertFalse(self._flagged(money))
        self.assertEqual(self.env["account.move"]._distri_marcar_saldo_a_favor(), 0,
                         "idempotent")
