"""19.0.1.129.64: venta-flexible, slice S4a. How a customer payment is put on
the vouchers: the voucher of its own sale first, then the oldest.

129.64: the writer of a sale (models/venta_flexible.py) calls it, to put
back what was applied to the voucher it has just regenerated.

19.0.1.129.75 (slice S3): it is the one rule of every collection.
`distri.route._apply_oldest_first` is now this function, so the cash of a
visit (depot delivery, route settlement, the driver's cash) goes to the
voucher of its own sale first; «cobrar» and a card apply the chosen voucher
through it too. A payment that names no sale or voucher («a cuenta», a
customer merge, a supplier payment) is oldest first, as always. Flag OFF:
every caller as before. Nothing already applied is moved.
"""
from odoo import models

from .venta_flexible import venta_flexible_on


def _family_domain(partner):
    """19.0.1.129.97: the open vouchers of `partner`'s account, i.e. of its
    commercial partner and every contact of it, archived ones included
    (models/cuenta_local.py). A customer without contacts is exactly the
    domain it always was."""
    from .cuenta_local import account_family_ids
    family = account_family_ids(partner.commercial_partner_id or partner)
    if len(family) == 1:
        return ("partner_id", "=", family[0])
    return ("partner_id", "in", family)


def imputar(env, suelto, partner, propios, company, first_always=False):
    """What is still loose of `suelto` (receivable lines of one entry) goes to
    the open vouchers of `partner`: `propios` first (with the flag ON, or
    always when `first_always`), then by due date, date and id. What is left
    stays as credit. 19.0.1.129.79: shared by the payments below and the
    driver's confirmed credit notes (models/nota_credito_repartidor.py).
    19.0.1.129.97: the vouchers of the whole account (`_family_domain`): a
    payment of the customer pays a shop's voucher and the other way round."""
    if not suelto:
        return
    Line = env["account.move.line"].sudo()
    abiertas = Line.search([
        _family_domain(partner),
        ("account_id", "=", suelto.account_id.id),
        ("parent_state", "=", "posted"),
        ("reconciled", "=", False),
        ("amount_residual", ">", 0),
        ("move_id.move_type", "=", "out_invoice"),
        ("company_id", "=", company.id),
    ], order="date_maturity, date, id")
    primero = abiertas.filtered(lambda l: l.move_id in propios) \
        if (first_always or venta_flexible_on(env)) else Line
    for line in primero + (abiertas - primero):
        if all(suelto.mapped("reconciled")):
            break
        (suelto.filtered(lambda l: not l.reconciled) + line).reconcile()


class AccountPaymentImputacion(models.Model):
    _inherit = "account.payment"

    def _distri_aplicar(self, partner, propios=None):
        """What is still loose of these payments goes to the open vouchers
        of `partner`: `propios` first (when empty, the voucher of the
        payment's sale), then by due date, date and id. What is left stays
        as credit. Flag OFF: oldest first only, as before."""
        for payment in self.sudo():
            suelto = payment.move_id.line_ids.filtered(
                lambda l: l.account_id.account_type == "asset_receivable" and not l.reconciled)
            if not suelto:
                continue
            imputar(self.env, suelto, partner,
                    propios or payment.distri_sale_order_id._distri_editar_comprobante(),
                    payment.company_id)
