"""19.0.1.129.69 (owner, price lists v2): base lists loaded once, the 8
customer lists, the migration, «Listas y accesos» and «Nueva venta»
(models/listas_distri.py, controllers/listas.py, controllers/nueva_venta.py).

- Base lists «Sarandí Lista 2/3/4», «May cigarrillos», «May general» and
  «General»; the customer lists «General», «May general», «Sarandí N» and
  «Sarandí N + May general» look a price up in Sarandí N, May cigarrillos,
  May general (when on) and General, in that order; a cigarette in none of
  them takes the General price, never «a presupuestar».
- The combination lists copy no price: a price or a product changed in a base
  list is seen at once.
- The migration moves the single-price rules of Lista 2/3/4 to «May
  cigarrillos» (Lista 3's price on disagreement, an archived product to its
  active namesake) and the Lista 2/3/4 customers to «Sarandí N + May general».
- /listas shows the two settings, never a numbered name.
- «Nueva venta»: administración picks the list of one sale; nobody else.
Synthetic data only.
"""
import re

from odoo import Command
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.distri_pedido.models.listas_distri import (
    A_REVISAR, CATEGORIAS, CLAVE_POR_CATEGORIA, GENERAL, NOMBRE_CATEGORIA, OTRA, es_sarandi,
)
from odoo.addons.distri_pedido.tests.test_v129_53_planilla import PlanillaCase

NOMBRES = {
    "ninguno_0": "General", "ninguno_1": "May general",
    "s2_0": "Sarandí 2", "s2_1": "Sarandí 2 + May general",
    "s3_0": "Sarandí 3", "s3_1": "Sarandí 3 + May general",
    "s4_0": "Sarandí 4", "s4_1": "Sarandí 4 + May general",
}
P_S = {"lista2": 14000.0, "lista3": 14500.0, "lista4": 14645.0}
P_B = 8580.0      # «May cigarrillos»
P_F = 2700.0      # «May general»
OPTION_TEXT = re.compile(r"<option[^>]*>\s*([^<]*)<", re.IGNORECASE)


class ListasV2Mixin:

    @classmethod
    def _fixtures(cls):
        env = cls.env
        cls.Listas = env["distri.listas"]
        cls.listas, _hecho = cls.Listas._asegurar_estructura()
        Categ = env["product.category"]
        cig = Categ.search([("name", "=", "CIGARRILLOS y relacionados")], limit=1) or \
            Categ.create({"name": "CIGARRILLOS y relacionados"})
        varios = Categ.search([("name", "=", "Varios")], limit=1) or Categ.create({"name": "Varios"})
        Tmpl = env["product.template"]
        comun = {"type": "consu", "sale_ok": True, "taxes_id": [Command.clear()]}
        cls.s = Tmpl.create(dict(comun, name="Red Point Prueba LV2", list_price=15400.0,
                                 categ_id=cig.id, distri_precio_por_lista=True))
        cls.b = Tmpl.create(dict(comun, name="Bold Prueba LV2", list_price=9000.0,
                                 categ_id=cig.id, distri_precio_por_lista=True))
        cls.x = Tmpl.create(dict(comun, name="Golden Prueba LV2", list_price=9300.0,
                                 categ_id=cig.id, distri_precio_por_lista=True))
        cls.f = Tmpl.create(dict(comun, name="Actron Prueba LV2", list_price=3400.0,
                                 categ_id=varios.id))
        cls.p = Tmpl.create(dict(comun, name="Yerba Prueba LV2", list_price=2000.0,
                                 categ_id=varios.id))
        for clave, precio in P_S.items():
            cls._regla(cls.listas[clave], cls.s, precio)
        cls._regla(cls.listas["maycig"], cls.b, P_B)
        cls._regla(cls.listas["may"], cls.f, P_F)

    @classmethod
    def _regla(cls, lista, plantilla, precio):
        return cls.env["product.pricelist.item"].create({
            "pricelist_id": lista.id, "applied_on": "1_product", "product_tmpl_id": plantilla.id,
            "compute_price": "fixed", "fixed_price": precio})

    def _lista_de(self, categoria):
        return self.Listas._lista(CLAVE_POR_CATEGORIA[categoria])

    def _precio(self, lista, plantilla):
        return lista._get_product_price(plantilla.product_variant_id, 1.0)


