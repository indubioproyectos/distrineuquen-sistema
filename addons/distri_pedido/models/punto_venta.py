"""19.0.1.129.102 (owner: «como Odoo»): «Punto de venta / Entregar en», the
delivery address under the customer, as Odoo's «Dirección de entrega».

The points of sale of a customer are his active shops: the contacts of type
«delivery» / «other» under him (129.97, models/cuenta_local.py). One rule,
`sale.order._distri_punto_de_venta`, for «Nueva venta» (phone and PC), its
drafts and the customer assigned to an AgilPedido order:

    no shop         delivered at the customer himself; nothing to choose
    one shop        that shop, preselected (his own address stays an option
                    when it has a street)
    two or more     choosing one is REQUIRED: nothing is preselected and the
                    sale is refused without it (129.97 defaulted silently to
                    the customer's own address: 12 of 13 sales went there)

Intentional difference with Odoo: Odoo preselects the first delivery contact
of the customer; here two or more shops force the choice.
"""
from odoo import api, models
from odoo.exceptions import UserError

FALTA_PUNTO = "Elegí el punto de venta: %s tiene %s."
PUNTO_AJENO = "Ese punto de venta no es del cliente: elegilo de nuevo."


def _domicilio(partner):
    return ", ".join(x for x in ((partner.street or "").strip(), (partner.city or "").strip())
                     if x)


class SaleOrderPuntoVenta(models.Model):
    _inherit = "sale.order"

    @api.model
    def _distri_locales(self, cliente, company=None):
        """The customer's active shops (delivery / other contacts), by name."""
        from .venta_flexible_entrega import TIPOS_LOCAL
        cliente = cliente.sudo()
        puntos = self._distri_puntos_de_entrega(cliente, company or self.env.company, TIPOS_LOCAL)
        return puntos - cliente

    @api.model
    def _distri_puntos_de_venta(self, cliente, company=None):
        """What the picker shows: {"puntos": [{id, nombre, domicilio,
        propio}], "elegido": id or False, "requerido": bool}. The shops
        first; the customer's own address when he has no shop, or as the
        last option when it has a street."""
        cliente = cliente.sudo()
        locales = self._distri_locales(cliente, company)
        puntos = [{"id": p.id, "nombre": p.name or "", "domicilio": _domicilio(p),
                   "propio": False} for p in locales]
        if not locales or (cliente.street or "").strip():
            puntos.append({"id": cliente.id,
                           "nombre": "Domicilio del cliente" if locales else (cliente.name or ""),
                           "domicilio": _domicilio(cliente), "propio": True})
        elegido = False
        if len(locales) == 1:
            elegido = locales.id
        elif not locales:
            elegido = cliente.id
        return {"puntos": puntos, "elegido": elegido, "requerido": len(locales) > 1}

    @api.model
    def _distri_punto_de_venta(self, cliente, valor, company=None, estricto=True):
        """The res.partner the sale is delivered at for the posted `valor`
        (an id, or empty). Empty with two or more shops is refused
        (`estricto`; a draft being typed passes False and keeps the
        customer until the choice is made)."""
        cliente = cliente.sudo()
        locales = self._distri_locales(cliente, company)
        try:
            punto_id = int(valor or 0)
        except (TypeError, ValueError):
            punto_id = -1
        if punto_id:
            punto = (cliente | locales).filtered(lambda p: p.id == punto_id)
            if not punto:
                if estricto:
                    raise UserError(PUNTO_AJENO)
                return cliente if len(locales) != 1 else locales
            return punto
        if len(locales) > 1:
            if estricto:
                raise UserError(FALTA_PUNTO % (cliente.name, "%d puntos de venta" % len(locales)))
            return cliente
        return locales or cliente
