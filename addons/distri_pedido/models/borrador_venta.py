"""19.0.1.129.102 («Nueva venta» redesign, phase 2; owner: «que funcione como
Odoo»): the sale being typed is a real sale.order, saved as it is typed.

A «Borrador» is a quotation (`state == "draft"`) with the flag
`distri_borrador`. It is created by «Nueva venta» (phone and PC) with the
customer and the first product, and every change of the screen is saved on
it (controllers/borrador_venta.py, POST /nueva-venta/borrador). «Nueva»
leaves it as it is and starts another one; any number of them may be open
and each one is taken up again from the phone or the PC («Borradores»).

Borrador ≠ Presupuesto. Both are `draft` in Odoo; the flag tells them apart:

    Borrador      flag ON: somebody is still typing it. It is in no queue:
                  not in Armado, «Pedidos para revisar», the depot's counter
                  list, AgilPedido, the customer's orders, the caja warning's
                  unfinished sales, nor in the totals of «Mis ventas». It has
                  no receipt code, no WhatsApp state and no `distri_original`.
    Presupuesto   flag OFF: a price given to the customer and kept on
                  purpose (the exit «Presupuesto»). Exactly as before.

The flag goes off when the sale leaves «Nueva venta» through one of its four
exits (the same record goes on: controllers/nueva_venta.py) and, as a safety
net, whenever the order is confirmed or sent by any other path (the backend's
«Confirmar»). A draft is kept until somebody discards it («Descartar
borrador»: cancelled with the flag still on, so it never counts as a
cancelled sale); nothing discards it automatically.

What the screen had (the exit chosen, the answers, the price list of the
sale) is kept as JSON in `distri_borrador_datos`; the customer, the delivery
point and the lines are the order's own, so the list shows its total and
the backend sees a normal quotation. `distri_borrador_version` grows with
every save: a screen that saves over a newer version is refused (two tabs,
or the phone and the PC, never overwrite each other silently).
"""
import json

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .deposito import ADMIN_GROUP

# every queue of real orders adds this leaf to its domain
SIN_BORRADORES = ("distri_borrador", "=", False)
MAX_DATOS = 60000
VIEJO = ("Este borrador se cambió en otra pantalla (otra pestaña, el celular o la PC). "
         "Recargá para ver cómo quedó.")
CERRADO = "Esa venta ya no es un borrador: buscala en «Mis ventas»."


class BorradorViejo(UserError):
    """The screen saved over a newer version of the draft."""


class BorradorCerrado(UserError):
    """The order is not a draft any more (confirmed, kept as a quotation or
    discarded)."""


def puede_ver_borrador(user, order):
    """The drafts he started; every draft for who sees every sale
    (administración, gerencia: models/mis_ventas.py `ve_todas`). Not the
    salesperson: administración's draft for a seller's customer is not his."""
    from .mis_ventas import ve_todas
    return ve_todas(user) or order.sudo().create_uid == user


def borradores_domain(user):
    """The drafts this user may take up again."""
    from .mis_ventas import ve_todas
    domain = [("distri_borrador", "=", True), ("state", "=", "draft"),
              ("company_id", "=", user.env.company.id)]
    if not ve_todas(user):
        domain.append(("create_uid", "=", user.id))
    return domain


