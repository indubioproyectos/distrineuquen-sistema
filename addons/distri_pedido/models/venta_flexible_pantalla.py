"""19.0.1.129.67: venta-flexible, slice SU. One button, one screen.

«Volver a borrador», on the voucher of a sale and on its order, for the
members of «Ventas: edición total» with the flag ON. It resets nothing: it
opens `distri.venta.editar.wizard` with the sale as it is (products,
quantities, prices, day, what was collected). «Confirmar» is one call to
`sale.order.distri_editar_venta`; «Descartar», or closing the window, leaves
nothing behind, because until then the screen is the only thing written.
No preview, no confirmation question, no mandatory reason (owner, 29/11).

- `account.move.button_draft` on a posted circuit voucher answers with the
  screen instead of the 129.49 refusal. Everybody else, the flag OFF, the
  writer itself, «Rearmar» (REABRIR_OK) and the superuser go on to the lock
  of models/bloqueo_factura.py as before.
- What was collected is typed on the same screen when the sale has one
  payment of its own that is still in an open box; otherwise it is shown
  read-only with the reason in one line. When that payment covers the whole
  sale, what was collected follows the total as products and prices change,
  until the user types another amount (owner, 29/11: «paid 100, adds 20»).
- A refusal of the writer is shown as it is and the screen stays open; what
  the writer has to tell («avisos») comes back as a notice.

19.0.1.129.68 (slice SU2): the same screen on the kit, where the staff work
(controllers/editar_venta.py, /pedidos/<id>/editar). The kit page opens this
wizard (`_distri_editar_abrir`), loads what was typed on it
(`_distri_cargar`) and presses its «Confirmar»: no rule lives there.

19.0.1.129.85: «Punto de venta / Entrega», the customer's own addresses
(models/venta_flexible_entrega.py); the current one by default. New
addresses are still made in Contactos.
"""
from urllib.parse import quote

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from .venta_flexible import en_el_escritor, puede_editar_ventas

WIZARD = "distri.venta.editar.wizard"
CERRAR = {"type": "ir.actions.act_window_close"}


class AccountMoveVolverABorrador(models.Model):
    _inherit = "account.move"

    distri_volver_a_borrador = fields.Boolean(compute="_compute_distri_volver_a_borrador")

    @api.depends("state")
    @api.depends_context("uid")
    def _compute_distri_volver_a_borrador(self):
        puede = puede_editar_ventas(self.env.user)
        for move in self:
            move.distri_volver_a_borrador = (
                puede and move.state == "posted" and move._distri_factura_circuito())

    def button_draft(self):
        if len(self) == 1 and not en_el_escritor() and not self._distri_reabrir_permitido() \
                and self.distri_volver_a_borrador:
            order = self.sudo().invoice_line_ids.sale_line_ids.order_id[:1]
            return self.env["sale.order"].browse(order.id).action_distri_editar_venta()
        return super().button_draft()