@tagged("post_install", "-at_install", "distri_listas_v2")
class TestListasV2(ListasV2Mixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._fixtures()
        Partner = cls.env["res.partner"]
        cls.cliente = Partner.create({"name": "Kiosco Prueba LV2", "company_type": "company"})
        cls.revendedor = cls.env["product.pricelist"].create({
            "name": "Revendedor Prueba LV2", "distri_mayorista": True,
            "currency_id": cls.env.company.currency_id.id})

    def test_names_never_numbered_and_lists_exist(self):
        for categoria, nombre in NOMBRES.items():
            self.assertEqual(NOMBRE_CATEGORIA[categoria], nombre)
            lista = self._lista_de(categoria)
            self.assertTrue(lista, categoria)
            self.assertEqual(lista.name, nombre)
        for clave, nombre in (("lista2", "Sarandí Lista 2"), ("lista3", "Sarandí Lista 3"),
                              ("lista4", "Sarandí Lista 4"), ("maycig", "May cigarrillos"),
                              ("may", "May general"), ("general", "General")):
            self.assertEqual(self.listas[clave].name, nombre)
        for _clave, nombre in CATEGORIAS:
            self.assertFalse(nombre[:1].isdigit(), nombre)
        for categoria in NOMBRES:
            if categoria != GENERAL:
                lista = self._lista_de(categoria)
                self.assertTrue(lista.distri_mayorista and lista._distri_es_oculta(), categoria)
        # 19.0.1.129.72: each one with and without «Precio especial»
        self.assertEqual(len([c for c in CLAVE_POR_CATEGORIA]), 16)

    def test_prices_per_customer_list(self):
        general = {"s": 15400.0, "b": 9000.0, "x": 9300.0, "f": 3400.0, "p": 2000.0}
        esperado = {
            "ninguno_0": general,
            # a cigarette without a price in his lists: General, not 0
            "ninguno_1": dict(general, f=P_F),
        }
        for n in ("2", "3", "4"):
            con = dict(general, s=P_S["lista" + n], b=P_B)
            esperado["s%s_0" % n] = con
            esperado["s%s_1" % n] = dict(con, f=P_F)
        for categoria, precios in esperado.items():
            lista = self._lista_de(categoria)
            for campo, precio in precios.items():
                self.assertEqual(self._precio(lista, getattr(self, campo)), precio,
                                 "%s / %s" % (NOMBRES[categoria], campo))

    def test_combinations_follow_the_base_lists_without_copying_prices(self):
        combo, sin_may = self._lista_de("s3_1"), self._lista_de("s3_0")
        regla = combo.item_ids.filtered(lambda i: i.product_tmpl_id == self.s)
        self.assertEqual((regla.compute_price, regla.base, regla.base_pricelist_id),
                         ("formula", "pricelist", self.listas["lista3"]))
        self.assertFalse(regla.fixed_price)
        # a price changed in the base list is seen at once
        base = self.listas["lista3"].item_ids.filtered(lambda i: i.product_tmpl_id == self.s)
        base.fixed_price = 15000.0
        self.assertEqual(self._precio(combo, self.s), 15000.0)
        self.assertEqual(self._precio(sin_may, self.s), 15000.0)
        # Sarandí wins over May cigarrillos
        self._regla(self.listas["maycig"], self.s, 13000.0)
        self.assertEqual(self._precio(combo, self.s), 15000.0)
        # taken out of Sarandí 3: May cigarrillos, then General
        base.unlink()
        self.assertEqual(self._precio(combo, self.s), 13000.0)
        self.assertEqual(self._precio(sin_may, self.s), 13000.0)
        self.listas["maycig"].item_ids.filtered(lambda i: i.product_tmpl_id == self.s).unlink()
        self.assertEqual(self._precio(combo, self.s), 15400.0)
        self.assertFalse(combo.item_ids.filtered(lambda i: i.product_tmpl_id == self.s))
        # a new product in a base list reaches the combinations
        self._regla(self.listas["lista3"], self.p, 1500.0)
        self.assertEqual(self._precio(combo, self.p), 1500.0)
        self.assertEqual(self._precio(self._lista_de("s4_1"), self.p), 2000.0)

    def test_structure_idempotent(self):
        _listas, hecho = self.Listas._asegurar_estructura()
        self.assertEqual(hecho, [])

    def test_old_orders_on_a_sarandi_list_keep_their_prices(self):
        """An open order of the former «Lista 3» (same record) still finds
        the single-price items, now in «May cigarrillos»."""
        lista3 = self.listas["lista3"]
        self.assertEqual(self._precio(lista3, self.b), P_B)
        self.assertEqual(self._precio(lista3, self.f), P_F)
        self.assertEqual(self._precio(lista3, self.x), 9300.0)

    def test_categories_apply_and_read_back(self):
        Listas = self.Listas
        self.assertEqual(Listas._categoria(self.cliente)[0], GENERAL)
        Listas._aplicar_categoria(self.cliente, "s3_1")
        self.assertEqual(self.cliente.property_product_pricelist, self._lista_de("s3_1"))
        self.assertTrue(self.cliente.distri_lista_oculta)
        self.assertEqual(Listas._categoria(self.cliente)[0], "s3_1")
        mensaje = self.cliente.message_ids[:1].body
        self.assertIn("Sarandí 3 + May general", mensaje)
        self.assertNotRegex(mensaje, r"Categoría: \d")
        Listas._aplicar_categoria(self.cliente, "ninguno_1")
        self.assertEqual(self.cliente.property_product_pricelist, self.listas["may"])
        Listas._aplicar_categoria(self.cliente, OTRA, self.revendedor.id)
        self.assertEqual(Listas._categoria(self.cliente)[0], OTRA)
        Listas._aplicar_categoria(self.cliente, GENERAL)
        self.assertFalse(self.cliente.distri_lista_oculta)
        # a base list given by hand is no customer list
        self.cliente.write({"property_product_pricelist": self.listas["lista3"].id,
                            "distri_lista_oculta": True})
        self.assertEqual(Listas._categoria(self.cliente)[0], A_REVISAR)

    def test_csv_reads_the_plain_names(self):
        otro = self.env["res.partner"].create({"name": "Otro Prueba LV2", "company_type": "company"})
        tercero = self.env["res.partner"].create({"name": "Tercero Prueba LV2",
                                                  "company_type": "company"})
        cuarto = self.env["res.partner"].create({"name": "Cuarto Prueba LV2",
                                                 "company_type": "company"})
        contenido = "\n".join([
            "id;lista;nombre",
            "%s;Sarandí 3 + May general;" % self.cliente.id,
            "%s;s2_0;" % otro.id,
            "%s;Otra lista;%s" % (tercero.id, self.revendedor.name),
            "%s;4;" % cuarto.id,
        ])
        filas = self.Listas._leer_csv(contenido)
        self.assertEqual([f["estado"] for f in filas], ["ok", "ok", "ok", "error"])
        self.assertEqual([f["categoria"] for f in filas[:3]], ["s3_1", "s2_0", OTRA])
        aplicadas, _filas = self.Listas._aplicar_csv(contenido)
        self.assertEqual(aplicadas, 3)
        self.assertEqual(otro.property_product_pricelist, self._lista_de("s2_0"))

    def test_es_sarandi(self):
        for nombre in ("Kiel común 20", "Master Box", "Red Point Común 20", "West Box 20",
                       "RED POINT SIX 10", "Red Point On Duo (Almendras y Mocaccino)"):
            self.assertTrue(es_sarandi(nombre), nombre)
        for nombre in ("Red Point Box 20 MIX", "Bold 20.", "Milenio Mint", "OCB Premium",
                       "Van Kiff Natural 5  x 30 g.", "Bulto KIEL BOX x 25 cartones"):
            self.assertFalse(es_sarandi(nombre), nombre)

    def test_migration_moves_rules_and_customers_same_prices(self):
        env = self.env
        Tmpl = env["product.template"]
        lista3, lista4, maycig = (self.listas["lista3"], self.listas["lista4"],
                                  self.listas["maycig"])
        comun = {"type": "consu", "sale_ok": True}
        kiel = Tmpl.create(dict(comun, name="Kiel Prueba LV2", list_price=12000.0))
        corona = Tmpl.create(dict(comun, name="Corona Prueba LV2", list_price=12300.0))
        vieja = Tmpl.create(dict(comun, name="Mill Prueba LV2", list_price=13200.0))
        mill = Tmpl.create(dict(comun, name="Mill  Prueba LV2", list_price=13200.0))
        vieja.active = False
        self._regla(lista3, kiel, 11280.0)
        self._regla(lista4, kiel, 11392.0)
        self._regla(lista3, corona, 11400.0)
        self._regla(lista4, corona, 11500.0)
        self._regla(lista3, vieja, 12480.0)
        Partner = env["res.partner"]
        base = {"company_type": "company", "distri_lista_oculta": True}
        c3 = Partner.create(dict(base, name="C3 Prueba LV2", property_product_pricelist=lista3.id))
        c4 = Partner.create(dict(base, name="C4 Prueba LV2", property_product_pricelist=lista4.id))
        cm = Partner.create(dict(base, name="CM Prueba LV2",
                                 property_product_pricelist=self.listas["may"].id))
        cg = Partner.create({"name": "CG Prueba LV2", "company_type": "company"})
        hecho = self.Listas._migrar_listas_v2()
        texto = "\n".join(hecho)
        # rules
        self.assertEqual(maycig.item_ids.filtered(lambda i: i.product_tmpl_id == corona).fixed_price,
                         11400.0, "Lista 3's price on disagreement")
        self.assertIn("Corona Prueba LV2", texto)
        self.assertIn("precios distintos", texto)
        self.assertEqual(maycig.item_ids.filtered(lambda i: i.product_tmpl_id == mill).fixed_price,
                         12480.0, "the archived product's rule goes to the active one")
        self.assertIn("archivado", texto)
        for lista in (lista3, lista4):
            self.assertFalse(lista.item_ids.filtered(lambda i: i.product_tmpl_id in corona | vieja))
        self.assertEqual(lista3.item_ids.filtered(lambda i: i.product_tmpl_id == kiel).fixed_price,
                         11280.0)
        # customers
        self.assertEqual(c3.property_product_pricelist, self._lista_de("s3_1"))
        self.assertEqual(c4.property_product_pricelist, self._lista_de("s4_1"))
        self.assertEqual(cm.property_product_pricelist, self.listas["may"])
        self.assertEqual(cg.property_product_pricelist, self.listas["general"])
        self.assertTrue(c3.distri_lista_oculta and c4.distri_lista_oculta)
        precios = {
            c3: {kiel: 11280.0, corona: 11400.0, mill: 12480.0, self.s: P_S["lista3"],
                 self.b: P_B, self.f: P_F, self.x: 9300.0},
            c4: {kiel: 11392.0, corona: 11400.0, self.s: P_S["lista4"], self.f: P_F},
            # former May farmacia: the Sarandí cigarettes now at General
            cm: {kiel: 12000.0, self.s: 15400.0, self.b: 9000.0, self.f: P_F, self.p: 2000.0},
            cg: {kiel: 12000.0, corona: 12300.0, self.s: 15400.0, self.f: 3400.0},
        }
        for socio, tabla in precios.items():
            for plantilla, precio in tabla.items():
                self.assertEqual(self._precio(socio.property_product_pricelist, plantilla), precio,
                                 "%s / %s" % (socio.name, plantilla.name))
        # idempotent
        segunda = self.Listas._migrar_listas_v2()
        self.assertFalse([l for l in segunda if "cliente" in l or "a «May cigarrillos»" in l],
                         segunda)


@tagged("post_install", "-at_install", "distri_listas_v2")
class TestListasV2Pantalla(ListasV2Mixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._fixtures()
        cls.gonzalo = new_test_user(cls.env, login="gonzalo_lv2", name="Gonzalo LV2",
                                    groups="base.group_user,distri_pedido.grupo_listas_accesos")
        cls.cliente = cls.env["res.partner"].create({"name": "Kiosco Pantalla LV2",
                                                     "company_type": "company",
                                                     "customer_rank": 1})

    def _sin_numeros(self, html, url):
        textos = [t.strip() for t in OPTION_TEXT.findall(html)]
        self.assertTrue(textos, url)
        for texto in textos:
            self.assertFalse(re.match(r"\d", texto), "%s: option «%s»" % (url, texto))
        self.assertNotRegex(html, r"dn-chip[^>]*>\s*\d\s*·", url)

    def test_screen_two_settings_no_numbering_and_apply(self):
        self.authenticate("gonzalo_lv2", "gonzalo_lv2")
        html = self.url_open("/listas?q=Pantalla LV2").text
        self._sin_numeros(html, "/listas")
        self.assertIn("Sarandí 3 + May general", html)
        url = "/listas/cliente/%s" % self.cliente.id
        html = self.url_open(url).text
        self._sin_numeros(html, url)
        self.assertIn('name="cig"', html)
        self.assertIn('name="mg"', html)
        for opcion in ("Ninguno", "Sarandí 2 + May cigarrillos", "Sarandí 3 + May cigarrillos",
                       "Sarandí 4 + May cigarrillos"):
            self.assertIn(">%s<" % opcion, html)
        self.assertNotIn("Solo May cigarrillos", html)
        html = self.url_open(url + "?cig=s3&mg=1").text
        self.assertIn("Sarandí 3 + May general", html)
        token = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)
        res = self.url_open(url, data={"categoria": "s3_1", "lista": "", "csrf_token": token})
        self.assertEqual(res.status_code, 200)
        self.assertIn("lista aplicada", res.text)
        self.assertEqual(self.cliente.property_product_pricelist, self._lista_de("s3_1"))
        self.assertTrue(self.cliente.distri_lista_oculta)
        # the same through the two selects
        res = self.url_open(url, data={"cig": "s2", "mg": "0", "csrf_token": token})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.cliente.property_product_pricelist, self._lista_de("s2_0"))

    def test_grid_has_the_may_cigarrillos_column(self):
        self.authenticate("gonzalo_lv2", "gonzalo_lv2")
        html = self.url_open("/listas/cigarrillos?todos=1").text
        columnas = re.findall(r'<th scope="col">([^<]*)</th>', html)
        # 19.0.1.129.89: no read-only «May» column
        self.assertEqual(columnas, ["Cigarrillo", "Sarandí 4", "Sarandí 3", "Sarandí 2",
                                    "May cigarrillos", "Especial"])


