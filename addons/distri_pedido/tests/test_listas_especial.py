"""19.0.1.129.70 (owner): the «Especial» list, for customers without a Sarandí
list (models/listas_distri.py).

- «Especial» was a third, standalone category; 19.0.1.129.72 (owner) made it
  the «Precio especial» checkbox, combinable with anything
  (tests/test_listas_especial_tilde.py): «Especial» is General + the
  checkbox. Lookup of the list itself: Especial, General. Hidden like
  the wholesale lists: sellers cannot read it, gerencia and administración
  can; its customers get the hidden-list flag.
- Its prices are derived, never typed: per unit product mapped to a bulk
  («Bulto para Especial», «Unidades del bulto»), the bulk's General price
  (list_price) divided by its units, rounded to whole pesos. A change of the
  bulk price, of the mapping or _asegurar_estructura brings it in sync.
- The mapping is seeded by exact active name (_sembrar_especial), never over
  a mapping already set; no customer is moved to Especial.
- /listas, the cigarette grid (read-only «Especial» column) and the «Nueva
  venta» chooser («Lista asignada», «Categoría») offer it; a seller sees no
  chooser and no list name.
Synthetic data, except the check of the seeded production clone prices,
which is skipped on a database without those products.
"""
import re

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import float_round

from odoo.addons.distri_pedido.models.listas_distri import (
    CIGARRILLOS, CLAVE_POR_CATEGORIA, ESPECIAL, ESPECIAL_OCULTA, NOMBRE_CATEGORIA,
    SEMILLA_ESPECIAL, TIPOS, categoria_de_tipo, tipo_de,
)
from odoo.addons.distri_pedido.tests.test_v129_53_planilla import PlanillaCase

P_MAY = 2700.0
# prices of the production clone (owner, 29/11/2026)
ESPERADO_CLON = {
    "Kiel común 20": 11750.0, "Kiel Box x 20": 11750.0, "Master común x 20": 12950.0,
    "Master Box": 14400.0, "Red Point Común 20": 15100.0, "Red Point Box 20": 16400.0,
    'Red Point ON 20 "Convertible"': 18200.0, "Red Point SIX Convertible 20": 18200.0,
    "Red Point On Duo (Almendras y Mocaccino)": 18200.0,
    "Heineken lata 473 x 24": 59000.0, "Latón Quilmes 710 cc. X 16u.": 46000.0,
    "Latón Schneider 710 x24": 56500.0, "Bulto SKY Cosmic 12 u.": 110000.0,
    "Viñas de Balbo 1125 Ml. X 6": 15300.0, "Vino blanco tetra Viñas Parrales X 12": 16600.0,
    "Vino tinto tetra Viñas Parrales X 12": 16600.0, "Andes 473 x 24u": 41500.0,
    "Andes 710 x 16u.": 42000.0, "Fernet Branca 750 ml. X 12": 189000.0,
    "Barril Heineken 5l.": 40000.0, "Cerveza Corona 710 x 12 u.": 57000.0,
}