class SaleOrderVolverABorrador(models.Model):
    _inherit = "sale.order"

    distri_volver_a_borrador = fields.Boolean(compute="_compute_distri_volver_a_borrador")

    @api.depends("state")
    @api.depends_context("uid")
    def _compute_distri_volver_a_borrador(self):
        puede = puede_editar_ventas(self.env.user)
        for order in self:
            order.distri_volver_a_borrador = puede and order.state == "sale" and any(
                move.state == "posted" and move._distri_factura_circuito()
                for move in order.sudo()._distri_editar_comprobante())

    def _distri_editar_cobro_motivo(self):
        """Why the screen does not let what was collected be changed; ""
        when it does (one payment of its own, not frozen)."""
        pagos = self._distri_editar_pagos()
        fijo = next(filter(None, (p._distri_pago_rendido() for p in pagos)), "")
        if fijo:
            return "Lo cobrado no se cambia: %s." % fijo
        if len(pagos) != 1:
            return "Lo cobrado no se cambia desde acá: la venta %s." % (
                "tiene más de un cobro" if pagos else "no tiene un cobro propio")
        return ""

    def _distri_editar_url(self, desde=""):
        """129.68: «Volver a borrador» on the kit screens: the edit screen
        of this sale (controllers/editar_venta.py) for this user, or ""
        (flag or kit off, not an editor, not a confirmed sale with its
        posted circuit voucher). `desde`: the screen to come back to."""
        from ..controllers.kit import ui_v2_on
        order = self.sudo(False)
        if len(order) != 1 or not ui_v2_on(order.env) or not order.distri_volver_a_borrador:
            return ""
        return "/pedidos/%s/editar%s" % (
            order.id, "?desde=%s" % quote(desde, safe="/") if desde else "")

    def _distri_editar_abrir(self):
        """The one screen, loaded with the sale as it is: the wizard, for
        the backend dialog and for the kit page (controllers/
        editar_venta.py). Nothing of the sale is written here."""
        self.ensure_one()
        motivos = self._distri_editar_motivos()
        if motivos:
            raise UserError(motivos[0])
        order = self.sudo()  # the editors may have no accounting rights
        plan = order._distri_editar_plan({})
        wizard = self.env[WIZARD].create({
            "order_id": order.id, "fecha": plan["antes"]["fecha"],
            "cobrado": plan["antes"]["cobrado"], "huella": plan["huella"],
            "cobrado_fijo": order._distri_editar_cobro_motivo() or False,
            "entrega_id": order.partner_shipping_id.id,
            "line_ids": [Command.create({
                "sale_line_id": line.id, "product_id": line.product_id.id,
                "cantidad": line.product_uom_qty, "precio": line.price_unit})
                for line in order._distri_editar_lineas_vivas()]})
        wizard.cobrado_sigue = not wizard.cobrado_fijo and wizard._cobrado_es_el_total()
        return wizard

    def action_distri_editar_venta(self):
        """«Volver a borrador» in the backend: the screen as a dialog."""
        wizard = self._distri_editar_abrir()
        return {"type": "ir.actions.act_window",
                "name": "Volver a borrador · %s" % wizard.order_id.name,
                "res_model": WIZARD, "res_id": wizard.id, "view_mode": "form", "target": "new"}

    def _distri_editar_precio(self, product, cantidad=1.0):
        """The price a product added on the screen starts at: the one of
        the sale's list."""
        return self.sudo().pricelist_id._get_product_price(product.sudo(), cantidad or 1.0)

    def _distri_editar_lineas_vivas(self):
        return self.order_line.filtered(lambda l: not l.display_type and l.product_uom_qty)


