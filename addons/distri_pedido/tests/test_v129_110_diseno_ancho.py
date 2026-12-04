"""19.0.1.129.110 (review findings H-45, H-46; plan stage 5.1 and 5.2).

- 5.1: every --dn-* variable a kit page uses is defined in kit/dn.css (the
  five the newer screens used without a definition are aliases of the kit's
  own tokens, so there is one palette).
- 5.2: body.dn-wide is the kit's wide layout for the office screens with
  lists and tables: only from 1024 px (phones unchanged), .dn-cols (cards in
  columns) and .dn-tablewrap (a table that scrolls inside its box with a
  sticky header). The screens that opt in carry it; the forms that stay a
  single column do not.
Layout only: no data, no route, no JavaScript is changed.
"""
import pathlib
import re

from odoo import Command
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2

DEFINED_RE = re.compile(r"(?<![\w-])(--dn-[\w-]+)\s*:")
USED_RE = re.compile(r"var\(\s*(--dn-[\w-]+)")
BODY_RE = re.compile(r'<body class="([^"]*)"')

WIDE = [
    "comprobantes_mios_page",
    "listas_clientes_page", "listas_cliente_page", "listas_cigarrillos_page",
    "listas_vincular_page", "listas_accesos_page", "listas_carga_page",
    "verificacion_page", "verificacion_cola", "verificacion_subidos",
    "ficha_cliente",
    "deposito_hub", "deposito_reclamar",
    "revisar_page",
]
# single-column forms on purpose (cash, uploads, one order to edit)
NARROW = [
    "comprobantes_page", "comprobante_ver_page", "comprobante_pago_proveedor_page",
    "comprobante_intento_page", "ficha_pedido", "ficha_factura", "ficha_anular", "ficha_editar",
    "deposito_entrega", "deposito_mostrador", "deposito_caja",
]


def _read(rel):
    with open("%s/%s" % (get_module_path("distri_pedido"), rel), encoding="utf-8") as handle:
        return handle.read()


def _kit_root():
    """The kit's :root block (the tokens every kit page gets)."""
    css = _read("static/src/kit/dn.css")
    return css[css.index(":root{"):css.index("}", css.index(":root{"))]


@tagged("post_install", "-at_install", "distri_v129_110")
class TestDisenoAncho(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}
        cls.admin = new_test_user(cls.env, login="admin_v110", name="Admin V110",
                                  groups="base.group_user,distri_pedido.grupo_administracion",
                                  **company)
        cls.gerente = new_test_user(cls.env, login="gerente_v110", name="Gerente V110",
                                    groups="base.group_user,distri_pedido.grupo_gerencia,distri_pedido.grupo_listas_accesos",
                                    **company)
        cls.cliente = cls.env["res.partner"].create({"name": "Kiosco Ancho V110",
                                                     "customer_rank": 1})
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "1")

    # ------------------------------------------------------------ 5.1 tokens

    def test_every_dn_variable_used_is_defined_in_the_kit(self):
        kit = set(DEFINED_RE.findall(_read("static/src/kit/dn.css")))
        root = _kit_root()
        for name in ("--dn-err", "--dn-err-ink", "--dn-ok-ink", "--dn-warn-ink", "--dn-surface",
                     "--dn-scale", "--dn-page-w", "--dn-page-w-wide"):
            self.assertIn(name + ":", root, name)
        missing = {}
        for path in pathlib.Path(get_module_path("distri_pedido")).rglob("*"):
            if path.suffix not in (".css", ".xml", ".js") or "tests" in path.parts:
                continue
            for name in USED_RE.findall(path.read_text(encoding="utf-8", errors="ignore")):
                if name not in kit:
                    missing.setdefault(name, path.name)
        self.assertEqual(missing, {}, "a --dn-* variable used but not defined in kit/dn.css")

    def test_new_names_are_aliases_not_a_new_palette(self):
        root = _kit_root()
        for alias, token in (("--dn-surface", "--dn-card"), ("--dn-err", "--dn-red"),
                             ("--dn-err-ink", "--dn-red-text"), ("--dn-ok-ink", "--dn-green-text"),
                             ("--dn-warn-ink", "--dn-amber-text"),
                             ("--red-border", "--dn-red-line")):
            self.assertIn("%s:var(%s)" % (alias, token), root, alias)

    # ------------------------------------------------------------ 5.2 layout

    def test_wide_layout_only_from_1024px(self):
        css = _read("static/src/kit/dn.css")
        self.assertIn(".dn-main{max-width:var(--dn-page-w);", css)
        block = css[css.index("@media (min-width:1024px){\n  .dn-wide"):]
        for rule in (".dn-wide{--dn-page-w:var(--dn-page-w-wide)}", ".dn-wide .dn-cols{",
                     ".dn-wide .dn-tablewrap{overflow:auto;",
                     ".dn-wide .dn-tablewrap thead th{position:sticky;top:0;"):
            self.assertIn(rule, block, rule)
        # no .dn-wide rule outside that media query (comments aside)
        rules = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        start = rules.index("@media (min-width:1024px){\n  .dn-wide")
        self.assertNotIn(".dn-wide", rules[:start])
        self.assertEqual(rules[start:].count("@media"), 1, "the wide block is the last one")
        self.assertIn("--dn-page-w:760px", _kit_root(), "phones and tablets keep 760 px")
        for rel in ("static/src/deposito/deposito.css", "static/src/revisar/revisar.css"):
            self.assertNotIn("max-width:760px", _read(rel), rel)

    def test_office_screens_opt_in_and_forms_do_not(self):
        for key in WIDE + NARROW:
            view = self.env.ref("distri_pedido.%s" % key)
            classes = BODY_RE.search(view.arch_db).group(1).split()
            self.assertEqual("dn-wide" in classes, key in WIDE, key)
        cig = self.env.ref("distri_pedido.listas_cigarrillos_page").arch_db
        self.assertIn('class="ls-tabla-wrap dn-tablewrap"', cig)
        self.assertIn('class="ls-tabla-wrap dn-tablewrap"',
                      self.env.ref("distri_pedido.listas_carga_page").arch_db)
        self.assertIn("rv-card dn-col", self.env.ref("distri_pedido.revisar_card").arch_db)
        self.assertIn('<ul class="ls-list dn-cols">',
                      self.env.ref("distri_pedido.listas_clientes_page").arch_db)
        hub = self.env.ref("distri_pedido.deposito_hub").arch_db
        self.assertIn('<main class="dn-main dn-cols">', hub)
        self.assertIn('class="dp-row dn-col dn-tap"', hub)
        self.assertIn('<main class="dn-main fi-main dn-cols">',
                      self.env.ref("distri_pedido.ficha_cliente").arch_db)

    def test_rendered_pages_carry_the_wide_layout(self):
        self.authenticate(self.admin.login, self.admin.login)
        for url in ("/revisar", "/clientes/%s" % self.cliente.id, "/comprobantes/mios"):
            page = self.url_open(url)
            self.assertEqual(page.status_code, 200, url)
            self.assertIn("dn-wide", BODY_RE.search(page.text).group(1).split(), url)
        self.assertIn('class="dn-main rv-main dn-cols"', self.url_open("/revisar").text)
        self.authenticate(self.gerente.login, self.gerente.login)
        page = self.url_open("/listas/cigarrillos")
        self.assertEqual(page.status_code, 200)
        self.assertIn("dn-wide", BODY_RE.search(page.text).group(1).split())
        self.assertIn("/dn/dn.css?v=", page.text)