class EspecialMixin:

    @classmethod
    def _fixtures(cls):
        env = cls.env
        cls.Listas = env["distri.listas"]
        cls.listas, _hecho = cls.Listas._asegurar_estructura()
        Categ = env["product.category"]
        cig = Categ.search([("name", "=", "CIGARRILLOS y relacionados")], limit=1) or \
            Categ.create({"name": "CIGARRILLOS y relacionados"})
        Tmpl = env["product.template"]
        comun = {"type": "consu", "sale_ok": True, "taxes_id": [Command.clear()]}
        cls.bulto = Tmpl.create(dict(comun, name="Bulto Kiel Prueba ESP x 25", list_price=293750.0))
        cls.kiel = Tmpl.create(dict(comun, name="Kiel Prueba ESP", list_price=12000.0,
                                    categ_id=cig.id, distri_precio_por_lista=True))
        cls.kiel_box = Tmpl.create(dict(comun, name="Kiel Box Prueba ESP", list_price=12000.0,
                                        categ_id=cig.id))
        cls.f = Tmpl.create(dict(comun, name="Actron Prueba ESP", list_price=3400.0))
        cls.p = Tmpl.create(dict(comun, name="Yerba Prueba ESP", list_price=2000.0))
        (cls.kiel | cls.kiel_box).write({"distri_bulto_especial_id": cls.bulto.id,
                                         "distri_unidades_bulto": 25})
        env["product.pricelist.item"].create({
            "pricelist_id": cls.listas["may"].id, "applied_on": "1_product",
            "product_tmpl_id": cls.f.id, "compute_price": "fixed", "fixed_price": P_MAY})

    def _precio(self, lista, plantilla):
        return lista._get_product_price(plantilla.product_variant_id, 1.0)

    def _regla(self, plantilla):
        return self.listas["especial"].item_ids.filtered(
            lambda i: i.product_tmpl_id == plantilla and i.applied_on == "1_product")


