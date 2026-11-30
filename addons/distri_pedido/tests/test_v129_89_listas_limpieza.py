"""19.0.1.129.89 (owner, 30/11): «Listas y accesos» cleanup.

- One header and one segmented control Clientes / Cigarrillos / Accesos web
  on the three tabs; «Carga inicial» is out of the navigation (the route
  stays).
- The /listas filter has no «… + Especial» combination («Precio especial»
  is a checkbox); «Especial» alone stays.
- The cigarette grid has one «May cigarrillos» price column, no read-only
  «May» column, no «May: $ …» hints and no «copiar precios» buttons; a row
  priced only in «May cigarrillos» shows one note over the Sarandí columns.
  Saving prices still works.
Synthetic data only."""
import re

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.main import CATEGORIAS_A_PRESUPUESTAR
from odoo.addons.distri_pedido.models.listas_distri import GRUPO_LISTAS

TAGS = ("post_install", "-at_install", "distri_v129_89")


@tagged(*TAGS)
class TestV12989ListasLimpieza(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.listas, _hecho = env["distri.listas"]._asegurar_estructura()
        Categ = env["product.category"]
        categ = Categ.search([("name", "=", CATEGORIAS_A_PRESUPUESTAR[0])], limit=1) or \
            Categ.create({"name": CATEGORIAS_A_PRESUPUESTAR[0]})
        base = {"type": "consu", "sale_ok": True, "is_published": True, "categ_id": categ.id,
                "taxes_id": [Command.clear()]}
        Tmpl = env["product.template"]
        cls.sarandi = Tmpl.create(dict(base, name="Sarandí Prueba189 20", list_price=9000.0))
        cls.solo_may = Tmpl.create(dict(base, name="Bold Prueba189 20", list_price=9500.0))
        cls.gonzalo = new_test_user(env, login="gonzalo_189", name="Gonzalo 189",
                                    groups="base.group_user,distri_pedido.grupo_gerencia,"
                                           + GRUPO_LISTAS)
        env["distri.listas"].with_user(cls.gonzalo)._guardar_precios({
            ("lista2", cls.sarandi.id): 7000.0, ("lista3", cls.sarandi.id): 7100.0,
            ("lista4", cls.sarandi.id): 7200.0, ("maycig", cls.solo_may.id): 8580.0})

    def setUp(self):
        super().setUp()
        self.authenticate("gonzalo_189", "gonzalo_189")

    def _precio(self, clave, plantilla):
        return self.listas[clave]._get_product_price(plantilla.product_variant_id, 1.0)

    def _fila(self, html, plantilla):
        return re.search(r'<tr data-cig="%s">(.*?)</tr>' % plantilla.id, html, re.S).group(1)

    # ------------------------------------------------------------ header

    def test_tabs_are_one_segmented_control_without_carga_inicial(self):
        for url in ("/listas", "/listas/cigarrillos", "/listas/accesos"):
            html = self.url_open(url).text
            nav = re.search(r'<nav class="ls-seg"[^>]*>(.*?)</nav>', html, re.S)
            self.assertTrue(nav, url)
            self.assertEqual(re.findall(r'class="ls-seg__op[^"]*"[^>]*>([^<]*)</a>', nav.group(1)),
                             ["Clientes", "Cigarrillos", "Accesos web"], url)
            self.assertEqual(nav.group(1).count('aria-current="page"'), 1, url)
            self.assertNotIn("Carga inicial", html, url)
            self.assertNotIn('href="/listas/carga"', html, url)
            self.assertNotIn("dp-tab", html, url)
            # one header for the three tabs
            self.assertRegex(html, r'<h1 class="dp-title">Listas y accesos</h1>', url)
        # the route stays, only out of the navigation
        self.assertEqual(self.url_open("/listas/carga").status_code, 200)

    # ----------------------------------------------------------- filter

    def test_filter_has_no_especial_combinations(self):
        html = self.url_open("/listas").text
        select = re.search(r'<select class="dn-input" name="cat"[^>]*>(.*?)</select>', html, re.S)
        opciones = [o.strip() for o in re.findall(r"<option[^>]*>([^<]*)", select.group(1))]
        self.assertFalse([o for o in opciones if "+ Especial" in o], opciones)
        for nombre in ("Todas las listas", "General", "May general", "Sarandí 3 + May general",
                       "Especial", "Otra lista", "A revisar"):
            self.assertIn(nombre, opciones)
        # an old link with a «+ Especial» key still answers
        self.assertEqual(self.url_open("/listas?cat=s3_1_e").status_code, 200)

    # ------------------------------------------------------- cigarettes

    def test_grid_one_may_cigarrillos_column_no_copy_buttons(self):
        html = self.url_open("/listas/cigarrillos").text
        cabecera = re.search(r"<thead>(.*?)</thead>", html, re.S).group(1)
        self.assertEqual(re.findall(r"<th[^>]*>([^<]*)</th>", cabecera),
                         ["Cigarrillo", "Sarandí 4", "Sarandí 3", "Sarandí 2", "May cigarrillos",
                          "Especial"])
        for texto in ('name="usar_todos"', 'name="usar"', "copiar precios", "Copiar precios",
                      "usar precio del producto May", "sin producto May",
                      "Vincular productos May", "ls-celda-may"):
            self.assertNotIn(texto, html)
        # a Sarandí cigarette: its own three prices and May cigarrillos
        fila = self._fila(html, self.sarandi)
        for clave, valor in (("lista4", "7200"), ("lista3", "7100"), ("lista2", "7000")):
            self.assertRegex(fila, r'name="p_%s_%s"[^>]*value="%s"' % (clave, self.sarandi.id, valor))
        self.assertIn('name="p_maycig_%s"' % self.sarandi.id, fila)
        self.assertNotIn("ls-celda-solo-may", fila)
        # priced only in May cigarrillos: one note, no empty Sarandí boxes
        fila = self._fila(html, self.solo_may)
        self.assertRegex(fila, r'<td[^>]*class="ls-celda-solo-may"[^>]*colspan="3"|<td[^>]*colspan="3"[^>]*class="ls-celda-solo-may"')
        self.assertIn("Sarandí 2, 3 y 4 usan el precio de May cigarrillos.", fila)
        for clave in ("lista2", "lista3", "lista4"):
            self.assertNotIn('p_%s_%s' % (clave, self.solo_may.id), fila)
        self.assertRegex(fila, r'name="p_maycig_%s"[^>]*value="8580"' % self.solo_may.id)

    def test_saving_prices_still_works(self):
        html = self.url_open("/listas/cigarrillos").text
        token = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)
        s, m = self.sarandi.id, self.solo_may.id
        res = self.url_open("/listas/cigarrillos", data={
            "csrf_token": token,
            "o_lista3_%s" % s: "7100", "p_lista3_%s" % s: "7150",
            "o_lista2_%s" % s: "7000", "p_lista2_%s" % s: "7000",
            "o_maycig_%s" % m: "8580", "p_maycig_%s" % m: "8600"})
        self.assertEqual(res.status_code, 200)
        self.assertIn("Listo:", res.text)
        self.assertEqual(self._precio("lista3", self.sarandi), 7150.0)
        self.assertEqual(self._precio("lista2", self.sarandi), 7000.0)
        self.assertEqual(self._precio("lista4", self.sarandi), 7200.0)
        self.assertEqual(self._precio("maycig", self.solo_may), 8600.0)
        # Sarandí lists without their own price take May cigarrillos
        self.assertEqual(self._precio("lista3", self.solo_may), 8600.0)
