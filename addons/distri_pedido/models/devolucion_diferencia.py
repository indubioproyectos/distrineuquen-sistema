"""19.0.1.129.102 (owner decision): a paid sale that is edited down leaves
money in favour of the customer. It is never decided silently: the order
screen offers two buttons until one is pressed.

    «Devolver $ X en efectivo»   a caja outflow «Devolución a cliente» in
                                 today's open caja (19.0.1.129.106: never
                                 one of another day left open) of the user
                                 who presses it, with
                                 the customer and the order, even when the
                                 caja of the original payment is closed. It
                                 is a customer refund payment in the caja's
                                 cash journal, applied to the credit the
                                 edit left: his balance is zero again at
                                 once, not at the closing.
    «Dejar a favor del cliente»  nothing moves: the credit stays in his
                                 account and pays his next sale first
                                 (129.64). The decision is written down.

X is what was collected for this sale above its voucher and is still open
as credit: money the editor already put on another voucher of the customer
(models/venta_flexible_pago.py `_distri_editar_imputar`) is not offered
back. Who: the editors of a paid sale («Ventas: edición total»); the cash
option also needs the cajero role and an open caja with that much in it.
"""
from markupsafe import Markup

from odoo import fields, models
from odoo.exceptions import AccessError, UserError

from .reparto import _money
from .reparto_cliente import today_ar
from .venta_flexible import puede_editar_ventas

RECEIVABLE = "asset_receivable"
EFECTIVO, A_FAVOR = "efectivo", "a_favor"
KIND = "devolucion"
SIN_DIFERENCIA = "Esta venta no tiene una diferencia a favor del cliente para resolver."
SIN_CAJA = "Abrí la caja de hoy para devolver en efectivo. También podés dejarlo a favor."
# 19.0.1.129.106 (owner): never out of the caja of another day left open
CAJA_DE_OTRO_DIA = ("Tu caja abierta es la del %s. Cerrala y abrí la caja de hoy para devolver en "
                    "efectivo. También podés dejarlo a favor.")
SOLO_CAJERO = ("Solo un cajero devuelve efectivo de la caja: pedíselo a quien tiene la caja, o "
               "elegí «Dejar a favor del cliente».")
SOLO_EDITORES = "Solo quienes están en «Ventas: edición total» resuelven la diferencia de una venta."


class DistriCajaMovimientoDevolucion(models.Model):
    _inherit = "distri.caja.movimiento"

    order_id = fields.Many2one("sale.order", string="Venta", readonly=True, index="btree_not_null",
                               ondelete="restrict",
                               help="La venta de una «Devolución a cliente».")


