"""19.0.1.129.52 (owner, 26/11/2026): price lists and web access of the
customers with a hidden list, managed from «Listas y accesos» (/listas,
controllers/listas.py) by the group «Listas y accesos de distribuidores»
(security/listas.xml: Gonzalo and Ale only).

19.0.1.129.69 (owner, price lists v2). Base lists, each price loaded once:

- «Sarandí Lista 2/3/4» (distri_clave lista2/3/4, the former «Lista 2/3/4»
  records): the Tabacalera Sarandí cigarettes.
- «May cigarrillos» («maycig»): single wholesale price cigarettes, papers,
  filters, rolling tobacco.
- «May general» («may», the former «May farmacia y varios» /
  «Distribuidoras»): pharmacy and misc.
- «General» («general»): public, ir.default.

They chain Sarandí N -> May cigarrillos -> May general -> General (one
global «based on» rule each, BASE_SIGUIENTE): a product without a price in a
customer's lists takes the General price; «Cigarrillos a presupuestar»
(«presupuestar», its 0 rules still kept in sync) is in no chain any more.

A customer has two settings: «Cigarrillos» (Ninguno, Sarandí 2/3/4 + May
cigarrillos) and «May general» (no / sí): 8 categories, each one list
(CLAVE_POR_CATEGORIA): «General», «May general» (the base lists themselves)
and six combination lists «Sarandí N» / «Sarandí N + May general»
(COMBINACIONES). A combination list copies no price: per item of the base
lists it mirrors it has a rule «based on» that base list, plus a global rule
on its next layer, rebuilt by _sincronizar_combinaciones whenever an item of
a base list is added, removed or moved (product.pricelist.item hooks). Odoo
forbids pricelist cycles, so no base list points to a combination. «Otra
lista» is any other hidden list (Revendedor NN). Every hidden category sets
res.partner.distri_lista_oculta: the prices show only to the customer logged
in. Names are never numbered (owner, 29/11/2026).

Every public method checks the group (check_listas), so nobody else can call
it through RPC; private helpers (_*) cannot be called through RPC at all.
Nothing here writes an invoice, a payment or an entry: only price lists, the
partner's list and flag, open (not packed, not invoiced) orders the user opts
in to reprice, and portal users.

19.0.1.129.70 (owner): «Especial» («especial»), a base list based on General
for the customers without a Sarandí list: a third, standalone category (the
customer's first setting «Categoría» is General / Especial / Mayorista; only
Mayorista has the two settings above). Lookup Especial, General; it combines
with nothing. Hidden like the wholesale lists (distri_mayorista on the list,
distri_lista_oculta on its customers) while ESPECIAL_OCULTA is on. Its
prices are derived, never typed: per unit product with a «Bulto para
Especial» and «Unidades del bulto», the bulk's General price (list_price) /
units, rounded to whole pesos (_sincronizar_especial, run on every change of
a bulk price or of the mapping and by _asegurar_estructura).

19.0.1.129.72 (owner, supersedes the standalone category of 129.70): «Precio
especial» is a checkbox of the customer, combinable with anything. Settings:
«Categoría» General / Distribuidoras (Distribuidoras adds «Cigarrillos» and
«May general») plus the checkbox for any category: 16 lists. Lookup Sarandí
N -> May cigarrillos -> May general -> Especial -> General: Especial prices
only what the enabled distribuidora lists do not. General + Especial is the
«Especial» base list itself (its base stays General); the others are
combination lists built like the 129.69 ones, whose next layer is Especial
(«May general + Especial», «Sarandí N + Especial», «Sarandí N + May general
+ Especial»), so «May general» is a mirrored base list too. The category key
of a ticked checkbox ends in "_e" (ESPECIAL = "ninguno_0_e"); 129.70's key
«especial» still reads as General + checkbox (CATEGORIA_ANTERIOR). Its
customers keep their list: _migrar_especial_tilde moves nobody.
"""
import csv
import difflib
import io
import re
import unicodedata

from markupsafe import Markup

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_round

from ..controllers.main import (
    CATEGORIAS_CIGARRILLOS_LISTAS, LISTA_GENERAL, LISTA_OCULTA, LISTA_OCULTA_129_52,
    LISTA_OCULTA_ANTERIOR,
)

GRUPO_LISTAS = "distri_pedido.grupo_listas_accesos"
# assigned by login in migrations/19.0.1.129.52 (never by id)
LOGINS_GRUPO_LISTAS = ("gonzalo", "admin")
MENSAJE_SIN_PERMISO = ("Las listas y los accesos de distribuidores los manejan solo Gonzalo y "
                       "Ale (Sistemas).")

LISTA_2 = "Sarandí Lista 2"
LISTA_MAY_CIGARRILLOS = "May cigarrillos"
# 19.0.1.129.69 (owner, price lists v2). Base lists, each price loaded once:
# «Sarandí Lista 2/3/4» (the Tabacalera Sarandí cigarettes; keys lista2/3/4,
# the same records as «Lista 2/3/4» before), «May cigarrillos» (single
# wholesale price cigarettes, papers, filters, tobacco), «May general»
# (pharmacy and misc, the former «May farmacia y varios») and «General».
# Combination lists (c_*), the customers' lists: see COMBINACIONES.
CLAVES_LISTA = [
    ("general", "General"),
    ("may", "May general"),
    ("lista2", "Sarandí Lista 2"),
    ("lista3", "Sarandí Lista 3"),
    ("lista4", "Sarandí Lista 4"),
    # 19.0.1.129.52, kept for its 0 rules but in no chain since 129.69
    ("presupuestar", "Cigarrillos a presupuestar"),
    ("maycig", LISTA_MAY_CIGARRILLOS),
    ("c_s2_0", "Sarandí 2"),
    ("c_s2_1", "Sarandí 2 + May general"),
    ("c_s3_0", "Sarandí 3"),
    ("c_s3_1", "Sarandí 3 + May general"),
    ("c_s4_0", "Sarandí 4"),
    ("c_s4_1", "Sarandí 4 + May general"),
    # 19.0.1.129.70 (owner): derived prices, see _sincronizar_especial
    ("especial", "Especial"),
    # 19.0.1.129.72 (owner): the «Precio especial» checkbox combined
    ("c_n_1_e", "May general + Especial"),
    ("c_s2_0_e", "Sarandí 2 + Especial"),
    ("c_s2_1_e", "Sarandí 2 + May general + Especial"),
    ("c_s3_0_e", "Sarandí 3 + Especial"),
    ("c_s3_1_e", "Sarandí 3 + May general + Especial"),
    ("c_s4_0_e", "Sarandí 4 + Especial"),
    ("c_s4_1_e", "Sarandí 4 + May general + Especial"),
]
NOMBRE_CLAVE = dict(CLAVES_LISTA)
# names used to find (and create) each list on a database without the key;
# the first one is the current name, the others are renamed to it
NOMBRES_POR_CLAVE = dict({clave: (nombre,) for clave, nombre in CLAVES_LISTA}, **{
    "general": (LISTA_GENERAL,),
    "may": (LISTA_OCULTA, LISTA_OCULTA_129_52, LISTA_OCULTA_ANTERIOR),
    "lista2": (LISTA_2, "Lista 2 + May farmacia"),
    "lista3": ("Sarandí Lista 3", "Lista 3"),
    "lista4": ("Sarandí Lista 4", "Lista 4"),
})
LISTAS_SARANDI = ("lista2", "lista3", "lista4")
# the editable columns of /listas/cigarrillos
LISTAS_CIGARRILLOS = LISTAS_SARANDI + ("maycig",)
# the base lists the combinations mirror (an item there changes the combos);
# 19.0.1.129.72: «May general» too, for the combinations with Especial
LISTAS_BASE = LISTAS_CIGARRILLOS + ("may",)
# Combination lists, built and kept in sync by _sincronizar_combinaciones.
# No price is copied: each combination has, per item of the mirrored base
# list, a rule «based on» that base list (so the price stays loaded once and
# a change there is seen at once), plus one global rule based on the next
# layer. The base lists chain Sarandí N -> May cigarrillos -> May general ->
# General, so the lookup is Sarandí N, May cigarrillos, May general, General.
# Without «May general» the combination mirrors May cigarrillos too and falls
# back to General directly. Odoo refuses pricelist cycles
# (product.pricelist.item._check_pricelist_recursion): no base list ever
# points to a combination.
COMBINACIONES = {
    "c_s2_0": (("lista2", "maycig"), "general"),
    "c_s2_1": (("lista2",), "maycig"),
    "c_s3_0": (("lista3", "maycig"), "general"),
    "c_s3_1": (("lista3",), "maycig"),
    "c_s4_0": (("lista4", "maycig"), "general"),
    "c_s4_1": (("lista4",), "maycig"),
    # 19.0.1.129.72 (owner): with «Precio especial» the next layer is
    # Especial (-> General), so everything above it is mirrored
    "c_n_1_e": (("may",), "especial"),
    "c_s2_0_e": (("lista2", "maycig"), "especial"),
    "c_s2_1_e": (("lista2", "maycig", "may"), "especial"),
    "c_s3_0_e": (("lista3", "maycig"), "especial"),
    "c_s3_1_e": (("lista3", "maycig", "may"), "especial"),
    "c_s4_0_e": (("lista4", "maycig"), "especial"),
    "c_s4_1_e": (("lista4", "maycig", "may"), "especial"),
}
# the global rule of each base list
BASE_SIGUIENTE = {"lista2": "maycig", "lista3": "maycig", "lista4": "maycig",
                  "maycig": "may", "may": "general", "presupuestar": "general",
                  "especial": "general"}
# 19.0.1.129.55 (owner): the key of a plain «May …» product (wholesale
# pharmacy and misc price, no distri_lista_personal) in the «one product per
# cigarette and list» rule of the links. Informational only: no price list
# reads it.
CLAVE_MAY_SUELTO = "may"
# the «May X - lista N» products (models/lista_personal.py) of each list
PERSONAL_POR_CLAVE = {"lista3": "lista_3", "lista4": "lista_4"}

