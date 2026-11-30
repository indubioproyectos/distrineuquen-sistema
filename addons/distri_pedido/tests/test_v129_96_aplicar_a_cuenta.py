"""19.0.1.129.96: «Aplicar a cuenta» (models/aplicar_a_cuenta.py). A
customer's loose credit goes to his real invoices when one is posted; never
to an «Ajuste de cuentas», never the credit of the Online history; the
balance of the account never changes. Synthetic data only.
"""
from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.tests import new_test_user, tagged

from odoo.addons.distri_pedido.controllers.tablero import pagos_banner
from odoo.addons.distri_pedido.models.aplicar_a_cuenta import AccountMoveACuenta
from odoo.addons.distri_pedido.tests.test_vf_s4 import VfS4Common

TAGS = ("post_install", "-at_install", "distri_v129_96")


@tagged(*TAGS)
class TestV12996AplicarACuenta(VfS4Common):

    # ------------------------------------------------------------ helpers

    def _history(self, debe=0.0, haber=0.0, comprobante="0001/2026/05998", tipo="factura"):
        return self.env["distri.cuenta.movimiento"].create({
            "partner_id": self.cliente.id, "fecha": date(2026, 8, 1),
            "comprobante": comprobante, "tipo": tipo, "debe": debe, "haber": haber})

    def _ajc(self, amount, refund=False):
        journal = self.env["account.journal"]._distri_ajc_journal(self.env.company)
        move = self.env["account.move"].sudo().create({
            "move_type": "out_refund" if refund else "out_invoice",
            "partner_id": self.cliente.id, "journal_id": journal.id, "ref": "Ajuste de cuenta",
            "invoice_line_ids": [Command.create({
                "name": "Ajuste de cuenta", "quantity": 1, "price_unit": amount,
                "tax_ids": [Command.clear()]})]})
        move.with_context(distri_factura_directa_interna=True).action_post()
        return move

    def _balance(self):
        self.env.invalidate_all()
        return self.cliente._distri_account_balance()

    def _loose(self, payment):
        self.env.invalidate_all()
        return -sum(payment.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable").mapped("amount_residual"))

    def _unpaid_invoice(self):
        """A posted real invoice of 12.500 left open (flag OFF: no hook)."""
        self._flag("0")
        order = self._packed()
        self._flag()
        self.assertEqual(self._owed(order), [12500])
        return order

    # ------------------------------------------------------------ the hook

    def test_posting_a_real_invoice_applies_the_loose_credit(self):
        self._flag()
        older, newer = self._pago(3000), self._pago(4000)
        self.assertEqual((self._loose(older), self._loose(newer)), (3000, 4000))
        order = self._packed()
        self.assertEqual(self._owed(order), [5500])
        self.assertEqual((self._loose(older), self._loose(newer)), (0, 0))
        self.assertEqual([a for _n, a in self._applied(order)], [3000, 4000])
        body = order.invoice_ids.message_ids.mapped("body")
        self.assertTrue(any("Saldo a favor aplicado" in str(b) for b in body), body)
        # more credit than the invoice: the rest stays credit, oldest used first
        big = self._pago(20000)
        second = self._packed()
        self.assertEqual(self._owed(second), [0])
        self.assertEqual(self._loose(big), 7500)

    def test_flag_off_applies_nothing(self):
        self._flag("0")
        pago = self._pago(3000)
        order = self._packed()
        self.assertEqual(self._owed(order), [12500])
        self.assertEqual(self._loose(pago), 3000)

    def test_own_sale_payment_goes_first(self):
        self._flag()
        order = self._quotation()
        order.action_confirm()
        otro = self._pago(12000)
        own = self._pago(5000)
        own.distri_sale_order_id = order
        self.assertFalse(self.env["distri.a.cuenta"]._plan(self.cliente)["pairs"],
                         "nothing to pay yet")
        # another sale still without its voucher keeps its money
        reserved = self._quotation()
        reserved.action_confirm()
        held = self._pago(1000)
        held.distri_sale_order_id = reserved
        self.assertEqual(order.distri_tomar(), "")
        self.assertEqual(order.distri_terminar(1), "")
        self.env.invalidate_all()
        self.assertEqual(order.invoice_ids.state, "posted")
        self.assertEqual(self._owed(order), [0])
        self.assertEqual((self._loose(own), self._loose(otro)), (0, 4500),
                         "its own payment first, then the oldest")
        self.assertEqual(self._loose(held), 1000, "the money of another sale waits for it")

    # ------------------------------------------------------------ never AJC, never Online

    def test_ajc_is_never_paid_and_never_pays(self):
        self._flag()
        debit = self._ajc(5000)
        pago = self._pago(6000)
        self.assertEqual(debit.amount_residual, 5000)
        plan = self.env["distri.a.cuenta"]._plan(self.cliente)
        self.assertFalse(plan["pairs"], "an AJC debit is not a real invoice")
        credit = self._ajc(4000, refund=True)
        order = self._packed()
        self.env.invalidate_all()
        # loose 10.000 (payment 6.000 + AJC credit 4.000) keeps 5.000 for the
        # open AJC debit: 5.000 of the payment reach the invoice, never the AJC credit
        self.assertEqual(self._owed(order), [7500])
        self.assertEqual(self._loose(pago), 1000)
        self.assertEqual((debit.amount_residual, credit.amount_residual), (5000, 4000))

    def test_payment_taken_back_by_an_ajc_debit_is_not_applied(self):
        """JONY VIDAL: a payment of 1.289.000 and an AJC debit of the same
        amount: the adjustment took it back, it pays no real invoice."""
        self._flag()
        self._ajc(1289000)
        pago = self._pago(1289000)
        order = self._packed()
        self.assertEqual(self._owed(order), [12500])
        self.assertEqual(self._loose(pago), 1289000)

    def test_online_history_credit_is_never_applied(self):
        self._flag()
        history = self._history(debe=1000, comprobante="0001/2026/05001")
        by_id = self._pago(1000)
        by_id.distri_history_invoice_id = history
        by_memo = self._pago(2000)
        by_memo.memo = "Mercado Pago 123 · 0001/2026/05998"
        by_tail = self._pago(1500)
        by_tail.memo = "Efectivo · planilla 20/10 · 05777"
        same = self._pago(700)
        self._history(haber=700, comprobante="REC-1", tipo="pago").write(
            {"active": False, "lab_payment_id": same.id})
        before = self._balance()
        order = self._unpaid_invoice()
        plan = self.env["distri.a.cuenta"]._plan(self.cliente)
        self.assertFalse(plan["pairs"])
        reasons = {line.move_id.origin_payment_id: why for line, why in plan["excluded"]}
        self.assertIn("sistema anterior", reasons[by_id])
        self.assertIn("05998", reasons[by_memo])
        self.assertIn("05777", reasons[by_tail])
        self.assertIn("sistema anterior", reasons[same])
        order.invoice_ids._distri_aplicar_a_cuenta()
        self.assertEqual(self._owed(order), [12500])
        self.assertEqual(self._balance(), before + 12500)

    def test_memo_naming_an_invoice_of_this_odoo_is_eligible(self):
        self._flag()
        order = self._unpaid_invoice()
        pago = self._pago(2500)
        pago.memo = "Efectivo · cobró Denis · %s" % order.invoice_ids.name
        self.assertEqual(order.invoice_ids._distri_aplicar_a_cuenta(), 2500)
        self.assertEqual(self._owed(order), [10000])

    def test_online_debt_keeps_its_share_of_the_credit(self):
        """Loose credit pays the Online history first: only the rest reaches
        the invoice, as one partial reconciliation of exactly that amount."""
        self._flag()
        self._history(debe=4000, comprobante="0001/2026/05002")
        pago = self._pago(5000)
        before = self._balance()
        order = self._unpaid_invoice()
        plan = self.env["distri.a.cuenta"]._plan(self.cliente)
        self.assertEqual((plan["online"], plan["cap"], plan["applied"]), (4000, 1000, 1000))
        order.invoice_ids._distri_aplicar_a_cuenta()
        self.assertEqual(self._owed(order), [11500])
        self.assertEqual(self._loose(pago), 4000)
        self.assertEqual(self._balance(), before + 12500, "the balance never changes")

    # ------------------------------------------------------------ balance, writer, alert

    def test_applying_never_changes_the_balance(self):
        self._flag()
        first, second = self._unpaid_invoice(), self._unpaid_invoice()
        self._pago(3000)
        self._pago(15000)
        self._history(debe=2000, comprobante="0001/2026/05003")
        before = self._balance()
        ACuenta = self.env["distri.a.cuenta"]
        plan = ACuenta._plan(self.cliente)
        self.assertEqual(plan["applied"], 16000, "min(open 25.000, cap 18.000-2.000)")
        self.assertEqual(ACuenta._aplicar(plan), 16000)
        self.assertEqual(self._owed(first, second), [0, 9000])
        self.assertEqual(self._balance(), before)
        self.assertFalse(ACuenta._plan(self.cliente)["pairs"], "nothing left to apply")

    def test_the_writer_is_not_applied_twice(self):
        self._flag()
        order, own = self._paid(cash=5000)
        loose = self._pago(2000)
        self.assertEqual(self._owed(order), [7500])
        calls = []
        original = AccountMoveACuenta._distri_aplicar_a_cuenta

        def spy(move):
            calls.append(move.id)
            return original(move)

        with patch.object(AccountMoveACuenta, "_distri_aplicar_a_cuenta", spy):
            self._edit(order, [{"line_id": order.order_line[0].id, "cantidad": 8}])
        self.assertEqual(calls, [], "the writer re-applies by itself")
        self.assertEqual(self._applied(order), [(own.move_id.name, 5000)])
        self.assertEqual(self._owed(order), [5500])
        self.assertEqual(self._loose(loose), 2000)

    def test_alert_counts_customers_with_credit_and_open_invoices(self):
        self._flag()
        ACuenta = self.env["distri.a.cuenta"]
        mine = lambda: [p for p in ACuenta._pendientes() if p["partner"] == self.cliente]  # noqa: E731
        self._unpaid_invoice()
        self.assertFalse(mine())
        self._pago(1000)
        self.assertEqual(len(mine()), 1)
        n = len(ACuenta._pendientes())
        banner = pagos_banner(self.env)
        self.assertIn("Pagos sin aplicar", banner["text"])
        self.assertIn("%s cliente" % n, banner["text"])
        seller = new_test_user(self.env, login="vendedor_v129_96", name="Vendedor 96",
                               groups="base.group_user,distri_pedido.grupo_vendedor")
        self.assertIsNone(pagos_banner(self.env(user=seller)))
        ACuenta._aplicar(mine()[0])
        self.assertFalse(mine())
