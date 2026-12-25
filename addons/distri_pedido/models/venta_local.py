"""19.0.1.129.140 «Venta en el local» (owner, 25/12/2026): a cashier who is
not administración sells at the counter, into his own caja.

Until now «Mostrador» of «Nueva venta» was only for administración (gerencia
implies it), which also opens the accounting, every account and the prices.
`grupo_venta_local` (security/grupos.xml) opens only this:

- the exit «Mostrador» of «Nueva venta» (models/nueva_venta.py salidas_de);
- `action_distri_counter_sale` of a quotation he made himself, at the prices
  of the customer's list (_distri_exigir_mostrador, _distri_precios_de_lista);
- the depot delivery of the counter sale he made himself
  (_distri_exigir_entrega: `distri_mostrador_user_id`).

It works together with two roles it does not give: «Vendedor» («Nueva venta»
itself) and «Cajero» (the caja). Without «Cajero» it opens nothing: the cash
would have no caja to go to. For the same reason his «Caja del día» has to be
open: each delivery takes its cash into it at once (_distri_a_mi_caja), so it
never waits in a box another cashier could receive. He does not receive the
box of another cashier either (`no_recibe_caja`).

Administración is never limited by any of this (it is asked first)."""
from odoo import fields, models
from odoo.exceptions import UserError

from .caja import is_cashier

GRUPO_VENTA_LOCAL = "distri_pedido.grupo_venta_local"
ADMIN_GROUP = "distri_pedido.grupo_administracion"

SOLO_ADMIN = "Solo administración y gerencia entregan en el depósito."
SIN_CAJA = ("Abrí tu caja del día en «Caja» antes de vender en el local: lo que cobres entra "
            "ahí.")
NO_ES_TUYA = "En el local solo vendés y entregás las ventas que cargaste vos."
SOLO_PRESUPUESTO = ("El pedido ya está confirmado: lo cobra en mostrador administración o "
                    "gerencia.")


def vende_en_local(user):
    """The narrow permission: a cashier with «Venta en el local» who is not
    administración (administración has the whole depot role)."""
    return (bool(user) and is_cashier(user) and user.has_group(GRUPO_VENTA_LOCAL)
            and not user.has_group(ADMIN_GROUP))


def puede_mostrador(user):
    """Who sees the exit «Mostrador» of «Nueva venta»."""
    return bool(user) and not user.share and (
        user.has_group(ADMIN_GROUP) or vende_en_local(user))


def no_recibe_caja(user, route):
    """He never receives the box of another cashier (its cash belongs to that
    cashier's own caja)."""
    return route.kind == "depot" and vende_en_local(user) and is_cashier(route.driver_id)


class SaleOrderVentaLocal(models.Model):
    _inherit = "sale.order"

    # who made the counter sale. No access outside sudo: a seller may write
    # his own orders through the API, and this field decides a permission
    distri_mostrador_user_id = fields.Many2one(
        "res.users", string="Vendió en mostrador", readonly=True, copy=False,
        groups=fields.NO_ACCESS)

    def _distri_exigir_local(self):
        """Whether the current user is limited to his own counter sales
        (False: administración, or code with sudo). UserError when he may not
        use the counter at all."""
        user = self.env.user
        if self.env.su or user.has_group(ADMIN_GROUP):
            return False
        if not vende_en_local(user):
            raise UserError(SOLO_ADMIN)
        if not self.env["distri.caja"].current_for(user):
            raise UserError(SIN_CAJA)
        return True

    def _distri_exigir_mostrador(self):
        """May the current user make a counter sale of this order: any for
        administración; with «Venta en el local», a quotation he made."""
        self.ensure_one()
        if not self._distri_exigir_local():
            return False
        self.check_access("write")
        if self.create_uid != self.env.user:
            raise UserError(NO_ES_TUYA)
        if self.state not in ("draft", "sent"):
            raise UserError(SOLO_PRESUPUESTO)
        return True

    def _distri_exigir_entrega(self):
        """May the current user deliver this order at the depot: any for
        administración; with «Venta en el local», his own counter sale."""
        self.ensure_one()
        if not self._distri_exigir_local():
            return False
        self.check_access("read")
        if self.sudo().distri_mostrador_user_id != self.env.user:
            raise UserError(NO_ES_TUYA)
        return True

    def _distri_mi_mostrador(self):
        """This is a counter sale the current user made with «Venta en el
        local» (for the links of the screens; nothing is raised)."""
        self.ensure_one()
        return (vende_en_local(self.env.user)
                and self.sudo().distri_mostrador_user_id == self.env.user)

    def _distri_precios_de_lista(self):
        """The counter sale of who cannot change prices goes out at the
        customer's list, whatever was written on the quotation before."""
        self.ensure_one()
        order = self.sudo()
        lista = order.partner_id.with_company(order.company_id).property_product_pricelist
        if lista and order.pricelist_id != lista:
            order.pricelist_id = lista
        order.order_line.filtered("distri_precio_manual").write({"distri_precio_manual": False})
        order._recompute_prices()

    def _distri_a_mi_caja(self):
        """The cash just collected enters the user's open caja now."""
        self.env["distri.caja"].current_for(self.env.user)._sync_own_collections()