# 19.0.1.129.69: the two settings of a customer. «Cigarrillos» (the Sarandí
# list, which always brings «May cigarrillos» along) and «May general».
CIGARRILLOS = [
    ("ninguno", "Ninguno"),
    ("s2", "Sarandí 2 + May cigarrillos"),
    ("s3", "Sarandí 3 + May cigarrillos"),
    ("s4", "Sarandí 4 + May cigarrillos"),
]
NOMBRE_CIGARRILLOS = dict(CIGARRILLOS)
# category key "<cigarrillos>_<0|1>[_e]" -> list key; 19.0.1.129.72: "_e"
# is the «Precio especial» checkbox
SUFIJO_ESPECIAL = "_e"
CLAVE_POR_CATEGORIA = {
    "ninguno_0": "general", "ninguno_1": "may",
    "s2_0": "c_s2_0", "s2_1": "c_s2_1",
    "s3_0": "c_s3_0", "s3_1": "c_s3_1",
    "s4_0": "c_s4_0", "s4_1": "c_s4_1",
    # General + Precio especial: the «Especial» base list itself
    "ninguno_0_e": "especial", "ninguno_1_e": "c_n_1_e",
    "s2_0_e": "c_s2_0_e", "s2_1_e": "c_s2_1_e",
    "s3_0_e": "c_s3_0_e", "s3_1_e": "c_s3_1_e",
    "s4_0_e": "c_s4_0_e", "s4_1_e": "c_s4_1_e",
}
CATEGORIA_POR_CLAVE = {v: k for k, v in CLAVE_POR_CATEGORIA.items()}
GENERAL = "ninguno_0"
ESPECIAL = "ninguno_0_e"
# 19.0.1.129.72: the category keys of before (a draft, an old link, a form)
CATEGORIA_ANTERIOR = {"especial": ESPECIAL}
# 19.0.1.129.70 (owner): whether «Especial» is a hidden list (prices only for
# the customer logged in, distri_mayorista on the list) like the wholesale
# ones. On (owner, 29/11/2026): only gerencia, administración and system see
# it, never sellers, packers or drivers (security/reglas.xml). The single
# switch: the list flag, the customer flag and _distri_es_oculta.
ESPECIAL_OCULTA = True
# the first setting of a customer: «Categoría». Only «Distribuidoras» shows
# the two wholesale settings («Cigarrillos» and «May general»); 19.0.1.129.72:
# «Especial» is no category any more but the «Precio especial» checkbox.
TIPOS = [("general", "General"), ("mayorista", "Distribuidoras")]
OTRA = "otra"
# plain names, never numbered (owner, 29/11/2026)
CATEGORIAS = [(cat, NOMBRE_CLAVE[clave]) for cat, clave in CLAVE_POR_CATEGORIA.items()]
CATEGORIAS.append((OTRA, "Otra lista"))
NOMBRE_CATEGORIA = dict(CATEGORIAS)
# list and flag that match no category (e.g. General with the hidden flag,
# the way the hidden «May» section was given before 129.52, or a base list)
A_REVISAR = "revisar"
NOMBRE_CATEGORIA[A_REVISAR] = "A revisar"
# 19.0.1.129.88: the /listas filter of the customers whose list nobody
# confirmed (res.partner.distri_lista_estado, models/lista_confirmada.py)
SIN_CONFIRMAR = "sin_confirmar"


def _si(valor):
    return valor in (True, 1, "1", "si", "sí", "on")


def categoria_actual(categoria):
    """19.0.1.129.72: a category key of before (CATEGORIA_ANTERIOR) as it is
    now; any other value as it is."""
    categoria = str(categoria or "")
    return CATEGORIA_ANTERIOR.get(categoria, categoria)


def categoria_de(cigarrillos, may_general, especial=False):
    """The category key of the wholesale settings and (19.0.1.129.72) the
    «Precio especial» checkbox, or "" when they are not valid."""
    cigarrillos = cigarrillos or ""
    if cigarrillos not in NOMBRE_CIGARRILLOS:
        return ""
    return "%s_%s%s" % (cigarrillos, "1" if _si(may_general) else "0",
                        SUFIJO_ESPECIAL if _si(especial) else "")


def categoria_de_tipo(tipo, cigarrillos="", may_general=False, especial=False):
    """19.0.1.129.70: the category key of the settings (Categoría, and for
    Distribuidoras Cigarrillos and May general; 19.0.1.129.72: plus the
    «Precio especial» checkbox for any), or "" when they are not valid.
    Without a Categoría (None) the wholesale settings alone, as before
    129.70; 129.70's Categoría «especial» is General + Precio especial."""
    if tipo == "general":
        return categoria_de("ninguno", False, especial)
    if tipo == "especial":
        return ESPECIAL
    if tipo in ("mayorista", None):
        return categoria_de(cigarrillos, may_general, especial)
    return ""


def tipo_de(categoria):
    """«Categoría» of a category key: general or mayorista ("" for «Otra
    lista» and the like). General with or without Precio especial is
    general."""
    categoria = categoria_actual(categoria)
    if categoria in (GENERAL, ESPECIAL):
        return "general"
    return "mayorista" if categoria in CLAVE_POR_CATEGORIA else ""


def especial_de(categoria):
    """19.0.1.129.72: whether a category key has «Precio especial»."""
    categoria = categoria_actual(categoria)
    return categoria in CLAVE_POR_CATEGORIA and categoria.endswith(SUFIJO_ESPECIAL)


def es_oculta(categoria):
    """Whether a customer of `categoria` gets the hidden-list flag."""
    categoria = categoria_actual(categoria)
    return categoria != GENERAL and (categoria != ESPECIAL or ESPECIAL_OCULTA)


def ajustes_de(categoria):
    """(cigarrillos, may general) of a category key, or ("", False)."""
    categoria = categoria_actual(categoria)
    if categoria not in CLAVE_POR_CATEGORIA:
        return "", False
    if categoria.endswith(SUFIJO_ESPECIAL):
        categoria = categoria[:-len(SUFIJO_ESPECIAL)]
    cigarrillos, _sep, may = categoria.rpartition("_")
    return cigarrillos, may == "1"


# Tabacalera Sarandí cigarettes (owner, 29/11/2026): Kiel, Master, Red Point
# (not the «MIX», single wholesale price) and West. Used only by the 129.69
# migration to split the former Lista 3/4 rules.
ES_SARANDI = re.compile(r"^\s*(kiel|master|west|red\s*point)\b", re.IGNORECASE)
NO_SARANDI = re.compile(r"\bmix\b", re.IGNORECASE)


def es_sarandi(nombre):
    return bool(ES_SARANDI.search(nombre or "") and not NO_SARANDI.search(nombre or ""))


# 19.0.1.129.70 (owner, 29/11/2026): the initial «Especial» mapping, by exact
# active name: (bulk, units per bulk, unit products). Seeded once by
# _sembrar_especial, never over a mapping already set.
SEMILLA_ESPECIAL = (
    ("Bulto kiel x 25 cartones", 25, ("Kiel común 20",)),
    ("Bulto KIEL BOX x 25 cartones", 25, ("Kiel Box x 20",)),
    ("Bulto Master ks x 25 cartones", 25, ("Master común x 20",)),
    ("Bulto MASTER BOX x 25 cartones", 25, ("Master Box",)),
    ("Bulto Red Point ks x 25 cartones", 25, ("Red Point Común 20",)),
    ("Bulto RED POINT BOX x 25 cartones", 25, ("Red Point Box 20",)),
    ("Bulto Red Point On x 25 cartones", 25, ('Red Point ON 20 "Convertible"',
                                              "Red Point SIX Convertible 20",
                                              "Red Point On Duo (Almendras y Mocaccino)")),
    ("10 bultos Heineken lata 473 x 24", 10, ("Heineken lata 473 x 24",)),
    ("10 bultos Latón Quilmes 710 x 16u.", 10, ("Latón Quilmes 710 cc. X 16u.",)),
    ("10 bultos Latón Schneider 710 x 24", 10, ("Latón Schneider 710 x24",)),
    ("10 bultos SKY Cosmic", 10, ("Bulto SKY Cosmic 12 u.",)),
    ("10 bultos Viñas de Balbo 1125 Ml.", 10, ("Viñas de Balbo 1125 Ml. X 6",)),
    ("10 Bultos Viñas Parrales BLANCO x 12u.", 10, ("Vino blanco tetra Viñas Parrales X 12",)),
    ("10 Bultos Viñas Parrales TINTO x 12", 10, ("Vino tinto tetra Viñas Parrales X 12",)),
    ("10 Pack Andes 473 x 24", 10, ("Andes 473 x 24u",)),
    ("10 Pack Andes 710 x 16u.", 10, ("Andes 710 x 16u.",)),
    ("Fernet Branca 750 ml x 10 bultos", 10, ("Fernet Branca 750 ml. X 12",)),
    ("10 Barril Heineken 5 lt.", 10, ("Barril Heineken 5l.",)),
    ("Cerveza Corona 710 cc. (10 bultos)", 10, ("Cerveza Corona 710 x 12 u.",)),
)
# a change of any of these on a unit or a bulk recomputes the Especial items
CAMPOS_ESPECIAL = {"list_price", "distri_bulto_especial_id", "distri_unidades_bulto", "active"}

CSV_MAX_BYTES = 2 * 1024 * 1024
CSV_MAX_FILAS = 5000


def puede_listas(user):
    """Gonzalo and Ale: internal users of the group «Listas y accesos de
    distribuidores». Gerencia or administración alone is not enough."""
    return bool(user) and not user._is_public() and not user.share and user.has_group(GRUPO_LISTAS)


def check_listas(env):
    """Raises AccessError unless the user is in the group. Code running as
    the superuser (migrations, tests' setup) passes; nothing reachable
    through RPC or a route runs as the superuser."""
    if env.su and env.uid == SUPERUSER_ID:
        return
    if not puede_listas(env.user):
        raise AccessError(MENSAJE_SIN_PERMISO)


def plata(monto):
    return "$ " + "{:,.0f}".format(monto or 0).replace(",", ".")


def cuit_digitos(vat):
    """The CUIT of a partner as 11 digits, or "" when the VAT is not one."""
    digitos = re.sub(r"\D", "", vat or "")
    return digitos if len(digitos) == 11 else ""


def _normalizar_texto(texto):
    """Lowercase, no accents, single spaces: to read a category typed in a CSV."""
    texto = unicodedata.normalize("NFKD", (texto or "").lower())
    return " ".join("".join(c for c in texto if not unicodedata.combining(c)).split())


# Words that mean the same cigarette within a brand (owner, 26/11/2026:
# «Milenio Mint» is the GREEN of «May Milenio RED / GREEN 20»)
ALIAS_POR_MARCA = {"milenio": {"mint": "green"}}


