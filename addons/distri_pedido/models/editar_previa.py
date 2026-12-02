"""19.0.1.129.102 («Nueva venta» redesign, phase 2): «Editar» before the
voucher, as Odoo edits a quotation or a confirmed order.

Until now nothing on the kit could change a «Presupuesto» or an «Orden de
venta» nobody packed: the editor of 129.62 (`distri_editar_venta`, models/
venta_flexible.py) needs the posted voucher and the done remito. This is the
writer for the stage before them, `sale.order.distri_editar_previa`:

    what    add a product, take one out, change a quantity; a price; the
            point of sale («Punto de venta / Entregar en»)
    when    a quotation (never a draft still being typed: that one is taken
            up again in «Nueva venta»), or a confirmed order with no voucher
            and no done remito that nobody is packing. From the moment the
            packer takes it (`en_armado`) it is refused with the reason the
            header already shows («Lo está armando X…»); after the packing
            the sale has its voucher and the other writer applies.
    who     administración (gerencia implies it): everything. A seller: only
            his OWN order (he is its salesperson, its «Mi vendedor es» or
            who loaded it) and never a price.
    prices  administración and Sistemas, the permission «Nueva venta»
            already has (`puede_cambiar_precios`, owner 27/11).

A confirmed line is never unlinked (Odoo follows what is delivered and
invoiced by it): a product taken out stays at quantity 0, as in
`_distri_reemplazar_renglones`; the pending remito follows the order (core).
Every edit leaves one message on the order that nobody changes or deletes
(`mail.message.distri_venta_editada`): who, when, and one line per change,
«before → after».

Intentional difference with Odoo: Odoo lets any salesperson edit any
confirmed order until it is locked; here a seller edits only his own, never
a price, and nobody edits while the packer has it.
"""
import hashlib

import pytz
from markupsafe import Markup

from odoo import SUPERUSER_ID, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .deposito import ADMIN_GROUP, EN_ARMADO

SIN_ROL = "Solo ventas y administración editan un pedido."
AJENO = "Un vendedor edita solo sus propios pedidos: este es de otro vendedor."
SOLO_ADMIN_PRECIOS = "Solo administración y gerencia cambian el precio de un producto."
CAMBIO = ("El pedido cambió mientras lo editabas: abrilo de nuevo y revisá los datos.")


