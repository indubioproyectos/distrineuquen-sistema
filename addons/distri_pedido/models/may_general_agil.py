"""19.0.1.129.91 (owner, option A, 30/11/2026): «May general» fed from the
AgilPedido «May …» rows.

AgilPedido has no price lists: the wholesale price is a row of its own whose
name starts with «May » («May Actron 400 x 10» = «Actron 400 x 10» at the
wholesale price). At the end of every catalog sync (catalogo_agil.py
_distri_aplicar) each visible «May X» row whose base row «X» is visible too
(same name once «May » is dropped, compared without accents, case or
punctuation; AgilPedido ids carry no codigo, so the name is the only key)
gives the temporary product of «X» one fixed rule in «May general» at the
«May X» price.

The sync owns the «May general» rules on temporary AgilPedido products only:
it creates, updates and removes them. Rules on archived products (the legacy
rules of the products the temporary catalog replaced) price nothing, so they
are removed and logged. Any other rule (a regular product, a category) is
never touched. A «May» row without exactly one base row is listed in the
run's detail, with the closest base name when there is one. General prices,
orders and invoices are never touched.
"""
import difflib
import logging
import re

from odoo import api, models

from .importar_pedido import PREFIJO_MAYORISTA, normalizar

_logger = logging.getLogger(__name__)

# how close a base name must be to be suggested for an unmatched «May» row
PARECIDO_MINIMO = 0.8
# spacing around a number never changes the product: «x 10» = «x10», «500 mg»
# = «500mg»; nor does a units word after a count: «x 30 u» = «x 30»
ESPACIO_NUMERO = re.compile(r"(?<=\d) (?=[a-z])|(?<=[a-z]) (?=\d)")
UNIDADES = re.compile(r"(?<=\d)(?:u|un|unid|unidad|unidades)\b")


def llave_may(nombre):
    """The comparison key of a row name, «May » prefix dropped: accents, case,
    punctuation and spacing around numbers aside."""
    llave = normalizar(PREFIJO_MAYORISTA.sub("", nombre or ""))
    return UNIDADES.sub("", ESPACIO_NUMERO.sub("", llave)).strip()


def _plata(monto):
    return "{:,.2f}".format(monto or 0).replace(",", "X").replace(".", ",").replace("X", ".")


def emparejar_may(filas):
    """({base agil_id: «May» row}, [unmatched description]) for the rows of a
    feed (agil_tienda.filas_agil). A «May X» row matches the only non-«May»
    row whose key (llave_may) equals X's; two base rows with that name, or a
    second «May» row for the same base, are reported, never guessed."""
    bases = {}
    for fila in filas:
        if not PREFIJO_MAYORISTA.match(fila["nombre"]):
            bases.setdefault(llave_may(fila["nombre"]), []).append(fila)
    pares, sin_base = {}, []
    for fila in filas:
        if not PREFIJO_MAYORISTA.match(fila["nombre"]):
            continue
        llave = llave_may(fila["nombre"])
        candidatas = bases.get(llave, [])
        if len(candidatas) == 1 and candidatas[0]["agil_id"] not in pares:
            pares[candidatas[0]["agil_id"]] = fila
            continue
        if len(candidatas) > 1:
            motivo = "hay %s productos con ese nombre" % len(candidatas)
        elif candidatas:
            motivo = "otro «May» ya usa «%s»" % candidatas[0]["nombre"]
        else:
            parecido = difflib.get_close_matches(llave, list(bases), n=1,
                                                 cutoff=PARECIDO_MINIMO)
            motivo = ("¿es «%s»? (el nombre no es igual)" % bases[parecido[0]][0]["nombre"]
                      if parecido else "no hay producto sin «May» con ese nombre")
        sin_base.append("%s: %s" % (fila["nombre"], motivo))
    return pares, sin_base


