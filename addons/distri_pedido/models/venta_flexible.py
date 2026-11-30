"""19.0.1.129.61: venta-flexible, slice S1a (openspec/changes/venta-flexible).

The flag, who may edit a sale, and the real date of a «Ya entregado» sale.

- Parameter distri_pedido.venta_flexible, OFF by default: with it off
  nothing here applies and every screen behaves as before.
- Group «Ventas: edición total» (security/grupos.xml,
  grupo_venta_edicion_total): the only users who will edit a sale that
  already has its voucher. Explicit membership, implied by no other group;
  nobody is put in it by a data file. The superuser does not pass either:
  the check reads the user's groups.
- «Ya entregado» with the flag ON: the voucher takes the day of the sale as
  the remito and its stock movements already did (models/nueva_venta.py).
  The day travels from that screen to the invoicing at the end of the
  packing (models/factura_armado.py) in a ContextVar, not in the Odoo
  context: a context key can be sent by any RPC caller.

The numbering is not touched: a voucher is numbered by Odoo in the series
of the year of its date (0001/YYYY/NNNNN).

19.0.1.129.62, slice S2a: the writer, `sale.order.distri_editar_venta`. It
is the one function that changes a sale that already has its voucher: for
now an unpaid one, and only its lines and its remito (the voucher is
regenerated in S2b; until then nothing offers the writer to a user).

- One call, one savepoint: any error leaves the sale as it was.
- The remito stays done and is the same one. Each changed line moves the
  stock by its difference, written on the done move. Core refuses an order
  quantity below what the remito delivered, so lowering and removing write
  the move first and the order line second; raising, the line first. A
  removed line stays at quantity 0: a confirmed line is never unlinked.
- Order lines are written with core's `skip_procurement`, so raising one
  makes no second remito.
- `escribiendo()` marks the code running inside the writer, in a ContextVar
  for the same reason as the day above. The 129.49 lock
  (models/bloqueo_factura.py) is untouched: the writer passes it as the
  module's own flows do (sudo), everything else is refused as before.

19.0.1.129.63, slice S2b: the writer brings the voucher along, changes the
day of the sale and leaves its trace.

- The voucher is the same record with the same number: reopened, its lines
  brought to the order (only the lines that changed), posted again. No
  credit note, no second document.
- `fecha`: voucher, remito and stock movements take the day together. The
  number carries its year, so a day of another year is refused before
  anything is written (owner, 29/11): void the sale and load it again.
- Everything that makes a sale not editable answers with its reason
  (`_distri_editar_motivos`). `huella` is the sale as the screen showed it:
  when it changed meanwhile, the edit is refused.
- The diff goes to the order, the voucher and the customer, posted by the
  superuser; no user changes or deletes those messages (mail.message below).

19.0.1.129.64, slice S4a: a paid sale is edited when its own payment is
already settled (models/venta_flexible_pago.py). That payment is never
reopened: what was applied to the voucher is taken off before the voucher
is reopened and put back afterwards, this voucher first and the remainder
on the oldest open ones (models/imputacion.py); the difference is the
customer's balance. `cobrado` is accepted when it is what was collected.

19.0.1.129.65, slice S4b: a payment still in an open box is rewritten to
`cobrado` with the sale (models/venta_flexible_pago.py).

19.0.1.129.66, slice S4c (owner, 29/11: «que se pueda editar todo»): every
circuit sale is edited. A stop already visited, a route already settled, a
transfer or Mercado Pago payment, a parcel, a return or a credit note, cash
in another person's open box: none of them refuses any more. Frozen money is
not changed, it is put back on the vouchers and the difference is the
customer's balance; a route keeps the totals it showed. The voucher is the
order's lines: a return stays in its own credit note and stock return, so a
line is not left below what came back nor repriced. What still refuses is
what somebody is writing at this moment: an order being packed, or handed
to another route.

19.0.1.129.85 (owner, 30/11): `entrega`, where the sale is delivered: one of
the customer's own addresses (models/venta_flexible_entrega.py).

19.0.1.129.86 (owner, 30/11): `cliente`, the customer of the sale
(models/venta_flexible_cliente.py). The voucher keeps its number.
"""
import hashlib
from contextlib import contextmanager
from contextvars import ContextVar

