"""19.0.1.129.77: venta-flexible, slice S5b. The old correction paths go
through the writer (owner, 30/11/2026: «todo pasa por Volver a borrador»).
All of it with distri_pedido.venta_flexible ON; with it OFF every path is
the one of models/anular_venta.py and models/rearmar.py, untouched.

- «Anular venta» of a sale that has its voucher is an edit to zero, made by
  the writer (`distri_editar_venta({"anular": True})`, design decision 10):
  the same remito stays done with nothing delivered, so the stock is back;
  a payment still in an open box is voided keeping its number and leaves
  the box; settled money is not reopened, it goes to the customer's oldest
  open vouchers and the rest is credit; the voucher is cancelled with its
  number; the order is cancelled with its lines as they were loaded. No
  credit note, no stock return, no second order. The screen still shows the
  plan and asks the reason. Who may: the editors, as any edit.
  A sale with no voucher yet has nothing to edit: it is cancelled as before.
- Refused: a sale with a return or a credit note («Devolver» is that path)
  and an order still to be visited on a route (take it off the route first).
- «Rearmar» is refused and its button hidden: the sale is corrected in place.
"""
import hashlib

from markupsafe import Markup

from odoo import SUPERUSER_ID, fields, models
from odoo.exceptions import UserError

from .anular_venta import CHANGED, FLAG_OFF, MOTIVO_MAX, NO_REASON
from .nueva_venta import nueva_venta_on
from .reparto import _money
from .venta_flexible import escribiendo, venta_flexible_on

REARMAR = ("«Rearmar» ya no se usa: la venta se corrige con «Volver a borrador» (Editar venta), "
           "que ajusta el remito y el comprobante sin cancelar el pedido.")


