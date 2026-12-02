"""19.0.1.129.99: «Pago confirmado» for the payments of a confirmed report income.

A payment registered by confirming a Mercado Pago income of the report
(action_confirm, the board) is the money seen in the report: its statement
row is `confirmed` (shown to everybody) and never `audit_pending`, even
without a verify card. A reversed income confirms nothing. The verify cards
keep their rule (verificado: confirmed; pendiente: «a verificar con MP»,
staff only), except that a confirmed income of the same payment wins.
Synthetic data only: no real customer, receipt or account.
"""
from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install", "distri_v129_99")
class TestV12999EstadoConfirmado(AccountTestInvoicingCommon):

    seq = 0

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("distri_pedido.grupo_cobros").id),
        ]})
        cls.partner = cls.env["res.partner"].create({"name": "Almacén Prueba V12999",
                                                     "company_type": "company"})
        cls.Collection = cls.env["distri.mp.collection"].sudo()

    # ------------------------------------------------------------ helpers

    def _payment(self, amount, journal=None):
        journal = journal or self.env["account.journal"]._distri_mp_journal()
        payment = self.env["account.payment"].sudo().create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": amount, "journal_id": journal.id,
            "date": fields.Date.today()})
        payment.action_post()
        return payment

    def _income(self, payment, reversal=False):
        TestV12999EstadoConfirmado.seq += 1
        return self.Collection.create({
            "kind": "income", "source_id": "12999%07d" % TestV12999EstadoConfirmado.seq,
            "date": fields.Datetime.now(), "amount": payment.amount,
            "method_type": "bank_transfer", "payer_name": "PAGADOR PRUEBA",
            "partner_id": self.partner.id, "state": "confirmed", "payment_id": payment.id,
            "confirmed_at": fields.Datetime.now(), "reversal": reversal})

    def _verify(self, payment, audit_state):
        return self.Collection.create({
            "kind": "verify", "date": fields.Datetime.now(), "amount": payment.amount,
            "partner_id": self.partner.id, "state": "confirmed", "payment_id": payment.id,
            "credited_at": fields.Datetime.now(), "audit_state": audit_state})

    def _row(self, payment):
        return next(r for r in self.partner._distri_statement_rows()
                    if r["res_model"] == "account.move" and r["res_id"] == payment.move_id.id)

    # ------------------------------------------------------------ tests

    def test_report_income_payment_is_confirmed(self):
        payment = self._payment(41000)
        income = self._income(payment)
        row = self._row(payment)
        self.assertIs(row["confirmed"], True)
        self.assertFalse(row["audit_pending"])
        self.assertEqual(row["card_id"], income.id)
        self.assertIn("Pago confirmado", self.partner.distri_statement_html)
        app_row = self.env["distri.account.app"]._app_row(row, {})
        self.assertIs(app_row["confirmed"], True)
        self.assertEqual(app_row["card_id"], income.id)

    def test_reversed_income_is_not_confirmed(self):
        payment = self._payment(42000)
        income = self._income(payment, reversal="Devolución informada por Mercado Pago")
        row = self._row(payment)
        self.assertFalse(row["confirmed"])
        self.assertFalse(row["audit_pending"])
        # still linked to its card, as before
        self.assertEqual(row["card_id"], income.id)

    def test_verify_card_verificado_still_confirmed(self):
        payment = self._payment(43000)
        card = self._verify(payment, "verificado")
        row = self._row(payment)
        self.assertIs(row["confirmed"], True)
        self.assertFalse(row["audit_pending"])
        self.assertEqual(row["card_id"], card.id)

    def test_verify_card_pendiente_without_income_still_pending(self):
        payment = self._payment(44000)
        card = self._verify(payment, "pendiente")
        row = self._row(payment)
        self.assertFalse(row["confirmed"])
        self.assertIs(row["audit_pending"], True)
        self.assertEqual(row["card_id"], card.id)
        self.assertIn("a verificar con MP", self.partner.distri_statement_html)
        self.assertNotIn("Pago confirmado", self.partner.distri_statement_html)

    def test_confirmed_income_wins_over_pending_verify_card(self):
        payment = self._payment(45000)
        self._verify(payment, "pendiente")
        income = self._income(payment)
        row = self._row(payment)
        self.assertIs(row["confirmed"], True)
        self.assertFalse(row["audit_pending"])
        self.assertEqual(row["card_id"], income.id, "the income card is preferred")
        self.assertNotIn("a verificar con MP", self.partner.distri_statement_html)

    def test_manual_payment_not_confirmed(self):
        payment = self._payment(46000, journal=self.company_data["default_journal_bank"])
        row = self._row(payment)
        self.assertFalse(row["confirmed"])
        self.assertFalse(row.get("audit_pending"))
        self.assertFalse(row.get("card_id"))
        self.assertNotIn("Pago confirmado", self.partner.distri_statement_html)
