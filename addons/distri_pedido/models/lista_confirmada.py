"""19.0.1.129.88 (owner, 30/11): «Preasignada / Confirmada», a mark on the
customer's price list in «Listas y accesos» (/listas).

The 33 customers with a hidden list got it by the move to the new lists
(129.69/129.72), mapped from how they worked in Odoo Online: PRE-ASSIGNED,
nobody confirmed them. Now:

- A user of «Listas y accesos de distribuidores» who applies a list in
  /listas («Aplicar», «Carga inicial»), enables a reseller («Habilitar
  revendedor») or taps «Confirmar lista» makes it «Confirmada», by him, now.
- Any other way a customer's list changes (migrations, scripts, the contact
  form, other users) makes it «Preasignada» again.
- A customer on plain General has no mark at all.

Only the commercial partner carries the mark. «Editar venta» never writes
the customer's list, so it never touches it. A chatter line on every
confirmation and on every list change made outside /listas.
"""
from markupsafe import Markup

from odoo import api, fields, models

from .listas_distri import GENERAL
from .tiene_cuenta import _local

ESTADOS_LISTA = [("preasignada", "Preasignada"), ("confirmada", "Confirmada")]
# the customer fields that change his list (models/lista_oculta.py)
CAMPOS_LISTA = {"distri_lista_oculta", "property_product_pricelist",
                "specific_property_product_pricelist"}
# context key: the caller marks the list itself (/listas, «Habilitar
# revendedor»), the write hook stays out
SIN_MARCA = "distri_lista_sin_marca"


def marca_lista(socio):
    """What /listas shows of the mark: None, or state, who and when (dd/mm)."""
    if not socio.distri_lista_estado:
        return None
    return {"estado": socio.distri_lista_estado,
            "quien": socio.distri_lista_confirmada_por_id.name or "",
            "cuando": _local(socio.distri_lista_confirmada_el).strftime("%d/%m")
            if socio.distri_lista_confirmada_el else ""}


class ResPartnerListaConfirmada(models.Model):
    _inherit = "res.partner"

    distri_lista_estado = fields.Selection(
        ESTADOS_LISTA, string="Lista del cliente", copy=False, readonly=True, index=True,
        help="Preasignada: la puso el sistema (o alguien fuera de «Listas y accesos») y nadie la "
             "confirmó. Confirmada: la eligió o confirmó Gonzalo o Ale. Vacío: lista General.")
    distri_lista_confirmada_por_id = fields.Many2one(
        "res.users", string="Lista confirmada por", copy=False, readonly=True)
    distri_lista_confirmada_el = fields.Datetime(
        string="Lista confirmada el", copy=False, readonly=True)

    def _distri_lista_marcar(self, confirmar=False, cambio=True, chatter=True):
        """Sets the mark of these commercial partners from their list as it
        is now: plain General clears it; else «confirmada» by the current
        user when `confirmar`, else «preasignada» when the list changed
        (`cambio`) or had no mark. Posts «Lista confirmada por X» when it
        confirms and `chatter`. Returns the partners it confirmed."""
        socios = self.sudo().filtered(lambda p: not p.parent_id)
        usuario = self.env.user
        categorias = self.env["distri.listas"]._categorias(socios)
        confirmados = self.browse()
        for socio in socios:
            if categorias[socio.id][0] == GENERAL:
                valores = {"distri_lista_estado": False}
            elif confirmar:
                if socio.distri_lista_estado == "confirmada" and not cambio \
                        and socio.distri_lista_confirmada_por_id == usuario:
                    continue
                valores = {"distri_lista_estado": "confirmada"}
            elif cambio or not socio.distri_lista_estado:
                valores = {"distri_lista_estado": "preasignada"}
            else:
                continue
            confirma = valores["distri_lista_estado"] == "confirmada"
            valores["distri_lista_confirmada_por_id"] = usuario.id if confirma else False
            valores["distri_lista_confirmada_el"] = fields.Datetime.now() if confirma else False
            if socio.distri_lista_estado == valores["distri_lista_estado"] and not confirma \
                    and not socio.distri_lista_confirmada_por_id:
                continue
            socio.write(valores)
            if confirma:
                confirmados |= socio
                if chatter:
                    socio.message_post(body=Markup("<b>Lista confirmada</b> por %s: %s.") % (
                        usuario.name, categorias[socio.id][1].name or "General"))
        return confirmados

    @api.model_create_multi
    def create(self, vals_list):
        socios = super().create(vals_list)
        if not self.env.context.get(SIN_MARCA) and any(
                CAMPOS_LISTA & set(vals) for vals in vals_list):
            socios._distri_lista_marcar()
        return socios

    def write(self, vals):
        if self.env.context.get(SIN_MARCA) or not CAMPOS_LISTA & set(vals):
            return super().write(vals)
        socios = self.sudo().filtered(lambda p: not p.parent_id)
        Listas = self.env["distri.listas"]
        antes = Listas._categorias(socios)
        # nested writes (the pricelist inverse) stay out of the hook
        resultado = super(ResPartnerListaConfirmada, self.with_context(**{SIN_MARCA: True})).write(
            vals)
        despues = Listas._categorias(socios)
        cambiados = socios.filtered(lambda s: antes[s.id] != despues[s.id])
        cambiados._distri_lista_marcar()
        for socio in cambiados:
            socio.message_post(body=Markup("<b>Lista cambiada</b> a %s por %s%s.") % (
                despues[socio.id][1].name or "General", self.env.user.name,
                " (sin confirmar)" if despues[socio.id][0] != GENERAL else ""))
        return resultado
