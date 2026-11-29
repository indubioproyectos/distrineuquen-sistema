"""venta-flexible S0-ii: voucher and payment (K5, K6, K11 of
openspec/changes/venta-flexible/design.md). Characterization only, see
test_vf_s0_core.py.

K8-K10 pinned a «C-» numbering prototype that the owner dropped (29/11):
the numbering stays 0001/YYYY/NNNNN, so those tests are gone.
"""
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.distri_pedido.tests.test_vf_s0_core import VfS0Common


@tagged("post_install", "-at_install", "distri_vf_s0")
class TestVfS0Comprobante(VfS0Common):

    def _receivable(self, move):
        return move.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")

    def _paid(self, user=None):
        """A packed order delivered at the depot and paid in cash, in full."""
        order = self._packed()
        pedido = order.with_user(user) if user else order
        action = pedido.action_distri_depot_delivery()
        self.env[action["res_model"]].with_user(user or self.env.user).with_context(
            action["context"]).create({"returns_answer": "none", "code_option": "without_code",
                                       "cash": 12500}).action_confirm()
        payment = order.distri_stop_ids.route_id.payment_ids
        self.assertEqual(payment.amount, 12500)
        self.assertIn(order.invoice_ids.payment_state, ("paid", "in_payment"))
        return order, payment

    # ------------------------------------------------------------ K5-K6: voucher

    def test_k5_draft_keeps_number_and_partials_and_reconciles_again(self):
        order, payment = self._paid()
        voucher = order.invoice_ids
        name, line = voucher.name, self._receivable(voucher)
        self.assertEqual(len(line.matched_credit_ids), 1)
        voucher.sudo().button_draft()
        self.assertEqual(voucher.state, "draft")
        self.assertEqual(voucher.name, name)
        self.assertEqual(len(line.matched_credit_ids), 1, "core does not unreconcile on draft")
        line.remove_move_reconcile()
        self.assertFalse(line.matched_credit_ids)
        voucher.invoice_line_ids[0].quantity = 8  # 12.500 -> 10.500
        voucher.action_post()
        self.assertEqual(voucher.name, name, "same number after the new post")
        self.assertEqual(voucher.amount_residual, 10500)
        line = self._receivable(voucher)
        (line + payment.move_id.line_ids.filtered(
            lambda l: l.account_id == line.account_id)).reconcile()
        self.assertEqual(voucher.amount_residual, 0)
        self.assertIn(voucher.payment_state, ("paid", "in_payment"))
        self.assertEqual(self.cliente.credit, -2000, "the rest of the payment is credit")

    def test_k5_changing_the_total_in_draft_drops_the_partials(self):
        order, _payment = self._paid()
        voucher = order.invoice_ids
        voucher.sudo().button_draft()
        voucher.invoice_line_ids[0].quantity = 8
        self.assertFalse(self._receivable(voucher).matched_credit_ids,
                         "core drops them when the receivable line changes")

    def test_k6_yearly_named_voucher_is_not_posted_in_another_year(self):
        voucher = self._packed().invoice_ids.with_context(lang="en_US")
        name = voucher.name
        self.assertEqual(voucher._deduce_sequence_number_reset(name), "year")
        voucher.sudo().button_draft()
        voucher.invoice_date = date(self.hoy.year - 1, 6, 15)
        self.assertEqual(voucher.date.year, self.hoy.year - 1)
        self.assertEqual(voucher.name, name, "posted before: the name stays in draft")
        error = r"isn't aligned with the existing sequence number \(%s\)" % name
        with self.assertRaisesRegex(ValidationError, error), self.env.cr.savepoint():
            voucher.action_post()
        self.assertEqual(voucher.state, "draft")

    # ------------------------------------------------------------ K11: payment

    def test_k11_payment_draft_amount_post_keeps_its_number(self):
        caja = self.env["distri.caja"].with_user(self.cajera).open_session("0").sudo()
        _order, payment = self._paid(self.cajera)
        payment = payment.sudo()
        name, entry = payment.name, payment.move_id.name

        def movement():
            caja._sync_own_collections()
            return caja.movement_ids.filtered(lambda m: m.payment_id == payment)

        def edit(amount, sync_in_draft):
            payment.action_draft()
            if sync_in_draft:
                self.assertFalse(movement(), "a draft payment leaves the open caja")
            payment.amount = amount
            payment.with_context(distri_caja_no_instant=True).action_post()
            self.assertEqual((payment.name, payment.move_id.name), (name, entry))
            self.assertIn(payment.state, ("in_process", "paid"))
            self.assertEqual((payment.move_id.state, payment.move_id.amount_total),
                             ("posted", amount))

        self.assertEqual((movement().kind, movement().amount), ("cobro", 12500))
        edit(10500, sync_in_draft=True)
        self.assertEqual(movement().amount, 10500, "dropped in draft, taken again on post")
        self.assertEqual(caja.total_cobros, 10500)
        # FINDING for S4 (task 6.7): draft, amount, post and only then the sync
        # (design decision 5 as written) leaves the old amount in the caja
        edit(9000, sync_in_draft=False)
        self.assertEqual(movement().amount, 10500, "the movement is not refreshed")