class SaleOrderEditarPrevia(models.Model):
    _inherit = "sale.order"

    def _distri_previa_aplica(self):
        """This sale is in the stage this writer covers: a quotation that is
        not a draft being typed, or a confirmed order with no voucher and no
        done remito yet."""
        self.ensure_one()
        o = self.sudo()
        if o.state in ("draft", "sent"):
            return not o.distri_borrador
        return o.state == "sale" and o._distri_sin_entregar()

    def _distri_previa_propia(self, user):
        """The seller's own order: he is its salesperson, its «Mi vendedor
        es» or who loaded it."""
        o = self.sudo()
        return (o.user_id == user or o.create_uid == user
                or o.distri_vendedor_web_id.user_id == user)

    def _distri_previa_sin_rol(self):
        """Why this user never edits this order, whatever its state ("" when
        his role allows it)."""
        self.ensure_one()
        from .nueva_venta import nueva_venta_on, puede_nueva_venta
        user = self.env.user
        if not nueva_venta_on(self.env) or not puede_nueva_venta(user):
            return SIN_ROL
        if user.has_group(ADMIN_GROUP):
            return ""
        if not self._distri_previa_propia(user) or not user._distri_may_reach_record(self):
            return AJENO
        return ""

    def _distri_previa_motivos(self):
        """Why this sale cannot be edited now by this user; empty when it can."""
        self.ensure_one()
        o = self.sudo()
        rol = self._distri_previa_sin_rol()
        if rol:
            return [rol]
        if o.state == "cancel":
            return ["La venta %s está anulada." % o.name]
        if o.distri_borrador:
            return ["%s es un borrador: seguilo en «Nueva venta»." % o.name]
        if not self._distri_previa_aplica():
            return ["El pedido %s ya tiene su remito o su comprobante." % o.name]
        if o.state == "sale" and o.distri_armado == "en_armado":
            return [EN_ARMADO % (o.distri_armador_id.name or "otra persona")]
        if o.state == "sale" and o.distri_armado != "pendiente":
            return ["El pedido %s ya está armado." % o.name]
        if o.locked:
            return ["El pedido %s está bloqueado." % o.name]
        if o._distri_sin_cliente():
            return ["Asigná el cliente del pedido %s antes de editarlo." % o.name]
        return []

    # ------------------------------------------------------------ the sale as it is

    def _distri_previa_lineas(self):
        return self.order_line.filtered(lambda l: not l.display_type)

    def _distri_previa_foto(self):
        o = self.sudo()
        return {"lineas": {line.id: (line.product_id.display_name, line.product_uom_qty,
                                     line.price_unit)
                           for line in o._distri_previa_lineas()},
                "total": o.amount_total, "entrega": o.partner_shipping_id.id,
                "estado": (o.state, o.distri_armado)}

    def _distri_previa_huella(self):
        foto = self._distri_previa_foto()
        return hashlib.sha256(repr(sorted(foto.items())).encode()).hexdigest()[:20]

    def _distri_previa_precio(self, product):
        """(unit of sale, list price in that unit) a product added on the
        screen starts at: as «Nueva venta» prices it."""
        from .nueva_venta import unidad_de_venta
        product = product.sudo()
        unidad = unidad_de_venta(product.product_tmpl_id)
        factor = unidad.relative_factor or 1.0
        lista = self.sudo().pricelist_id
        precio = lista._get_product_price(product, factor) * factor if lista \
            else product.lst_price * factor
        return unidad, precio

    # ------------------------------------------------------------ the writer

    def distri_editar_previa(self, cambios, motivo="", huella=""):
        """Change this sale before its voucher. `cambios["lineas"]`: a list
        of {"line_id" or "product_id", "cantidad", "precio"}; a line that is
        not named stays as it is; quantity 0 takes it out.
        `cambios["entrega"]`: the point of sale (a res.partner id of the
        customer). All or nothing. Returns {"ok", "cambios"}."""
        self.ensure_one()
        from .nueva_venta import puede_cambiar_precios
        cambios = cambios or {}
        self.sudo()._distri_bloquear()
        motivos = self._distri_previa_motivos()
        if motivos:
            raise UserError(motivos[0])
        order = self.sudo()
        if huella and huella != order._distri_previa_huella():
            raise UserError(CAMBIO)
        if set(cambios) - {"lineas", "entrega"}:
            raise UserError("Antes del comprobante se cambian los productos, las cantidades, "
                            "los precios y el punto de venta.")
        antes = order._distri_previa_foto()
        precios = puede_cambiar_precios(self.env.user)
        plan = order._distri_previa_plan(cambios, precios)
        entrega = order._distri_previa_entrega(cambios)
        if not plan and not entrega:
            return {"ok": True, "cambios": 0}
        with self.env.cr.savepoint():
            for item in plan:
                order._distri_previa_linea(*item)
            if entrega:
                order.with_context(update_delivery_shipping_partner=True,
                                   distri_pickup_zone=True).write(
                    {"partner_shipping_id": entrega.id})
            if not any(float_compare(line.product_uom_qty, 0, precision_digits=6) > 0
                       for line in order._distri_previa_lineas()):
                raise UserError("El pedido no puede quedar sin productos: para eso usá "
                                "«Cancelar».")
            order._distri_previa_aviso(antes, motivo)
        return {"ok": True, "cambios": len(plan) + bool(entrega)}

    def _distri_previa_plan(self, cambios, precios):
        """Validates the lines and returns [(line or product, quantity,
        price or None)] for what changes. A price only from who may change
        prices: a seller's different price on a line is refused, and the
        price he posts for a product he adds is ignored (the list's)."""
        lines = self._distri_previa_lineas()
        Product = self.env["product.product"].sudo()
        plan = []
        for item in cambios.get("lineas") or []:
            line = lines.browse(item.get("line_id") or [])
            if line and line not in lines:
                raise UserError("Una de las líneas no es de este pedido.")
            product = line.product_id or Product.browse(item.get("product_id") or []).exists()
            if not product:
                raise UserError("Falta el producto de una de las líneas.")
            if not line and (not product.sale_ok or product.type == "service"):
                raise UserError("%s no está a la venta: elegí otro producto."
                                % product.display_name)
            cantidad = item.get("cantidad", line.product_uom_qty if line else 1.0)
            precio = item.get("precio")
            if cantidad is None or cantidad < 0 or (precio or 0) < 0:
                raise UserError("%s: la cantidad y el precio no pueden ser negativos."
                                % product.display_name)
            if line:
                cambia_precio = precio is not None and float_compare(
                    precio, line.price_unit, precision_digits=2) != 0
                if cambia_precio and not precios:
                    raise UserError(SOLO_ADMIN_PRECIOS)
                if cambia_precio or float_compare(cantidad, line.product_uom_qty,
                                                  precision_digits=6):
                    plan.append((line, cantidad, precio if cambia_precio else None))
            elif float_compare(cantidad, 0, precision_digits=6) > 0:
                plan.append((product, cantidad, precio if precios else None))
        return plan

    def _distri_previa_linea(self, line, cantidad, precio):
        """One line. A new product is added in its unit of sale at the
        list's price (a typed price on top, as in «Nueva venta»); a
        quotation's line at 0 is removed, a confirmed one stays at 0."""
        Line = self.env["sale.order.line"].sudo()
        if line._name == "product.product":
            unidad, de_lista = self._distri_previa_precio(line)
            nueva = Line.create({"order_id": self.id, "product_id": line.id,
                                 "product_uom_qty": cantidad, "product_uom_id": unidad.id})
            if precio is not None and float_compare(precio, nueva.price_unit,
                                                    precision_digits=2):
                nueva.write({"price_unit": precio, "distri_precio_manual": True})
            return nueva
        if self.state != "sale" and float_compare(cantidad, 0, precision_digits=6) <= 0:
            line.unlink()
            return Line
        # the price goes with the quantity: Odoo would price the line again
        # with the order's list, and a line keeps the price it was sold at
        # (/pedido fixes each one with the list of who ordered)
        vals = {"price_unit": line.price_unit}
        if float_compare(cantidad, line.product_uom_qty, precision_digits=6):
            vals["product_uom_qty"] = cantidad
        if precio is not None:
            vals.update({"price_unit": precio, "distri_precio_manual": True})
        line.write(vals)
        return line

    def _distri_previa_entrega(self, cambios):
        """The point of sale to write, or None when it stays."""
        valor = cambios.get("entrega")
        if not valor:
            return None
        partner = self.env["res.partner"].sudo().browse(int(valor)).exists()
        if not partner or partner not in self._distri_entrega_opciones():
            raise UserError("Ese punto de venta no es del cliente: elegilo de nuevo.")
        return None if partner == self.partner_shipping_id else partner

    def _distri_previa_aviso(self, antes, motivo=""):
        """The diff on the order, posted by the superuser and naming the
        user: nobody owns, changes or deletes the message."""
        from .nueva_venta import AR_TZ
        from .reparto import _money
        from .venta_flexible_entrega import entrega_nombre
        ahora = self._distri_previa_foto()

        def texto(linea, nada):
            return "%g × %s" % (linea[1], _money(linea[2])) if linea and linea[1] else nada

        filas = []
        for clave in sorted(set(antes["lineas"]) | set(ahora["lineas"])):
            a, b = antes["lineas"].get(clave), ahora["lineas"].get(clave)
            if a == b:
                continue
            filas.append("%s: %s → %s" % ((b or a)[0], texto(a, "no estaba"),
                                          texto(b, "se sacó")))
        total_a, total_b = _money(antes["total"]), _money(ahora["total"])
        filas.append("Total: %s" % (total_a if total_a == total_b
                                    else "%s → %s" % (total_a, total_b)))
        if antes["entrega"] != ahora["entrega"]:
            Partner = self.env["res.partner"].sudo()
            filas.append("Entrega en: %s → %s" % (
                entrega_nombre(Partner.browse(antes["entrega"])) or "sin dirección",
                entrega_nombre(Partner.browse(ahora["entrega"]))))
        motivo = " ".join((motivo or "").split())[:250]
        if motivo:
            filas.append("Motivo: %s" % motivo)
        etapa = "orden de venta sin armar" if self.state == "sale" else "presupuesto"
        body = Markup("<b>Pedido %s editado</b> por %s el %s (%s, antes del comprobante).<br/>%s") % (
            self.name, self.env.user.name,
            pytz.utc.localize(fields.Datetime.now()).astimezone(AR_TZ).strftime("%d/%m/%Y %H:%M"),
            etapa, Markup("<br/>").join(filas))
        self.with_user(SUPERUSER_ID).message_post(body=body).sudo().distri_venta_editada = True
