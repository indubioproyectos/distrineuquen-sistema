"""19.0.1.129.76: venta-flexible, slice S5a. One guard.

With distri_pedido.venta_flexible ON, the voucher of a sale and the lines of
its order change only inside the writer (`sale.order.distri_editar_venta`,
«Volver a borrador»). Outside it everybody is refused, the superuser and the
old context keys (REABRIR_OK, LINEAS_OK) included, from a button, the data
API or a script: reset to draft, cancel, a write of the state, the date or
the lines of a posted circuit voucher; a change of the lines of an order
that has one; backend «Revertir» on it; backend «Cancelar» of an order whose
voucher is live or whose goods are out. The mark of the writer is a
ContextVar (models/venta_flexible.py), which no caller can send.

Not touched: a draft voucher, an order with no voucher yet (packing, the
kit), the credit note and the stock return of a real «Devolver»
(models/devolucion.py, models/reparto.py), vouchers that are not of the
circuit. Flag OFF: nothing here applies and the 129.49 lock
(models/bloqueo_factura.py) answers as before.

19.0.1.129.85: the customer and the delivery address of an order whose
voucher is live change only in the writer too (`cambios["entrega"]`). A
write that leaves them as they are passes; an order with no live voucher
(a web order getting its customer, a voided sale confirmed again) is not
touched.

Nothing here writes data: it only refuses.
"""
from odoo import api, models
from odoo.exceptions import UserError

from .venta_flexible import en_el_escritor, venta_flexible_on

COMPROBANTE = (
    "El comprobante %s no se reabre, cancela ni cambia desde acá: la venta se corrige entera "
    "con «Volver a borrador» (Editar venta), en el pedido o en el comprobante. Si el cliente "
    "devolvió mercadería, usá «Devolver».")
REVERTIR = (
    "El comprobante %s no se revierte con una nota de crédito: si la venta se cargó mal, "
    "corregila con «Volver a borrador» (Editar venta). Si el cliente devolvió mercadería, usá "
    "«Devolver».")
PEDIDO = (
    "El pedido %s ya tiene su comprobante: sus productos, cantidades y precios se cambian con "
    "«Volver a borrador» (Editar venta), que corrige también el remito y el comprobante.")
CANCELAR = (
    "El pedido %s ya salió del depósito o tiene su comprobante: no se cancela desde acá. Para "
    "corregirlo usá «Volver a borrador» (Editar venta); para dejarlo sin efecto, «Anular venta».")
ENTREGA = (
    "El pedido %s ya tiene su comprobante: el punto de entrega se cambia con «Volver a "
    "borrador» (Editar venta), que corrige también el remito y el comprobante. El cliente de "
    "una venta no se cambia desde acá.")
CAMPOS_ENTREGA = ("partner_id", "partner_shipping_id")
CAMPOS_COMPROBANTE = {"invoice_line_ids", "line_ids", "invoice_date", "date", "partner_id"}
CAMPOS_ASIENTO = {"quantity", "price_unit", "discount", "product_id", "tax_ids", "debit",
                  "credit", "balance", "amount_currency"}


def guardia(env):
    """The guard answers: flag ON and not inside the writer."""
    return not en_el_escritor() and venta_flexible_on(env)


class AccountMoveGuardia(models.Model):
    _inherit = "account.move"

    def _distri_reabrir_permitido(self):
        if venta_flexible_on(self.env):
            return en_el_escritor()  # nobody else: not the superuser, not REABRIR_OK
        return super()._distri_reabrir_permitido()

    def _distri_check_reabrir(self, moves, mensaje=COMPROBANTE):
        if not guardia(self.env):
            return super()._distri_check_reabrir(moves)
        for move in moves:
            if move._distri_factura_circuito():
                raise UserError(mensaje % (move.name or move.display_name))

    def write(self, vals):
        if CAMPOS_COMPROBANTE & vals.keys() and guardia(self.env):
            self._distri_check_reabrir(self.filtered(lambda m: m.state == "posted"))
        return super().write(vals)

    def action_reverse(self):
        if guardia(self.env):
            self._distri_check_reabrir(self.filtered(lambda m: m.state == "posted"), REVERTIR)
        return super().action_reverse()


class AccountMoveLineGuardia(models.Model):
    _inherit = "account.move.line"

    def write(self, vals):
        if CAMPOS_ASIENTO & vals.keys() and guardia(self.env):
            moves = self.sudo().filtered(lambda l: l.parent_state == "posted").move_id
            moves._distri_check_reabrir(moves)
        return super().write(vals)


class AccountMoveReversalGuardia(models.TransientModel):
    _inherit = "account.move.reversal"

    def reverse_moves(self, is_modify=False):
        if guardia(self.env):
            moves = self.sudo().move_ids.filtered(lambda m: m.state == "posted")
            moves._distri_check_reabrir(moves, REVERTIR)
        return super().reverse_moves(is_modify=is_modify)


class SaleOrderGuardia(models.Model):
    _inherit = "sale.order"

    def _distri_comprobante_vivo(self):
        """The posted circuit voucher of this sale that still counts (one
        reversed by the credit note of «Anular venta» does not)."""
        return self.sudo()._distri_editar_comprobante().filtered(
            lambda m: m.state == "posted" and m.payment_state != "reversed"
            and m._distri_factura_circuito())

    def write(self, vals):
        if guardia(self.env) and any(name in vals for name in CAMPOS_ENTREGA):
            for order in self.sudo().filtered(lambda o: o.state == "sale"):
                cambia = any(name in vals and order[name].id != (int(vals[name] or 0) or False)
                             for name in CAMPOS_ENTREGA)
                if cambia and order._distri_comprobante_vivo():
                    raise UserError(ENTREGA % order.name)
        return super().write(vals)

    def _action_cancel(self):
        if guardia(self.env):
            for order in self.sudo().filtered(lambda o: o.state == "sale"):
                if order._distri_comprobante_vivo() or order._distri_anular_devoluciones():
                    raise UserError(CANCELAR % order.name)
        return super()._action_cancel()


class SaleOrderLineGuardia(models.Model):
    _inherit = "sale.order.line"

    def _distri_solo_el_escritor(self, orders):
        for order in orders.sudo().filtered(lambda o: o.state == "sale"):
            if order._distri_comprobante_vivo():
                raise UserError(PEDIDO % order.name)

    @api.model_create_multi
    def create(self, vals_list):
        if guardia(self.env):
            self._distri_solo_el_escritor(self.env["sale.order"].browse(
                [vals["order_id"] for vals in vals_list
                 if vals.get("order_id") and not vals.get("display_type")]))
        return super().create(vals_list)

    def write(self, vals):
        if guardia(self.env):
            self._distri_solo_el_escritor(
                self._distri_cambia(vals).order_id
                | self.env["sale.order"].browse(vals.get("order_id") or []))
        return super().write(vals)

    def unlink(self):
        if guardia(self.env):
            self._distri_solo_el_escritor(self.filtered(lambda l: not l.display_type).order_id)
        return super().unlink()