class SaleOrderDevolucionDiferencia(models.Model):
    _inherit = "sale.order"

    distri_a_favor_decidido = fields.Monetary(
        string="A favor del cliente (decidido)", copy=False, readonly=True,
        help="La diferencia de esta venta que se decidió dejar a favor del cliente.")

    def _distri_diferencia_creditos(self):
        """The open credit lines of what was collected for this sale."""
        self.ensure_one()
        pagos = self.sudo()._distri_editar_pagos()
        return pagos.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == RECEIVABLE and not l.reconciled
            and l.parent_state == "posted" and l.amount_residual < 0)

    def _distri_diferencia_a_favor(self):
        """What was collected for this sale above its voucher and is still
        open as the customer's credit."""
        self.ensure_one()
        o = self.sudo()
        if o.state != "sale":
            return 0.0
        vouchers = o._distri_editar_comprobante().filtered(lambda m: m.state == "posted")
        if len(vouchers) != 1:
            return 0.0
        cobrado = sum(o._distri_editar_pagos().mapped("amount"))
        exceso = cobrado - vouchers.amount_total
        if exceso <= 0.005:
            return 0.0
        abierto = -sum(o._distri_diferencia_creditos().mapped("amount_residual"))
        return round(max(min(exceso, abierto), 0.0), 2)

    def _distri_diferencia_pendiente(self):
        """The difference nobody decided about yet (0 when there is none)."""
        self.ensure_one()
        a_favor = self._distri_diferencia_a_favor()
        return a_favor if a_favor > (self.sudo().distri_a_favor_decidido or 0.0) + 0.005 else 0.0

    def distri_resolver_diferencia(self, modo):
        """«Devolver $ X en efectivo» (`efectivo`) or «Dejar a favor del
        cliente» (`a_favor`) for the pending difference of this sale.
        Returns the text of what was done."""
        self.ensure_one()
        user = self.env.user
        if not puede_editar_ventas(user):
            raise AccessError(SOLO_EDITORES)
        if modo not in (EFECTIVO, A_FAVOR):
            raise UserError("Elegí qué hacer con la diferencia.")
        order = self.sudo()
        order._distri_bloquear()
        importe = order._distri_diferencia_pendiente()
        if importe <= 0.005:
            raise UserError(SIN_DIFERENCIA)
        cliente = order.partner_id.commercial_partner_id
        if modo == A_FAVOR:
            order.distri_a_favor_decidido = order._distri_diferencia_a_favor()
            texto = "Diferencia de %s de la venta %s: queda a favor del cliente (lo decidió %s)." % (
                _money(importe), order.name, user.name)
            order.message_post(body=texto)
            cliente.message_post(body=texto)
            return "Listo: %s quedan a favor de %s." % (_money(importe), cliente.name)
        return order._distri_devolver_efectivo(importe, cliente)

    def _distri_devolver_efectivo(self, importe, cliente):
        from .caja import is_cashier
        user = self.env.user
        if not is_cashier(user):
            raise UserError(SOLO_CAJERO)
        Caja = self.env["distri.caja"]
        # 19.0.1.129.106 (owner): only the caja of today. A cashier has one
        # open session at most (models/caja.py): the one of a previous day
        # he did not close is not «la caja de hoy».
        caja = Caja.current_for(user)
        if not caja:
            raise UserError(SIN_CAJA)
        if caja.date != today_ar():
            raise UserError(CAJA_DE_OTRO_DIA % caja.date.strftime("%d/%m"))
        # the session row first: two taps at once serialize (models/caja.py)
        self.env.cr.execute("UPDATE distri_caja SET write_date = write_date WHERE id = %s",
                            [caja.id])
        caja.invalidate_recordset()
        if caja.currency_id.compare_amounts(importe, caja.expected) > 0:
            raise UserError("No alcanza: en tu caja tiene que haber %s y hay que devolver %s. "
                            "Podés dejarlo a favor del cliente." % (
                                _money(caja.expected), _money(importe)))
        creditos = self._distri_diferencia_creditos()
        valores = {
            "payment_type": "outbound", "partner_type": "customer", "partner_id": cliente.id,
            "amount": importe, "journal_id": caja.journal_id.id, "date": today_ar(),
            "memo": "Devolución a cliente · %s" % self.name,
            "company_id": self.company_id.id,
        }
        # the same «Recibos pendientes» account the caja's collections use,
        # so the closing reconciles it like them
        cuenta = caja.journal_id.inbound_payment_method_line_ids.payment_account_id[:1]
        if cuenta:
            valores["outstanding_account_id"] = cuenta.id
        payment = self.env["account.payment"].sudo().create(valores)
        payment.action_post()
        debe = payment.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == RECEIVABLE and not l.reconciled)
        if not debe or not creditos:
            raise UserError("No se pudo aplicar la devolución a la cuenta del cliente: no se "
                            "registró nada. Dejalo a favor del cliente y avisá a Sistemas.")
        (debe | creditos).reconcile()
        self.env["distri.caja.movimiento"].sudo().create({
            "caja_id": caja.id, "kind": KIND, "amount": -importe,
            "partner_id": cliente.id, "who": cliente.name, "order_id": self.id,
            "payment_id": payment.id,
            "note": "Devolución a cliente · %s" % self.name,
        })
        texto = Markup("Devolución a cliente: <b>%s</b> en efectivo por la venta %s editada, de "
                       "%s (%s). Lo devolvió %s.") % (
            _money(importe), self.name, caja.name, payment.name, self.env.user.name)
        self.message_post(body=texto)
        cliente.message_post(body=texto)
        caja.message_post(body=texto)
        return "Listo: devolvé %s en efectivo a %s. Quedó como salida de tu caja." % (
            _money(importe), cliente.name)