class SaleOrderBorrador(models.Model):
    _inherit = "sale.order"

    distri_borrador = fields.Boolean(
        string="Borrador de «Nueva venta»", copy=False, index=True, readonly=True,
        help="La venta se está cargando en «Nueva venta» y se guarda sola. No entra a Armado "
             "ni a ninguna lista de pedidos hasta que se confirma o se guarda como presupuesto.")
    distri_borrador_datos = fields.Text(string="Pantalla del borrador", copy=False,
                                        readonly=True)
    distri_borrador_version = fields.Integer(string="Versión del borrador", copy=False,
                                             readonly=True)
    distri_borrador_guardado = fields.Datetime(string="Borrador guardado", copy=False,
                                               readonly=True)
    # the form («envio») that turned the draft into this order: only a second
    # post of that same form is answered with it (controllers/nueva_venta.py)
    distri_borrador_envio = fields.Char(string="Envío que cerró el borrador", copy=False,
                                        readonly=True)

    def _distri_es_borrador(self):
        self.ensure_one()
        return bool(self.distri_borrador) and self.state == "draft"

    def write(self, vals):
        eran = self.sudo().filtered("distri_borrador")
        # the safety net: confirmed or sent by any path, it is a real order
        if vals.get("state") in ("sale", "sent") and "distri_borrador" not in vals and eran:
            vals = dict(vals, distri_borrador=False, distri_borrador_datos=False)
        res = super().write(vals)
        if eran and "distri_borrador" in vals and not vals["distri_borrador"]:
            # it is an order from now on: the alert `create` held back
            # (models/revisar.py «Pedido para revisar (rojo)»)
            eran._distri_revisar_alertar()
        return res

    # ------------------------------------------------------------ save

    def _distri_borrador_vendedor(self, cliente):
        """The salesperson, as /pedido sets it for staff (controllers/
        main.py `_valores_del_personal`): the seller himself; for
        administración the customer's salesperson, else the user."""
        user = self.env.user
        if user.has_group(ADMIN_GROUP):
            return cliente.user_id or cliente.commercial_partner_id.user_id or user
        return user

    @staticmethod
    def _distri_borrador_json(datos):
        """What is kept of the screen: never the cart (the lines are the
        order's), the CSRF token nor anything oversized."""
        limpio = {k: v for k, v in (datos or {}).items()
                  if k not in ("renglones", "carrito", "precios", "csrf_token", "t")}
        texto = json.dumps(limpio, ensure_ascii=False)
        return texto if len(texto) <= MAX_DATOS else "{}"

    def _distri_borrador_lista(self, cliente, lista):
        """The price list of the draft: the one chosen for this sale
        (administración), else the customer's."""
        return lista or cliente.with_company(self.env.company).property_product_pricelist

    @api.model
    def _distri_borrador_crear(self, cliente, entrega, lista, renglones, precios, datos):
        """A new draft, as the current user (sudo keeps the uid: a seller
        has no create rights on every customer; the caller checked he may
        sell to this one). `renglones`: [(product.template, quantity)];
        `precios`: {template id: unit price} typed by administración."""
        valores = {
            "partner_id": cliente.id,
            "partner_shipping_id": (entrega or cliente).id,
            "user_id": self._distri_borrador_vendedor(cliente).id,
            "distri_borrador": True,
            "distri_borrador_datos": self._distri_borrador_json(datos),
            "distri_borrador_version": 1,
            "distri_borrador_guardado": fields.Datetime.now(),
        }
        pricelist = self._distri_borrador_lista(cliente, lista)
        if pricelist:
            valores["pricelist_id"] = pricelist.id
        order = self.sudo().create(valores)
        order._distri_borrador_lineas(renglones, precios)
        return self.browse(order.id)

    def _distri_borrador_guardar(self, cliente, entrega, lista, renglones, precios, datos,
                                 version=0):
        """One autosave of the screen on this draft. `version` is the one
        the screen last saw (0: do not check). Returns the new version."""
        self.ensure_one()
        order = self.sudo()
        order._distri_bloquear()
        if not order._distri_es_borrador():
            raise BorradorCerrado(CERRADO)
        if version and version != order.distri_borrador_version:
            raise BorradorViejo(VIEJO)
        valores = {
            "distri_borrador_datos": self._distri_borrador_json(datos),
            "distri_borrador_version": order.distri_borrador_version + 1,
            "distri_borrador_guardado": fields.Datetime.now(),
        }
        if order.partner_id != cliente:
            valores.update({"partner_id": cliente.id,
                            "user_id": self._distri_borrador_vendedor(cliente).id})
        if order.partner_shipping_id != (entrega or cliente):
            valores["partner_shipping_id"] = (entrega or cliente).id
        pricelist = self._distri_borrador_lista(cliente, lista)
        otra_lista = bool(pricelist) and pricelist != order.pricelist_id
        if otra_lista:
            valores["pricelist_id"] = pricelist.id
        order.write(valores)
        if otra_lista:
            order._recompute_prices()
        order._distri_borrador_lineas(renglones, precios)
        return order.distri_borrador_version

    def _distri_borrador_lineas(self, renglones, precios):
        """The draft's lines follow the cart: quantity changed in place, new
        products added, the ones taken out removed. A typed price stays on
        its line (`distri_precio_manual`); taking it off recreates the line
        at the list's price."""
        self.ensure_one()
        order = self.sudo()
        Line = self.env["sale.order.line"].sudo()
        actuales = {}
        for line in order.order_line.filtered(lambda l: not l.display_type):
            clave = line.product_id.product_tmpl_id.id
            if clave in actuales:
                line.unlink()
                continue
            actuales[clave] = line
        from .nueva_venta import unidad_de_venta
        for plantilla, cantidad in renglones:
            line = actuales.pop(plantilla.id, None)
            precio = (precios or {}).get(plantilla.id)
            if line and line.distri_precio_manual and precio is None:
                line.unlink()
                line = None
            if not line:
                line = Line.create({
                    "order_id": order.id,
                    "product_id": plantilla.product_variant_id.id,
                    "product_uom_qty": float(cantidad),
                    "product_uom_id": unidad_de_venta(plantilla).id,
                })
            elif float_compare(line.product_uom_qty, float(cantidad), precision_digits=6):
                line.product_uom_qty = float(cantidad)
            if precio is not None and (order.currency_id.compare_amounts(
                    line.price_unit, precio) or not line.distri_precio_manual):
                line.write({"price_unit": precio, "distri_precio_manual": True})
        for line in actuales.values():
            line.unlink()

    # ------------------------------------------------------------ read

    def _distri_borrador_renglones(self):
        """The cart of the draft as the screens post it: [{id: template,
        cantidad, precio?}] in the unit of sale."""
        self.ensure_one()
        out = []
        for line in self.sudo().order_line.filtered(
                lambda l: not l.display_type and l.product_uom_qty > 0):
            qty = line.product_uom_qty
            renglon = {"id": line.product_id.product_tmpl_id.id,
                       "cantidad": int(qty) if float(qty).is_integer() else qty}
            if line.distri_precio_manual:
                renglon["precio"] = line.price_unit
            out.append(renglon)
        return out

    def _distri_borrador_leer(self):
        """The draft for the screen that takes it up again: what the screen
        had, with the customer, the delivery point and the cart read from
        the order itself (so a change made in the backend is not lost)."""
        self.ensure_one()
        order = self.sudo()
        try:
            datos = json.loads(order.distri_borrador_datos or "{}")
        except ValueError:
            datos = {}
        if not isinstance(datos, dict):
            datos = {}
        cliente = order.partner_id.commercial_partner_id
        datos["cliente"] = {"id": cliente.id, "nombre": cliente.name or ""}
        datos["renglones"] = order._distri_borrador_renglones()
        campos = datos.get("campos") if isinstance(datos.get("campos"), dict) else {}
        entrega = order.partner_shipping_id
        # "" while no point of sale was chosen (controllers/punto_venta.py)
        campos["entrega_id"] = str(entrega.id) if campos.get("entrega_id") and entrega else ""
        datos["campos"] = campos
        datos["srv"] = {"id": order.id, "v": order.distri_borrador_version,
                        "nombre": order.name}
        return datos

    # ------------------------------------------------------------ exits

    def _distri_borrador_a_presupuesto(self, cliente, renglones, entrega=None):
        """«Mostrador» and «Ya entregado» on this same record: the draft
        becomes the backend quotation `_distri_nueva_venta_presupuesto`
        would create (the customer, his own price list, each line in the
        unit of sale priced by it), keeping its number."""
        self.ensure_one()
        from .nueva_venta import unidad_de_venta
        order = self.sudo()
        order._distri_bloquear()
        if not order._distri_es_borrador():
            raise BorradorCerrado(CERRADO)
        order.order_line.unlink()
        pricelist = cliente.with_company(order.company_id).property_product_pricelist
        valores = {
            "partner_id": cliente.id,
            "partner_shipping_id": (entrega or cliente).id,
            "distri_borrador": False,
            "distri_borrador_datos": False,
            "date_order": fields.Datetime.now(),
            "order_line": [(0, 0, {
                "product_id": plantilla.product_variant_id.id,
                "product_uom_qty": float(cantidad),
                "product_uom_id": unidad_de_venta(plantilla).id,
            }) for plantilla, cantidad in renglones],
        }
        if pricelist:
            valores["pricelist_id"] = pricelist.id
        order.write(valores)
        return self

    def _distri_borrador_descartar(self):
        """«Descartar borrador»: cancelled, the flag stays (it never was an
        order: it does not count as a cancelled sale)."""
        self.ensure_one()
        order = self.sudo()
        order._distri_bloquear()
        if order.state == "cancel" and order.distri_borrador:
            return True
        if not order._distri_es_borrador():
            raise BorradorCerrado(CERRADO)
        order.with_context(disable_cancel_warning=True)._action_cancel()
        if order.state != "cancel":
            raise UserError("No se pudo descartar el borrador %s." % order.name)
        order.message_post(body="Borrador descartado por %s." % self.env.user.name)
        return True