class AgilSincronizacionMayGeneral(models.Model):
    _inherit = "distri.agil.sincronizacion"

    @api.model
    def _distri_may_general(self, filas, detalle):
        """Idempotent: «May general» rules of the temporary products as the
        visible «May» rows say. Fills detalle["may_general"] (changes) and
        detalle["may_sin_base"]; returns whether a rule was created or
        removed (the combination lists then re-sync once)."""
        Listas = self.env["distri.listas"].sudo()
        may = Listas._lista("may")
        if not may:
            return False
        pares, sin_base = emparejar_may(filas)
        detalle["may_sin_base"] += sin_base
        Tmpl = self.env["product.template"].sudo().with_context(active_test=False)
        plantillas = {t.distri_agil_id: t for t in Tmpl.search([
            ("distri_agil_temporal", "=", True), ("distri_agil_id", "in", list(pares))])}
        deseado = {plantillas[agil_id].id: (plantillas[agil_id], fila)
                   for agil_id, fila in pares.items() if agil_id in plantillas}

        Item = self.env["product.pricelist.item"].sudo().with_context(
            active_test=False, distri_sin_combinar=True)
        items = Item.search([("pricelist_id", "=", may.id), ("applied_on", "!=", "3_global")])
        moneda = may.currency_id
        quitar, legado, actuales = Item.browse(), Item.browse(), {}
        for item in items:
            plantilla = item.product_tmpl_id or item.product_id.product_tmpl_id
            if not plantilla:
                continue  # a category rule: never ours
            if plantilla.distri_agil_temporal:
                if (item.applied_on == "1_product" and plantilla.id in deseado
                        and plantilla.id not in actuales):
                    actuales[plantilla.id] = item
                else:
                    quitar |= item
                    detalle["may_general"].append("%s: quitado de «May general»" % plantilla.name)
            elif not plantilla.active or (item.product_id and not item.product_id.active):
                legado |= item

        crear = []
        for tmpl_id, (plantilla, fila) in deseado.items():
            valores = {"compute_price": "fixed", "fixed_price": fila["precio"],
                       "min_quantity": 0.0, "date_start": False, "date_end": False}
            item = actuales.get(tmpl_id)
            if not item:
                crear.append(dict(valores, pricelist_id=may.id, applied_on="1_product",
                                  product_tmpl_id=tmpl_id))
                detalle["may_general"].append("%s: $ %s (nuevo)" % (
                    plantilla.name, _plata(fila["precio"])))
            elif (item.compute_price != "fixed" or item.min_quantity or item.date_start
                  or item.date_end or moneda.compare_amounts(item.fixed_price, fila["precio"])):
                detalle["may_general"].append("%s: $ %s → $ %s" % (
                    plantilla.name, _plata(item.fixed_price), _plata(fila["precio"])))
                item.write(valores)
        if legado:
            _logger.info("May general: %s rules on archived products removed (ids %s)",
                         len(legado), legado.ids)
            detalle["may_general"].append(
                "%s regla(s) viejas sobre productos archivados quitadas" % len(legado))
        (quitar | legado).unlink()
        if crear:
            Item.create(crear)
        if quitar or legado or crear:
            Listas._sincronizar_combinaciones()
            return True
        return False


class DistriListasMayGeneral(models.AbstractModel):
    _inherit = "distri.listas"

    @api.model
    def _may_general_filas(self):
        """The «May general» rules fed from AgilPedido, for a read-only view:
        [{producto, precio_general, precio_may, agil_id}] by product name."""
        may = self._lista("may")
        if not may:
            return []
        items = self.env["product.pricelist.item"].sudo().search([
            ("pricelist_id", "=", may.id), ("applied_on", "=", "1_product"),
            ("compute_price", "=", "fixed"), ("product_tmpl_id.distri_agil_temporal", "=", True)])
        filas = [{"producto": item.product_tmpl_id.name,
                  "precio_general": item.product_tmpl_id.list_price,
                  "precio_may": item.fixed_price,
                  "agil_id": item.product_tmpl_id.distri_agil_id} for item in items]
        return sorted(filas, key=lambda f: (normalizar(f["producto"]), f["agil_id"] or ""))
