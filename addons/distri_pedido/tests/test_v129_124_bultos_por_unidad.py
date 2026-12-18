"""19.0.1.129.124: «Bultos por unidad» (models/bultos_por_unidad.py).

S01365 (17/12/2026): 2 × «Cerveza Corona 710 cc. (10 bultos)» read «2» on
/armado and 2 boxes were packed instead of 20. A product sold as a pack of
N closed boxes now shows on /armado in boxes:
- the field (default 1, never below 1) and the name without the pack wording;
- migrations/19.0.1.129.124 sets it by id, only when the name still matches;
- «Tradicional» and «Tarjetas»: 20 + «BULTOS», the cleaned name and the chip
  «2 packs de 10 · así figura en la factura»; a line of 1 box per unit renders
  byte for byte as in 19.0.1.129.123 (tests/data/*_v129_123.xml);
- «¿Cuántos bultos hay?» (/sync) and «Falta» (/falta) take whole packs only,
  checked on the server, and store packs.
Synthetic data; the order's amounts never change by showing it."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import uuid
from unittest import SkipTest

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools.misc import file_path

from odoo.addons.distri_pedido.models.bultos_por_unidad import bultos_a_packs, nombre_sin_pack

FETCH = {"X-Distri-Fetch": "1"}
CSRF = re.compile(r'name="csrf-token" content="([^"]+)"')


def _uuid():
    return str(uuid.uuid4())


def _li(html, line):
    """The «Tradicional» <li> of `line` in a page."""
    match = re.search(r'<li id="t%s".*?</li>' % line.id, html, re.S)
    assert match, "line %s not on the page" % line.id
    return match.group(0)


def _migration():
    path = file_path("distri_pedido/migrations/19.0.1.129.124/post-migrate.py")
    spec = importlib.util.spec_from_file_location("distri_v129_124_post_migrate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install", "distri_v129_124")
class TestV129124BultosPorUnidad(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.packer = new_test_user(
            cls.env, login="armador_v124", name="Armador V124",
            groups="base.group_user,distri_pedido.grupo_armador",
            company_id=company.id, company_ids=[Command.set(company.ids)])
        cls.partner = cls.env["res.partner"].create({"name": "Kiosco Bultos V124", "city": "Centenario"})
        Product = cls.env["product.product"]
        cls.corona = Product.create({
            "name": "Cerveza Corona V124 710 cc. (10 bultos)", "list_price": 100, "type": "consu",
            "taxes_id": [Command.clear()]})
        cls.corona.product_tmpl_id.distri_bultos_por_unidad = 10
        cls.agua = Product.create({
            "name": "Agua V124 2 L", "list_price": 10, "type": "consu", "taxes_id": [Command.clear()]})
        cls.pricelist = cls.env["product.pricelist"].create({
            "name": "Lista V124", "company_id": company.id, "currency_id": company.currency_id.id})

    def setUp(self):
        super().setUp()
        self.order = self.env["sale.order"].create({
            "partner_id": self.partner.id, "pricelist_id": self.pricelist.id,
            "order_line": [Command.create({"product_id": p.id, "product_uom_qty": q, "price_unit": 10,
                                           "tax_ids": [Command.clear()]})
                           for p, q in ((self.corona, 2), (self.agua, 3))]})
        self.order.action_confirm()
        self.line = {l.product_id: l for l in self.order.order_line}
        self.url = "/armado/pedido/%s" % self.order.id

    def _open(self, vista="tradicional"):
        self.packer.distri_armado_vista = vista
        self.authenticate(self.packer.login, self.packer.login)
        page = self.url_open(self.url)
        self.assertEqual(page.status_code, 200, page.text[:300])
        self.csrf = CSRF.search(page.text).group(1)
        if self.order.distri_armado == "pendiente":
            self._post(self.url + "/tomar")
            self.env.invalidate_all()
        return self.url_open(self.url).text

    def _post(self, url, **data):
        data["csrf_token"] = self.csrf
        return self.url_open(url, data=data, headers=FETCH, allow_redirects=False)

    def _sync(self, *eventos):
        res = self._post(self.url + "/sync", eventos=json.dumps(list(eventos)))
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.env.invalidate_all()
        return res.json()["resultados"]

    def _hay(self, line, valor, bultos=None):
        ev = {"uuid": _uuid(), "tipo": "hay", "linea": line.id, "valor": valor}
        if bultos is not None:
            ev["bultos"] = bultos
        return self._sync(ev)[0]

    # ------------------------------------------------------------ the field

    def test_field_default_and_constraint(self):
        self.assertEqual(self.agua.product_tmpl_id.distri_bultos_por_unidad, 1)
        for bad in (0, -3):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.agua.product_tmpl_id.distri_bultos_por_unidad = bad
        self.assertEqual(self.line[self.corona]._distri_bultos_factor(), 10)
        self.assertEqual(self.line[self.agua]._distri_bultos_factor(), 1)
        self.assertEqual(self.line[self.corona]._distri_nombre_armado(), "Cerveza Corona V124 710 cc.")
        self.assertEqual(self.line[self.agua]._distri_nombre_armado(), "Agua V124 2 L")

    def test_name_without_the_pack_wording(self):
        cases = {
            "Cerveza Corona 710 cc. (10 bultos)": "Cerveza Corona 710 cc.",
            "10 Bultos Viñas Parrales TINTO x 12": "Viñas Parrales TINTO x 12",
            "10 Pack Andes 473 x 24": "Andes 473 x 24",
            "Jugazo Super Cremoso x 10 cajas x 120u.": "Jugazo Super Cremoso x 120u.",
            "Fernet Branca 750 ml x 10 bultos": "Fernet Branca 750 ml",
            "Palet Viñas de Balbo 1125 L. (100 bultos)": "Viñas de Balbo 1125 L.",
            "75 Bultos Fernet Branca 750cc (1palet)": "Fernet Branca 750cc",
            "10 bultos SKY Cosmic": "SKY Cosmic",
            # nothing sensible left: the full name stays
            "10 bultos": "10 bultos",
            "": "",
        }
        for nombre, limpio in cases.items():
            self.assertEqual(nombre_sin_pack(nombre), limpio, nombre)

    def test_boxes_to_packs(self):
        self.assertEqual(bultos_a_packs(20, 10, 2), 2)
        self.assertEqual(bultos_a_packs(0, 10, 2), 0)
        self.assertEqual(bultos_a_packs("10", 10, 2), 1)
        self.assertIsNone(bultos_a_packs(15, 10, 2))
        self.assertIsNone(bultos_a_packs("x", 10, 2))
        self.assertIsNone(bultos_a_packs(float("nan"), 10, 2))
        # the whole line is always whole, even 1.5 packs ordered
        self.assertEqual(bultos_a_packs(15, 10, 1.5), 1.5)

    # ------------------------------------------------------------ migration

    def _amounts(self):
        self.env.flush_all()
        self.env.cr.execute("""SELECT count(*), coalesce(sum(product_uom_qty), 0),
                                      coalesce(sum(price_total), 0) FROM sale_order_line""")
        lines = self.env.cr.fetchone()
        self.env.cr.execute("SELECT count(*), coalesce(sum(amount_total), 0) FROM account_move")
        return lines, self.env.cr.fetchone(), self.env["distri.promised.transfer"]._distri_ledger_fingerprint()

    def test_migration_sets_by_id_only_when_the_name_matches(self):
        Tmpl = self.env["product.template"]
        pack = Tmpl.create({"name": "Cerveza Prueba V124 710 (10 bultos)"})
        renamed = Tmpl.create({"name": "Otro producto V124"})
        missing = Tmpl.create({"name": "Borrado V124"})
        missing_id = missing.id
        missing.unlink()
        before = self._amounts()
        migration = _migration()
        puestos, salteados = migration.aplicar(self.env.cr, {
            pack.id: (10, "%Prueba V124 710%10 bultos%"),
            renamed.id: (10, "%Prueba V124%"),
            missing_id: (10, "%Borrado%"),
        })
        self.env.invalidate_all()
        self.assertEqual(puestos, [pack.id])
        self.assertEqual(sorted(salteados), sorted([renamed.id, missing_id]))
        self.assertEqual(pack.distri_bultos_por_unidad, 10)
        self.assertEqual(renamed.distri_bultos_por_unidad, 1)
        # idempotent, and no order, invoice or balance moves
        migration.migrate(self.env.cr, "19.0.1.129.123")
        migration.migrate(self.env.cr, "19.0.1.129.123")
        self.assertEqual(self._amounts(), before)

    def test_migration_table(self):
        tabla = _migration().BULTOS_POR_UNIDAD
        self.assertEqual(len(tabla), 15)
        self.assertEqual({n for n, _patron in tabla.values()}, {10, 75, 100})
        self.assertEqual(tabla[921][0], 10)
        self.assertEqual(tabla[1172][0], 100)
        self.assertEqual(tabla[700][0], 75)
        # on a copy of the practice base (the test runner's), the update set
        # them: every id that is there with its name has its value
        for plantilla_id, (bultos, patron) in tabla.items():
            self.env.cr.execute("SELECT distri_bultos_por_unidad FROM product_template "
                                "WHERE id = %s AND name::text ILIKE %s", (plantilla_id, patron))
            fila = self.env.cr.fetchone()
            if fila:
                self.assertEqual(fila[0], bultos, plantilla_id)

    # ------------------------------------------------------------ the screen

    def test_traditional_shows_boxes(self):
        page = self._open()
        corona = _li(page, self.line[self.corona])
        self.assertIn('data-factor="10"', corona)
        self.assertIn('<span class="tl__cant dn-num tl__cant--bul"><span class="tl__q">20</span>'
                      '<small class="tl__bul">BULTOS</small></span>', corona)
        self.assertIn('<span class="tl__nom">Cerveza Corona V124 710 cc.<span class="tl__pack">'
                      '2 packs de 10 · así figura en la factura</span>', corona)
        self.assertNotIn("(10 bultos)", corona)
        agua = _li(page, self.line[self.agua])
        self.assertIn('<span class="tl__cant dn-num">3</span>', agua)
        self.assertNotIn("data-factor", agua)
        self.assertNotIn("tl__pack", agua)
        self.assertRegex(page, r'<span class="dn-num">2</span> productos\s*· <span class="dn-num">3</span> '
                               r'unidades · <span class="dn-num">20</span> bultos')

    def test_cards_show_boxes(self):
        page = self._open("tarjetas")
        ren = re.search(r'<details id="r%s".*?</details>' % self.line[self.corona].id, page, re.S).group(0)
        self.assertIn('data-factor="10"', ren)
        self.assertIn("<b>20</b>", ren)
        self.assertIn('class="ren__uni ren__bul">BULTOS</small>', ren)
        self.assertIn('<span class="ren__prod">Cerveza Corona V124 710 cc.</span><span class="ren__pack">'
                      '2 packs de 10 · así figura en la factura</span>', ren)
        self.assertIn("Listo, 20", ren)
        self.assertIn("¿Cuántos bultos faltan?", ren)
        self.assertIn("Faltan todas (20)", ren)
        agua = re.search(r'<details id="r%s".*?</details>' % self.line[self.agua].id, page, re.S).group(0)
        self.assertIn("¿Cuántas faltan?", agua)
        self.assertNotIn("BULTOS", agua)

    def test_one_box_per_unit_renders_as_in_123(self):
        """Lines of 1 box per unit: the current templates against 19.0.1.129.123's,
        in every state, byte for byte."""
        self._open()
        agua = self.line[self.agua]
        root = get_module_path("distri_pedido")
        View = self.env["ir.ui.view"].sudo()
        viejas = {}
        for nombre in ("armado_linea_trad", "armado_renglon"):
            with open(os.path.join(root, "tests/data/%s_v129_123.xml" % nombre), encoding="utf-8") as f:
                arch = f.read()
            arch = arch[arch.index("<t t-name="):]
            viejas[nombre] = View.create({
                "name": "v129.123 %s" % nombre, "type": "qweb",
                "key": "distri_pedido.test_v129_123_%s" % nombre, "arch": arch}).id

        def render(template, line, actual=None):
            ctx = {"l": line, "pedido": self.order, "puede_tocar": True, "actual": actual,
                   "cant": lambda n: "{:g}".format(n or 0), "foto": lambda p: "/foto/%s" % p.id,
                   "unidad_rara": lambda l: "", "csrf_token": "tok", "dn": {"icons": "/i.svg"}}
            return str(self.env["ir.qweb"]._render(template, ctx)).strip()

        def compare(label):
            self.env.invalidate_all()
            for nombre, vieja in viejas.items():
                for actual in (None, agua):
                    self.assertEqual(render("distri_pedido.%s" % nombre, agua, actual),
                                     render(vieja, agua, actual), "%s %s" % (nombre, label))

        compare("pend")
        self._sync({"uuid": _uuid(), "tipo": "listo", "linea": agua.id, "valor": True})
        compare("listo")
        self.assertEqual(self._hay(agua, 1)["status"], "ok")
        compare("falta")

    # --------------------------------------------- «¿Cuántos bultos hay?»

    def test_hay_takes_whole_packs_only(self):
        self._open()
        corona = self.line[self.corona]
        # 15 boxes are not whole packs of 10: refused, nothing stored
        res = self._hay(corona, 1.5, bultos=15)
        self.assertEqual((res["status"], res["retry"]), ("error", False))
        self.assertEqual(res["error"], "Contá packs enteros de 10 bultos.")
        self.assertEqual((corona.product_uom_qty, corona.distri_faltante), (2, 0))
        # the boxes win over a forged pack count
        res = self._hay(corona, 2, bultos=13)
        self.assertEqual(res["status"], "error")
        self.assertEqual(corona.product_uom_qty, 2)
        # an event without boxes (an older page) must be whole packs
        self.assertEqual(self._hay(corona, 1.5)["status"], "error")
        # more than ordered
        res = self._hay(corona, 3, bultos=30)
        self.assertEqual(res["error"], "Poné cuántos bultos hay: de 0 a 20.")
        # 10 boxes = 1 pack: stored in packs, the invoice unit
        self.assertEqual(self._hay(corona, 1, bultos=10)["status"], "ok")
        self.assertEqual((corona.product_uom_qty, corona.distri_faltante, corona.distri_listo), (1, 1, False))
        evento = self.env["distri.armado.evento"].sudo().search([("linea_id", "=", corona.id)], limit=1)
        self.assertEqual(evento.valor, 1)
        page = self.url_open(self.url).text
        li = _li(page, corona)
        self.assertIn('<span class="tl__q">10/20</span>', li)
        self.assertIn("FALTAN 10", li)
        # all of them
        self.assertEqual(self._hay(corona, 2, bultos=20)["status"], "ok")
        self.assertEqual((corona.product_uom_qty, corona.distri_faltante, corona.distri_listo), (2, 0, True))
        # a line of 1 box per unit takes any count, as before
        self.assertEqual(self._hay(self.line[self.agua], 2)["status"], "ok")
        self.assertEqual(self.line[self.agua].distri_faltante, 1)

    def test_falta_form_in_boxes(self):
        self._open("tarjetas")
        corona = self.line[self.corona]
        res = self._post(self.url + "/falta", linea_id=corona.id, accion="faltan", faltan="15")
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["error"], "Contá packs enteros de 10 bultos.")
        self.env.invalidate_all()
        self.assertEqual(corona.distri_faltante, 0)
        res = self._post(self.url + "/falta", linea_id=corona.id, accion="faltan", faltan="10")
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.env.invalidate_all()
        self.assertEqual((corona.distri_faltante, corona.product_uom_qty), (1, 1))
        self.assertIn("Faltan 10 · se entregan 10", res.json()["html"])
        # «Faltantes del día» is used for purchasing: it stays in packs,
        # with the full product name (owner's decision, 18/12)
        faltantes = self.url_open("/armado/faltantes").text
        self.assertIn(corona.product_id.name, faltantes)
        self.assertRegex(faltantes, r'<b>1</b>')
        self.assertNotIn("BULTOS", faltantes)

    def test_js_in_node(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/armado_v129_124.js"), root],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out, {"cero": 0, "diez": 1, "veinte": 2, "quince": None, "uno": None,
                               "mitadTodos": 1.5, "nan": None, "palet": 2})
