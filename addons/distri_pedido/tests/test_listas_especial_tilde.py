"""19.0.1.129.72 (owner): «Precio especial» is a checkbox of the customer,
combinable with anything (models/listas_distri.py), superseding 129.70's
standalone «Especial» category.

- Settings: «Categoría» General / Distribuidoras (no «Especial» any more);
  Distribuidoras adds «Cigarrillos» and «May general»; the «Precio especial»
  checkbox goes with any category. 16 lists: General, «Especial» (General +
  the checkbox, the base list itself), May general and the Sarandí combos,
  each with and without Especial («Sarandí 3 + May general + Especial»...).
- Lookup Sarandí N -> May cigarrillos -> May general -> Especial -> General:
  Especial prices only what the enabled distribuidora lists do not.
  Especial's base stays General; no base list points to a combination.
- The 129.70 «Especial» customers keep their list (now General + checkbox):
  the migration moves nobody and no price changes.
- /listas and the «Nueva venta» chooser offer the checkbox; «Lista asignada»
  shows the combination's name. The new lists are hidden like the others.
- distri_origen_precio: Especial -> especial, Sarandí / May -> distribuidora.
- The PC planilla keeps its rows in entry order (no regrouping while
  typing): a small origin tag per row and the per-origin subtotals in the
  totals area (node checks, tests/data/planilla_v129_72.js).
Synthetic data only.
"""
import json
import os
import re
import shutil
import subprocess
from unittest import SkipTest

from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.distri_pedido.models.listas_distri import (
    CLAVE_POR_CATEGORIA, COMBINACIONES, ESPECIAL, GENERAL, NOMBRE_CATEGORIA, TIPOS, ajustes_de,
    categoria_de_tipo, especial_de, tipo_de,
)
from odoo.addons.distri_pedido.tests.test_origen_precio import P_SARANDI, OrigenMixin
from odoo.addons.distri_pedido.tests.test_v129_53_planilla import PlanillaCase

TAGS = ("post_install", "-at_install", "distri_listas_especial_tilde")
P_MAYCIG = 500.0


class TildeMixin(OrigenMixin):

    @classmethod
    def _fixtures_tilde(cls):
        cls._fixtures_origen()
        env = cls.env
        # a rolling paper with a single wholesale price (May cigarrillos)
        cls.papel = env["product.template"].create({
            "name": "Papel Prueba TILDE", "type": "consu", "sale_ok": True, "list_price": 800.0})
        env["product.pricelist.item"].create({
            "pricelist_id": cls.listas["maycig"].id, "applied_on": "1_product",
            "product_tmpl_id": cls.papel.id, "compute_price": "fixed", "fixed_price": P_MAYCIG})


