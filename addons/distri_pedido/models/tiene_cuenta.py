"""19.0.1.129.81 (owner, 30/11): «Tiene cuenta», a mark on the customer
inside the debt alert (models/deuda_alerta.py): this customer is allowed
to run a tab (may owe his last invoice).

RECORD ONLY (owner decision): the mark changes no behaviour. The «sirena
roja», «Aprobar solo pedidos sin deuda» (sale.order.
_distri_aprobar_sin_deuda) and the approval flow read nothing of it. It
only says who marked it and when, on the alert, in the chatter of the
customer and in «Clientes con cuenta» (Cobros).

Who may mark or unmark: the roles that see the debt (`ve_deuda`), on a
customer they can already reach on the staff screens
(res.users._distri_may_reach_customer, the rule of «Nueva venta»: an
external seller only his customers). A refusal changes nothing.
"""
from datetime import timezone

from odoo import fields, models
from odoo.exceptions import AccessError, UserError

from .deposito import ADMIN_GROUP
from .reparto_cliente import AR_TZ

CUENTA_URL = "/clientes/%s/tiene-cuenta"
NO_PUEDE = "No podés marcar a este cliente."
GENERICO = "Un cliente genérico no tiene cuenta."
LISTA_GROUPS = ADMIN_GROUP + ",base.group_system"


def _local(moment):
    """A stored (UTC, naive) datetime in Argentine time."""
    return fields.Datetime.to_datetime(moment).replace(tzinfo=timezone.utc).astimezone(AR_TZ)


def puede_marcar_cuenta(user, partner):
    """Whether `user` may mark or unmark «Tiene cuenta» on `partner`."""
    from .deuda_alerta import ve_deuda
    if not ve_deuda(user):
        return False
    cliente = partner.sudo().commercial_partner_id
    if not cliente or cliente.distri_generic_partner:
        return False
    return user._distri_may_reach_customer(cliente)


def marca_tiene_cuenta(cliente):
    """What the alert shows of the mark: None, or who and when (short)."""
    if not cliente.distri_tiene_cuenta:
        return None
    return {"quien": cliente.distri_tiene_cuenta_por_id.name or "",
            "cuando": _local(cliente.distri_tiene_cuenta_el).strftime("%d/%m")
            if cliente.distri_tiene_cuenta_el else ""}


class ResPartnerTieneCuenta(models.Model):
    _inherit = "res.partner"

    distri_tiene_cuenta = fields.Boolean(
        string="Tiene cuenta", copy=False, readonly=True, index=True,
        help="Constancia: el cliente puede quedar debiendo (por ejemplo la última factura). No "
             "cambia nada: la alerta de deuda y la aprobación siguen igual.")
    distri_tiene_cuenta_por_id = fields.Many2one(
        "res.users", string="Marcado por", copy=False, readonly=True)
    distri_tiene_cuenta_el = fields.Datetime(string="Marcado el", copy=False, readonly=True)
    distri_tiene_cuenta_saldo = fields.Monetary(
        string="Saldo", currency_field="currency_id", compute="_compute_distri_tiene_cuenta_saldo",
        compute_sudo=True, groups=LISTA_GROUPS,
        help="Saldo de la cuenta del cliente (el mismo de la alerta de deuda).")

    def _compute_distri_tiene_cuenta_saldo(self):
        # one batch of three queries for the whole list (models/contactos.py)
        commercial = {p.id: p.commercial_partner_id.id for p in self}
        saldos = self.env["res.partner"].sudo()._distri_account_balances(
            [c for c in commercial.values() if c])
        for partner in self:
            partner.distri_tiene_cuenta_saldo = round(saldos.get(commercial[partner.id], 0.0), 2)

    def _distri_marcar_tiene_cuenta(self, marcar):
        """Marks (True) or unmarks (False) the commercial partner as «Tiene
        cuenta» for the current user, with a chatter line. Raises
        AccessError for a user who may not (nothing changes). Marking an
        already marked customer (or unmarking an unmarked one) is a no-op.
        Returns the commercial partner (sudo)."""
        self.ensure_one()
        user = self.env.user
        cliente = self.sudo().commercial_partner_id
        if cliente.distri_generic_partner:
            raise UserError(GENERICO)
        if not self.env.su and not puede_marcar_cuenta(user, self):
            raise AccessError(NO_PUEDE)
        marcar = bool(marcar)
        if bool(cliente.distri_tiene_cuenta) == marcar:
            return cliente
        ahora = fields.Datetime.now()
        cliente.write({
            "distri_tiene_cuenta": marcar,
            "distri_tiene_cuenta_por_id": user.id if marcar else False,
            "distri_tiene_cuenta_el": ahora if marcar else False,
        })
        cuando = _local(ahora).strftime("%d/%m/%Y %H:%M")
        if marcar:
            body = "Marcado «Tiene cuenta» por %s el %s (solo constancia)." % (user.name, cuando)
        else:
            body = "Quitada la marca «Tiene cuenta» por %s el %s." % (user.name, cuando)
        cliente.message_post(body=body, author_id=user.partner_id.id,
                             message_type="comment", subtype_xmlid="mail.mt_note")
        return cliente
