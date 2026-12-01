"""19.0.1.129.85 (owner, 30/11): «Editar venta» changes where the sale is
delivered (punto de venta). S00595: the address could not be changed in the
writer, so the sale was voided and loaded again by hand, and it ended with a
delivery contact as its customer and no voucher.

`cambios["entrega"]` (models/venta_flexible.py) is a res.partner id: the
customer itself (its commercial partner) or one of its active addresses or
contacts. An address of another customer is refused: changing the customer
is another operation (129.86).

- The order: `partner_id` is the commercial partner (this also repairs an
  order left with a contact as its customer, the S00595 shape) and
  `partner_shipping_id` the chosen address. Written with core's
  `update_delivery_shipping_partner` (sale_stock), so the remitos, done ones
  included, and their moves take the new address. No stock move is made.
- What core recomputes from the customer stays as it is: the invoicing
  address (so the voucher, its receivable and the balance are untouched),
  terms, fiscal position, salesperson, team, list, parcel rule.
- The voucher keeps its number and its state: its delivery address is
  written in place, no reset to draft.
- The route stop reads the address from the order. A stop already on the
  driver's phone gets the usual «que actualice la ruta»; a new zone is only
  told: the stop stays on its route.
"""
from odoo import api, models
from odoo.exceptions import UserError

from .pedido_link import ROUTE_REFRESH_HINT

TIPOS = ("delivery", "other", "contact")
# 19.0.1.129.97: a customer's shops («Nueva venta» › «Entregar en»)
TIPOS_LOCAL = ("delivery", "other")
# computed from the customer by core and by this module; an order already
# invoiced keeps them when only its delivery address changes
QUEDAN = ("partner_invoice_id", "payment_term_id", "fiscal_position_id",
          "preferred_payment_method_line_id", "pricelist_id", "user_id", "team_id", "note",
          "warehouse_id", "currency_id", "currency_rate", "distri_encomienda",
          "distri_carrier_id", "distri_envio_paga")
OTRO_CLIENTE = ("%s es de otro cliente (%s): el punto de entrega se elige entre las direcciones "
                "del mismo cliente. Cambiar el cliente de una venta es otra operación.")


def entrega_nombre(partner):
    """«name · street · city» of a delivery point."""
    partner = partner.sudo()
    nombre = partner.name or partner.commercial_partner_id.name or ""
    return " · ".join(filter(None, (nombre, partner.street, partner.city)))


class SaleOrderEntrega(models.Model):
    _inherit = "sale.order"

    def _distri_entrega_opciones(self, cliente=None):
        """The delivery points the screen offers: the customer itself and
        its active addresses and contacts, the current one first if it is
        not among them (it stays as the default). 129.87: `cliente`, the
        new customer picked on the screen: its own points."""
        self.ensure_one()
        order = self.sudo()
        actual = order.partner_id.commercial_partner_id
        cliente = (cliente or actual).sudo()
        opciones = self._distri_puntos_de_entrega(cliente, order.company_id)
        if cliente == actual and order.partner_shipping_id \
                and order.partner_shipping_id not in opciones:
            opciones = order.partner_shipping_id | opciones
        return opciones

    @api.model
    def _distri_puntos_de_entrega(self, cliente, company, tipos=TIPOS):
        """The customer itself, then its active addresses and contacts of
        `tipos` (by name). 19.0.1.129.97: shared with «Nueva venta»'s
        «Entregar en», which offers only the shops (delivery / other)."""
        cliente = cliente.sudo()
        return cliente | self.env["res.partner"].sudo().search([
            ("id", "child_of", cliente.id), ("id", "!=", cliente.id), ("active", "=", True),
            ("is_company", "=", False), ("type", "in", tipos),
            ("company_id", "in", (False, company.id))], order="name, id")

    def _distri_editar_entrega_plan(self, cambios, nuevo=None):
        """The delivery point to write, or None when the order already has
        it with its commercial partner as the customer. 129.86: with `nuevo`
        (the new customer) the point is one of its addresses."""
        valor = (cambios or {}).get("entrega")
        if not valor:
            return None
        order = self.sudo()
        partner = self.env["res.partner"].sudo().browse(int(valor)).exists()
        cliente = nuevo or order.partner_id.commercial_partner_id
        if not partner:
            raise UserError("Esa dirección de entrega no existe: abrí la venta de nuevo.")
        if partner.commercial_partner_id != cliente:
            raise UserError(OTRO_CLIENTE % (entrega_nombre(partner),
                                            partner.commercial_partner_id.name))
        if partner == order.partner_shipping_id:
            # the same address; only an order with a contact as its customer
            # (S00595) still has something to write
            return partner if order.partner_id != cliente else None
        if partner != cliente and (not partner.active or partner.is_company
                                   or partner.type not in TIPOS):
            raise UserError("%s no es un punto de entrega del cliente." % entrega_nombre(partner))
        if partner.company_id and partner.company_id != order.company_id:
            raise UserError("%s es de otra empresa." % entrega_nombre(partner))
        return partner

    def _distri_editar_entregar(self, partner):
        """Order, remitos and voucher delivered at `partner`. Returns what
        the user has to be told."""
        order = self.sudo()
        cliente = order.partner_id.commercial_partner_id
        zona = order.distri_zona_id
        vals = {"partner_shipping_id": partner.id}
        if order.partner_id != cliente:
            vals["partner_id"] = cliente.id
        quedan = [order._fields[name] for name in QUEDAN if name in order._fields]
        with self.env.protecting(quedan, order):
            # core moves the address to every remito of the order, done ones
            # included; the parcel and pickup rules are not run again
            order.with_context(update_delivery_shipping_partner=True,
                               distri_pickup_zone=True).write(vals)
        voucher = order._distri_editar_comprobante()
        if voucher:
            Move = self.env["account.move"]
            with self.env.protecting([Move._fields["fiscal_position_id"]], voucher):
                voucher.write({"partner_shipping_id": partner.id})
        return order._distri_editar_entrega_avisos(zona)

    def _distri_editar_entrega_avisos(self, zona):
        """What the user is told once the sale is delivered elsewhere: the
        zone it had was `zona`."""
        order = self.sudo()
        order.invalidate_recordset(["distri_zona_id"])
        avisos = []
        if order.distri_zona_id != zona:
            avisos.append("La entrega pasó de la zona %s a %s: la venta sigue en su ruta; si "
                          "hace falta, pasala a otra." % (zona.name or "sin zona",
                                                          order.distri_zona_id.name or "sin zona"))
        if order._distri_on_driver_phone():
            avisos.append(ROUTE_REFRESH_HINT)
        return avisos
