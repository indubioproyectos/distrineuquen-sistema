"""19.0.1.129.64: venta-flexible, slice S4a. The payment of a sale.

- `account.payment.distri_sale_order_id`: the sale a payment was collected
  for, written where the cash of a visit becomes a payment (depot delivery
  and route settlement in models/reparto.py, the driver's cash in
  models/efectivo_a_rendir.py). A payment from before this version has no
  link and is found by its memo, which ends with « · <order>».
- Settled money is frozen (`_distri_pago_rendido`): the writer of a sale
  never reopens it, it only puts it back on the vouchers.
- The writer takes off the voucher what is applied to it before reopening
  it, and puts it back afterwards with the voucher as own voucher.

19.0.1.129.65, slice S4b: the payment whose cash is still in an open box.

- `cobrado` different from what was collected rewrites that same payment
  (draft, amount, post: same record, number and entry); zero voids it
  keeping its number. No second payment, no refund.
- Its «cobro» movement of the cashier's open session takes the new amount in
  place (`distri.caja._refresh_own_collection`): the session's own sync never
  refreshes a payment it already took. The visit's cash follows, and so do
  the totals of the box.
- 19.0.1.129.66 (owner, #1997): any editor does it, whoever's open box
  holds the cash; the session's chatter names who edited. Once the box is
  settled the payment is frozen.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

RECEIVABLE = "asset_receivable"
VIVO = ("in_process", "paid")


class AccountPaymentVentaFlexible(models.Model):
    _inherit = "account.payment"

    distri_sale_order_id = fields.Many2one(
        "sale.order", string="Venta cobrada", index="btree_not_null", copy=False, readonly=True,
        help="La venta por la que se cobró este pago (entrega en depósito o visita de reparto).")

    def _distri_pago_rendido(self):
        """Why this payment is never reopened; "" when it may be (it is cash
        in a box and a session that are still open)."""
        self.ensure_one()
        payment = self.sudo()
        movement = self.env["distri.caja.movimiento"].sudo().search(
            [("payment_id", "=", payment.id)])
        if payment.journal_id.type != "cash":
            return "no es efectivo de una caja"
        if payment.distri_driver_cash_state or payment.distri_driver_route_id:
            return "es efectivo que cobró el repartidor"
        if self.env["distri.route"].sudo().search_count(
                [("payment_ids", "in", payment.ids), ("state", "=", "settled")]):
            return "su caja ya está rendida"
        if movement.statement_line_ids:
            return "ya está en la contabilidad de la caja"
        if movement.caja_id.filtered(lambda c: c.state != "open"):
            return "está en una caja cerrada"
        return ""


class SaleOrderVentaFlexiblePago(models.Model):
    _inherit = "sale.order"

    def _distri_editar_pagos(self):
        """The live payments collected for this sale."""
        self.ensure_one()
        cola = " · %s" % self.name
        return self.env["account.payment"].sudo().search([
            ("state", "in", ("in_process", "paid")), ("payment_type", "=", "inbound"),
            ("company_id", "=", self.company_id.id),
            "|", ("distri_sale_order_id", "=", self.id),
            "&", ("distri_sale_order_id", "=", False), ("memo", "=like", "%" + cola),
        ]).filtered(lambda p: p.distri_sale_order_id or p.memo.endswith(cola))

    def _distri_editar_desimputar(self):
        """Takes off the voucher what is applied to it, before it is
        reopened (design decision 4: core keeps or drops it depending on
        what changes). Returns those credit lines, first applied first."""
        cobrar = self._distri_editar_comprobante().line_ids.filtered(
            lambda l: l.account_id.account_type == RECEIVABLE)
        creditos = cobrar.matched_credit_ids.sorted("id").credit_move_id
        # 19.0.1.129.121: applied credit stays «saldo a favor» when put back
        saldo_a_favor = cobrar.matched_credit_ids.filtered("distri_saldo_a_favor").credit_move_id
        cobrar.remove_move_reconcile()
        return creditos.with_context(distri_saldo_a_favor_ids=tuple(saldo_a_favor.ids))

    def _distri_editar_imputar(self, creditos):
        """Puts them back: a payment by the rule, this voucher first and its
        remainder on the oldest open ones; anything else on this voucher."""
        voucher = self._distri_editar_comprobante()
        # S4b: a voided payment gives nothing back
        for credito in creditos.exists().filtered(lambda l: l.parent_state == "posted"):
            payment = credito.move_id.origin_payment_id
            if payment:
                payment._distri_aplicar(voucher.commercial_partner_id, propios=voucher)
                continue
            cobrar = voucher.line_ids.filtered(
                lambda l: l.account_id.account_type == RECEIVABLE and not l.reconciled)[:1]
            if cobrar and not credito.reconciled:
                (credito + cobrar).reconcile()
        saldo_a_favor = creditos.env.context.get("distri_saldo_a_favor_ids")
        if saldo_a_favor and voucher:
            voucher.line_ids.filtered(
                lambda l: l.account_id.account_type == RECEIVABLE).matched_credit_ids.filtered(
                lambda p: p.credit_move_id.id in saldo_a_favor).write(
                {"distri_saldo_a_favor": True})

    def _distri_editar_cobro_fijo(self):
        """One line per frozen payment of this sale: it was not reopened and
        why (SSW R6.5)."""
        from .reparto import _money
        return ["El cobro %s de %s no se reabrió: %s. La diferencia queda en la cuenta del "
                "cliente." % (p.name, _money(p.amount), p._distri_pago_rendido())
                for p in self._distri_editar_pagos() if p._distri_pago_rendido()]

    # ------------------------------------------------------------ 19.0.1.129.65

    def _distri_editar_caja(self, payment):
        """The depot box (or route) that holds that payment."""
        return self.env["distri.route"].sudo().search([("payment_ids", "in", payment.ids)])

    def _distri_editar_cobro_plan(self, cambios):
        """What the sale's payment has to read; None when it stays as it is."""
        cobrado, pagos = cambios.get("cobrado"), self._distri_editar_pagos()
        if cobrado is None or not float_compare(
                cobrado, self._distri_editar_foto()["cobrado"], precision_digits=2):
            return None
        fijos = self._distri_editar_cobro_fijo()
        if fijos:
            raise UserError(fijos[0].replace("no se reabrió", "no se reabre"))
        if len(pagos) != 1:
            raise UserError("El pedido %s %s: lo cobrado no se cambia desde acá." % (
                self.name, "tiene más de un cobro" if pagos else "no tiene un cobro propio"))
        if cobrado < 0:
            raise UserError("Lo cobrado no puede ser negativo.")
        return cobrado

    def _distri_editar_cobrar(self, cobrado, payment=None):
        """The sale's payment, still in an open box, reads `cobrado` (design
        decision 5): the same record, its box movement and its visit. Zero
        voids it keeping its number. Returns the line for the audit."""
        from .reparto import _money
        payment = payment or self._distri_editar_pagos()
        name, antes, box = payment.name, payment.amount, self._distri_editar_caja(payment)
        if cobrado:
            # no caja sync between draft and post: it would drop the movement
            payment.action_draft()
            payment.amount = cobrado
            payment.with_context(distri_caja_no_instant=True).action_post()
            if payment.state not in VIVO or payment.name != name:
                raise UserError("El cobro %s no quedó confirmado con su número: no se "
                                "cambió nada." % name)
            voucher = self._distri_editar_comprobante()
            payment._distri_aplicar(voucher.commercial_partner_id, propios=voucher)
        else:
            payment._distri_cancel_keep_number()
        self.env["distri.caja"]._refresh_own_collection(payment)
        self.distri_stop_ids.filtered(lambda s: s.route_id in box).write({"cash_amount": cobrado})
        self.env["distri.caja"].sudo().search([
            ("user_id", "in", box.driver_id.ids), ("state", "=", "open"),
            ("company_id", "=", self.company_id.id)])._sync_own_collections()
        return "Cobro %s: %s → %s" % (name, _money(antes), _money(cobrado) if cobrado
                                      else "anulado, conserva su número")

    def _distri_editar_visitas(self, total):
        """The visits follow the sale: a pending one is read again; a done
        one of a depot box still open moves by what the total moved from
        `total` (a settled box keeps what it showed)."""
        self.distri_stop_ids._refresh_amounts()
        mas = self._distri_editar_comprobante().amount_total - total
        for stop in self.distri_stop_ids.filtered(
                lambda s: mas and s.route_kind == "depot" and s.state != "pending"
                and s.route_id.state != "settled"):
            stop.order_amount += mas


