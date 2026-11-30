"""19.0.1.129.71 (owner): where the unit price of a sale line came from, and
the lines grouped by it on the remito and on the sale screens.

sale.order.line.distri_origen_precio is «general», «especial» or
«distribuidora». It is resolved like Odoo prices the line: the rule of the
order's list for the product, and while that rule is «based on» another list
(the combination lists and the base chain Sarandí N -> May cigarrillos ->
May general -> General, Especial -> General), the rule of that list, down to
the list whose own rule matched (origen_de_lista):

- «General» (or no rule at all: the product's sales price, the General
  price) -> general;
- «Especial» -> especial;
- Sarandí Lista 2/3/4, May cigarrillos, May general and any other hidden
  list (_distri_es_oculta: the «Revendedor NN» lists, «Cigarrillos a
  presupuestar») -> distribuidora; any other visible list -> general.
- A «lista 3/4» product (models/lista_personal.py: its own sales price, no
  rule) -> distribuidora.

It is stored when Odoo prices the line (same triggers as price_unit:
product, unit, quantity) and recomputed when the order is repriced
(_recompute_prices: «Actualizar precios», the «Nueva venta» list chooser).
A price typed by hand (administración in «Nueva venta», the venta-flexible
edit) keeps the origin of the list price it replaced (owner's question:
«general only if the list gave General, otherwise the computed origin» -
both cases are the same rule: the origin is always the list's), and the
lines «Actualizar precios» leaves alone (typed, invoiced) keep theirs.

Orders of before 129.71 have no value (the column is created empty by
migrations/19.0.1.129.71, no recompute of the history): _distri_origen
resolves them best-effort on read from the order's list as it is now,
never writing; a line that still has none means no grouping.

The grouping (agrupar_por_origen) is shown only when a sale mixes origins:
«Lista distribuidora», «Lista especial», «Lista general», in that order,
each with its subtotal. The remito shows it to whoever prints it (it is the
customer's document); the screens only to gerencia, administración and
sistemas (ve_lista_oculta), since the hidden lists are secret to sellers,
packers and drivers.
"""
from odoo import api, fields, models

ORIGENES = [("distribuidora", "Lista distribuidora"), ("especial", "Lista especial"),
            ("general", "Lista general")]
TITULO_ORIGEN = dict(ORIGENES)
SELECCION_ORIGEN = [("general", "General"), ("especial", "Especial"),
                    ("distribuidora", "Distribuidora")]
# «based on» hops followed at most (Odoo forbids cycles; the deepest chain
# today is combination -> Sarandí N -> May cigarrillos -> May general -> General)
MAX_SALTOS = 10


def origen_de_lista(lista):
    """The origin of a price given by an own rule of `lista`."""
    lista = lista.sudo()
    if not lista or lista.distri_clave == "general":
        return "general"
    if lista.distri_clave == "especial":
        return "especial"
    return "distribuidora" if lista._distri_es_oculta() else "general"


def agrupar_por_origen(items, origen=None, monto=None):
    """[{"origen", "titulo", "items", "subtotal"}] in ORIGENES order, or None
    when the items share one origin, are empty or any has none (no
    grouping: the list as before)."""
    origen = origen or (lambda item: item.get("origen"))
    monto = monto or (lambda item: item.get("subtotal") or 0.0)
    claves = [origen(item) for item in items]
    if not claves or not all(c in TITULO_ORIGEN for c in claves) or len(set(claves)) < 2:
        return None
    grupos = []
    for clave, titulo in ORIGENES:
        suyos = [item for item, c in zip(items, claves) if c == clave]
        if suyos:
            grupos.append({"origen": clave, "titulo": titulo, "items": suyos,
                           "subtotal": sum(monto(item) for item in suyos)})
    return grupos


def lineas_de_factura(move, ve_listas):
    """19.0.1.129.73: (lines, groups) of an invoice or credit note for the
    shared template views/fichas.xml ficha_lineas (/facturas/<id> and the
    voucher of «Cuentas»). The groups (money already as text) only for who
    sees the hidden lists (`ve_listas`), from the origin of each line's sale
    line; a line without one means no grouping."""
    from .agilpedido_wa import cantidad_texto
    from .reparto import _money
    lines = []
    for line in move.sudo().invoice_line_ids:
        if line.display_type in ("line_section", "line_note"):
            lines.append({"section": line.name or ""})
            continue
        if line.display_type != "product":
            continue
        sale_line = line.sale_line_ids[:1]
        lines.append({
            "section": "",
            "name": line.product_id.display_name or line.name or "",
            "q": cantidad_texto(line.quantity),
            "unidad": line.product_uom_id.name or "",
            "precio": _money(line.price_unit),
            "sub": _money(line.price_subtotal),
            "monto": line.price_subtotal,
            "origen": sale_line._distri_origen() if ve_listas and sale_line else False,
        })
    grupos = ve_listas and all(not l["section"] for l in lines) and agrupar_por_origen(
        lines, monto=lambda l: l["monto"])
    return lines, [dict(g, subtotal=_money(g["subtotal"])) for g in grupos or ()]