def _normalizar(nombre):
    texto = unicodedata.normalize("NFKD", (nombre or "").lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"-\s*lista\s*\d\s*$", " ", texto)
    texto = re.sub(r"^\s*may\s+", " ", texto)
    palabras = [p for p in re.split(r"[^a-z0-9]+", texto)
                if p and p not in ("x", "cigarrillo", "cigarrillos", "de", "u", "un")]
    for marca, alias in ALIAS_POR_MARCA.items():
        if marca in palabras:
            palabras = [alias.get(p, p) for p in palabras]
    return " ".join(palabras)


# 19.0.1.129.52 (owner): papers, filters and rolling tobacco share the
# AgilPedido category with the cigarettes but are not cigarette packs
NO_ES_CIGARRILLO = re.compile(
    r"\b(ocb|filtros?|papel(es|illos?)?|celulosas?|tips|sedas?|tabacos?|boquillas?|"
    r"encendedor(es)?|picadoras?|armadoras?|tubos?)\b", re.IGNORECASE)
# the categories that were «a presupuestar» before the AgilPedido sync moved
# the cigarettes (CIGARRILLOS, Tabaco VAN KIFF)
CATEGORIAS_ANTERIORES = ("CIGARRILLOS", "Tabaco VAN KIFF")


def precio_por_lista_sugerido(nombre, categoria, vinculado=False):
    """Whether a product needs a list price (True: «a presupuestar» without
    one) or takes the General price (False). Papers, filters and rolling
    tobacco by name («OCB», «Papel», «Filtro», «Celulosa», «Tabaco»...), no,
    whatever the category; the old cigarette categories (CIGARRILLOS, Tabaco
    VAN KIFF), a product linked from a «May X - lista N» one or anything else
    in the AgilPedido cigarette category, yes."""
    if NO_ES_CIGARRILLO.search(nombre or ""):
        return False
    return bool(categoria in CATEGORIAS_ANTERIORES or vinculado
                or categoria in CATEGORIAS_CIGARRILLOS_LISTAS)


class ProductPricelistClave(models.Model):
    _inherit = "product.pricelist"

    distri_clave = fields.Selection(
        CLAVES_LISTA, string="Lista del sistema", copy=False, readonly=True, index=True,
        help="Referencia fija de las listas que usa el sistema (General, May farmacia y "
             "varios, Lista 2/3/4): se pueden renombrar sin romper nada.")

    @api.constrains("distri_clave")
    def _check_distri_clave_unica(self):
        for lista in self.filtered("distri_clave"):
            otras = self.with_context(active_test=False).search_count(
                [("distri_clave", "=", lista.distri_clave), ("id", "!=", lista.id)])
            if otras:
                raise UserError("Ya hay otra lista «%s»." % dict(CLAVES_LISTA)[lista.distri_clave])


SOLO_PRECIO = {"fixed_price", "percent_price", "price_discount", "price_surcharge",
               "price_round", "price_min_margin", "price_max_margin", "price_markup"}


class ProductPricelistItemCombinar(models.Model):
    """19.0.1.129.69: an item added, changed or removed in a base list
    (LISTAS_BASE) brings the combination lists along at once
    (distri.listas._sincronizar_combinaciones). Only which products each
    base list prices is mirrored, never a price."""
    _inherit = "product.pricelist.item"

    def _distri_toca_base(self):
        return any(item.applied_on != "3_global"
                   and item.pricelist_id.sudo().distri_clave in LISTAS_BASE for item in self)

    def _distri_combinar(self, tocadas):
        if tocadas and not self.env.context.get("distri_sin_combinar"):
            self.env["distri.listas"].sudo()._sincronizar_combinaciones()

    @api.model_create_multi
    def create(self, vals_list):
        items = super().create(vals_list)
        items._distri_combinar(items._distri_toca_base())
        return items

    def write(self, vals):
        if set(vals) <= SOLO_PRECIO:
            # a price changed, not which products the list has: the
            # combinations read it through their «based on» rule
            return super().write(vals)
        antes = self._distri_toca_base()
        resultado = super().write(vals)
        self._distri_combinar(antes or self._distri_toca_base())
        return resultado

    def unlink(self):
        tocadas = self._distri_toca_base()
        resultado = super().unlink()
        self.env["product.pricelist.item"]._distri_combinar(tocadas)
        return resultado