class DistriCajaVentaFlexible(models.Model):
    _inherit = "distri.caja"

    @api.model
    def _refresh_own_collection(self, payment):
        """The «cobro» movement of that payment takes its amount, in place
        (`_sync_own_collections` never refreshes one already taken). No
        movement: nothing to do, the next sync takes the payment as it is."""
        from .reparto import _money
        movement = self.env["distri.caja.movimiento"].sudo().search(
            [("payment_id", "=", payment.id)])
        caja = movement.caja_id
        if not movement:
            return
        self.env.cr.execute("SELECT id FROM distri_caja WHERE id = %s FOR UPDATE", [caja.id])
        caja.invalidate_recordset(["state"])
        if movement.statement_line_ids or caja.state != "open":
            raise UserError("El cobro %s ya está en una caja cerrada o en su contabilidad: "
                            "no se cambia." % payment.name)
        if payment.state not in VIVO \
                or not caja.currency_id.compare_amounts(movement.amount, payment.amount):
            return  # a voided payment is taken out by the session's own sync
        caja.message_post(body="El cobro %s de %s pasó de %s a %s: %s editó la venta%s." % (
            payment.name, payment.partner_id.name or "", _money(movement.amount),
            _money(payment.amount), self.env.user.name,
            " %s" % payment.distri_sale_order_id.name if payment.distri_sale_order_id else ""))
        movement.write({"amount": payment.amount, "note": payment.memo or False})