class VentaEditarWizard(models.TransientModel):
    _name = WIZARD
    _description = "Volver a borrador: editar una venta"

    order_id = fields.Many2one("sale.order", string="Venta", required=True, readonly=True,
                               ondelete="cascade")
    # 129.85: the customer is the commercial partner, also for an order left
    # with one of its contacts as the customer (S00595)
    partner_id = fields.Many2one(related="order_id.partner_id.commercial_partner_id",
                                 string="Cliente")
    entrega_id = fields.Many2one(
        "res.partner", string="Punto de venta / Entrega",
        domain="['|', ('id', '=', partner_id), '&', ('id', 'child_of', partner_id), "
               "('type', 'in', ['delivery', 'other', 'contact'])]",
        help="Dónde se entrega la venta: el cliente o una de sus direcciones. Las direcciones "
             "nuevas se cargan en Contactos.")
    currency_id = fields.Many2one(related="order_id.currency_id")
    line_ids = fields.One2many(WIZARD + ".line", "wizard_id", string="Productos")
    fecha = fields.Date(string="Fecha de la venta", required=True)
    total = fields.Monetary(compute="_compute_total")
    cobrado = fields.Monetary()
    cobrado_fijo = fields.Char(readonly=True)
    # paid in full by its own payment when the screen opened: «Cobrado»
    # follows the total until the user types another amount
    cobrado_sigue = fields.Boolean()
    saldo = fields.Char(string="Diferencia", compute="_compute_total")
    motivo = fields.Char()
    huella = fields.Char(readonly=True)

    @api.depends("line_ids.subtotal", "cobrado")
    def _compute_total(self):
        from .reparto import _money
        for wizard in self:
            wizard.total = sum(wizard.line_ids.mapped("subtotal"))
            resto = wizard.currency_id.round(wizard.total - wizard.cobrado)
            wizard.saldo = ("El cliente queda debiendo %s de esta venta." if resto > 0
                            else "Quedan %s a favor del cliente.") % _money(abs(resto)) \
                if resto else False

    def _cobrado_es_el_total(self):
        return not self.currency_id.compare_amounts(self.cobrado, self.total)

    @api.onchange("line_ids")
    def _onchange_line_ids(self):
        if self.cobrado_sigue and not self.cobrado_fijo:
            self.cobrado = self.total

    @api.onchange("cobrado")
    def _onchange_cobrado(self):
        if not self._cobrado_es_el_total():
            self.cobrado_sigue = False

    def _distri_cargar(self, filas, fecha, cobrado, sigue, motivo, huella, entrega=None):
        """129.68: what the kit page posted, on this wizard as the form
        would have left it. `filas`: [{line_id | product_id, cantidad,
        precio}]; a line of the sale that did not come back leaves it.
        `huella` is the one of the screen the user was looking at;
        `entrega` the delivery point chosen (129.85), None to keep it.
        «Cobrado» follows the total while the screen said so (`sigue`) and
        the amount is still the one it opened with or the new total; any
        other amount is what the user typed."""
        self.ensure_one()
        propias = {line.sale_line_id.id: line for line in self.line_ids}
        nuevos = self.env["product.product"].sudo().browse(
            [f["product_id"] for f in filas if f.get("line_id") not in propias]).exists()
        if any(not p.sale_ok for p in nuevos) or len(nuevos) != len(
                [f for f in filas if f.get("line_id") not in propias]):
            raise UserError("Ese producto no está a la venta: elegí otro.")
        vistas, comandos = self.env[WIZARD + ".line"], []
        for fila in filas:
            valores = {"cantidad": fila["cantidad"], "precio": fila["precio"]}
            line = propias.get(fila.get("line_id"))
            if line:
                vistas |= line
                comandos.append(Command.update(line.id, valores))
            else:
                comandos.append(Command.create(dict(valores, product_id=fila["product_id"])))
        comandos += [Command.delete(line.id) for line in self.line_ids - vistas]
        abierto = self.cobrado
        vals = {"line_ids": comandos, "fecha": fecha, "motivo": motivo or False,
                "huella": huella}
        if entrega:
            partner = self.env["res.partner"].sudo().browse(entrega).exists()
            if not partner:
                raise UserError("Esa dirección de entrega no existe: abrí la venta de nuevo.")
            vals["entrega_id"] = partner.id
        self.write(vals)
        if self.cobrado_fijo:
            return
        compare = self.currency_id.compare_amounts
        if not (self.cobrado_sigue and sigue
                and (not compare(cobrado, abierto) or not compare(cobrado, self.total))):
            self.cobrado_sigue = False
        self.cobrado = self.total if self.cobrado_sigue else cobrado

    def action_confirmar(self):
        """«Confirmar»: everything on the screen, in one call to the writer."""
        self.ensure_one()
        lineas = [dict({"line_id": line.sale_line_id.id} if line.sale_line_id
                       else {"product_id": line.product_id.id},
                       cantidad=line.cantidad, precio=line.precio)
                  for line in self.line_ids if line.sale_line_id or line.cantidad]
        # a row taken out of the screen leaves the sale
        lineas += [{"line_id": line.id, "cantidad": 0} for line in
                   self.order_id.sudo()._distri_editar_lineas_vivas() - self.line_ids.sale_line_id]
        cambios = {"lineas": lineas, "fecha": self.fecha}
        if not self.cobrado_fijo:
            cambios["cobrado"] = self.cobrado
        if self.entrega_id:
            cambios["entrega"] = self.entrega_id.id
        res = self.order_id.distri_editar_venta(
            cambios, motivo=self.motivo or "", huella=self.huella or "")
        if not res.get("avisos"):
            return CERRAR
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "title": "Venta %s editada" % self.order_id.name, "type": "warning", "sticky": True,
            "message": " ".join(res["avisos"]), "next": CERRAR}}


class VentaEditarWizardLine(models.TransientModel):
    _name = WIZARD + ".line"
    _description = "Volver a borrador: un producto de la venta"

    wizard_id = fields.Many2one(WIZARD, required=True, ondelete="cascade")
    sale_line_id = fields.Many2one("sale.order.line", readonly=True)
    product_id = fields.Many2one("product.product", string="Producto", required=True,
                                 domain=[("sale_ok", "=", True)])
    cantidad = fields.Float(digits="Product Unit", default=1.0)
    precio = fields.Float(digits="Product Price")
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    subtotal = fields.Monetary(compute="_compute_subtotal")

    @api.depends("cantidad", "precio")
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.cantidad * line.precio

    @api.onchange("product_id")
    def _onchange_product_id(self):
        """A product added on the screen starts at the price of the sale's list."""
        if self.product_id and not self.sale_line_id:
            self.precio = self.wizard_id.order_id._distri_editar_precio(
                self.product_id, self.cantidad)
