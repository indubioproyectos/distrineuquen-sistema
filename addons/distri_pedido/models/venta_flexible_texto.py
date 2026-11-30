"""19.0.1.129.78: venta-flexible, slice S6. Words, and two retired entries.
All of it with distri_pedido.venta_flexible ON; with it OFF, 129.74.

- «Comprobante»: the voucher of a sale is internal (no ARCA), so it is not
  called «Factura». `rotular(env, text)` is the one helper: it takes the
  129.60 text and answers it as the flag says; `account.move._distri_tipo()`
  names a document (a voucher of the circuit only: a direct services
  invoice is still a «Factura»). Applied in this slice to the kit screens of
  a sale (order, voucher, customer: controllers/fichas.py); the refusals of
  the guard already say «comprobante». The number is not touched.
- «Venta sin registrar» and «Ajustar saldo» are not offered for new cases
  (owner, 30/11): their buttons leave the views and their actions refuse.
  The documents already made, their lists and the balances stay as they are.
"""
from odoo import api, models
from odoo.exceptions import UserError

from .venta_flexible import venta_flexible_on

# longest first: the article and the gender go with the word
VOCES = (("su propia factura", "su propio comprobante"), ("una factura", "un comprobante"),
         ("Las facturas", "Los comprobantes"), ("las facturas", "los comprobantes"),
         ("La factura", "El comprobante"), ("la factura", "el comprobante"),
         ("Facturas", "Comprobantes"), ("facturas", "comprobantes"),
         ("Factura", "Comprobante"), ("factura", "comprobante"))
CASOS_NUEVOS = ("«%s» ya no se usa para casos nuevos: la venta se carga con «Nueva venta» en "
                "su fecha real, o se corrige con «Volver a borrador» (Editar venta).")


def rotular(env, texto):
    """A 129.60 text about the voucher of a sale, as the flag says."""
    if venta_flexible_on(env):
        for antes, ahora in VOCES:
            texto = texto.replace(antes, ahora)
    return texto


class AccountMoveTexto(models.Model):
    _inherit = "account.move"

    def _distri_tipo(self):
        """What this customer document is called."""
        self.ensure_one()
        if self.move_type == "out_refund":
            return "Nota de crédito"
        return rotular(self.env, "Factura") if self._distri_factura_circuito() else "Factura"


class VentaFlexibleOculto(models.AbstractModel):
    """Buttons that are not offered with the flag ON."""
    _name = "distri.venta.flexible.oculto"
    _description = "Botones que no se ofrecen con venta flexible"
    _distri_ocultos = ()

    @api.model
    def _get_view_cache_key(self, view_id=None, view_type="form", **options):
        return super()._get_view_cache_key(view_id, view_type, **options) + (
            venta_flexible_on(self.env),)

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if venta_flexible_on(self.env):
            for name in self._distri_ocultos:
                for node in arch.xpath("//button[@name='%s']" % name):
                    node.getparent().remove(node)
        return arch, view

    def _distri_caso_nuevo(self, nombre):
        if venta_flexible_on(self.env):
            raise UserError(CASOS_NUEVOS % nombre)


class ResPartnerOculto(models.Model):
    _name = "res.partner"
    _inherit = ["res.partner", "distri.venta.flexible.oculto"]
    _distri_ocultos = ("action_distri_balance_adjustment",)

    def action_distri_balance_adjustment(self):
        self._distri_caso_nuevo("Ajustar saldo")
        return super().action_distri_balance_adjustment()


class DistriBalanceReviewOculto(models.Model):
    _name = "distri.balance.review"
    _inherit = ["distri.balance.review", "distri.venta.flexible.oculto"]
    _distri_ocultos = ("action_balance_adjustment", "action_unrecorded_sale")


class DistriBalanceReviewLineOculto(models.Model):
    _name = "distri.balance.review.line"
    _inherit = ["distri.balance.review.line", "distri.venta.flexible.oculto"]
    _distri_ocultos = ("action_unrecorded_sale",)

    def action_unrecorded_sale(self):
        self._distri_caso_nuevo("Venta sin registrar")
        return super().action_unrecorded_sale()


class DistriMpCollectionOculto(models.Model):
    _name = "distri.mp.collection"
    _inherit = ["distri.mp.collection", "distri.venta.flexible.oculto"]
    _distri_ocultos = ("action_unrecorded_sale",)

    def action_unrecorded_sale(self):
        self._distri_caso_nuevo("Venta sin registrar")
        return super().action_unrecorded_sale()
