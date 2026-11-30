"""venta-flexible S5a (19.0.1.129.76): with the flag ON a circuit voucher and
the lines of its order change only inside the writer («Volver a borrador»),
for every user, the superuser and the old context keys included; backend
«Revertir» and «Cancelar» are refused (openspec/changes/venta-flexible:
correction-path-retirement R1, R2, R5; design decision 2). Flag OFF: the
129.49 lock, as before (tests/test_v129_49_1_bloqueo.py). Synthetic data only.
"""
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.models.bloqueo_factura import LINEAS_OK, REABRIR_OK
from odoo.addons.distri_pedido.tests.test_vf_s2a import FACTURA_MSG
from odoo.addons.distri_pedido.tests.test_vf_su import VfSuCommon

EDITAR = "Editar venta"
LIBRE = {"skip_readonly_check": True}


@tagged("post_install", "-at_install", "distri_vf_s5a")
class TestVfS5aGuardia(VfSuCommon):
    """Tasks 7.2, 7.3, 7.5."""

    def _nobody(self, order, calls):
        before = self._state(order)
        for n, call in enumerate(calls):
            with self.assertRaisesRegex(UserError, EDITAR, msg="call %s" % n):
                call()
        self.assertEqual(self._state(order), before, "nothing changed")

    def test_a_voucher_changes_only_inside_the_writer(self):
        """CPR R2.1, R2.3, S6: by button and by direct call, whoever asks."""
        order = self._packed()
        voucher, line = order.invoice_ids, order.invoice_ids.invoice_line_ids[:1]
        for who in (voucher.with_user(self.editor), voucher.with_user(self.cajera), voucher.sudo(),
                    voucher.with_user(self.editor).with_context(**{REABRIR_OK: True})):
            libre = who.with_context(**LIBRE)
            self._nobody(order, [
                who.button_cancel,
                lambda: who.write({"state": "draft"}),
                lambda: who.write({"state": "cancel"}),
                lambda: libre.write({"invoice_date": self.hoy.replace(day=1)}),
                lambda: libre.write({"invoice_line_ids": [
                    Command.update(line.id, {"price_unit": 1.0})]}),
                lambda: line.with_env(libre.env).write({"price_unit": 1.0}),
                lambda: line.with_env(libre.env).write({"quantity": 1.0}),
            ])
            self.assertFalse(who.show_reset_to_draft_button)
        for who in (voucher.with_user(self.cajera), voucher.sudo(),
                    voucher.with_user(self.manager).with_context(**{REABRIR_OK: True})):
            self._nobody(order, [who.button_draft])
        # an editor's «Volver a borrador» is the screen, and the writer writes
        self.assertEqual(self._open(order).order_id, order)
        self._edit(order, [{"line_id": self._line(order, self.p1).id, "cantidad": 12}])
        self.assertEqual((voucher.state, voucher.amount_total), ("posted", 14500))
        # a draft voucher never reached a balance: cancelled as always
        draft = self._packed().invoice_ids
        self.env.cr.execute("UPDATE account_move SET state = 'draft' WHERE id = %s", [draft.id])
        draft.invalidate_recordset()
        draft.with_user(self.editor).sudo().button_cancel()
        self.assertEqual(draft.state, "cancel")

    def test_order_lines_change_only_inside_the_writer(self):
        """CPR R2.2, S7: also without a backend request and with the old keys."""
        order = self._packed()
        line = self._line(order, self.p1)
        for who in (line.with_user(self.editor), line.sudo(),
                    line.with_user(self.editor).with_context(**{LINEAS_OK: True})):
            self._nobody(order, [
                lambda: who.write({"product_uom_qty": 12}),
                lambda: who.write({"price_unit": 900.0}),
                who.unlink,
                lambda: who.create({"order_id": order.id, "product_id": self.p3.id,
                                    "product_uom_qty": 1}),
                lambda: who.order_id.write({"order_line": [
                    Command.update(line.id, {"product_uom_qty": 1})]}),
            ])
        line.with_user(self.editor).write({"product_uom_qty": 10, "name": "Gaseosa (nota)"})
        self.assertEqual(line.name, "Gaseosa (nota)", "nothing of the sale changes: allowed")
        # no voucher yet: the packer and the kit change it as before
        pending = self._quotation()
        pending.action_confirm()
        self._line(pending, self.p2).sudo().write({"product_uom_qty": 3})
        self.assertEqual(self._line(pending, self.p2).product_uom_qty, 3)

    def test_revertir_and_cancelar_are_refused(self):
        """CPR R1 table, S4."""
        order = self._packed()
        voucher = order.invoice_ids
        wizard = self.env["account.move.reversal"].sudo().with_context(
            active_model="account.move", active_ids=voucher.ids).create(
            {"journal_id": voucher.journal_id.id})
        moves = self.env["account.move"].sudo().search_count([])
        self._nobody(order, [
            voucher.with_user(self.editor).action_reverse, voucher.sudo().action_reverse,
            wizard.refund_moves, wizard.modify_moves,
            order.with_user(self.editor).action_cancel, order.with_user(self.cajera).action_cancel,
            order.sudo()._action_cancel,
        ])
        self.assertEqual(self.env["account.move"].sudo().search_count([]), moves, "no credit note")
        # an order with no voucher is cancelled as always
        pending = self._quotation()
        pending.action_confirm()
        pending.action_cancel()
        self.assertEqual(pending.state, "cancel")

    def test_a_real_return_and_the_other_refusals_stay(self):
        """CPR S8, S10, S13, R5.1."""
        order = self._packed()
        line, on_hand = self._line(order, self.p2), self._on_hand(self.p2)
        action = order.action_distri_depot_delivery()
        wizard = self.env[action["res_model"]].with_context(action["context"]).create({
            "returns_answer": "yes", "code_option": "without_code", "returns_received": True,
            "cash": 0, "no_payment": True})
        self.env["distri.depot.delivery.return"].create({
            "wizard_id": wizard.id, "order_line_id": line.id, "quantity": 1, "reason": "Roto"})
        wizard.action_confirm()
        nota = order.distri_stop_ids.return_ids.credit_note_id
        self.assertEqual((nota.state, nota.move_type), ("posted", "out_refund"))
        self.assertEqual(self._on_hand(self.p2), on_hand + 1, "the DEV put it back")
        self.assertEqual((order.invoice_ids - nota).state, "posted")
        for flag in ("1", "0"):
            self._flag(flag)
            with self.assertRaisesRegex(UserError, "no salen de un pedido"):
                self.env["account.move"].create({
                    "move_type": "out_invoice", "partner_id": self.cliente.id,
                    "invoice_line_ids": [Command.create({
                        "product_id": self.p1.id, "quantity": 1, "price_unit": 10.0,
                        "tax_ids": [Command.clear()]})]}).action_post()
            pending = self._quotation()
            pending.action_confirm()
            with self.assertRaisesRegex(UserError, "arm"):
                pending.with_user(self.cajera)._create_invoices()
            self.assertFalse(pending.invoice_ids)

    def test_flag_off_is_the_129_49_lock(self):
        """CPR R2.5, R3.1, S1, S9."""
        order = self._packed()
        self._edit(order, [{"line_id": self._line(order, self.p1).id, "cantidad": 12}])
        self._flag("0")
        voucher, line = order.invoice_ids, self._line(order, self.p1)
        self.assertEqual((voucher.state, voucher.amount_total), ("posted", 14500), "S9")
        with self.assertRaisesRegex(UserError, FACTURA_MSG):
            voucher.with_user(self.editor).button_cancel()
        self.assertIsInstance(voucher.with_user(self.manager).action_reverse(), dict)
        line.with_user(self.editor).write({"price_unit": 900.0})  # no backend request
        self.assertEqual(line.price_unit, 900)
        self.assertTrue(voucher.sudo().show_reset_to_draft_button)
        voucher.with_context(**{REABRIR_OK: True}).button_draft()
        self.assertEqual(voucher.state, "draft")
        other = self._packed()
        other.sudo().with_context(distri_skip_cancel_notice=True)._action_cancel()
        self.assertEqual(other.state, "cancel", "the order is cancelled as in 129.60")
