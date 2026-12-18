"""19.0.1.129.124: products sold as a pack of closed boxes («bultos»).

Some products are one sale unit that holds several closed boxes: «Cerveza
Corona 710 cc. (10 bultos)» is sold by the unit, and each unit is 10 boxes.
The invoice keeps saying «2 x Cerveza Corona 710 cc. (10 bultos)», but the
packer must take 20 boxes: on 17/12 (S01365) a «2» read on /armado became
2 boxes instead of 20.

`product.template.distri_bultos_por_unidad` (N, default 1) says how many
closed boxes one sale unit holds. With N > 1 the packing screen shows the
line in boxes (ordered × N, the name without the pack wording and a chip
«2 packs de 10 · así figura en la factura») and «¿Cuántos bultos hay?»
takes whole packs only. Nothing else changes: orders, invoices, prices and
balances stay in sale units.
"""
import math
import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError

# the pack wording stripped from the name on /armado (case-insensitive):
# «10 bultos …», «10 Pack …», «… (10 bultos)», «… x 10 bultos», «… x 10
# cajas …», «Palet …», «… (1palet)»
_PACK = r"(?:bultos?|packs?|cajas?)"
_LIMPIAR = [
    re.compile(r"^\s*\d+\s*" + _PACK + r"\b\s*", re.IGNORECASE),
    re.compile(r"^\s*palet\b\s*", re.IGNORECASE),
    re.compile(r"\(\s*\d+\s*" + _PACK + r"\s*\)", re.IGNORECASE),
    re.compile(r"\(\s*\d*\s*palets?\s*\)", re.IGNORECASE),
    re.compile(r"\bx\s*\d+\s*" + _PACK + r"\b", re.IGNORECASE),
]
# what is left must still read as a product: a few letters at least
_LETRAS = re.compile(r"[^\W\d_]", re.UNICODE)
MIN_LETRAS = 3


BULTOS_ENTEROS = "Contá packs enteros de %s bultos."


def bultos_a_packs(bultos, factor, pedida):
    """Boxes counted on /armado -> sale units (packs) to store. None when
    they are not whole packs of `factor` boxes; the whole line (`pedida`
    packs × factor) is always accepted."""
    try:
        bultos = float(bultos)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(bultos):
        return None
    if abs(bultos - (pedida or 0.0) * factor) < 1e-6:
        return pedida
    packs = bultos / factor
    if abs(packs - round(packs)) > 1e-6:
        return None
    return float(round(packs))


def nombre_sin_pack(nombre):
    """The product name without the pack wording, for the packing screen.
    Keeps the full name when stripping leaves nothing sensible."""
    nombre = nombre or ""
    limpio = nombre
    for patron in _LIMPIAR:
        limpio = patron.sub(" ", limpio)
    limpio = re.sub(r"\s+", " ", limpio).strip(" -·,")
    if len(_LETRAS.findall(limpio)) < MIN_LETRAS:
        return nombre
    return limpio


class ProductTemplate(models.Model):
    _inherit = "product.template"

    distri_bultos_por_unidad = fields.Integer(
        string="Bultos por unidad", default=1, required=True,
        help="Cuántos bultos cerrados trae una unidad de venta. Con más de 1 "
             "(por ejemplo «Cerveza Corona 710 cc. (10 bultos)»: 10), la pantalla "
             "del armador muestra la cantidad en bultos: 2 unidades pedidas se "
             "ven como 20 bultos. La factura y los precios no cambian.")

    @api.constrains("distri_bultos_por_unidad")
    def _check_distri_bultos_por_unidad(self):
        for plantilla in self:
            if plantilla.distri_bultos_por_unidad < 1:
                raise ValidationError("«Bultos por unidad» tiene que ser 1 o más.")


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _distri_bultos_factor(self):
        """Closed boxes per unit of this line on /armado: the product's
        «Bultos por unidad» when the line is in the product's own unit, else
        1 (a line in another unit is shown as it is)."""
        self.ensure_one()
        plantilla = self.product_id.product_tmpl_id
        if not plantilla or self.display_type or self.product_uom_id != plantilla.uom_id:
            return 1
        return max(plantilla.distri_bultos_por_unidad or 1, 1)

    def _distri_nombre_armado(self):
        """The product name on /armado: without the pack wording for a line
        shown in boxes, as it is otherwise."""
        self.ensure_one()
        nombre = self.product_id.name or ""
        return nombre_sin_pack(nombre) if self._distri_bultos_factor() > 1 else nombre
