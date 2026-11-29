"""19.0.1.129.64: venta-flexible, slice S4a. How a customer payment is put on
the vouchers: the voucher of its own sale first, then the oldest.

For now only the writer of a sale (models/venta_flexible.py) calls it, to
put back what was applied to the voucher it has just regenerated. Every
other collection still goes through `distri.route._apply_oldest_first`,
unchanged; moving them here is a later slice (S3).
"""
from odoo import models

from .venta_flexible import venta_flexible_on


class AccountPaymentImputacion(models.Model):
    _inherit = "account.payment"

    def _distri_aplicar(self, partner, propios=None):
        """What is still loose of these payments goes to the open vouchers
        of `partner`: `propios` first (when empty, the voucher of the
        payment's sale), then by due date, date and id. What is left stays
        as credit. Flag OFF: oldest first only, as before."""
        Line = self.env["account.move.line"].sudo()
        for payment in self.sudo():
            suelto = payment.move_id.line_ids.filtered(
                lambda l: l.account_id.account_type == "asset_receivable" and not l.reconciled)
            if not suelto:
                continue
            abiertas = Line.search([
                ("partner_id", "=", partner.id),
                ("account_id", "=", suelto.account_id.id),
                ("parent_state", "=", "posted"),
                ("reconciled", "=", False),
                ("amount_residual", ">", 0),
                ("move_id.move_type", "=", "out_invoice"),
            ], order="date_maturity, date, id")
            suyos = propios or payment.distri_sale_order_id._distri_editar_comprobante()
            primero = abiertas.filtered(lambda l: l.move_id in suyos) \
                if venta_flexible_on(self.env) else Line
            for line in primero + (abiertas - primero):
                if suelto.reconciled:
                    break
                (suelto + line).reconcile()