import pytz
from markupsafe import Markup

from odoo import SUPERUSER_ID, Command, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

PARAM_VENTA_FLEXIBLE = "distri_pedido.venta_flexible"
GRUPO_EDICION = "distri_pedido.grupo_venta_edicion_total"
ON_VALUES = ("1", "true", "yes", "si", "sí", "on")

_FECHA_DE_VENTA = ContextVar("distri_fecha_de_venta", default=None)


def venta_flexible_on(env):
    value = env["ir.config_parameter"].sudo().get_param(PARAM_VENTA_FLEXIBLE) or "0"
    return str(value).strip().lower() in ON_VALUES


def puede_editar_ventas(user):
    """A member of the editing group, with the flag ON."""
    return venta_flexible_on(user.env) and user.has_group(GRUPO_EDICION)


@contextmanager
def fecha_de_venta(dia):
    """The voucher made inside this block is dated `dia`."""
    token = _FECHA_DE_VENTA.set(dia)
    try:
        yield
    finally:
        _FECHA_DE_VENTA.reset(token)


def fecha_de_venta_actual():
    return _FECHA_DE_VENTA.get()


# ---------------------------------------------------------------- 19.0.1.129.62

_ESCRIBIENDO = ContextVar("distri_escribiendo_venta", default=False)
CAMBIOS = ("lineas", "fecha", "cobrado", "anular", "entrega", "cliente")
FIJO = "El registro de una venta editada no se cambia ni se borra."


@contextmanager
def escribiendo():
    """The code inside this block is the writer of a sale."""
    token = _ESCRIBIENDO.set(True)
    try:
        yield
    finally:
        _ESCRIBIENDO.reset(token)


def en_el_escritor():
    return _ESCRIBIENDO.get()


