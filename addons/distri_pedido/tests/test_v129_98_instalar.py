"""19.0.1.129.98: «Instalar la app» always visible in «Ajustes» for
logged-in users.

- Logged-in customers and staff get the install block without the hidden
  attribute, with the «Ya tenés la app» note and the manual Chrome steps
  (and the in-app browser hint) ready for ajustes.js.
- Visitors (public user) still get no block and no manifest (129.47).
- ajustes.js: the button falls back to the steps when Chrome gives no
  prompt, and detects the in-app browsers.
Synthetic data only; nothing here writes an order, a payment or a move."""
import re

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.controllers.main import LISTA_GENERAL
from odoo.addons.distri_pedido.models.nueva_venta import PARAM_NUEVA_VENTA
from odoo.addons.distri_pedido.tests.common_pedido import PedidoAbiertoMixin

SECTION_RE = re.compile(r'<section class="dn-aj__sec dn-aj__inst"([^>]*)>(.*?)</section>', re.S)
STEPS = ("Tocá el menú <b>⋮</b> de Chrome (arriba a la derecha)", "«Instalar app»",
         "«Agregar a la pantalla principal»", "buscá el ícono <b>Distri</b> en el celular")


@tagged("post_install", "-at_install", "distri_v129_98")
class TestV12998Instalar(PedidoAbiertoMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env["website"].search([]).company_id = env.company
        if not env["product.pricelist"].search([("name", "=", LISTA_GENERAL)], limit=1):
            env["product.pricelist"].create({"name": LISTA_GENERAL,
                                             "currency_id": env.company.currency_id.id})
        company = {"company_id": env.company.id, "company_ids": [Command.set(env.company.ids)]}
        cliente = env["res.partner"].create({"name": "Almacen Prueba198", "company_type": "company"})
        cls.portal = new_test_user(env, login="cliente_i198", groups="base.group_portal",
                                   partner_id=cliente.id, **company)
        cls.vendedor = new_test_user(env, login="vendedor_i198",
                                     groups="base.group_user,distri_pedido.grupo_vendedor", **company)
        cls.armador = new_test_user(env, login="armador_i198",
                                    groups="base.group_user,distri_pedido.grupo_armador", **company)

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAM_NUEVA_VENTA, "1")

    def _flag(self, on):
        self.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "1" if on else "0")

    def _section(self, url):
        res = self.url_open(url)
        self.assertEqual(res.status_code, 200, url)
        found = SECTION_RE.findall(res.text)
        self.assertEqual(len(found), 1, "%s: one install block" % url)
        return found[0]

    def _assert_visible_with_steps(self, url):
        attrs, body = self._section(url)
        self.assertNotIn("hidden", attrs, "%s: the install block is not hidden" % url)
        self.assertRegex(body, r'<button type="button" class="dn-aj__btn" data-aj-instalar=""[^>]*>'
                               r'Instalar la app</button>', url)
        self.assertIn('<p class="dn-aj__nota dn-aj__ya" hidden="hidden">Ya tenés la app instalada.</p>',
                      body, url)
        self.assertIn('class="dn-aj__ios" hidden="hidden"', body, url)
        self.assertIn('id="dn-aj-pasos" class="dn-aj__nota dn-aj__pasos" hidden="hidden"', body, url)
        flat = " ".join(body.split())
        for text in STEPS:
            self.assertIn(text, flat, url)
        self.assertIn('class="dn-aj__webview" hidden="hidden">Estás dentro de otra app.', flat, url)
        self.assertIn("<b>«Abrir en Chrome»</b>, después instalá desde ahí.", flat, url)

    def test_customer_sees_install_always(self):
        for on in (False, True):
            self._flag(on)
            self.authenticate(self.portal.login, self.portal.login)
            self._assert_visible_with_steps("/pedido")

    def test_staff_sees_install_always(self):
        self._flag(True)
        self.authenticate(self.vendedor.login, self.vendedor.login)
        for url in ("/tablero", "/nueva-venta"):
            self._assert_visible_with_steps(url)
        self.authenticate(self.armador.login, self.armador.login)
        self._assert_visible_with_steps("/armado")

    def test_visitors_still_get_nothing(self):
        for on in (False, True):
            self._flag(on)
            self.authenticate(None, None)
            for url in ("/pedido", "/", "/web/login"):
                page = self.url_open(url).text
                self.assertIn('id="dn-gear"', page, url)
                for text in ("Instalar la app", "data-aj-instalar", "dn-aj__inst", "dn-aj__pasos",
                             "Abrir en Chrome", "data-manifest", "cliente.webmanifest"):
                    self.assertNotIn(text, page, url)

    def test_script_fallback_and_in_app_detection(self):
        from odoo.tools.misc import file_path
        with open(file_path("distri_pedido/static/src/kit/ajustes.js")) as f:
            js = f.read()
        # absent block (visitors): untouched
        self.assertIn("if (!box || !tip || !btn) { return; }", js)
        # the block is never hidden as a whole any more
        self.assertIn("box.hidden = false;", js)
        self.assertNotIn("box.hidden = standalone()", js)
        # a click with no prompt shows the manual steps
        self.assertIn("steps = !steps;", js)
        self.assertIn("deferred.prompt();", js)
        for ua in ("WhatsApp", "FBAN", "FBAV", "Instagram", "; wv\\)"):
            self.assertIn(ua, js)