@tagged(*TAGS)
class TestEspecialTilde(TildeMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._fixtures_tilde()

    def test_settings_and_sixteen_lists(self):
        self.assertEqual([n for _v, n in TIPOS], ["General", "Distribuidoras"])
        self.assertEqual(len(CLAVE_POR_CATEGORIA), 16)
        self.assertEqual(CLAVE_POR_CATEGORIA[ESPECIAL], "especial")
        self.assertEqual(CLAVE_POR_CATEGORIA[GENERAL], "general")
        self.assertEqual(categoria_de_tipo("general", "s3", "1", "1"), ESPECIAL)
        self.assertEqual(categoria_de_tipo("general", "s3", "1", ""), GENERAL)
        self.assertEqual(categoria_de_tipo("mayorista", "s3", "1", "1"), "s3_1_e")
        self.assertEqual(categoria_de_tipo("mayorista", "s3", "1"), "s3_1")
        self.assertEqual(categoria_de_tipo("mayorista", "ninguno", "1", "on"), "ninguno_1_e")
        self.assertEqual(categoria_de_tipo("mayorista", "ninguno", "0", "1"), ESPECIAL)
        # 129.70's «Especial» category (a draft, an old link): General + checkbox
        self.assertEqual(categoria_de_tipo("especial", "s3", "1"), ESPECIAL)
        self.assertEqual(categoria_de_tipo("", "s3", "1", "1"), "")
        self.assertEqual((tipo_de(ESPECIAL), tipo_de(GENERAL), tipo_de("s2_0_e"), tipo_de("otra")),
                         ("general", "general", "mayorista", ""))
        self.assertEqual(ajustes_de("s4_1_e"), ("s4", True))
        self.assertEqual(ajustes_de(ESPECIAL), ("ninguno", False))
        self.assertEqual((especial_de("s4_1_e"), especial_de(ESPECIAL), especial_de("s4_1"),
                          especial_de("otra")), (True, True, False, False))
        nombres = {cat: NOMBRE_CATEGORIA[cat] for cat in CLAVE_POR_CATEGORIA}
        self.assertEqual(nombres[ESPECIAL], "Especial")
        self.assertEqual(nombres["ninguno_1_e"], "May general + Especial")
        self.assertEqual(nombres["s2_0_e"], "Sarandí 2 + Especial")
        self.assertEqual(nombres["s3_1_e"], "Sarandí 3 + May general + Especial")
        self.assertEqual(len(set(nombres.values())), 16)
        for cat, clave in CLAVE_POR_CATEGORIA.items():
            lista = self.listas[clave]
            self.assertEqual(lista.name, nombres[cat])
            self.assertEqual(lista._distri_es_oculta(), cat != GENERAL, cat)

    def test_lookup_order_sarandi_may_especial_general(self):
        precio = self._precio
        s3_mg_e = self.listas["c_s3_1_e"]
        # Sarandí keeps the cheaper Sarandí price over Especial
        self.assertEqual(precio(s3_mg_e, self.kiel), P_SARANDI)
        self.assertEqual(precio(s3_mg_e, self.papel), P_MAYCIG)
        self.assertEqual(precio(s3_mg_e, self.f), 2700.0)
        # only Especial prices it: Especial
        self.assertEqual(precio(s3_mg_e, self.kiel_box), 11750.0)
        self.assertEqual(precio(s3_mg_e, self.p), 2000.0)
        # without May general: May general's own prices do not apply
        s3_e = self.listas["c_s3_0_e"]
        self.assertEqual([precio(s3_e, t) for t in (self.kiel, self.papel, self.f, self.kiel_box)],
                         [P_SARANDI, P_MAYCIG, 3400.0, 11750.0])
        # the combinations without Especial are as before
        self.assertEqual([precio(self.listas["c_s3_1"], t) for t in (self.kiel, self.kiel_box)],
                         [P_SARANDI, 12000.0])
        # May general + Especial: May general wins over Especial
        mg_e = self.listas["c_n_1_e"]
        self.env["product.pricelist.item"].create({
            "pricelist_id": self.listas["may"].id, "applied_on": "1_product",
            "product_tmpl_id": self.kiel_box.id, "compute_price": "fixed", "fixed_price": 11000.0})
        self.assertEqual([precio(mg_e, t) for t in (self.kiel, self.kiel_box, self.f, self.papel,
                                                    self.p)],
                         [11750.0, 11000.0, 2700.0, 800.0, 2000.0])
        self.assertEqual(precio(s3_mg_e, self.kiel_box), 11000.0)

    def test_especial_base_is_general_and_no_base_points_to_a_combo(self):
        combos = {self.listas[c] for c in COMBINACIONES}
        for clave, lista in self.listas.items():
            globales = lista.item_ids.filtered(lambda i: i.applied_on == "3_global")
            if clave in COMBINACIONES:
                continue
            self.assertFalse(set(globales.base_pricelist_id) & combos, clave)
            self.assertFalse(set(lista.item_ids.base_pricelist_id) & combos, clave)
        globales = self.listas["especial"].item_ids.filtered(lambda i: i.applied_on == "3_global")
        self.assertEqual(globales.base_pricelist_id, self.listas["general"])
        for clave in ("c_n_1_e", "c_s2_0_e", "c_s3_1_e"):
            globales = self.listas[clave].item_ids.filtered(lambda i: i.applied_on == "3_global")
            self.assertEqual(globales.base_pricelist_id, self.listas["especial"], clave)

    def test_combos_follow_the_base_items_and_stay_idempotent(self):
        mg_e = self.listas["c_n_1_e"]
        espejo = lambda: mg_e.item_ids.filtered(lambda i: i.product_tmpl_id == self.p)
        self.assertFalse(espejo())
        regla = self.env["product.pricelist.item"].create({
            "pricelist_id": self.listas["may"].id, "applied_on": "1_product",
            "product_tmpl_id": self.p.id, "compute_price": "fixed", "fixed_price": 1800.0})
        self.assertEqual(espejo().base_pricelist_id, self.listas["may"])
        self.assertEqual(self._precio(mg_e, self.p), 1800.0)
        self.assertEqual(self._precio(self.listas["c_s4_1_e"], self.p), 1800.0)
        regla.unlink()
        self.assertFalse(espejo())
        self.assertEqual(self._precio(mg_e, self.p), 2000.0)
        _listas, hecho = self.Listas._asegurar_estructura()
        self.assertEqual(hecho, [])

    def test_origin_especial_and_distribuidora(self):
        order = self._order(self.listas["c_s3_1_e"], [(self.kiel, 1), (self.f, 1),
                                                     (self.kiel_box, 1), (self.p, 1)])
        self.assertEqual(self._origenes(order), {
            self.kiel: "distribuidora", self.f: "distribuidora", self.kiel_box: "especial",
            self.p: "general"})

    def test_apply_category_and_read_back(self):
        cliente = self.env["res.partner"].create({"name": "Kiosco TILDE", "company_type": "company"})
        self.Listas._aplicar_categoria(cliente, "s3_1_e")
        self.assertEqual(cliente.property_product_pricelist, self.listas["c_s3_1_e"])
        self.assertTrue(cliente.distri_lista_oculta)
        self.assertEqual(self.Listas._categoria(cliente)[0], "s3_1_e")
        self.assertIn("Sarandí 3 + May general + Especial", cliente.message_ids[:1].body)
        self.Listas._aplicar_categoria(cliente, GENERAL)
        self.assertFalse(cliente.distri_lista_oculta)
        # 129.70's key still means General + Precio especial
        self.Listas._aplicar_categoria(cliente, "especial")
        self.assertEqual(cliente.property_product_pricelist, self.listas["especial"])
        self.assertTrue(cliente.distri_lista_oculta)
        self.assertEqual(self.Listas._categoria(cliente)[0], ESPECIAL)
        filas = self.Listas._leer_csv("id;lista\n%s;Sarandí 2 + Especial\n" % cliente.id)
        self.assertEqual((filas[0]["estado"], filas[0]["categoria"]), ("ok", "s2_0_e"))

    def test_migration_keeps_every_customer_and_price(self):
        Partner = self.env["res.partner"]
        especial = Partner.create({"name": "Kiosco Especial TILDE", "company_type": "company",
                                   "property_product_pricelist": self.listas["especial"].id,
                                   "distri_lista_oculta": True})
        s3 = Partner.create({"name": "Mayorista TILDE", "company_type": "company",
                             "property_product_pricelist": self.listas["c_s3_1"].id,
                             "distri_lista_oculta": True})
        general = Partner.create({"name": "Almacen TILDE", "company_type": "company"})
        socios = especial | s3 | general
        productos = (self.kiel, self.kiel_box, self.f, self.papel, self.p)

        def foto():
            return {(s.id, t.id): (s.property_product_pricelist,
                                   self._precio(s.property_product_pricelist, t),
                                   s.distri_lista_oculta)
                    for s in socios for t in productos}

        antes = foto()
        hecho = self.Listas._migrar_especial_tilde()
        self.assertEqual(foto(), antes)
        self.assertEqual(self.Listas._categoria(especial)[0], ESPECIAL)
        self.assertEqual((tipo_de(ESPECIAL), especial_de(ESPECIAL)), ("general", True))
        self.assertEqual(self.Listas._categoria(s3)[0], "s3_1")
        self.assertEqual(self.Listas._categoria(general)[0], GENERAL)
        self.assertTrue(any("Kiosco Especial TILDE" in linea for linea in hecho), hecho)
        self.assertFalse(any("Mayorista TILDE" in linea for linea in hecho), hecho)
        # idempotent
        self.assertEqual(self.Listas._migrar_especial_tilde(),
                         [l for l in hecho if "Kiosco Especial TILDE" in l])

    def test_new_lists_hidden_from_sellers(self):
        lista = self.listas["c_s3_1_e"]
        for grupo, ve in (("distri_pedido.grupo_vendedor", False),
                          ("distri_pedido.grupo_administracion", True),
                          ("distri_pedido.grupo_gerencia", True)):
            usuario = new_test_user(self.env, login="tilde_%s" % grupo.split(".")[-1],
                                    groups="base.group_user,%s" % grupo)
            self.assertEqual(bool(self.env(user=usuario)["product.pricelist"].search(
                [("id", "=", lista.id)])), ve, grupo)


@tagged(*TAGS)
class TestEspecialTildePantalla(TildeMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._fixtures_tilde()
        new_test_user(cls.env, login="gonzalo_tilde", name="Gonzalo TILDE",
                      groups="base.group_user,distri_pedido.grupo_listas_accesos")
        cls.cliente_pantalla = cls.env["res.partner"].create({
            "name": "Kiosco Pantalla TILDE", "company_type": "company", "customer_rank": 1})

    def test_customer_screen_has_the_checkbox(self):
        self.authenticate("gonzalo_tilde", "gonzalo_tilde")
        url = "/listas/cliente/%s" % self.cliente_pantalla.id
        html = self.url_open(url).text
        self.assertIn('name="esp"', html)
        self.assertIn("Precio especial", html)
        self.assertNotIn('<option value="especial"', html)
        html = self.url_open(url + "?tipo=mayorista&cig=s3&mg=1&esp=1").text
        self.assertIn("Sarandí 3 + May general + Especial", html)
        token = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)
        socio = self.cliente_pantalla
        self.url_open(url, data={"tipo": "mayorista", "cig": "s3", "mg": "1", "esp": "1",
                                 "csrf_token": token})
        self.assertEqual(socio.property_product_pricelist, self.listas["c_s3_1_e"])
        self.assertTrue(socio.distri_lista_oculta)
        # the page shows the checkbox ticked for its customer
        html = self.url_open(url).text
        self.assertRegex(html, r'name="esp"[^>]*checked')
        self.url_open(url, data={"tipo": "general", "esp": "1", "csrf_token": token})
        self.assertEqual(socio.property_product_pricelist, self.listas["especial"])
        self.url_open(url, data={"tipo": "general", "csrf_token": token})
        self.assertEqual(socio.property_product_pricelist, self.listas["general"])
        self.assertFalse(socio.distri_lista_oculta)


@tagged(*TAGS)
class TestEspecialTildeNuevaVenta(PlanillaCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Listas = cls.env["distri.listas"]
        cls.listas, _hecho = Listas._asegurar_estructura()
        cls.env["product.pricelist"].union(*cls.listas.values()).sudo().write(
            {"company_id": False, "currency_id": cls.env.company.currency_id.id})
        cls.bulto = cls.env["product.template"].create({
            "name": "Bulto Planilla TILDE", "type": "consu", "list_price": 35000.0})
        cls.p1.write({"distri_bulto_especial_id": cls.bulto.id, "distri_unidades_bulto": 10})

    def test_chooser_has_the_checkbox_and_names_the_combo(self):
        self._flags()
        url = "/nueva-venta/catalogo?cliente_id=%s" % self.cliente.id
        self._login(self.admin)
        lv = self.url_open(url).json()["lista_venta"]
        self.assertEqual([o["nombre"] for o in lv["tipos"]], ["General", "Distribuidoras"])
        self.assertEqual((lv["tipo"], lv["esp"], lv["asignada"]), ("general", False, "General"))
        data = self.url_open(url + "&lista_tipo=general&lista_esp=1").json()
        self.assertEqual({p["id"]: p["precio"] for p in data["productos"]}[self.p1.id], 3500.0)
        self.assertEqual(data["cliente"]["lista"], "Especial")
        data = self.url_open(url + "&lista_tipo=mayorista&lista_cig=s3&lista_mg=1&lista_esp=1"
                             ).json()
        self.assertEqual(data["cliente"]["lista"], "Sarandí 3 + May general + Especial")
        self.assertEqual({p["id"]: p["precio"] for p in data["productos"]}[self.p1.id], 3500.0)
        # the sale takes it; the customer's record does not change
        order = self._order_of(self._crear("presupuesto", lista_tipo="mayorista", lista_cig="s2",
                                           lista_mg="0", lista_esp="1",
                                           renglones=[{"id": self.p1.id, "cantidad": 1}]))
        self.assertEqual(order.pricelist_id, self.listas["c_s2_0_e"])
        self.assertEqual(order.order_line.price_unit, 3500.0)
        self.assertEqual(order.order_line.distri_origen_precio, "especial")
        # «Lista asignada»: the combination's name
        self.cliente.write({"property_product_pricelist": self.listas["c_s4_1_e"].id,
                            "distri_lista_oculta": True})
        lv = self.url_open(url).json()["lista_venta"]
        self.assertEqual((lv["tipo"], lv["cig"], lv["mg"], lv["esp"], lv["asignada"]),
                         ("mayorista", "s4", True, True, "Sarandí 4 + May general + Especial"))
        for path in ("/nueva-venta", "/nueva-venta/planilla"):
            html = self.url_open(path).text
            self.assertIn("lv-esp", html, path)
            self.assertIn("Precio especial", html, path)

    def test_planilla_rows_in_entry_order_js(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/planilla_v129_72.js"), root],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        failed = [k for k, v in out.items() if v is not True]
        self.assertFalse(failed, "%s\n%s" % (failed, json.dumps(out, indent=1)))
        self.assertGreaterEqual(len(out), 5)