class SaleOrderVentaFlexible(models.Model):
    _inherit = "sale.order"

    def _distri_pase_en_curso(self):
        """A handoff of this sale to another route is in flight. pasar-pedido
        overrides this (OQ11); until then there is none."""
        return False

    def _distri_editar_comprobante(self):
        return self.invoice_ids.filtered(
            lambda m: m.move_type == "out_invoice" and m.state != "cancel")

    def _distri_editar_remito_hecho(self, hecho=True):
        """The remito of the sale (never the stock return of a «devolución»)."""
        return self.picking_ids.filtered(
            lambda p: p.picking_type_code == "outgoing"
            and (p.state == "done" if hecho else p.state != "cancel"))

    def _distri_editar_motivos(self, cambios=None):
        """Why this sale cannot be edited by this user; empty when it can.
        129.66 (owner, #1997): besides the flag, the group and what makes it
        not a circuit sale, only what somebody is writing right now refuses
        (being packed, being handed to another route)."""
        self.ensure_one()
        if not venta_flexible_on(self.env):
            return ["La edición de ventas no está habilitada."]
        if not puede_editar_ventas(self.env.user):
            return ["Solo quienes están en «Ventas: edición total» pueden editar una venta."]
        order, motivos = self.sudo(), []
        vouchers = order._distri_editar_comprobante()
        otros = vouchers.invoice_line_ids.sale_line_ids.order_id - order
        remitos = order._distri_editar_remito_hecho(hecho=False)
        if order.state != "sale":
            motivos.append("El pedido %s no está confirmado." % order.name)
        elif len(vouchers) != 1 or vouchers.state != "posted" \
                or not vouchers._distri_factura_circuito():
            motivos.append("El pedido %s no tiene un único comprobante publicado." % order.name)
        elif otros:
            motivos.append("El comprobante %s también es de %s." % (
                vouchers.name, ", ".join(otros.mapped("name"))))
        elif len(remitos) != 1 or remitos.state != "done":
            motivos.append("El pedido %s no tiene un único remito entregado." % order.name)
        elif order.distri_armado == "en_armado":
            motivos.append("Al pedido %s lo están armando ahora." % order.name)
        elif order._distri_pase_en_curso():
            motivos.append("El pedido %s se está pasando a otro reparto: esperá que "
                           "termine." % order.name)
        elif (order._distri_editar_dia(cambios) or vouchers.date).year != vouchers.date.year:
            motivos.append("El comprobante %s lleva el año %s en su número y la venta no se "
                           "pasa a otro año: anulá la venta y cargala de nuevo con la fecha que "
                           "corresponde." % (vouchers.name, vouchers.date.year))
        return motivos

    def distri_editar_venta(self, cambios, motivo="", huella=""):
        """Change this sale: `cambios["lineas"]` is a list of
        {"line_id" or "product_id", "cantidad", "precio"}; a line that is not
        named stays as it is. `cambios["fecha"]` is the day of the sale,
        `cambios["cobrado"]` what was collected for it, `cambios["entrega"]`
        the address it is delivered at (129.85) and `cambios["cliente"]` its
        customer (129.86). All or nothing.
        "avisos" in the answer: what the user has to be told."""
        cambios = cambios or {}
        self.sudo()._distri_bloquear()
        motivos = self._distri_editar_motivos(cambios)
        if motivos:
            raise UserError(motivos[0])
        order = self.sudo()
        # before the lines are looked at: a stale screen is told so
        if huella and huella != order._distri_editar_huella(order._distri_editar_foto()):
            raise UserError("La venta cambió mientras la editabas: abrila de nuevo y revisá "
                            "los datos.")
        if cambios.get("anular"):
            # 129.77: «Anular venta», the edit to zero (models/venta_flexible_anular.py)
            return order._distri_editar_anular(motivo)
        plan = order._distri_editar_plan(cambios)
        cobrar, cliente = plan["cobrado"] is not None, plan["cliente"]
        # 129.85: only the delivery point changes: no money is touched
        dinero = bool(plan["lineas"] or plan["fecha"] or cobrar)
        if not dinero and not plan["entrega"] and not cliente:
            return {"ok": True, "cambios": 0}
        avisos, pago, lines = order._distri_editar_cobro_fijo() if dinero else [], [], []
        with self.env.cr.savepoint(), escribiendo():
            if cliente:
                # 129.86: another customer, its own money path
                lines, avisos = order._distri_editar_cambiar_cliente(cliente, plan)
            elif dinero:
                # a payment from before 129.64, found by its memo, now knows its sale
                order._distri_editar_pagos().filtered(
                    lambda p: not p.distri_sale_order_id).distri_sale_order_id = order
                creditos = order._distri_editar_desimputar()
                lines = [order._distri_editar_linea(*item) for item in plan["lineas"]]
                if lines or plan["fecha"]:
                    order._distri_editar_publicar(lines, plan["fecha"])
                if plan["fecha"]:
                    order._distri_editar_fechar(plan["fecha"])
                if cobrar:
                    pago = [order._distri_editar_cobrar(plan["cobrado"])]
                order._distri_editar_imputar(creditos)
                order._distri_editar_visitas(plan["antes"]["total"])
            if plan["entrega"] and not cliente:
                avisos += order._distri_editar_entregar(plan["entrega"])
            order._distri_editar_aviso(plan["antes"], motivo, avisos + pago)
        return dict({"ok": True, "cambios": len(lines) + bool(plan["fecha"]) + cobrar
                     + bool(plan["entrega"]) + bool(cliente)},
                    **({"avisos": avisos} if avisos else {}))

    def _distri_editar_dia(self, cambios):
        """The new day of the sale; None when it stays as it is."""
        fecha = (cambios or {}).get("fecha")
        dia = self._distri_fecha_entregado(fecha) if fecha else None
        return None if dia == self._distri_editar_comprobante()[:1].invoice_date else dia

    def _distri_editar_foto(self):
        """The sale as the diff and the fingerprint read it."""
        voucher, pagos = self._distri_editar_comprobante()[:1], self._distri_editar_pagos()
        return {"lineas": {line.id: (line.product_id.display_name, line.product_uom_qty,
                                     line.price_unit)
                           for line in self.order_line if not line.display_type},
                "total": voucher.amount_total, "fecha": voucher.invoice_date,
                # 129.85: customer and delivery point
                "entrega": (self.partner_id.id, self.partner_shipping_id.id),
                # what was collected for this sale; with no payment of its
                # own, what other payments cover of its voucher
                "cobrado": sum(pagos.mapped("amount")) if pagos
                else voucher.amount_total - voucher.amount_residual}

    def _distri_editar_plan(self, cambios):
        """{"lineas": [(line, quantity, price)] that change, "cobrado": what
        its payment has to read or None, "fecha": the new day or None,
        "entrega": the new delivery point or None, "cliente": the new
        customer or None, "antes": the sale now, "huella": its fingerprint}."""
        antes = self._distri_editar_foto()
        cliente = self._distri_editar_cliente_plan(cambios)
        return {"lineas": self._distri_editar_lineas_plan(cambios),
                "cobrado": self._distri_editar_cobro_plan(cambios),
                "fecha": self._distri_editar_dia(cambios), "cliente": cliente,
                "entrega": self._distri_editar_entrega_plan(cambios, cliente), "antes": antes,
                "huella": self._distri_editar_huella(antes)}

    @staticmethod
    def _distri_editar_huella(antes):
        return hashlib.sha256(repr(sorted(antes.items())).encode()).hexdigest()[:20]

    def _distri_editar_lineas_plan(self, cambios):
        """Validates `cambios` and returns [(line, quantity, price)] for the
        lines that change; a new product comes as its id instead of a line."""
        if "partner_id" in cambios:
            raise UserError("El cliente de una venta no se cambia con partner_id: se elige el "
                            "cliente nuevo en «Editar venta».")
        if cambios.get("anular"):
            raise UserError("Para dejar la venta sin mercadería usá «Anular venta».")
        if set(cambios) - set(CAMBIOS):
            raise UserError("De una venta se cambian los productos, la fecha, lo cobrado, el "
                            "cliente y el punto de entrega.")
        from .bloqueo_factura import es_bien  # here: that module's imports reach this one
        lines = self.order_line.filtered(lambda l: not l.display_type)
        final = {line.id: line.product_uom_qty for line in lines if es_bien(line.product_id)}
        plan = []
        for n, item in enumerate(cambios.get("lineas") or []):
            line = lines.browse(item.get("line_id") or [])
            product = line.product_id or self.env["product.product"].browse(
                item.get("product_id") or []).exists()
            if line and line not in lines:
                raise UserError("Una de las líneas no es de este pedido.")
            if not product:
                raise UserError("Falta el producto de una de las líneas.")
            cantidad = item.get("cantidad", line.product_uom_qty)
            precio = item.get("precio") if item.get("precio") is not None else (
                line.price_unit if line else None)
            if cantidad is None or cantidad < 0 or (precio or 0) < 0:
                raise UserError("%s: la cantidad y el precio no pueden ser negativos. Si el "
                                "cliente devuelve algo, usá «Devolver»." % product.display_name)
            devuelto = sum(line.distri_return_ids.mapped("quantity"))
            if devuelto and (float_compare(cantidad, devuelto, precision_digits=6) < 0
                             or float_compare(precio, line.price_unit, precision_digits=6)):
                # the voucher is the order's lines and the return stays in
                # its own credit note: this would count it twice or misprice it
                raise UserError("%s tiene una devolución de %g, que se descuenta aparte con su "
                                "nota de crédito: no se le cambia el precio ni se deja en menos "
                                "de lo devuelto." % (product.display_name, devuelto))
            if es_bien(product):
                final[line.id or "nueva %s" % n] = cantidad
            if not line or float_compare(cantidad, line.product_uom_qty, precision_digits=6) \
                    or float_compare(precio, line.price_unit, precision_digits=6):
                plan.append((line or product, cantidad, precio))
        if not any(float_compare(q, 0, precision_digits=6) > 0 for q in final.values()):
            raise UserError("Para dejar la venta sin mercadería usá «Anular venta».")
        return plan

    def _distri_editar_linea(self, line, cantidad, precio):
        """One line, in the order core accepts (design decision 3): lowering
        writes the done move first, raising the order line first. Returns
        the order line."""
        Line = self.env["sale.order.line"].with_context(skip_procurement=True)
        vals = {"product_uom_qty": cantidad}
        if precio is not None:
            vals["price_unit"] = precio
        if line._name == "product.product":  # a new product
            line = Line.create(dict(vals, order_id=self.id, product_id=line.id))
            self._distri_editar_remito(line, cantidad)
            return line
        baja = float_compare(cantidad, line.product_uom_qty, precision_digits=6) < 0
        if baja:
            self._distri_editar_remito(line, cantidad)
        line.with_context(skip_procurement=True).write(vals)
        if not baja:
            self._distri_editar_remito(line, cantidad)
        return line

    def _distri_editar_remito(self, line, cantidad):
        """The done remito delivers `cantidad` of that line."""
        from .bloqueo_factura import es_bien
        if not es_bien(line.product_id):
            return
        picking = self._distri_editar_remito_hecho()
        move = picking.move_ids.filtered(lambda m: m.sale_line_id == line)[:1]
        if not move:
            move = self.env["stock.move"].create({
                "product_id": line.product_id.id, "product_uom": line.product_uom_id.id,
                "product_uom_qty": cantidad, "quantity": cantidad, "picking_id": picking.id,
                "location_id": picking.location_id.id,
                "location_dest_id": picking.location_dest_id.id, "sale_line_id": line.id})
            # it left with the rest of the remito, not now
            move.date = picking.date_done
            move.move_line_ids.write({"date": picking.date_done})
            return
        cantidad = line.product_uom_id._compute_quantity(cantidad, move.product_uom)
        if float_compare(cantidad, move.quantity, precision_rounding=move.product_uom.rounding):
            move.quantity = cantidad

    def _distri_editar_publicar(self, lines, dia, extra=None):
        """The same voucher, reopened, brought to the changed `lines` of the
        order, to `dia` and to the `extra` values (129.86: the customer),
        and posted again (design decision 4)."""
        voucher = self._distri_editar_comprobante()
        name, commands = voucher.name, []
        for line in lines:
            suyas = voucher.invoice_line_ids.filtered(lambda l: line in l.sale_line_ids)
            if not line.product_uom_qty:
                commands += [Command.delete(suya.id) for suya in suyas]
            elif suyas:
                commands.append(Command.update(suyas[0].id, {
                    "quantity": line.product_uom_qty, "price_unit": line.price_unit}))
            else:
                commands.append(Command.create(
                    line._prepare_invoice_line(quantity=line.product_uom_qty)))
        vals = dict(extra or {}, invoice_line_ids=commands)
        if dia:
            vals["invoice_date"] = dia
            if not voucher.invoice_payment_term_id:
                vals["invoice_date_due"] = dia  # as a new sale of that day (129.61)
        voucher.button_draft()
        voucher.write(vals)
        voucher.action_post()
        if voucher.state != "posted" or voucher.name != name:
            raise UserError("El comprobante %s no quedó publicado con su número: no se "
                            "cambió nada." % name)

    def _distri_editar_fechar(self, dia):
        """Remito and stock movements on the day of the sale: noon of a past
        day, as «Ya entregado»; this moment when the sale comes back to today."""
        from .reparto_cliente import today_ar
        if self.distri_entregado_fuera:
            self.distri_entregado_fuera_fecha = dia
        if dia < today_ar():
            return self._distri_fechar_remito(dia, origen="«Editar venta»")
        picking = self._distri_editar_remito_hecho()
        ahora = fields.Datetime.now()
        picking.write({"date_done": ahora})
        picking.move_ids.filtered(lambda m: m.state == "done").write({"date": ahora})
        picking.move_line_ids.write({"date": ahora})

    def _distri_editar_aviso(self, antes, motivo, avisos=()):
        """The diff on the order, the voucher and the customer. Posted by the
        superuser and naming the user: nobody owns the message."""
        from .nueva_venta import AR_TZ
        from .reparto import _money
        ahora, voucher = self._distri_editar_foto(), self._distri_editar_comprobante()

        def texto(linea, nada):
            return "%g × %s" % (linea[1], _money(linea[2])) if linea and linea[1] else nada

        filas = ["%s: %s → %s" % (linea[0], texto(antes["lineas"].get(clave), "no estaba"),
                                  texto(linea, "se sacó"))
                 for clave, linea in ahora["lineas"].items() if antes["lineas"].get(clave) != linea]
        for clave, nombre, ver in (("total", "Total", _money), ("cobrado", "Cobrado", _money),
                                   ("fecha", "Fecha", lambda d: d.strftime("%d/%m/%Y"))):
            a, b = ver(antes[clave]), ver(ahora[clave])
            filas.append("%s: %s" % (nombre, a if a == b else "%s → %s" % (a, b)))
        Partner = self.env["res.partner"].sudo()
        clientes = Partner.browse([antes["entrega"][0], ahora["entrega"][0]]).commercial_partner_id
        if len(clientes) > 1:  # 129.86
            filas.append("Cliente: %s → %s" % (
                Partner.browse(antes["entrega"][0]).commercial_partner_id.name,
                self.partner_id.commercial_partner_id.name))
        if antes["entrega"][1] != ahora["entrega"][1]:
            from .venta_flexible_entrega import entrega_nombre
            filas.append("Entrega en: %s → %s" % (
                entrega_nombre(Partner.browse(antes["entrega"][1])) or "sin dirección",
                entrega_nombre(Partner.browse(ahora["entrega"][1]))))
        filas += avisos
        motivo = " ".join((motivo or "").split())[:250]
        if motivo:
            filas.append("Motivo: %s" % motivo)
        body = Markup("<b>Venta %s editada</b> por %s el %s (comprobante %s).<br/>%s") % (
            self.name, self.env.user.name,
            pytz.utc.localize(fields.Datetime.now()).astimezone(AR_TZ).strftime("%d/%m/%Y %H:%M"),
            voucher.name, Markup("<br/>").join(filas))
        # 129.86: on the customer it had and on the one it has
        for record in (self, voucher, *clientes.filtered(lambda p: not p.distri_generic_partner)):
            if record:
                record.with_user(SUPERUSER_ID).message_post(
                    body=body).sudo().distri_venta_editada = True


class MailMessageVentaFlexible(models.Model):
    _inherit = "mail.message"

    distri_venta_editada = fields.Boolean(
        string="Edición de una venta", readonly=True, copy=False,
        help="El registro de una venta editada con «Editar venta»: no se cambia ni se borra.")

    def _distri_fijo(self):
        if not self.env.su and self.sudo().filtered("distri_venta_editada"):
            raise UserError(FIJO)

    def write(self, vals):
        self._distri_fijo()
        return super().write(vals)

    def unlink(self):
        self._distri_fijo()
        return super().unlink()
