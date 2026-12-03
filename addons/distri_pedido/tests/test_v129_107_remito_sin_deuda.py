"""19.0.1.129.107 (owner, 03/12/2026): the remito's «total a pagar» is this
order only. The customer's other unpaid orders are listed apart, as
one line with their total (never the invoice number); nothing is added
to what the driver collects."""
from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.tests.test_reparto import RepartoMixin


@tagged("post_install", "-at_install", "distri_v129_107")
class TestV129107RemitoSinDeuda(RepartoMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_reparto()
        cls.product = cls.env["product.product"].create({
            "name": "Agua Remito 107", "type": "consu", "list_price": 100.0})
        cls.cliente = cls.env["res.partner"].create({
            "name": "Kiosco Remito 107", "company_type": "company", "street": "Roca 107"})

    def _invoiced(self, order, date):
        order.action_confirm() if order.state in ("draft", "sent") else None
        invoice = order._create_invoices()
        invoice.invoice_date = date
        invoice.action_post()
        return invoice

    def test_total_to_pay_is_this_order_and_old_orders_go_apart(self):
        old = self._order(self.cliente, self.product, qty=5, price=100.0)
        old_invoice = self._invoiced(old, "2026-11-20")
        order = self._order(self.cliente, self.product, qty=10, price=100.0)

        values = order._distri_remito_values()
        self.assertEqual(values["total"], "$ 1.000")
        self.assertEqual(values["to_pay"], "$ 1.000")
        pending = values["pending"]
        self.assertEqual(len(pending["rows"]), 1)
        self.assertEqual(pending["rows"][0]["order"], old.name)
        self.assertEqual(pending["rows"][0]["date"], "20/11/2026")
        self.assertEqual(pending["rows"][0]["amount"], "$ 500")
        self.assertEqual(pending["total"], "$ 500")
        self.assertNotIn(old_invoice.name, str(pending))

        html = self.env["ir.actions.report"]._render_qweb_html(
            "distri_pedido.report_remito_pedido", order.ids)[0].decode()
        self.assertIn("Total a pagar de este pedido", html)
        self.assertIn("Otros pedidos pendientes:", html)
        self.assertIn("$ 500", html)
        self.assertNotIn("debía de antes", html)
        self.assertNotIn(old_invoice.name, html)

    def test_own_invoice_and_paid_ones_are_not_listed(self):
        order = self._order(self.cliente, self.product, qty=10, price=100.0)
        self._invoiced(order, "2026-12-01")
        values = order._distri_remito_values()
        self.assertEqual(values["to_pay"], "$ 1.000")
        self.assertEqual(values["pending"]["rows"], [])
