"""19.0.1.129.97 x 19.0.1.129.96: «Aplicar a cuenta» and the payment rule
(`imputar`) over the customer's account family (models/cuenta_local.py): a
shop's loose credit pays its customer's real invoices and the other way
round; the cap counts the shop's Online history; the alert lists the
customer. A customer without contacts is unchanged. Synthetic data only.
"""
from datetime import date

from odoo.tests import tagged

from odoo.addons.distri_pedido.models.imputacion import _family_domain
from odoo.addons.distri_pedido.tests.test_vf_s4 import VfS4Common

TAGS = ("post_install", "-at_install", "distri_v129_97", "distri_v129_97_familia")


@tagged(*TAGS)
class TestV12997AplicarFamilia(VfS4Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.local = cls.env["res.partner"].create({
            "name": "LOCAL V97 FAMILIA", "parent_id": cls.cliente.id, "type": "delivery",
            "street": "Brown 1090"})

    # ------------------------------------------------------------ helpers

    def _pago_de(self, partner, amount):
        payment = self.env["account.payment"].sudo().create({
            "payment_type": "inbound", "partner_type": "customer", "amount": amount,
            "partner_id": partner.id, "journal_id": self.cash_journal.id})
        payment.with_context(distri_caja_no_instant=True).action_post()
        return payment

    def _loose(self, payment):
        self.env.invalidate_all()
        return -sum(payment.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable").mapped("amount_residual"))

    def _balance(self):
        self.env.invalidate_all()
        return self.cliente._distri_account_balance()

    def _unpaid_invoice(self):
        """A posted real invoice of 12.500 of the customer, left open."""
        self._flag("0")
        order = self._packed()
        self._flag()
        self.assertEqual(self._owed(order), [12500])
        return order

    def _on_the_shop(self, order):
        """The voucher's receivable item on the shop, as one core did not move
        to the customer (linked outside the ORM)."""
        line = order.invoice_ids.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable")
        self.env.flush_all()
        self.env.cr.execute("UPDATE account_move_line SET partner_id = %s WHERE id = ANY(%s)",
                            [self.local.id, line.ids])
        self.env.invalidate_all()
        self.assertEqual(line.partner_id, self.local)
        return line

    # ------------------------------------------------------------ «aplicar a cuenta»

    def test_posting_the_customers_invoice_applies_a_shops_credit(self):
        self._flag()
        pago = self._pago_de(self.local, 3000)
        before = self._balance()
        order = self._packed()
        self.assertEqual(self._owed(order), [9500])
        self.assertEqual(self._loose(pago), 0)
        self.assertEqual(self._balance(), before + 12500, "the balance never changes")

    def test_the_customers_credit_pays_a_shops_invoice(self):
        self._flag()
        order = self._unpaid_invoice()
        self._on_the_shop(order)
        pago = self._pago(5000)
        before = self._balance()
        ACuenta = self.env["distri.a.cuenta"]
        plan = ACuenta._plan(self.cliente)
        self.assertEqual(plan["applied"], 5000)
        self.assertEqual(ACuenta._aplicar(plan), 5000)
        self.assertEqual(self._owed(order), [7500])
        self.assertEqual(self._loose(pago), 0)
        self.assertEqual(self._balance(), before)
        self.assertEqual(ACuenta._plan(self.local)["partner"], self.cliente,
                         "a shop's plan is its customer's")

    def test_the_shops_online_history_keeps_its_share(self):
        """The cap is the family's Online net, as the balance counts it."""
        self._flag()
        self.env["distri.cuenta.movimiento"].create({
            "partner_id": self.local.id, "fecha": date(2026, 8, 1),
            "comprobante": "0001/2026/05097", "tipo": "factura", "debe": 4000})
        pago = self._pago_de(self.local, 5000)
        before = self._balance()
        order = self._unpaid_invoice()
        plan = self.env["distri.a.cuenta"]._plan(self.cliente)
        self.assertEqual((plan["online"], plan["cap"], plan["applied"]), (4000, 1000, 1000))
        order.invoice_ids._distri_aplicar_a_cuenta()
        self.assertEqual(self._owed(order), [11500])
        self.assertEqual(self._loose(pago), 4000)
        self.assertEqual(self._balance(), before + 12500)

    def test_a_shops_memo_naming_an_online_invoice_is_never_applied(self):
        self._flag()
        pago = self._pago_de(self.local, 2000)
        pago.memo = "Mercado Pago 9 · 0001/2026/05998"
        order = self._unpaid_invoice()
        plan = self.env["distri.a.cuenta"]._plan(self.cliente)
        self.assertFalse(plan["pairs"])
        self.assertIn("05998", dict((l.move_id.origin_payment_id, w)
                                    for l, w in plan["excluded"])[pago])
        self.assertEqual(self._owed(order), [12500])

    def test_the_alert_lists_the_customer_not_the_shop(self):
        self._flag()
        ACuenta = self.env["distri.a.cuenta"]
        self._unpaid_invoice()
        self._pago_de(self.local, 1000)
        self.assertIn(self.cliente, ACuenta._candidatos())
        self.assertNotIn(self.local, ACuenta._candidatos())
        mine = [p for p in ACuenta._pendientes() if p["partner"] == self.cliente]
        self.assertEqual(len(mine), 1)
        self.assertEqual(ACuenta._aplicar(mine[0]), 1000)
        self.assertFalse([p for p in ACuenta._pendientes() if p["partner"] == self.cliente])

    # ------------------------------------------------------------ imputar

    def test_imputar_reads_the_whole_family(self):
        self._flag()
        order = self._unpaid_invoice()
        self._on_the_shop(order)
        pago = self._pago(2000)
        pago._distri_aplicar(self.cliente)
        self.assertEqual(self._owed(order), [10500], "the customer's payment pays the shop")
        other = self._unpaid_invoice()
        shop_pago = self._pago_de(self.local, 3000)
        shop_pago._distri_aplicar(self.local)
        self.assertEqual(self._owed(order, other), [7500, 12500],
                         "the shop's payment pays the family, oldest first")
        self.assertEqual(self._loose(shop_pago), 0)

    def test_imputar_is_unchanged_without_contacts(self):
        solo = self.env["res.partner"].create({"name": "SOLO V97 FAMILIA"})
        self.assertEqual(_family_domain(solo), ("partner_id", "=", solo.id))
        self.assertEqual(_family_domain(self.cliente)[:2], ("partner_id", "in"))
        self.assertEqual(sorted(_family_domain(self.local)[2]),
                         sorted([self.cliente.id, self.local.id]))