@tagged("post_install", "-at_install", "distri_listas_especial")
class TestListasEspecial(EspecialMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._fixtures()

    def test_standalone_category_and_settings(self):
        especial = self.Listas._lista("especial")
        self.assertEqual(especial.name, "Especial")
        self.assertTrue(ESPECIAL_OCULTA)
        self.assertTrue(especial.distri_mayorista and especial._distri_es_oculta())
        # 19.0.1.129.72: General + «Precio especial» is the Especial list itself
        self.assertEqual(CLAVE_POR_CATEGORIA[ESPECIAL], "especial")
        self.assertEqual(NOMBRE_CATEGORIA[ESPECIAL], "Especial")
        self.assertEqual([n for _v, n in TIPOS], ["General", "Distribuidoras"])
        self.assertEqual([n for _v, n in CIGARRILLOS],
                         ["Ninguno", "Sarandí 2 + May cigarrillos",
                          "Sarandí 3 + May cigarrillos", "Sarandí 4 + May cigarrillos"])
        # 129.70's «especial» ignores the wholesale settings; Mayorista +
        # Ninguno + Sí = May general
        self.assertEqual(categoria_de_tipo("especial", "s3", "1"), ESPECIAL)
        self.assertEqual(categoria_de_tipo("general", "s3", "1"), "ninguno_0")
        self.assertEqual(categoria_de_tipo("mayorista", "ninguno", "1"), "ninguno_1")
        self.assertEqual(categoria_de_tipo("mayorista", "s2", "0"), "s2_0")
        self.assertEqual(categoria_de_tipo("", "s2", "0"), "")
        self.assertEqual((tipo_de("especial"), tipo_de("ninguno_0"), tipo_de("ninguno_1"),
                          tipo_de("s4_1"), tipo_de("otra")),
                         ("general", "general", "mayorista", "mayorista", ""))

    def test_derived_price_and_lookup(self):
        especial = self.listas["especial"]
        self.assertEqual(self._regla(self.kiel).fixed_price, 11750.0)
        self.assertEqual(self._regla(self.kiel_box).fixed_price, 11750.0)
        # Especial -> General, never May general
        self.assertEqual(self._precio(especial, self.kiel), 11750.0)
        self.assertEqual(self._precio(especial, self.f), 3400.0)
        self.assertEqual(self._precio(especial, self.p), 2000.0)
        globales = especial.item_ids.filtered(lambda i: i.applied_on == "3_global")
        self.assertEqual(globales.base_pricelist_id, self.listas["general"])
        # the bulk itself is in no Especial rule: General price
        self.assertEqual(self._precio(especial, self.bulto), 293750.0)

    def test_bulk_price_change_keeps_it_in_sync_rounded(self):
        especial = self.listas["especial"]
        self.bulto.list_price = 300013.0          # 12000.52 -> 12001
        self.assertEqual(self._precio(especial, self.kiel), 12001.0)
        self.assertEqual(self._precio(especial, self.kiel_box), 12001.0)
        self.bulto.product_variant_id.lst_price = 300010.0   # 12000.4 -> 12000
        self.assertEqual(self._precio(especial, self.kiel), 12000.0)
        # unmapped: back to General; mapped again: back in Especial
        self.kiel.distri_bulto_especial_id = False
        self.assertFalse(self._regla(self.kiel))
        self.assertEqual(self._precio(especial, self.kiel), 12000.0)
        self.kiel.write({"distri_bulto_especial_id": self.bulto.id, "distri_unidades_bulto": 10})
        self.assertEqual(self._regla(self.kiel).fixed_price, 30001.0)
        # an archived unit leaves the list
        self.kiel_box.active = False
        self.assertFalse(self._regla(self.kiel_box))

    def test_prices_are_not_typed(self):
        regla = self._regla(self.kiel)
        regla.fixed_price = 1.0
        _listas, hecho = self.Listas._asegurar_estructura()
        self.assertTrue(hecho)
        self.assertEqual(regla.fixed_price, 11750.0)
        _listas, hecho = self.Listas._asegurar_estructura()
        self.assertEqual(hecho, [])

    def test_units_must_be_positive(self):
        with self.assertRaises(ValidationError):
            self.kiel.distri_unidades_bulto = 0
        with self.assertRaises(ValidationError):
            self.bulto.write({"distri_bulto_especial_id": self.bulto.id,
                              "distri_unidades_bulto": 25})

    def test_seed_by_exact_active_name_never_over_a_mapping(self):
        Tmpl = self.env["product.template"]
        comun = {"type": "consu", "sale_ok": True}
        bulto = Tmpl.create(dict(comun, name="Bulto Semilla ESP", list_price=100000.0))
        unidad = Tmpl.create(dict(comun, name="Unidad Semilla ESP", list_price=12000.0))
        Tmpl.create(dict(comun, name="Doble Semilla ESP"))
        Tmpl.create(dict(comun, name="Doble Semilla ESP"))
        semilla = (("Bulto Semilla ESP", 10, ("Unidad Semilla ESP", "Doble Semilla ESP",
                                               "Kiel Prueba ESP", "Falta Semilla ESP")),)
        hecho = self.Listas._sembrar_especial(semilla)
        texto = "\n".join(hecho)
        self.assertEqual((unidad.distri_bulto_especial_id, unidad.distri_unidades_bulto),
                         (bulto, 10))
        self.assertEqual(self._regla(unidad).fixed_price, 10000.0)
        self.assertIn("Doble Semilla ESP", texto)
        self.assertIn("Falta Semilla ESP", texto)
        # already mapped by hand: untouched
        self.assertEqual(self.kiel.distri_bulto_especial_id, self.bulto)
        # idempotent: only the two names it cannot map are reported again
        self.assertEqual(self.Listas._sembrar_especial(semilla),
                         [l for l in hecho if l.startswith("Especial:")
                          and "Unidad Semilla ESP" not in l])

    def test_seed_table_and_production_clone(self):
        self.assertEqual(len(SEMILLA_ESPECIAL), 19)
        self.assertEqual(sum(len(u) for _b, _n, u in SEMILLA_ESPECIAL), 21)
        Tmpl = self.env["product.template"]
        unidades = {t.name: t for t in Tmpl.search([("name", "in", list(ESPERADO_CLON))])}
        if len(unidades) != len(ESPERADO_CLON):
            self.skipTest("not the production clone")
        self.Listas._sembrar_especial()
        especial = self.listas["especial"]
        bultos = {u: (b, n) for b, n, nombres in SEMILLA_ESPECIAL for u in nombres}
        for nombre in ESPERADO_CLON:
            # ESPERADO_CLON is the clone of 29/11/2026 and production's prices
            # move: each unit is its bulk's price of today over its units
            bulto, n = bultos[nombre]
            precio = float_round(Tmpl.search([("name", "=", bulto)]).list_price / n,
                                 precision_digits=0)
            self.assertEqual(self._precio(especial, unidades[nombre]), precio, nombre)
        # no customer is moved to Especial
        socios = self.env["res.partner"].with_context(active_test=False).search(
            [("parent_id", "=", False)]).filtered(
            lambda p: p.property_product_pricelist.distri_clave == "especial")
        self.assertFalse(socios)

    def test_category_apply_and_read_back(self):
        cliente = self.env["res.partner"].create({"name": "Kiosco ESP", "company_type": "company"})
        self.Listas._aplicar_categoria(cliente, "especial")
        self.assertEqual(cliente.property_product_pricelist, self.listas["especial"])
        self.assertTrue(cliente.distri_lista_oculta)
        self.assertEqual(self.Listas._categoria(cliente)[0], ESPECIAL)
        self.assertIn("Especial", cliente.message_ids[:1].body)
        # Especial without the hidden flag matches no category
        cliente.distri_lista_oculta = False
        self.assertEqual(self.Listas._categoria(cliente)[0], "revisar")
        filas = self.Listas._leer_csv("id;lista\n%s;Especial\n" % cliente.id)
        self.assertEqual((filas[0]["estado"], filas[0]["categoria"]), ("ok", ESPECIAL))

    def test_only_gerencia_and_administracion_read_especial(self):
        especial = self.listas["especial"]
        regla = self._regla(self.kiel)
        usuarios = {
            grupo: new_test_user(self.env, login="esp_%s" % grupo.split(".")[-1],
                                 groups="base.group_user,%s" % grupo)
            for grupo in ("distri_pedido.grupo_vendedor", "distri_pedido.grupo_armador",
                          "distri_pedido.grupo_reparto", "distri_pedido.grupo_administracion",
                          "distri_pedido.grupo_gerencia")}
        for grupo, usuario in usuarios.items():
            env = self.env(user=usuario)
            ve = grupo in ("distri_pedido.grupo_administracion", "distri_pedido.grupo_gerencia")
            self.assertEqual(bool(env["product.pricelist"].search([("id", "=", especial.id)])), ve,
                             grupo)
            self.assertEqual(bool(env["product.pricelist.item"].search(
                [("id", "=", regla.id)])), ve, grupo)


@tagged("post_install", "-at_install", "distri_listas_especial")
class TestListasEspecialPantalla(EspecialMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._fixtures()
        cls.gonzalo = new_test_user(cls.env, login="gonzalo_esp", name="Gonzalo ESP",
                                    groups="base.group_user,distri_pedido.grupo_listas_accesos")
        cls.cliente = cls.env["res.partner"].create({"name": "Kiosco Pantalla ESP",
                                                     "company_type": "company",
                                                     "customer_rank": 1})

    def test_customer_screen_offers_especial(self):
        self.authenticate("gonzalo_esp", "gonzalo_esp")
        url = "/listas/cliente/%s" % self.cliente.id
        html = self.url_open(url).text
        self.assertIn('name="tipo"', html)
        # 19.0.1.129.72: «Especial» is the «Precio especial» checkbox
        for valor, nombre in (("general", "General"), ("mayorista", "Distribuidoras")):
            self.assertIn('<option value="%s"' % valor, html)
            self.assertIn(nombre, html)
        self.assertIn('name="esp"', html)
        self.assertIn('class="ls-mayorista"', html)
        html = self.url_open(url + "?tipo=especial&cig=s3&mg=1").text
        self.assertIn("Especial", html)
        self.assertNotIn("Sarandí 3 + May general", html)
        token = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)
        res = self.url_open(url, data={"tipo": "especial", "cig": "s3", "mg": "1",
                                       "csrf_token": token})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.cliente.property_product_pricelist, self.listas["especial"])
        self.assertTrue(self.cliente.distri_lista_oculta)
        # Mayorista + Ninguno + Sí = May general
        res = self.url_open(url, data={"tipo": "mayorista", "cig": "ninguno", "mg": "1",
                                       "csrf_token": token})
        self.assertEqual(self.cliente.property_product_pricelist, self.listas["may"])
        res = self.url_open(url, data={"tipo": "general", "cig": "s2", "mg": "1",
                                       "csrf_token": token})
        self.assertEqual(self.cliente.property_product_pricelist, self.listas["general"])
        self.assertFalse(self.cliente.distri_lista_oculta)

    def test_grid_shows_the_read_only_especial_column(self):
        self.authenticate("gonzalo_esp", "gonzalo_esp")
        html = self.url_open("/listas/cigarrillos?todos=1").text
        columnas = re.findall(r'<th scope="col">([^<]*)</th>', html)
        self.assertEqual(columnas[-1], "Especial")
        fila = re.search(r'<tr data-cig="%s">(.*?)</tr>' % self.kiel.id, html, re.S).group(1)
        self.assertIn("$ 11.750", fila)
        self.assertNotIn('name="p_especial_', html)