class SaleOrderVentaFlexibleAnular(models.Model):
    _inherit = "sale.order"

    distri_venta_flexible = fields.Boolean(compute="_compute_distri_venta_flexible")

    def _compute_distri_venta_flexible(self):
        self.distri_venta_flexible = venta_flexible_on(self.env)

    def action_distri_rearmar(self):
        if venta_flexible_on(self.env):
            raise UserError(REARMAR)
        return super().action_distri_rearmar()

    # ------------------------------------------------------------ «Anular venta»

    def _distri_anular_por_edicion(self):
        """«Anular venta» of this sale is an edit to zero."""
        self.ensure_one()
        return venta_flexible_on(self.env) and self.state == "sale" \
            and bool(self._distri_comprobante_vivo())

    def _distri_editar_anular_motivos(self):
        """Why this sale is not voided as a whole; empty when it can be."""
        order, motivos = self.sudo(), []
        stop = order.distri_stop_ids.filtered(
            lambda s: s.state == "pending" and s.route_kind != "depot")[:1]
        if stop:
            motivos.append("El pedido %s está en %s y todavía no se visitó: sacalo de la ruta "
                           "antes de anular la venta." % (order.name, stop.route_id.display_name))
        if order._distri_tiene_devolucion():
            motivos.append("El pedido %s tiene una devolución o una nota de crédito: lo que "
                           "volvió ya se descontó, y una venta que existió no se anula entera."
                           % order.name)
        return motivos

    def _distri_tiene_devolucion(self):
        """A return or a credit note (also 129.86: the customer is not changed)."""
        order = self.sudo()
        return bool(order.order_line.distri_return_ids.filtered("quantity")
                    or order.invoice_ids.filtered(
                        lambda m: m.move_type == "out_refund" and m.state != "cancel"))

    def _distri_anular_plan(self):
        if not self._distri_anular_por_edicion():
            return super()._distri_anular_plan()
        order = self.sudo()
        voucher, remito = order._distri_editar_comprobante(), order._distri_editar_remito_hecho()
        steps = ["Vuelve al stock lo del remito %s (%s): el mismo remito queda en cero." % (
            ", ".join(remito.mapped("name")), ", ".join(
                "%g %s" % (m.quantity, m.product_id.display_name)
                for m in remito.move_ids if m.quantity))]
        for pago in order._distri_editar_pagos():
            fijo = pago._distri_pago_rendido()
            steps.append(
                "El cobro %s de %s no se reabre (%s): queda a favor del cliente, primero sobre "
                "sus comprobantes más viejos." % (pago.name, _money(pago.amount), fijo) if fijo
                else "El cobro %s de %s se anula y conserva su número: sale de la caja." % (
                    pago.name, _money(pago.amount)))
        steps += ["El comprobante %s se anula y conserva su número: no se emite otro documento."
                  % ", ".join(voucher.mapped("name")),
                  "Se cancela el pedido %s, con sus productos como se cargaron." % order.name]
        Move = self.env["account.move"]
        return {"refusals": self._distri_editar_motivos() + order._distri_editar_anular_motivos(),
                "steps": steps, "invoices": Move, "drafts": Move, "returns": [],
                "baja": sum(voucher.mapped("amount_residual")),
                "huella": hashlib.sha256("\n".join(steps).encode()).hexdigest()[:20]}

    def distri_anular_venta(self, motivo, huella=""):
        self.ensure_one()
        if not self._distri_anular_por_edicion():
            return super().distri_anular_venta(motivo, huella=huella)
        if not nueva_venta_on(self.env):
            raise UserError(FLAG_OFF)
        motivo = " ".join((motivo or "").split())[:MOTIVO_MAX]
        if len(motivo) < 3:
            raise UserError(NO_REASON)
        self.sudo()._distri_bloquear()
        plan = self._distri_anular_plan()
        if plan["refusals"]:
            raise UserError(plan["refusals"][0])
        if huella and huella != plan["huella"]:
            raise UserError(CHANGED)
        self.distri_editar_venta({"anular": True}, motivo=motivo)
        return dict(plan, refunds=self.env["account.move"], returned=self.env["stock.picking"])

    def _distri_editar_anular(self, motivo):
        """The writer's edit to zero (called by `distri_editar_venta`, which
        has locked the order and checked who asks)."""
        order = self.sudo()
        motivos = order._distri_editar_anular_motivos()
        if motivos:
            raise UserError(motivos[0])
        voucher, pasos = order._distri_editar_comprobante(), order._distri_anular_plan()["steps"]
        name, total, partner = voucher.name, voucher.amount_total, voucher.commercial_partner_id
        with self.env.cr.savepoint(), escribiendo():
            pagos = order._distri_editar_pagos()
            pagos.filtered(lambda p: not p.distri_sale_order_id).distri_sale_order_id = order
            creditos = order._distri_editar_desimputar()
            # the same remito, nothing delivered: the stock moves by the difference
            order._distri_editar_remito_hecho().move_ids.filtered(
                lambda m: m.state == "done" and m.quantity).write({"quantity": 0})
            for pago in pagos.filtered(lambda p: not p._distri_pago_rendido()):
                order._distri_editar_cobrar(0, pago)
            voucher.with_context(distri_skip_cancel_notice=True).button_cancel()
            # settled money stays the customer's: the oldest vouchers, then credit
            creditos.exists().filtered(
                lambda l: l.parent_state == "posted").move_id.origin_payment_id._distri_aplicar(
                partner)
            order.with_context(distri_skip_cancel_notice=True)._action_cancel()
            if order.state != "cancel" or voucher.state != "cancel" or voucher.name != name:
                raise UserError("La venta %s no quedó anulada con su comprobante %s: no se "
                                "cambió nada." % (order.name, name))
            order._distri_editar_visitas(total)
            order.write({"distri_anulada_motivo": motivo, "distri_anulada_por_id": self.env.uid,
                         "distri_anulada_el": fields.Datetime.now()})
            body = Markup("<b>Venta %s anulada</b> por %s (comprobante %s, %s).<br/>%s") % (
                order.name, self.env.user.name, name, _money(total),
                Markup("<br/>").join(pasos + ["Motivo: %s" % motivo]))
            for record in (order, voucher, partner.filtered(lambda p: not p.distri_generic_partner)):
                if record:
                    record.with_user(SUPERUSER_ID).message_post(
                        body=body).sudo().distri_venta_editada = True
        return {"ok": True, "cambios": 1, "anulada": True}