class ProductTemplateCigarrilloMay(models.Model):
    _inherit = "product.template"

    distri_precio_por_lista = fields.Boolean(
        string="Precio por lista obligatorio", copy=False, index=True,
        help="Con la marca, en las listas ocultas el producto sin precio propio en la lista "
             "del cliente queda «a presupuestar» (los cigarrillos). Sin la marca toma el precio "
             "de la lista General (papel, filtros, tabaco para armar...).")
    # set by hand (grid) or by the migration: the migration never changes it again
    distri_precio_por_lista_fijado = fields.Boolean(copy=False, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "distri_precio_por_lista" not in vals and vals.get("categ_id"):
                categoria = self.env["product.category"].sudo().browse(vals["categ_id"])
                vals["distri_precio_por_lista"] = precio_por_lista_sugerido(
                    vals.get("name"), categoria.name)
        plantillas = super().create(vals_list)
        self.env["distri.listas"]._sincronizar_presupuestar(
            plantillas.filtered("distri_precio_por_lista"))
        return plantillas

    def write(self, vals):
        resultado = super().write(vals)
        if "distri_precio_por_lista" in vals:
            self.env["distri.listas"]._sincronizar_presupuestar(self)
        return resultado

    distri_cigarrillo_ids = fields.Many2many(
        "product.template", "distri_cigarrillo_may_rel", "producto_may_id", "cigarrillo_id",
        string="Cigarrillos de la lista", copy=False,
        help="En un producto «May X - lista 3/4»: los cigarrillos cuyo precio de lista 3/4 es "
             "este (uno, o varios si el producto vale para todos, como «Milenio RED / GREEN»). "
             "Lo usa «Listas y accesos» para «usar precio del producto May». En un producto "
             "«May …» común (sin lista 3/4) solo se muestra en la columna May de la grilla: "
             "no cambia ningún precio.")


class ProductTemplateEspecial(models.Model):
    """19.0.1.129.70 (owner): the «Especial» price of a unit product is
    derived from a bulk product: the bulk's General price (list_price)
    divided by its units, rounded to whole pesos. Kept in sync on every
    change of a bulk price or of the mapping (distri.listas
    ._sincronizar_especial)."""
    _inherit = "product.template"

    distri_bulto_especial_id = fields.Many2one(
        "product.template", string="Bulto para Especial", copy=False, index=True,
        ondelete="set null",
        help="Su precio en la lista Especial es el precio General de este bulto dividido "
             "por las unidades del bulto (redondeado a pesos). Se actualiza solo.")
    distri_unidades_bulto = fields.Integer(string="Unidades del bulto", copy=False)

    @api.constrains("distri_bulto_especial_id", "distri_unidades_bulto")
    def _check_bulto_especial(self):
        for plantilla in self.filtered("distri_bulto_especial_id"):
            if plantilla.distri_bulto_especial_id == plantilla:
                raise ValidationError("Un producto no puede ser su propio bulto para Especial.")
            if plantilla.distri_unidades_bulto < 1:
                raise ValidationError("«%s»: las unidades del bulto tienen que ser 1 o más."
                                      % plantilla.name)

    def _distri_toca_especial(self, vals):
        if not CAMPOS_ESPECIAL & set(vals) or self.env.context.get("distri_sin_especial"):
            return False
        if {"distri_bulto_especial_id", "distri_unidades_bulto"} & set(vals):
            return True  # mapped or unmapped (rare, by hand)
        if "active" in vals and self.sudo().with_context(active_test=False).filtered(
                "distri_bulto_especial_id"):
            return True
        return bool(self.ids) and bool(self.sudo().with_context(active_test=False).search_count(
            [("distri_bulto_especial_id", "in", self.ids)], limit=1))

    @api.model_create_multi
    def create(self, vals_list):
        plantillas = super().create(vals_list)
        if plantillas.filtered("distri_bulto_especial_id") and not self.env.context.get(
                "distri_sin_especial"):
            self.env["distri.listas"].sudo()._sincronizar_especial()
        return plantillas

    def write(self, vals):
        resultado = super().write(vals)
        if self._distri_toca_especial(vals):
            self.env["distri.listas"].sudo()._sincronizar_especial()
        return resultado


class DistriListas(models.AbstractModel):
    _name = "distri.listas"
    _description = "Listas y accesos de distribuidores"

    # ------------------------------------------------------------ lists

    @api.model
    def _lista(self, clave, activas=True):
        Pl = self.env["product.pricelist"].sudo().with_context(active_test=activas)
        return Pl.search([("distri_clave", "=", clave)], limit=1)

    @api.model
    def _buscar_para_clave(self, clave):
        Pl = self.env["product.pricelist"].sudo().with_context(active_test=False)
        return (Pl.search([("distri_clave", "=", clave)], limit=1)
                or Pl.search([("distri_clave", "=", False),
                              ("name", "in", list(NOMBRES_POR_CLAVE[clave]))],
                             order="active desc, id", limit=1))

    @api.model
    def _asegurar_regla_base(self, lista, base):
        """One global rule of `lista` based on `base` (same price). An
        existing global rule based on another list is pointed to `base`."""
        Item = self.env["product.pricelist.item"].sudo()
        globales = lista.item_ids.filtered(lambda i: i.applied_on == "3_global")
        if globales.filtered(lambda i: i.compute_price == "formula" and i.base == "pricelist"
                             and i.base_pricelist_id == base):
            return False
        valores = {"applied_on": "3_global", "compute_price": "formula", "base": "pricelist",
                   "base_pricelist_id": base.id, "price_discount": 0.0, "price_surcharge": 0.0,
                   "price_round": 0.0, "min_quantity": 0.0}
        if globales:
            globales[:1].write(valores)
        else:
            Item.create(dict(valores, pricelist_id=lista.id))
        return True

    @api.model
    def _renombrar(self, lista, nombre):
        """`nombre` in every installed language (name is translatable: a
        plain write would leave the other languages with the old name)."""
        lista.name = nombre
        idiomas = [codigo for codigo, _nombre in self.env["res.lang"].get_installed()]
        lista.update_field_translations("name", {codigo: nombre for codigo in idiomas})

    @api.model
    def _asegurar_estructura(self):
        """Idempotent: the keyed lists and their rules as described in the
        module docstring and COMBINACIONES. Returns {clave: pricelist} and a
        list of what it changed (for the migration log)."""
        env = self.env(su=True)
        Pl = env["product.pricelist"].with_context(active_test=False)
        moneda = env.company.currency_id
        hecho = []
        listas = {}
        for clave, _nombre in CLAVES_LISTA:
            lista = self.sudo()._buscar_para_clave(clave)
            valores = {}
            nombre = NOMBRES_POR_CLAVE[clave][0]
            if not lista:
                lista = Pl.create({"name": nombre, "currency_id": moneda.id,
                                   "selectable": clave == "general", "sequence": 16})
                hecho.append("creada la lista «%s» (id %s)" % (lista.name, lista.id))
            if lista.distri_clave != clave:
                valores["distri_clave"] = clave
            if not lista.active:
                valores["active"] = True
                hecho.append("reactivada la lista «%s» (id %s)" % (lista.name, lista.id))
            if clave == "especial":
                if lista.distri_mayorista != ESPECIAL_OCULTA:
                    valores["distri_mayorista"] = ESPECIAL_OCULTA
            elif clave != "general" and not lista.distri_mayorista:
                valores["distri_mayorista"] = True
            if valores:
                lista.write(valores)
            if lista.name in NOMBRES_POR_CLAVE[clave][1:]:
                hecho.append("«%s» (id %s) renombrada «%s»" % (lista.name, lista.id, nombre))
                self._renombrar(lista, nombre)
            listas[clave] = lista
        # the base chain: Sarandí N -> May cigarrillos -> May general -> General
        for clave, siguiente in BASE_SIGUIENTE.items():
            if self._asegurar_regla_base(listas[clave], listas[siguiente]):
                hecho.append("«%s» basada en «%s»" % (listas[clave].name,
                                                       listas[siguiente].name))
        may = listas["may"]
        # the per-category 0 rules of the first 129.52 builds give way to the
        # per-product ones
        viejas = may.item_ids.filtered(lambda i: i.applied_on == "2_product_category"
                                       and i.compute_price == "fixed" and not i.fixed_price)
        if viejas:
            hecho.append("«%s»: reglas por categoría quitadas (%s)" % (
                may.name, ", ".join(viejas.mapped("categ_id.name"))))
            viejas.unlink()
        n = self._sincronizar_presupuestar(
            env["product.template"].with_context(active_test=False).search(
                [("distri_precio_por_lista", "=", True)]))
        if n:
            hecho.append("«%s»: %s producto(s) a presupuestar" % (listas["presupuestar"].name, n))
        hecho += self._sincronizar_especial(listas["especial"])
        hecho += self._sincronizar_combinaciones(listas)
        return listas, hecho

    @api.model
    def _precio_especial(self, unidad):
        """The derived Especial price of a unit product, or None (no bulk,
        no units or a bulk without a price)."""
        bulto, unidades = unidad.distri_bulto_especial_id, unidad.distri_unidades_bulto
        if not bulto or unidades < 1 or bulto.list_price <= 0:
            return None
        return float_round(bulto.list_price / unidades, precision_digits=0)

    @api.model
    def _sincronizar_especial(self, lista=None):
        """19.0.1.129.70: «Especial» holds one fixed rule per active unit
        product with a bulk (its _precio_especial) and nothing else but its
        global rule (based on General): its prices are derived, never typed.
        No combination list mirrors it. Idempotent; returns what it changed."""
        lista = lista or self._lista("especial")
        if not lista:
            return []
        Item = self.env["product.pricelist.item"].sudo()
        unidades = self.env["product.template"].sudo().with_context(active_test=True).search(
            [("distri_bulto_especial_id", "!=", False)], order="id")
        deseado = {}
        for unidad in unidades:
            precio = self._precio_especial(unidad)
            if precio is not None:
                deseado[unidad.id] = precio
        actuales, sobran = {}, Item.browse()
        for item in Item.search([("pricelist_id", "=", lista.id),
                                 ("applied_on", "!=", "3_global")], order="id"):
            tmpl_id = item.product_tmpl_id.id
            if item.applied_on == "1_product" and tmpl_id in deseado and tmpl_id not in actuales:
                actuales[tmpl_id] = item
            else:
                sobran |= item
        if sobran:
            sobran.unlink()
        crear, cambiadas = [], 0
        for tmpl_id, precio in deseado.items():
            valores = {"compute_price": "fixed", "fixed_price": precio, "min_quantity": 0.0,
                       "date_start": False, "date_end": False}
            item = actuales.get(tmpl_id)
            if not item:
                crear.append(dict(valores, pricelist_id=lista.id, applied_on="1_product",
                                  product_tmpl_id=tmpl_id))
            elif item.compute_price != "fixed" or lista.currency_id.compare_amounts(
                    item.fixed_price, precio) or item.min_quantity or item.date_start \
                    or item.date_end:
                item.write(valores)
                cambiadas += 1
        if crear:
            Item.create(crear)
        hecho = []
        if crear or sobran or cambiadas:
            hecho.append("«%s»: %s precio(s) nuevos, %s actualizados, %s quitados" % (
                lista.name, len(crear), cambiadas, len(sobran)))
        return hecho

    @api.model
    def _sembrar_especial(self, semilla=SEMILLA_ESPECIAL):
        """19.0.1.129.70: maps each unit product of `semilla` to its bulk, by
        exact active name (exactly one each). A unit already mapped is left
        as it is. Idempotent; returns the lines of the report."""
        Tmpl = self.env["product.template"].sudo().with_context(distri_sin_especial=True,
                                                                active_test=True)
        hecho = []

        def unica(nombre, que):
            encontradas = Tmpl.search([("name", "=", nombre)])
            if len(encontradas) != 1:
                hecho.append("Especial: %s «%s»: %s producto(s) activo(s) con ese nombre, sin "
                             "vincular" % (que, nombre, len(encontradas)))
                return None
            return encontradas

        for nombre_bulto, unidades, nombres in semilla:
            bulto = unica(nombre_bulto, "bulto")
            if not bulto:
                continue
            for nombre in nombres:
                unidad = unica(nombre, "producto")
                if not unidad or unidad.distri_bulto_especial_id:
                    continue
                unidad.write({"distri_bulto_especial_id": bulto.id,
                              "distri_unidades_bulto": unidades})
                hecho.append("Especial: «%s» (id %s) = «%s» (id %s) / %s" % (
                    unidad.name, unidad.id, bulto.name, bulto.id, unidades))
        hecho += self._sincronizar_especial()
        return hecho

    @api.model
    def _migrar_especial(self):
        """19.0.1.129.70 (owner), idempotent: the «Especial» lists, the seeded
        mapping and its derived prices. No customer is moved."""
        _listas, hecho = self._asegurar_estructura()
        return hecho + self._sembrar_especial()

    @api.model
    def _migrar_especial_tilde(self):
        """19.0.1.129.72 (owner), idempotent: the combination lists with
        «Precio especial» (_asegurar_estructura) and the report of the
        customers of «Especial»: their category reads now General + Precio
        especial on the same list, so nobody is moved and no price changes.
        Returns the lines of the report."""
        _listas, hecho = self._asegurar_estructura()
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        socios = Partner.search([("parent_id", "=", False)]).filtered(
            lambda p: p.property_product_pricelist.distri_clave == "especial")
        categorias = self._categorias(socios)
        for socio in socios:
            cat = categorias[socio.id][0]
            hecho.append("cliente «%s» (id %s): «Especial» → %s (la misma lista, los mismos "
                         "precios)" % (socio.name, socio.id, "General + Precio especial"
                                       if cat == ESPECIAL else NOMBRE_CATEGORIA[cat]))
        return hecho

    @api.model
    def _sincronizar_combinaciones(self, listas=None):
        """19.0.1.129.69: each combination list (COMBINACIONES) holds one
        rule «based on» a base list per item of the base lists it mirrors
        (the first one wins), and one global rule based on its next layer;
        nothing else. Idempotent; returns what it changed."""
        Item = self.env["product.pricelist.item"].sudo().with_context(distri_sin_combinar=True)
        if listas is None:
            listas = {clave: self._lista(clave) for clave, _n in CLAVES_LISTA}
        hecho = []
        for clave, (bases, siguiente) in COMBINACIONES.items():
            combo = listas.get(clave)
            if not combo or not listas.get(siguiente) or not all(listas.get(b) for b in bases):
                continue
            deseadas = {}
            for base_clave in bases:
                base = listas[base_clave]
                for item in base.item_ids.filtered(lambda i: i.applied_on != "3_global"):
                    llave = (item.applied_on, item.product_tmpl_id.id, item.product_id.id,
                             item.categ_id.id)
                    deseadas.setdefault(llave, base)
            actuales = {}
            sobran = Item.browse()
            for item in combo.item_ids:
                if item.applied_on == "3_global":
                    continue
                llave = (item.applied_on, item.product_tmpl_id.id, item.product_id.id,
                         item.categ_id.id)
                if llave in actuales or llave not in deseadas:
                    sobran |= item
                else:
                    actuales[llave] = item
            if sobran:
                sobran.unlink()
            crear = []
            for llave, base in deseadas.items():
                valores = {"compute_price": "formula", "base": "pricelist",
                           "base_pricelist_id": base.id, "price_discount": 0.0,
                           "price_surcharge": 0.0, "price_round": 0.0, "min_quantity": 0.0,
                           "date_start": False, "date_end": False}
                item = actuales.get(llave)
                if item:
                    if (item.compute_price, item.base, item.base_pricelist_id) != (
                            "formula", "pricelist", base) or item.price_discount \
                            or item.price_surcharge or item.min_quantity \
                            or item.date_start or item.date_end:
                        item.write(valores)
                    continue
                applied_on, tmpl_id, variante_id, categ_id = llave
                crear.append(dict(valores, pricelist_id=combo.id, applied_on=applied_on,
                                  product_tmpl_id=tmpl_id or False,
                                  product_id=variante_id or False, categ_id=categ_id or False))
            if crear:
                Item.create(crear)
            if sobran or crear:
                hecho.append("«%s»: %s regla(s) nuevas, %s quitadas" % (
                    combo.name, len(crear), len(sobran)))
            if self.with_context(distri_sin_combinar=True)._asegurar_regla_base(
                    combo, listas[siguiente]):
                hecho.append("«%s» basada en «%s»" % (combo.name, listas[siguiente].name))
            sobra_global = combo.item_ids.filtered(lambda i: i.applied_on == "3_global")[1:]
            if sobra_global:
                sobra_global.with_context(distri_sin_combinar=True).unlink()
        return hecho

    @api.model
    def _migrar_listas_v2(self):
        """19.0.1.129.69 (owner), idempotent: the price list v2 data.

        1. The single wholesale price items of the former Lista 2/3/4 (every
           rule whose product is not a Tabacalera Sarandí cigarette, es_sarandi)
           move to «May cigarrillos» at the same price; when Lista 3 and 4
           disagree, Lista 3's price wins (reported). A rule on an archived
           product goes to the active product with the same name, when there
           is exactly one.
        2. The customers of Lista 2/3/4 go to «Sarandí N + May general»
           (hidden flag on). «May general» and General customers stay.
        Returns the lines of the report."""
        env = self.env(su=True)
        listas, hecho = self._asegurar_estructura()
        Item = env["product.pricelist.item"]
        Tmpl = env["product.template"].with_context(active_test=False)
        maycig = listas["maycig"]
        moneda = maycig.currency_id
        # 1. single-price items -> May cigarrillos
        precios = {}  # active template -> [(list key, price, rule)]
        reglas_sarandi = Item.browse()
        for clave in ("lista3", "lista4", "lista2"):
            # searched: the list's item_ids leave out archived products
            for item in Item.search([("pricelist_id", "=", listas[clave].id),
                                     ("applied_on", "=", "1_product"),
                                     ("compute_price", "=", "fixed")], order="id"):
                plantilla = item.product_tmpl_id
                activa = plantilla if plantilla.active else self._plantilla_activa(plantilla)
                if activa != plantilla:
                    hecho.append("«%s»: regla de «%s» (id %s, archivado) pasa al producto activo "
                                 "id %s" % (listas[clave].name, plantilla.name, plantilla.id,
                                            activa.id) if activa else
                                 "«%s»: «%s» (id %s) está archivado y no tiene un único producto "
                                 "activo con ese nombre: queda como está" % (
                                     listas[clave].name, plantilla.name, plantilla.id))
                if es_sarandi(plantilla.name):
                    if activa and activa != plantilla and not listas[clave].item_ids.filtered(
                            lambda i, a=activa: i.product_tmpl_id == a):
                        item.product_tmpl_id = activa
                    reglas_sarandi |= item
                    continue
                precios.setdefault(activa or plantilla, []).append((clave, item.fixed_price, item))
        propias = {i.product_tmpl_id: i for i in maycig.item_ids.filtered(
            lambda i: i.applied_on == "1_product")}
        crear = []
        for plantilla, valores in precios.items():
            elegido = valores[0][1]
            distintos = {round(p, 2) for _c, p, _i in valores}
            if len(distintos) > 1:
                hecho.append("«%s» (id %s): precios distintos (%s): queda el de %s, %s" % (
                    plantilla.name, plantilla.id, ", ".join(
                        "%s %s" % (listas[c].name, plata(p)) for c, p, _i in valores),
                    listas[valores[0][0]].name, plata(elegido)))
            if plantilla not in propias:
                crear.append({"pricelist_id": maycig.id, "applied_on": "1_product",
                              "product_tmpl_id": plantilla.id, "compute_price": "fixed",
                              "fixed_price": elegido, "min_quantity": 0.0})
                hecho.append("«%s» (id %s) a «%s» a %s" % (plantilla.name, plantilla.id,
                                                          maycig.name, plata(elegido)))
            elif moneda.compare_amounts(propias[plantilla].fixed_price, elegido):
                hecho.append("«%s» (id %s) ya estaba en «%s» a %s: queda ese precio" % (
                    plantilla.name, plantilla.id, maycig.name,
                    plata(propias[plantilla].fixed_price)))
        if crear:
            Item.create(crear)
        movidas = Item.browse()
        for valores in precios.values():
            for _c, _p, item in valores:
                movidas |= item
        if movidas:
            movidas.unlink()
        hecho += self._sincronizar_combinaciones(listas)
        # 2. customers
        destino = {"lista2": "c_s2_1", "lista3": "c_s3_1", "lista4": "c_s4_1"}
        Partner = env["res.partner"].with_context(active_test=False)
        socios = Partner.search([("parent_id", "=", False)]).filtered(
            lambda p: p.property_product_pricelist.distri_clave in destino)
        for socio in socios:
            antes = socio.property_product_pricelist
            nueva = listas[destino[antes.distri_clave]]
            socio.write({"property_product_pricelist": nueva.id, "distri_lista_oculta": True})
            socio.message_post(body=Markup(
                "<b>Lista cambiada</b> por la actualización de listas de precios: %s → <b>%s</b> "
                "(los mismos precios).") % (antes.name, nueva.name))
            hecho.append("cliente «%s» (id %s): %s → %s" % (socio.name, socio.id, antes.name,
                                                            nueva.name))
        return hecho

    @api.model
    def _plantilla_activa(self, plantilla):
        """The only active template with the same (normalized) name, or an
        empty recordset."""
        Tmpl = self.env["product.template"].sudo()
        nombre = " ".join((plantilla.name or "").lower().split())
        palabras = nombre.split()
        if not palabras:
            return Tmpl.browse()
        candidatas = Tmpl.search([("name", "ilike", palabra) for palabra in palabras])
        candidatas = candidatas.filtered(
            lambda t: " ".join((t.name or "").lower().split()) == nombre)
        return candidatas if len(candidatas) == 1 else Tmpl.browse()

    @api.model
    def _sincronizar_presupuestar(self, plantillas):
        """One 0 rule in «Cigarrillos a presupuestar» per product with
        distri_precio_por_lista, none for the rest of `plantillas`. Returns
        how many rules it created or removed."""
        lista = self._lista("presupuestar")
        if not lista or not plantillas:
            return 0
        Item = self.env["product.pricelist.item"].sudo()
        plantillas = plantillas.sudo().with_context(active_test=False)
        actuales = Item.search([("pricelist_id", "=", lista.id), ("applied_on", "=", "1_product"),
                                ("product_tmpl_id", "in", plantillas.ids)])
        con_regla = set(actuales.mapped("product_tmpl_id").ids)
        crear = [p for p in plantillas if p.distri_precio_por_lista and p.id not in con_regla]
        sobran = actuales.filtered(lambda i: not i.product_tmpl_id.distri_precio_por_lista)
        if crear:
            Item.create([{"pricelist_id": lista.id, "applied_on": "1_product",
                          "product_tmpl_id": p.id, "compute_price": "fixed",
                          "fixed_price": 0.0, "min_quantity": 0.0} for p in crear])
        sobran.unlink()
        return len(crear) + len(sobran)

    @api.model
    def _marcar_precio_por_lista(self):
        """For the migration: sets distri_precio_por_lista on the products of
        the cigarette categories (and those linked from a «May X - lista N»
        product) that nobody fixed yet (precio_por_lista_sugerido), and marks
        them fixed. Idempotent; never touches a value set by hand. Returns
        {True: templates, False: templates} changed."""
        Tmpl = self.env["product.template"].sudo().with_context(active_test=False)
        vinculados = Tmpl.search([("distri_lista_personal", "!=", False)]).mapped(
            "distri_cigarrillo_ids")
        candidatos = Tmpl.search([
            ("distri_lista_personal", "=", False), ("distri_precio_por_lista_fijado", "=", False),
            "|", ("categ_id.name", "in", list(CATEGORIAS_CIGARRILLOS_LISTAS)),
            ("id", "in", vinculados.ids)])
        cambios = {True: Tmpl.browse(), False: Tmpl.browse()}
        for plantilla in candidatos:
            valor = precio_por_lista_sugerido(plantilla.name, plantilla.categ_id.name,
                                              plantilla in vinculados)
            cambios[valor] |= plantilla
        for valor, plantillas in cambios.items():
            if plantillas:
                plantillas.write({"distri_precio_por_lista": valor,
                                  "distri_precio_por_lista_fijado": True})
        return cambios

    @api.model
    def _guardar_obligatorio(self, cambios):
        """The grid's toggle: {template id: bool}. Fixed by hand from then on."""
        check_listas(self.env)
        validos = set(self._cigarrillos().ids)
        Tmpl = self.env["product.template"].sudo()
        hechos = []
        for tmpl_id, valor in cambios.items():
            if tmpl_id not in validos:
                raise UserError("Ese producto no es de la grilla de cigarrillos.")
            plantilla = Tmpl.browse(tmpl_id)
            if plantilla.distri_precio_por_lista != bool(valor):
                hechos.append("%s: sin precio de lista → %s" % (
                    plantilla.name, "a presupuestar" if valor else "precio General"))
            plantilla.write({"distri_precio_por_lista": bool(valor),
                             "distri_precio_por_lista_fijado": True})
        lista = self._lista("presupuestar")
        if hechos and lista:
            lista.message_post(body=Markup("Cambiado por %s:<br/>%s") % (
                self.env.user.name, Markup("<br/>").join(hechos)))
        return len(hechos)

    @api.model
    def _listas_otra(self):
        """The hidden lists a gerente may pick for «Otra lista»: active, hidden
        (Revendedor NN and the like), not one of the keyed ones."""
        Pl = self.env["product.pricelist"].sudo()
        return Pl.search([("distri_clave", "=", False)]).filtered(
            lambda l: l._distri_es_oculta()).sorted(lambda l: (l.name or "", l.id))

    # ------------------------------------------------------- categories

    @api.model
    def _socio(self, socio):
        """The customer's company in this env (the caller's user), sudo."""
        return self.env["res.partner"].sudo().browse(socio.id).commercial_partner_id

    @api.model
    def _categoria(self, socio):
        """(category key, price list) of a customer, from its list and flag."""
        return self._categorias(socio)[socio.id]

    @api.model
    def _categorias(self, socios):
        """19.0.1.129.59.1 (#5): {partner id: (category key, price list)} for
        a whole recordset, keyed by the partners passed (a contact takes its
        company's). One search of the General list and one pricelist read
        for all of them, instead of one of each per customer."""
        socios = self.env["res.partner"].sudo().browse(socios.ids)
        comerciales = socios.commercial_partner_id
        Pricelist = self.env["product.pricelist"].sudo()
        listas = Pricelist._get_partner_pricelist_multi(comerciales.ids)
        general = self._lista("general")
        return {socio.id: self._categoria_de(
                    socio.commercial_partner_id,
                    listas.get(socio.commercial_partner_id.id) or Pricelist, general)
                for socio in socios}

    @api.model
    def _categoria_de(self, socio, lista, general):
        """The category of `socio` (a company) with `lista`, its price list."""
        if not socio.distri_lista_oculta:
            es_general = not lista or lista == general or (
                not general and lista.name == LISTA_GENERAL)
            if not es_general and not ESPECIAL_OCULTA and lista.distri_clave == "especial":
                return ESPECIAL, lista
            return (GENERAL if es_general else A_REVISAR), lista
        if lista.distri_clave == "especial" and not ESPECIAL_OCULTA:
            return A_REVISAR, lista
        clave = lista.distri_clave
        if clave in CATEGORIA_POR_CLAVE and clave != "general":
            return CATEGORIA_POR_CLAVE[clave], lista
        if not clave and lista and lista._distri_es_oculta():
            return OTRA, lista
        # a base list (Sarandí Lista N, May cigarrillos...) is no customer's list
        return A_REVISAR, lista

    @api.model
    def _lista_destino(self, categoria, lista_id=None):
        categoria = categoria_actual(categoria)
        if categoria not in CLAVE_POR_CATEGORIA and categoria != OTRA:
            raise UserError("Elegí la categoría (y si es Distribuidoras, los cigarrillos y si "
                            "lleva May general).")
        if categoria != OTRA:
            lista = self._lista(CLAVE_POR_CATEGORIA[categoria])
            if not lista:
                raise UserError("Falta la lista «%s»: hay que actualizar el sistema."
                                % NOMBRE_CATEGORIA[categoria])
            return lista
        try:
            lista = self._listas_otra().filtered(lambda l: l.id == int(lista_id or 0))
        except (TypeError, ValueError):
            lista = None
        if not lista:
            raise UserError("Para «Otra lista» elegí una de las listas ocultas.")
        return lista

    @api.model
    def _pedidos_abiertos(self, socio):
        """The customer's orders whose prices may still change: not
        cancelled, not locked, not taken by the packer, no invoice."""
        socio = self._socio(socio)
        pedidos = self.env["sale.order"].sudo().search([
            ("partner_id", "child_of", socio.id), ("state", "in", ("draft", "sent", "sale")),
            ("distri_armado", "=", "pendiente"), ("locked", "=", False)], order="date_order, id")
        return pedidos.filtered(lambda p: not p.invoice_ids.filtered(
            lambda m: m.state != "cancel"))

    @api.model
    def _total_con_lista(self, pedido, lista):
        """About what the order would cost (untaxed) with `lista`."""
        total = 0.0
        for linea in pedido.order_line.filtered(lambda l: not l.display_type and l.product_id):
            plantilla = linea.product_id.product_tmpl_id
            if plantilla.distri_lista_personal:
                total += linea.price_subtotal
                continue
            precio = lista._get_product_price(linea.product_id, linea.product_uom_qty or 1.0,
                                              uom=linea.product_uom_id)
            total += precio * linea.product_uom_qty
        return total

    @api.model
    def _vista_previa(self, socio, categoria, lista_id=None):
        check_listas(self.env)
        socio = self._socio(socio)
        categoria = categoria_actual(categoria)
        destino = self._lista_destino(categoria, lista_id)
        cat_antes, lista_antes = self._categoria(socio)
        pedidos = []
        for pedido in self._pedidos_abiertos(socio):
            pedidos.append({
                "id": pedido.id, "nombre": pedido.name,
                "fecha": pedido.date_order and pedido.date_order.strftime("%d/%m/%Y") or "",
                "lista": pedido.pricelist_id.name or "",
                "total": plata(pedido.amount_untaxed),
                "total_nuevo": plata(self._total_con_lista(pedido, destino)),
                "estado": "Confirmado" if pedido.state == "sale" else "Presupuesto",
            })
        oculta = es_oculta(categoria)
        return {
            "categoria_antes": cat_antes, "categoria_antes_nombre": NOMBRE_CATEGORIA[cat_antes],
            "lista_antes": lista_antes.name or "General",
            "categoria": str(categoria), "categoria_nombre": NOMBRE_CATEGORIA[str(categoria)],
            "lista": destino.name, "lista_id": destino.id,
            "oculta_antes": bool(socio.distri_lista_oculta), "oculta": oculta,
            "cambia": lista_antes != destino or bool(socio.distri_lista_oculta) != oculta,
            "pedidos": pedidos,
        }

    @api.model
    def _aplicar_categoria(self, socio, categoria, lista_id=None, pedido_ids=(), origen=""):
        """Sets the customer's list and hidden flag for the category and
        reprices the open orders in `pedido_ids` (opt-in). Posts who, when
        (the message's date) and old → new in the customer's chatter.
        Returns {"cambio": bool, "pedidos": [names]}."""
        check_listas(self.env)
        usuario = self.env.user
        socio = self._socio(socio)
        categoria = categoria_actual(categoria)
        destino = self._lista_destino(categoria, lista_id)
        cat_antes, lista_antes = self._categoria(socio)
        oculta_antes = bool(socio.distri_lista_oculta)
        oculta = es_oculta(categoria)
        cambios = {}
        if lista_antes != destino:
            cambios["property_product_pricelist"] = destino.id
        if oculta_antes != oculta:
            cambios["distri_lista_oculta"] = oculta
        if cambios:
            socio.with_context(distri_lista_sin_marca=True).write(cambios)
        # 19.0.1.129.88: applied by the group, the list is confirmed
        confirmada = socio._distri_lista_marcar(confirmar=puede_listas(usuario),
                                                cambio=bool(cambios), chatter=not cambios)
        abiertos = self._pedidos_abiertos(socio)
        pedido_ids = {int(i) for i in pedido_ids or () if str(i).isdigit()}
        actualizados = []
        for pedido in abiertos.filtered(lambda p: p.id in pedido_ids):
            antes = pedido.amount_total
            lista_pedido = pedido.pricelist_id
            pedido = pedido.with_context(distri_armado=True)
            if lista_pedido != destino:
                pedido.write({"pricelist_id": destino.id})
            pedido._recompute_prices()
            pedido.message_post(body=Markup(
                "Precios actualizados con la lista <b>%s</b> (antes %s) por %s desde «Listas y "
                "accesos»: %s → %s.") % (destino.name, lista_pedido.name or "-", usuario.name,
                                         plata(antes), plata(pedido.amount_total)))
            actualizados.append("%s (%s → %s)" % (pedido.name, plata(antes),
                                                  plata(pedido.amount_total)))
        if cambios or actualizados:
            renglones = []
            if cambios:
                renglones.append(Markup("Categoría: %s → <b>%s</b>") % (
                    NOMBRE_CATEGORIA[cat_antes], NOMBRE_CATEGORIA[str(categoria)]))
                renglones.append(Markup("Lista de precios: %s → <b>%s</b>") % (
                    lista_antes.name or "General", destino.name))
                renglones.append(Markup("Lista oculta: %s → <b>%s</b>") % (
                    "sí" if oculta_antes else "no", "sí" if oculta else "no"))
                if confirmada:
                    renglones.append(Markup("<b>Lista confirmada</b> por %s.") % usuario.name)
            if actualizados:
                renglones.append(Markup("Pedidos con precios actualizados: %s")
                                 % ", ".join(actualizados))
            socio.message_post(body=Markup(
                "<b>Lista cambiada</b> por %s%s.<br/>%s") % (
                usuario.name, (" (%s)" % origen) if origen else "",
                Markup("<br/>").join(renglones)))
        return {"cambio": bool(cambios), "pedidos": actualizados}

    @api.model
    def _confirmar_lista(self, socio):
        """19.0.1.129.88: «Confirmar lista»: keeps the customer's list and
        marks it confirmed by the current user, now (chatter line). Group
        only; a customer on plain General has nothing to confirm. Returns
        whether it confirmed (False: already confirmed by him)."""
        check_listas(self.env)
        socio = self._socio(socio)
        if self._categoria(socio)[0] == GENERAL:
            raise UserError("Este cliente tiene la lista General: no hay nada que confirmar.")
        return bool(socio._distri_lista_marcar(confirmar=puede_listas(self.env.user),
                                               cambio=False))

    @api.model
    def _migrar_lista_preasignada(self):
        """19.0.1.129.88 (owner), idempotent: every active customer of /listas
        whose list is not plain General and has no mark yet becomes
        «preasignada» (the lists the move to the new lists gave them).
        Returns the partners marked."""
        Partner = self.env["res.partner"].sudo()
        socios = Partner.search(self._dominio_clientes()
                                + [("distri_lista_estado", "=", False)], order="name, id")
        categorias = self._categorias(socios)
        socios = socios.filtered(lambda s: categorias[s.id][0] != GENERAL)
        socios.write({"distri_lista_estado": "preasignada"})
        return socios

    @api.model
    def _clientes(self, texto="", categoria=""):
        """Customers for the list of the screen: companies (no contacts of a
        company), not the generic ones, with the category of each."""
        Partner = self.env["res.partner"].sudo()
        dominio = self._dominio_clientes(texto)
        return self._filas_clientes(Partner.search(dominio, order="name, id"), categoria)

    @api.model
    def _dominio_clientes(self, texto=""):
        dominio = [("parent_id", "=", False), ("distri_generic_partner", "=", False),
                   "|", "|", ("customer_rank", ">", 0), ("distri_lista_oculta", "=", True),
                   ("distri_usuario_id", "!=", False)]
        texto = (texto or "").strip()
        if texto:
            dominio += ["|", "|", ("name", "ilike", texto), ("ref", "ilike", texto),
                        ("vat", "ilike", texto)]
        return dominio

    @api.model
    def _filas_clientes(self, socios, categoria=""):
        categorias = self._categorias(socios)
        filas = []
        for socio in socios:
            cat, lista = categorias[socio.id]
            if categoria and cat != categoria:
                continue
            filas.append({"socio": socio, "categoria": cat,
                          "categoria_nombre": NOMBRE_CATEGORIA[cat],
                          "lista": lista.name or "General",
                          "acceso": bool(socio.distri_usuario_id),
                          "estado": socio.distri_lista_estado or ""})
        return filas

    @api.model
    def _sin_confirmar_count(self):
        """19.0.1.129.88: how many customers of /listas wait for «Confirmar»."""
        return self.env["res.partner"].sudo().search_count(
            self._dominio_clientes() + [("distri_lista_estado", "=", "preasignada")])

    @api.model
    def _clientes_pagina(self, texto="", categoria="", limite=200):
        """19.0.1.129.59.1 (#5): (the first `limite` rows, how many there
        are). Without a category filter only the page is read; 19.0.1.129.88:
        «Sin confirmar» (SIN_CONFIRMAR) is a filter of the search."""
        if categoria and categoria != SIN_CONFIRMAR:
            filas = self._clientes(texto, categoria)
            return filas[:limite], len(filas)
        Partner = self.env["res.partner"].sudo()
        dominio = self._dominio_clientes(texto)
        if categoria == SIN_CONFIRMAR:
            dominio += [("distri_lista_estado", "=", "preasignada")]
        socios = Partner.search(dominio, order="name, id", limit=limite)
        return self._filas_clientes(socios), Partner.search_count(dominio)

    # ------------------------------------------------- cigarette prices

    @api.model
    def _cigarrillos(self):
        """The cigarettes of the grid: active, for sale, not a «May X - lista
        N» product. The temporary AgilPedido copies count: while that catalog
        is on (production, 26/11/2026) they are the only cigarettes for sale."""
        return self.env["product.template"].sudo().search([
            ("categ_id.name", "in", list(CATEGORIAS_CIGARRILLOS_LISTAS)), ("sale_ok", "=", True),
            ("distri_lista_personal", "=", False)], order="name, id")

    @api.model
    def _regla_cigarrillo(self, lista, plantilla_ids):
        """{template id: its own fixed rule} in `lista` (any quantity, no dates)."""
        reglas = {}
        for item in lista.sudo().item_ids:
            if (item.applied_on == "1_product" and item.product_tmpl_id.id in plantilla_ids
                    and item.compute_price == "fixed" and (item.min_quantity or 0) <= 1
                    and not item.date_start and not item.date_end):
                reglas.setdefault(item.product_tmpl_id.id, item)
        return reglas

    @api.model
    def _productos_may(self):
        """{(lista_3|lista_4, cigarette id): «May X - lista N» product}. A
        product may stand for several cigarettes (19.0.1.129.52, owner:
        «Milenio RED / GREEN 20» is RED and GREEN)."""
        productos = self.env["product.template"].sudo().search(
            [("distri_lista_personal", "in", ("lista_3", "lista_4")),
             ("distri_cigarrillo_ids", "!=", False)], order="id")
        mapa = {}
        for producto in productos:
            for cig in producto.distri_cigarrillo_ids:
                mapa.setdefault((producto.distri_lista_personal, cig.id), producto)
        return mapa

    @api.model
    def _dominio_may_suelto(self):
        """19.0.1.129.55: a plain «May …» product: active, name starting with
        «May » (any case), not a «May X - lista N» one. Its own sale price is
        the real «May farmacia y varios» price (that list only has a global
        rule)."""
        return [("name", "=ilike", "may %"), ("distri_lista_personal", "=", False)]

    @api.model
    def _es_may_suelto(self, producto):
        producto = producto.sudo()
        return bool(producto.active and not producto.distri_lista_personal
                    and (producto.name or "").lower().startswith("may "))

    @api.model
    def _clave_vinculo(self, producto):
        """The key of the «one product per cigarette» rule: lista_3 / lista_4
        or CLAVE_MAY_SUELTO."""
        return producto.distri_lista_personal or CLAVE_MAY_SUELTO

    @api.model
    def _productos_may_sueltos(self):
        """{cigarette id: plain «May …» product linked to it}. Only shown in
        the «May» column of the grid; no price comes from it."""
        productos = self.env["product.template"].sudo().search(
            self._dominio_may_suelto() + [("distri_cigarrillo_ids", "!=", False)], order="id")
        mapa = {}
        for producto in productos:
            for cig in producto.distri_cigarrillo_ids:
                mapa.setdefault(cig.id, producto)
        return mapa

    @api.model
    def _may_sueltos_para_vincular(self, cigarrillos=None):
        """The plain «May …» products the link screen offers: the linked ones
        plus those whose name (without «May») starts with the first word of a
        cigarette of the grid («May Milenio Red» -> «Milenio …», «May Ocb
        premium» -> «OCB …»). Keeps the screen short: there are many «May …»
        pharmacy products that are no cigarette at all."""
        if cigarrillos is None:
            cigarrillos = self._cigarrillos()
        def marca(nombre):
            palabras = _normalizar(nombre).split()
            return palabras[0] if palabras and not palabras[0].isdigit() else None

        marcas = {marca(c.name) for c in cigarrillos} - {None}
        productos = self.env["product.template"].sudo().search(
            self._dominio_may_suelto(), order="name, id")
        return productos.filtered(lambda p: p.distri_cigarrillo_ids or marca(p.name) in marcas)

    @api.model
    def _grilla(self):
        check_listas(self.env)
        cigarrillos = self._cigarrillos()
        ids = set(cigarrillos.ids)
        listas = {clave: self._lista(clave) for clave in LISTAS_CIGARRILLOS}
        reglas = {clave: self._regla_cigarrillo(lista, ids) if lista else {}
                  for clave, lista in listas.items()}
        # 19.0.1.129.70: read only, derived from the bulk
        especial = self._lista("especial")
        reglas_especial = self._regla_cigarrillo(especial, ids) if especial else {}
        may = self._productos_may()
        may_sueltos = self._productos_may_sueltos()
        filas = []
        for cig in cigarrillos:
            suelto = may_sueltos.get(cig.id)
            fila = {"id": cig.id, "nombre": cig.name, "precio_lista": cig.list_price,
                    "obligatorio": cig.distri_precio_por_lista,
                    "may": ({"id": suelto.id, "nombre": suelto.name, "precio": suelto.list_price}
                            if suelto else None),
                    "especial": (reglas_especial[cig.id].fixed_price
                                 if cig.id in reglas_especial else None)}
            for clave in LISTAS_CIGARRILLOS:
                regla = reglas[clave].get(cig.id)
                fila[clave] = regla.fixed_price if regla else None
                if clave in PERSONAL_POR_CLAVE:
                    producto = may.get((PERSONAL_POR_CLAVE[clave], cig.id))
                    fila["may_" + clave] = ({"id": producto.id, "nombre": producto.name,
                                             "precio": producto.list_price}
                                            if producto else None)
            filas.append(fila)
        return {"filas": filas, "listas": listas}

    @api.model
    def _guardar_precios(self, cambios):
        """cambios: {(clave, template id): price or None}. None (or 0) takes
        the rule away: the product goes back to its fallback («a presupuestar»
        with «Precio por lista obligatorio», else the General price). Returns
        how many rules changed. Logged in each list's chatter."""
        check_listas(self.env)
        validos = set(self._cigarrillos().ids)
        Item = self.env["product.pricelist.item"].sudo()
        Tmpl = self.env["product.template"].sudo()
        hechos = {}
        for (clave, tmpl_id), precio in cambios.items():
            if clave not in LISTAS_CIGARRILLOS or tmpl_id not in validos:
                raise UserError("Ese producto no es un cigarrillo de la grilla.")
            if precio is not None and precio < 0:
                raise UserError("El precio no puede ser negativo.")
            lista = self._lista(clave)
            if not lista:
                raise UserError("Falta la lista «%s»: hay que actualizar el sistema."
                                % dict(CLAVES_LISTA)[clave])
            regla = self._regla_cigarrillo(lista, {tmpl_id}).get(tmpl_id)
            antes = regla.fixed_price if regla else None
            nuevo = precio if precio else None
            if antes == nuevo or (antes is not None and nuevo is not None
                                  and lista.currency_id.compare_amounts(antes, nuevo) == 0):
                continue
            if nuevo is None:
                regla.unlink()
            elif regla:
                regla.fixed_price = nuevo
            else:
                Item.create({"pricelist_id": lista.id, "applied_on": "1_product",
                             "product_tmpl_id": tmpl_id, "compute_price": "fixed",
                             "fixed_price": nuevo, "min_quantity": 0.0})
            hechos.setdefault(lista, []).append("%s: %s → %s" % (
                Tmpl.browse(tmpl_id).name, plata(antes) if antes is not None else "sin precio",
                plata(nuevo) if nuevo is not None else "sin precio"))
        for lista, renglones in hechos.items():
            lista.message_post(body=Markup("Precios de cigarrillos cambiados por %s:<br/>%s") % (
                self.env.user.name, Markup("<br/>").join(renglones)))
        return sum(len(r) for r in hechos.values())

    @api.model
    def _usar_precio_may(self, clave, tmpl_ids=None):
        """«Usar precio del producto May» for one cigarette or (tmpl_ids None)
        all that have a linked «May X - lista N» product."""
        check_listas(self.env)
        if clave not in PERSONAL_POR_CLAVE:
            raise UserError("Solo la lista 3 y la lista 4 tienen productos May.")
        may = self._productos_may()
        cambios = {}
        for cig in self._cigarrillos():
            if tmpl_ids is not None and cig.id not in tmpl_ids:
                continue
            producto = may.get((PERSONAL_POR_CLAVE[clave], cig.id))
            if producto and producto.list_price > 0:
                cambios[(clave, cig.id)] = producto.list_price
        return self._guardar_precios(cambios)

    @api.model
    def _vincular(self, producto_may, cigarrillos):
        """Sets the cigarettes a «May X - lista N» product prices (empty =
        unlinked). One product per cigarette and list: a cigarette taken
        here is unlinked from any other product of the same list.
        19.0.1.129.55: a plain «May …» product (no list 3/4) links too, as
        its own list (CLAVE_MAY_SUELTO); that link only feeds the «May»
        column of the grid and changes no price."""
        check_listas(self.env)
        producto_may = producto_may.sudo()
        cigarrillos = cigarrillos.sudo()
        suelto = self._es_may_suelto(producto_may)
        if not producto_may.distri_lista_personal and not suelto:
            raise UserError("Ese producto no es de la lista 3 ni de la lista 4 ni un "
                            "producto «May …».")
        if cigarrillos - self._cigarrillos():
            raise UserError("Ese producto no es un cigarrillo de la grilla.")
        if producto_may.distri_cigarrillo_ids == cigarrillos:
            return False
        if cigarrillos:
            dominio = (self._dominio_may_suelto() if suelto else
                       [("distri_lista_personal", "=", producto_may.distri_lista_personal)])
            otros = self.env["product.template"].sudo().search(dominio + [
                ("distri_cigarrillo_ids", "in", cigarrillos.ids),
                ("id", "!=", producto_may.id)])
            for otro in otros:
                otro.distri_cigarrillo_ids = [(3, c.id) for c in cigarrillos]
        producto_may.distri_cigarrillo_ids = [(6, 0, cigarrillos.ids)]
        return True

    @api.model
    def _variantes_nombre(self, nombre):
        """The cigarettes a «May X - lista N» name stands for: «May Milenio
        RED / GREEN 20 - lista 3» -> ["milenio red 20", "milenio green 20"];
        a name without «/» -> [itself], normalized."""
        texto = re.sub(r"-\s*lista\s*\d\s*$", " ", nombre or "", flags=re.IGNORECASE)
        partido = re.search(r"(\S+)\s*/\s*(\S+)", texto)
        if not partido:
            return [_normalizar(texto)]
        antes, despues = texto[:partido.start()], texto[partido.end():]
        return [_normalizar("%s %s %s" % (antes, alternativa, despues))
                for alternativa in (partido.group(1), partido.group(2))]

    @api.model
    def _sugerir_vinculos(self):
        """For the migration: links each unlinked «May X - lista N» product
        to its cigarette(s) when the match is clear. A name with «A / B»
        («Milenio RED / GREEN 20») stands for one cigarette per alternative.
        For each one: first the cigarettes whose current Lista 3/4 rule has
        exactly the product's price, the closest name among them; else the
        closest name if it is clearly the best. Idempotent: linked products
        are skipped. Returns [(May product, cigarette)]."""
        Tmpl = self.env["product.template"].sudo().with_context(active_test=False)
        cigarrillos = self._cigarrillos()
        nombres = {c.id: _normalizar(c.name) for c in cigarrillos}
        hechos = []
        for valor, clave in (("lista_3", "lista3"), ("lista_4", "lista4")):
            lista = self._lista(clave, activas=False)
            reglas = self._regla_cigarrillo(lista, set(cigarrillos.ids)) if lista else {}
            usados = set(Tmpl.search([("distri_lista_personal", "=", valor),
                                      ("distri_cigarrillo_ids", "!=", False)]
                                     ).mapped("distri_cigarrillo_ids").ids)
            for producto in Tmpl.search([("distri_lista_personal", "=", valor),
                                         ("distri_cigarrillo_ids", "=", False)], order="id"):
                variantes = self._variantes_nombre(producto.name)
                elegidos = Tmpl.browse()
                for propio in variantes:

                    def parecido(cig, propio=propio):
                        return difflib.SequenceMatcher(None, propio, nombres[cig.id]).ratio()

                    def de_otra_variante(cig, propio=propio):
                        # «RED / GREEN»: the GREEN cigarette is not a rival of RED
                        mio = parecido(cig)
                        return any(difflib.SequenceMatcher(None, otra, nombres[cig.id]).ratio()
                                   > mio for otra in variantes if otra != propio)

                    libres = cigarrillos.filtered(
                        lambda c: c.id not in usados and c not in elegidos
                        and not de_otra_variante(c))
                    por_precio = libres.filtered(
                        lambda c: c.id in reglas and lista.currency_id.compare_amounts(
                            reglas[c.id].fixed_price, producto.list_price) == 0)
                    elegido = None
                    if por_precio:
                        mejor = max(por_precio, key=parecido)
                        if parecido(mejor) >= 0.4:
                            elegido = mejor
                    if not elegido and libres:
                        orden = sorted(libres, key=parecido, reverse=True)
                        primero = parecido(orden[0])
                        segundo = parecido(orden[1]) if len(orden) > 1 else 0.0
                        if primero >= 0.75 and primero - segundo >= 0.1:
                            elegido = orden[0]
                    if elegido:
                        elegidos |= elegido
                if elegidos:
                    producto.distri_cigarrillo_ids = [(6, 0, elegidos.ids)]
                    usados.update(elegidos.ids)
                    hechos += [(producto, cig) for cig in elegidos]
        return hechos

    # --------------------------------------------------------- web access

    @api.model
    def _accesos(self):
        """Customers with the hidden list or a web user: login, last login,
        active, must change the password."""
        check_listas(self.env)
        socios = self.env["res.partner"].sudo().with_context(active_test=False).search(
            [("parent_id", "=", False), "|", ("distri_lista_oculta", "=", True),
             ("distri_usuario_id", "!=", False)], order="name, id")
        filas = []
        socios = socios.filtered("active")
        categorias = self._categorias(socios)
        for socio in socios:
            usuario = socio.distri_usuario_id.sudo().with_context(active_test=False)
            cat, lista = categorias[socio.id]
            filas.append({
                "socio": socio, "categoria": cat, "categoria_nombre": NOMBRE_CATEGORIA[cat],
                "lista": lista.name or "General", "cuit": cuit_digitos(socio.vat),
                "login": usuario.login or "", "activo": bool(usuario) and usuario.active,
                "ultimo": usuario.login_date and usuario.login_date.strftime("%d/%m/%Y %H:%M")
                or "",
                "debe_cambiar": bool(usuario) and usuario.distri_debe_cambiar_clave,
                "tiene_usuario": bool(usuario),
            })
        return filas

    # ----------------------------------------------------- initial load

    @api.model
    def _leer_csv(self, contenido):
        """The rows of an initial-load CSV (partner id, category: its name
        or key, e.g. «Sarandí 3 + May general» / s3_1, or «Otra lista» and
        the list name), checked. Nothing is written."""
        check_listas(self.env)
        if isinstance(contenido, str):
            contenido = contenido.encode("utf-8")
        if not contenido:
            raise UserError("El archivo está vacío.")
        if len(contenido) > CSV_MAX_BYTES:
            raise UserError("El archivo es muy grande (máximo 2 MB).")
        try:
            texto = contenido.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = contenido.decode("latin-1")
        primera = texto.splitlines()[0] if texto.splitlines() else ""
        separador = max((";", ",", "\t"), key=primera.count)
        lectores = list(csv.reader(io.StringIO(texto), delimiter=separador))
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        otras = {l.name.strip().lower(): l for l in self._listas_otra()}
        por_texto = {}
        for cat, nombre in CATEGORIAS:
            por_texto[cat] = cat
            por_texto[_normalizar_texto(nombre)] = cat
        vistos = set()
        filas = []
        for n, columnas in enumerate(lectores, start=1):
            columnas = [c.strip() for c in columnas]
            if not any(columnas):
                continue
            if n == 1 and columnas and not columnas[0].isdigit():
                continue  # header
            if len(filas) >= CSV_MAX_FILAS:
                raise UserError("Demasiadas filas (máximo %s)." % CSV_MAX_FILAS)
            fila = {"linea": n, "id": columnas[0] if columnas else "",
                    "categoria": columnas[1] if len(columnas) > 1 else "",
                    "lista_nombre": columnas[2] if len(columnas) > 2 else "",
                    "estado": "error", "mensaje": "", "avisos": [], "socio": None,
                    "antes": "", "despues": "", "lista_id": False, "pedidos": 0}
            filas.append(fila)
            if not fila["id"].isdigit():
                fila["mensaje"] = "El id del cliente no es un número."
                continue
            socio = Partner.browse(int(fila["id"])).exists()
            if not socio or socio.distri_generic_partner:
                fila["mensaje"] = "Cliente desconocido."
                continue
            if socio.parent_id:
                fila["mensaje"] = ("Es un contacto de %s: usá el id de la empresa (%s)."
                                   % (socio.parent_id.name, socio.commercial_partner_id.id))
                continue
            if not socio.active:
                fila["mensaje"] = "El cliente está archivado."
                continue
            fila["socio"] = socio
            if socio.id in vistos:
                fila["mensaje"] = "El cliente está repetido en el archivo."
                continue
            vistos.add(socio.id)
            categoria = por_texto.get(fila["categoria"]) or por_texto.get(
                _normalizar_texto(fila["categoria"]))
            if not categoria:
                fila["mensaje"] = ("Categoría inválida «%s»: escribí una de estas: %s."
                                   % (fila["categoria"], ", ".join(n for _c, n in CATEGORIAS)))
                continue
            fila["categoria"] = categoria
            if categoria == OTRA:
                lista = otras.get(fila["lista_nombre"].lower())
                if not lista:
                    fila["mensaje"] = ("Lista desconocida «%s»: para «Otra lista» escribí el "
                                       "nombre de una lista oculta (por ejemplo Revendedor 01)."
                                       % fila["lista_nombre"])
                    continue
                fila["lista_id"] = lista.id
            elif fila["lista_nombre"]:
                fila["avisos"].append("La lista «%s» se ignora: solo cuenta para «Otra lista»."
                                      % fila["lista_nombre"])
            destino = self._lista_destino(categoria, fila["lista_id"])
            cat_antes, lista_antes = self._categoria(socio)
            fila["antes"] = "%s · %s" % (NOMBRE_CATEGORIA[cat_antes], lista_antes.name or "General")
            fila["despues"] = "%s · %s" % (NOMBRE_CATEGORIA[categoria], destino.name)
            oculta = es_oculta(categoria)
            if lista_antes == destino and bool(socio.distri_lista_oculta) == oculta:
                fila["estado"] = "igual"
                fila["mensaje"] = "Sin cambios."
            else:
                fila["estado"] = "ok"
            cuit = cuit_digitos(socio.vat)
            if oculta and not socio.distri_usuario_id and cuit:
                conflicto = socio._distri_conflicto_cuit(cuit)
                if conflicto:
                    fila["avisos"].append(conflicto + " No se le va a poder crear el acceso web "
                                          "con el CUIT.")
            pedidos = len(self._pedidos_abiertos(socio))
            fila["pedidos"] = pedidos
            if pedidos and fila["estado"] == "ok":
                fila["avisos"].append(
                    "%s pedido(s) abierto(s): la carga no les cambia el precio; para "
                    "actualizarlos, cambiá la lista desde «Clientes»." % pedidos)
        return filas

    @api.model
    def _aplicar_csv(self, contenido):
        """Applies the valid rows that change something. Idempotent: a
        second run finds every row «Sin cambios». Returns (applied, rows)."""
        check_listas(self.env)
        filas = self._leer_csv(contenido)
        aplicadas = 0
        for fila in filas:
            if fila["estado"] == "igual" and fila["socio"]._distri_lista_marcar(
                    confirmar=puede_listas(self.env.user), cambio=False):
                # 19.0.1.129.88: the same list, stated by the group: confirmed
                fila["mensaje"] = "Sin cambios: lista confirmada."
            if fila["estado"] != "ok":
                continue
            self._aplicar_categoria(fila["socio"], fila["categoria"], fila["lista_id"],
                                    origen="carga inicial")
            aplicadas += 1
        return aplicadas, filas