@tagged("post_install", "-at_install", "distri_listas_especial")
class TestListasEspecialNuevaVenta(PlanillaCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Listas = cls.env["distri.listas"]
        cls.listas, _hecho = Listas._asegurar_estructura()
        cls.env["product.pricelist"].union(*cls.listas.values()).sudo().write(
            {"company_id": False, "currency_id": cls.env.company.currency_id.id})
        cls.bulto = cls.env["product.template"].create({
            "name": "Bulto Planilla ESP", "type": "consu", "list_price": 35000.0})
        cls.p1.write({"distri_bulto_especial_id": cls.bulto.id, "distri_unidades_bulto": 10})

    def test_chooser_offers_especial_and_prices_with_it(self):
        self._flags()
        url = "/nueva-venta/catalogo?cliente_id=%s" % self.cliente.id
        self._login(self.admin)
        data = self.url_open(url).json()
        lv = data["lista_venta"]
        self.assertEqual([o["nombre"] for o in lv["tipos"]], ["General", "Distribuidoras"])
        self.assertEqual((lv["tipo"], lv["asignada"]), ("general", "General"))
        self.assertNotIn("Especial", [o["nombre"] for o in lv["opciones"]])
        data = self.url_open(url + "&lista_tipo=especial&lista_cig=s3&lista_mg=1").json()
        precios = {p["id"]: p["precio"] for p in data["productos"]}
        self.assertEqual(precios[self.p1.id], 3500.0)
        self.assertEqual(data["cliente"]["lista"], "Especial")
        # «La de su ficha»: nothing picked
        data = self.url_open(url + "&lista_tipo=&lista_cig=s3&lista_mg=1").json()
        self.assertEqual({p["id"]: p["precio"] for p in data["productos"]}[self.p1.id], 4000.0)
        # the sale takes it; the customer's record does not change
        order = self._order_of(self._crear("presupuesto", lista_tipo="especial",
                                           renglones=[{"id": self.p1.id, "cantidad": 1}]))
        self.assertEqual(order.pricelist_id, self.listas["especial"])
        self.assertEqual(order.order_line.price_unit, 3500.0)
        self.assertNotEqual(self.cliente.property_product_pricelist, self.listas["especial"])
        for path in ("/nueva-venta", "/nueva-venta/planilla"):
            html = self.url_open(path).text
            self.assertIn('lv-tipo', html, path)
            self.assertIn('lv-asignada', html, path)

    def test_a_seller_sees_no_chooser_nor_list_name(self):
        self._flags()
        self._login(self.vendedor)
        url = "/nueva-venta/catalogo?cliente_id=%s" % self.cliente.id
        data = self.url_open(url + "&lista_tipo=especial").json()
        self.assertIsNone(data["lista_venta"])
        self.assertEqual(data["cliente"]["lista"], "")
        self.assertEqual({p["id"]: p["precio"] for p in data["productos"]}[self.p1.id], 4000.0)
