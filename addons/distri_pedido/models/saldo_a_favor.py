"""19.0.1.129.121: «Pagada con saldo a favor».

Since 19.0.1.129.96 (models/aplicar_a_cuenta.py) a customer's loose credit
pays his next real invoice by itself. The sale then read «Pagado» like any
other, and staff did not see that no money came in for it (owner, 17/12/2026,
option a: it stays automatic, but it says so).

Marker: every reconciliation `distri.a.cuenta._aplicar` makes is flagged
(`account.partial.reconcile.distri_saldo_a_favor`). Timestamps or dates
cannot tell it apart: a payment collected for a sale may be reconciled
minutes later in another request, and money of another sale is credit too.
The sale writer (venta_flexible_pago) takes the voucher's reconciliations off
and puts them back: it keeps the flag of the ones it puts back. Data from
before this version is flagged once from the chatter line «Saldo a favor
aplicado» that 129.96 left on each invoice (`_distri_marcar_saldo_a_favor`,
migrations/19.0.1.129.121): only the reconciliations still alive between that
invoice and a payment or credit note the line names.

One helper for every screen: `_distri_con_saldo_a_favor(label)` on
account.move and sale.order turns the payment label into
- «Pagada con saldo a favor» when applied credit covers the whole total;
- «<label> · $ X con saldo a favor» when it covers part of it;
- the label unchanged when no credit was applied.
"""
import logging

from odoo import api, fields, models
from odoo.tools import html2plaintext

_logger = logging.getLogger(__name__)

RECEIVABLE = "asset_receivable"
CHATTER_MARK = "Saldo a favor aplicado"
SUFFIX = "con saldo a favor"


def _money(amount):
    from .reparto import _money as money
    return money(amount)


def con_saldo_a_favor(label, credito, total, pagada="Pagada"):
    """The payment `label` of a sale or invoice of `total` of which
    `credito` was paid by applied credit."""
    if credito <= 0.005:
        return label
    if credito >= total - 0.005:
        return "%s %s" % (pagada, SUFFIX)
    texto = "%s %s" % (_money(credito), SUFFIX)
    return "%s · %s" % (label, texto) if label else texto


class AccountPartialReconcileSaldoAFavor(models.Model):
    _inherit = "account.partial.reconcile"

    distri_saldo_a_favor = fields.Boolean(
        string="Saldo a favor aplicado", readonly=True, copy=False,
        help="Saldo a favor que el cliente ya tenía, aplicado a esta factura: no es un "
             "cobro nuevo (19.0.1.129.121).")


class AccountMoveSaldoAFavor(models.Model):
    _inherit = "account.move"

    def _distri_partials_saldo_a_favor(self):
        """The flagged reconciliations that pay these invoices."""
        lines = self.sudo().filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted").line_ids.filtered(
            lambda l: l.account_id.account_type == RECEIVABLE)
        return lines.matched_credit_ids.filtered("distri_saldo_a_favor")

    def _distri_saldo_a_favor(self):
        """How much of these invoices applied credit paid."""
        return sum(self._distri_partials_saldo_a_favor().mapped("amount"))

    def _distri_con_saldo_a_favor(self, label, pagada="Pagada"):
        invoices = self.sudo().filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted")
        return con_saldo_a_favor(label, invoices._distri_saldo_a_favor(),
                                 sum(invoices.mapped("amount_total")), pagada)

    @api.model
    def _distri_marcar_saldo_a_favor(self):
        """Flags the reconciliations made by «Aplicar a cuenta» before the flag
        existed, from the chatter line it left on each invoice. Idempotent.
        Returns how many were flagged."""
        messages = self.env["mail.message"].sudo().search([
            ("model", "=", "account.move"), ("body", "ilike", CHATTER_MARK)])
        textos = {}
        for message in messages:
            textos.setdefault(message.res_id, []).append(html2plaintext(message.body or ""))
        flagged = self.env["account.partial.reconcile"]
        for invoice in self.sudo().browse(list(textos)).exists():
            text = " ".join(textos[invoice.id])
            receivable = invoice.line_ids.filtered(
                lambda l: l.account_id.account_type == RECEIVABLE)
            for partial in receivable.matched_credit_ids:
                name = partial.credit_move_id.move_id.name
                if not partial.distri_saldo_a_favor and name and (name + " $") in text:
                    flagged |= partial
        flagged.write({"distri_saldo_a_favor": True})
        _logger.info("Saldo a favor: %s conciliaciones marcadas", len(flagged))
        return len(flagged)


class SaleOrderSaldoAFavor(models.Model):
    _inherit = "sale.order"

    def _distri_facturas_reales(self):
        return self.sudo().invoice_ids.filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted")

    def _distri_saldo_a_favor(self):
        """How much of these sales' invoices applied credit paid."""
        return self._distri_facturas_reales()._distri_saldo_a_favor()

    def _distri_con_saldo_a_favor(self, label, pagada="Pagada"):
        return self._distri_facturas_reales()._distri_con_saldo_a_favor(label, pagada)