def origenes_en_lote(env, lista, plantillas, factor_de):
    """{template id: origin} of catalog rows priced with `lista`, in batch
    (as controllers/main.py _precios_en_lote: one call per unit factor).
    `factor_de(template)` is the factor of its unit of sale."""
    resultado, por_factor = {}, {}
    for plantilla in plantillas:
        if plantilla.distri_lista_personal:
            resultado[plantilla.id] = "distribuidora"
        elif plantilla.product_variant_id:
            por_factor.setdefault(factor_de(plantilla) or 1.0, []).append(plantilla)
    for factor, grupo in por_factor.items():
        variantes = env["product.product"].browse([p.product_variant_id.id for p in grupo])
        mapa = lista._distri_origenes(variantes, quantity=factor)
        for plantilla in grupo:
            resultado[plantilla.id] = mapa.get(plantilla.product_variant_id.id, "general")
    return resultado


class ProductPricelistOrigen(models.Model):
    _inherit = "product.pricelist"

    def _distri_origenes(self, products, quantity=1.0, **kwargs):
        """{product id: origin} of `products` priced with this list (at most
        one; none = the sales price, General). kwargs as _compute_price_rule
        (uom, date, currency); one rule lookup per list of the chain."""
        Item = self.env["product.pricelist.item"].sudo()
        kwargs.pop("compute_price", None)
        resultado = {}
        pendientes = [(self.sudo()[:1], products)]
        for _salto in range(MAX_SALTOS):
            siguientes = {}
            for lista, prods in pendientes:
                if not lista:
                    resultado.update({p.id: "general" for p in prods})
                    continue
                reglas = lista._compute_price_rule(prods, quantity, compute_price=False, **kwargs)
                for product in prods:
                    regla = Item.browse(reglas[product.id][1])
                    if regla.base == "pricelist" and regla.base_pricelist_id:
                        base = regla.base_pricelist_id
                        siguientes[base] = siguientes.get(base, product.browse()) | product
                    else:
                        resultado[product.id] = origen_de_lista(lista) if regla else "general"
            # the base lists price in their own currency, as Odoo does
            kwargs.pop("currency", None)
            pendientes = list(siguientes.items())
            if not pendientes:
                break
        for _lista, prods in pendientes:  # deeper than MAX_SALTOS: never today
            resultado.update({p.id: "general" for p in prods if p.id not in resultado})
        return resultado


class SaleOrderLineOrigen(models.Model):
    _inherit = "sale.order.line"

    distri_origen_precio = fields.Selection(
        SELECCION_ORIGEN, string="Origen del precio", compute="_compute_distri_origen_precio",
        store=True, readonly=True, copy=False,
        help="La lista de la que salió el precio: General, Especial o una de distribuidoras "
             "(Sarandí, May cigarrillos, May general u otra lista oculta). Un precio puesto a "
             "mano conserva el origen del precio de lista que reemplazó.")

    # the triggers of price_unit (sale.order.line._compute_price_unit)
    @api.depends("product_id", "product_uom_id", "product_uom_qty")
    def _compute_distri_origen_precio(self):
        forzar = self.env.context.get("force_price_recomputation")
        for line in self:
            if line.display_type or not line.product_id:
                line.distri_origen_precio = False
                continue
            # the price stays (typed, invoiced): so does its origin
            if line.distri_origen_precio and not forzar and (
                    line.qty_invoiced > 0 or line._distri_precio_a_mano()):
                continue
            line.distri_origen_precio = line._distri_origen_calculado()

    def _distri_precio_a_mano(self):
        """A price typed over the list's (core's has_manual_price, or
        «Nueva venta»'s flag)."""
        self.ensure_one()
        moneda = self.currency_id or self.company_id.currency_id or self.env.company.currency_id
        return bool(self.distri_precio_manual
                    or moneda.compare_amounts(self.technical_price_unit, self.price_unit))

    def _distri_origen_calculado(self):
        """The origin the order's list gives this line now."""
        self.ensure_one()
        line = self.sudo()
        if not line.product_id or line.display_type:
            return False
        if line.product_id.product_tmpl_id.distri_lista_personal:
            return "distribuidora"
        lista = line.order_id.pricelist_id
        if not lista:
            return "general"
        return lista._distri_origenes(line.product_id, **line._get_pricelist_kwargs()).get(
            line.product_id.id, "general")

    def _distri_origen(self):
        """The stored origin; for a line of before 129.71, the one the order's
        list gives now (best-effort, never written). False: unknown."""
        self.ensure_one()
        return self.sudo().distri_origen_precio or self._distri_origen_calculado()


class SaleOrderOrigen(models.Model):
    _inherit = "sale.order"

    def _recompute_prices(self):
        """«Actualizar precios», the list chooser of «Nueva venta», a customer
        assigned: the repriced lines take the origin of the new price."""
        lineas = self._get_update_prices_lines()
        res = super()._recompute_prices()
        lineas.with_context(force_price_recomputation=True)._compute_distri_origen_precio()
        return res