@tagged("post_install", "-at_install", "distri_listas_v2")
class TestListasV2NuevaVenta(PlanillaCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Listas = cls.env["distri.listas"]
        cls.listas, _hecho = Listas._asegurar_estructura()
        # a copy of production: the keyed lists belong to the real company
        # and its currency
        cls.env["product.pricelist"].union(*cls.listas.values()).sudo().write(
            {"company_id": False, "currency_id": cls.env.company.currency_id.id})
        Item = cls.env["product.pricelist.item"]
        Item.create({"pricelist_id": cls.listas["lista3"].id, "applied_on": "1_product",
                     "product_tmpl_id": cls.p1.id, "compute_price": "fixed",
                     "fixed_price": 3500.0})
        Item.create({"pricelist_id": cls.listas["maycig"].id, "applied_on": "1_product",
                     "product_tmpl_id": cls.p2.id, "compute_price": "fixed",
                     "fixed_price": 2000.0})
        cls.combo = Listas._lista(CLAVE_POR_CATEGORIA["s3_1"])

    def _precios(self, data):
        return {p["id"]: p["precio"] for p in data["productos"]}

    def test_only_administracion_sees_and_uses_the_chooser(self):
        self._flags()
        url = "/nueva-venta/catalogo?cliente_id=%s" % self.cliente.id
        self._login(self.admin)
        data = self.url_open(url).json()
        lv = data["lista_venta"]
        self.assertEqual((lv["cig"], lv["mg"]), ("ninguno", False))
        self.assertEqual([o["nombre"] for o in lv["opciones"]],
                         ["Ninguno", "Sarandí 2 + May cigarrillos", "Sarandí 3 + May cigarrillos",
                          "Sarandí 4 + May cigarrillos"])
        self.assertEqual(self._precios(data)[self.p1.id], 4000.0)
        data = self.url_open(url + "&lista_cig=s3&lista_mg=1").json()
        self.assertEqual(self._precios(data)[self.p1.id], 3500.0)
        self.assertEqual(self._precios(data)[self.p2.id], 2000.0)
        self.assertEqual(data["cliente"]["lista"], "Sarandí 3 + May general")
        for path in ("/nueva-venta", "/nueva-venta/planilla"):
            self.assertIn('id="%s-lista-venta"' % ("nv" if path == "/nueva-venta" else "pl"),
                          self.url_open(path).text, path)
        self._login(self.vendedor)
        data = self.url_open(url + "&lista_cig=s3&lista_mg=1").json()
        self.assertIsNone(data["lista_venta"])
        self.assertEqual(self._precios(data)[self.p1.id], 4000.0)
        for path in ("/nueva-venta", "/nueva-venta/planilla"):
            self.assertNotIn("lista-venta", self.url_open(path).text, path)

    def test_the_sale_takes_the_picked_list_and_reprices(self):
        self._flags()
        self._login(self.admin)
        for salida in ("presupuesto", "mostrador"):
            order = self._order_of(self._crear(salida, lista_cig="s3", lista_mg="1"))
            self.assertEqual(order.pricelist_id, self.combo, salida)
            linea = order.order_line.filtered(lambda l: l.product_id.product_tmpl_id == self.p1)
            self.assertEqual(linea.price_unit, 3500.0, salida)
            linea = order.order_line.filtered(lambda l: l.product_id.product_tmpl_id == self.p2)
            self.assertEqual(linea.price_unit, 2000.0, salida)
            self.assertIn("Lista de esta venta", " ".join(order.message_ids.mapped("body")))
        self.assertNotEqual(self.cliente.property_product_pricelist, self.combo)
        # a typed price still wins over the picked list
        order = self._order_of(self._crear(
            "presupuesto", lista_cig="s3", lista_mg="1",
            renglones=[{"id": self.p1.id, "cantidad": 1, "precio": 3333}]))
        self.assertEqual(order.order_line.price_unit, 3333.0)

    def test_a_seller_cannot_pick_a_list(self):
        self._flags()
        self._login(self.vendedor)
        # above the web minimum purchase
        order = self._order_of(self._crear("armar", lista_cig="s3", lista_mg="1",
                                           renglones=[{"id": self.p1.id, "cantidad": 30}]))
        self.assertNotEqual(order.pricelist_id, self.combo)
        linea = order.order_line.filtered(lambda l: l.product_id.product_tmpl_id == self.p1)
        self.assertEqual(linea.price_unit, 4000.0)
