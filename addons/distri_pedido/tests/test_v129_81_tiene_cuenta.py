"""19.0.1.129.81: «Tiene cuenta» on the debt alert (models/tiene_cuenta.py).

1. Marking / unmarking writes who and when on the commercial partner and a
   chatter line; marking twice is a no-op.
2. Only the roles that see the debt (`ve_deuda`) on a customer they reach;
   a refusal changes nothing.
3. The alert dict carries the mark (who, dd/mm) and the toggle URL; the
   screens draw «Marcar: tiene cuenta» or the chip with «Quitar».
4. RECORD ONLY: a marked debtor still gets the «sirena roja» («debe») and
   «Aprobar solo pedidos sin deuda» still skips him.

Synthetic data only."""
import json
import os
import re
import shutil
import subprocess
from unittest import SkipTest

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.controllers.main import LISTA_GENERAL
from odoo.addons.distri_pedido.models.deuda_alerta import (
    PARAM_APROBAR_SIN_DEUDA, deuda_alerta)
from odoo.addons.distri_pedido.models.nueva_venta import PARAM_NUEVA_VENTA
from odoo.addons.distri_pedido.models.tiene_cuenta import _local, puede_marcar_cuenta
from odoo.addons.distri_pedido.tests.common_pedido import (
    PedidoAbiertoMixin, ensure_company_chart, post_pedido)

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
TOKEN_RE = re.compile(r'name="csrf[-_]token" (?:value|content)="([^"]+)"')
FETCH = {"X-Distri-Fetch": "1"}


@tagged("post_install", "-at_install", "distri_v129_81")
class TestV12981TieneCuenta(PedidoAbiertoMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_company_chart(cls.env)
        cls.env["website"].search([]).company_id = cls.env.company
        Pricelist = cls.env["product.pricelist"]
        if not Pricelist.search([("name", "=", LISTA_GENERAL)], limit=1):
            Pricelist.create({"name": LISTA_GENERAL, "company_id": False,
                              "currency_id": cls.env.company.currency_id.id})
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}

        def user(login, groups):
            return new_test_user(cls.env, login=login, name=login.replace("_", " ").title(),
                                 groups="base.group_user," + groups, **company)

        cls.admin = user("admin_t81", "distri_pedido.grupo_administracion")
        cls.vendedor = user("vendedor_t81", "distri_pedido.grupo_vendedor")
        cls.externo = user("externo_t81", "distri_pedido.grupo_vendedor")
        cls.externo.sudo().distri_tipo_vendedor = "externo"
        cls.armador = user("armador_t81", "distri_pedido.grupo_armador")
        cls.producto = cls.env["product.template"].create({
            "name": "Gaseosa T81", "type": "consu", "list_price": 30000.0,
            "is_published": True, "sale_ok": True, "invoice_policy": "order",
            "taxes_id": [Command.clear()]})
        Partner = cls.env["res.partner"]
        cls.deudor = Partner.create({"name": "Almacen Deudor T81", "company_type": "company",
                                     "distri_whatsapp": "2995001190", "city": "Neuquén",
                                     "user_id": cls.vendedor.id})
        cls.contacto = Partner.create({"name": "Encargado T81", "parent_id": cls.deudor.id})
        cls.al_dia = Partner.create({"name": "Kiosco Al Dia T81", "company_type": "company",
                                     "distri_whatsapp": "2995001191", "city": "Neuquén",
                                     "user_id": cls.vendedor.id})
        mov = cls.env["distri.cuenta.movimiento"].sudo()

        def row(partner, fecha, comprobante, debe=0.0, haber=0.0, n=0):
            mov.create({"partner_id": partner.id, "fecha": fecha, "comprobante": comprobante,
                        "concepto": "Factura" if debe else "Pago",
                        "tipo": "factura" if debe else "pago",
                        "debe": debe, "haber": haber, "origen_id": 8100 + n})

        row(cls.deudor, "2026-09-01", "0001/2026/81001", debe=10000.0, n=1)
        row(cls.deudor, "2026-10-01", "0001/2026/81002", debe=5000.0, n=2)
        row(cls.deudor, "2026-10-05", "REC/2026/81003", haber=4000.0, n=3)

    def setUp(self):
        super().setUp()
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(PARAM_UI_V2, "1")
        params.set_param(PARAM_NUEVA_VENTA, "1")
        params.set_param(PARAM_APROBAR_SIN_DEUDA, "1")

    # ------------------------------------------------------------ helpers

    def _login(self, user):
        self.authenticate(user.login, user.login)

    def _order(self, partner, **vals):
        return self.env["sale.order"].create(dict({
            "partner_id": partner.id,
            "order_line": [Command.create({"product_id": self.producto.product_variant_id.id,
                                           "product_uom_qty": 2, "price_unit": 1000.0})]},
            **vals))

    def _csrf(self, url):
        page = self.url_open(url)
        self.assertEqual(page.status_code, 200, page.text[:300])
        return CSRF_RE.search(page.text).group(1), page.text

    def _notas(self, partner):
        return " ".join(partner.message_ids.mapped("body"))

    def _marcar(self, user, partner=None):
        return (partner or self.deudor).with_user(user)._distri_marcar_tiene_cuenta(True)

    # ------------------------------------------------------------ 1. mark / unmark

    def test_mark_and_unmark(self):
        antes = len(self.deudor.message_ids)
        # from a contact: the mark goes on the company
        cliente = self._marcar(self.vendedor, self.contacto)
        self.assertEqual(cliente, self.deudor)
        self.env.invalidate_all()
        self.assertTrue(self.deudor.distri_tiene_cuenta)
        self.assertEqual(self.deudor.distri_tiene_cuenta_por_id, self.vendedor)
        self.assertTrue(self.deudor.distri_tiene_cuenta_el)
        self.assertFalse(self.contacto.distri_tiene_cuenta, "only the commercial partner")
        self.assertEqual(len(self.deudor.message_ids), antes + 1)
        self.assertIn("Marcado «Tiene cuenta» por Vendedor T81", self._notas(self.deudor))
        self.assertEqual(self.deudor.message_ids[0].author_id, self.vendedor.partner_id)
        # twice: nothing new
        self._marcar(self.admin)
        self.env.invalidate_all()
        self.assertEqual(self.deudor.distri_tiene_cuenta_por_id, self.vendedor)
        self.assertEqual(len(self.deudor.message_ids), antes + 1)
        # unmark
        self.deudor.with_user(self.admin)._distri_marcar_tiene_cuenta(False)
        self.env.invalidate_all()
        self.assertFalse(self.deudor.distri_tiene_cuenta)
        self.assertFalse(self.deudor.distri_tiene_cuenta_por_id)
        self.assertFalse(self.deudor.distri_tiene_cuenta_el)
        self.assertEqual(len(self.deudor.message_ids), antes + 2)
        self.assertIn("Quitada la marca «Tiene cuenta» por Admin T81", self._notas(self.deudor))

    # ------------------------------------------------------------ 2. who may

    def test_refused_without_ve_deuda(self):
        self.assertFalse(puede_marcar_cuenta(self.armador, self.deudor))
        antes = len(self.deudor.message_ids)
        with self.assertRaises(AccessError):
            self._marcar(self.armador)
        # an external seller only reaches his own customers
        self.assertFalse(puede_marcar_cuenta(self.externo, self.deudor))
        with self.assertRaises(AccessError):
            self._marcar(self.externo)
        self.env.invalidate_all()
        self.assertFalse(self.deudor.distri_tiene_cuenta)
        self.assertEqual(len(self.deudor.message_ids), antes)

    def test_refused_over_http(self):
        url = "/clientes/%s/tiene-cuenta" % self.deudor.id
        for user, page in ((self.armador, "/armado"), (self.externo, "/nueva-venta")):
            self._login(user)
            res = self.url_open(page)
            self.assertEqual(res.status_code, 200, (user.login, res.text[:300]))
            token = TOKEN_RE.search(res.text).group(1)
            res = self.url_open(url, allow_redirects=False, headers=FETCH,
                                data={"csrf_token": token, "marcar": "1"})
            self.assertEqual(res.status_code, 403, (user.login, res.text[:300]))
            self.assertFalse(res.json()["ok"])
            # a plain form is refused too
            res = self.url_open(url, allow_redirects=False,
                                data={"csrf_token": token, "marcar": "1", "volver": "/revisar"})
            self.assertEqual(res.status_code, 403, (user.login, res.text[:300]))
        self.env.invalidate_all()
        self.assertFalse(self.deudor.distri_tiene_cuenta)
        self.assertNotIn("Tiene cuenta", self._notas(self.deudor))

    # ------------------------------------------------------------ 3. the alert

    def test_alert_carries_the_mark(self):
        d = deuda_alerta(self.env, self.deudor)
        self.assertEqual(d["estado"], "debe")
        self.assertIsNone(d["tiene_cuenta"])
        self.assertEqual(d["cuenta_url"], "/clientes/%s/tiene-cuenta" % self.deudor.id)
        self._marcar(self.vendedor)
        d = deuda_alerta(self.env, self.deudor)
        self.assertEqual(d["tiene_cuenta"]["quien"], "Vendedor T81")
        hoy = _local(fields.Datetime.now()).strftime("%d/%m")
        self.assertEqual(d["tiene_cuenta"]["cuando"], hoy)
        # the «saldo already computed» path carries it too
        d = deuda_alerta(self.env, self.deudor, saldo=11000.0)
        self.assertTrue(d["tiene_cuenta"])
        # nothing owed: no mark nor button (only inside the red alert)
        self._marcar(self.vendedor, self.al_dia)
        d = deuda_alerta(self.env, self.al_dia)
        self.assertEqual(d["estado"], "al_dia")
        self.assertIsNone(d["tiene_cuenta"])
        self.assertFalse(d["cuenta_url"])

    def test_order_screen_button_and_form_post(self):
        order = self._order(self.deudor)
        self._login(self.admin)
        csrf, page = self._csrf("/pedidos/%s" % order.id)
        self.assertIn("Marcar: tiene cuenta", page)
        self.assertIn('action="/clientes/%s/tiene-cuenta"' % self.deudor.id, page)
        res = self.url_open("/clientes/%s/tiene-cuenta" % self.deudor.id, allow_redirects=False,
                            data={"csrf_token": csrf, "marcar": "1",
                                  "volver": "/pedidos/%s" % order.id})
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertTrue(res.headers["Location"].endswith("/pedidos/%s" % order.id))
        self.env.invalidate_all()
        self.assertEqual(self.deudor.distri_tiene_cuenta_por_id, self.admin)
        page = self.url_open("/pedidos/%s" % order.id).text
        self.assertIn("Tiene cuenta · Admin T81", page)
        self.assertIn(">Quitar<", page)
        self.assertIn("Debe $ 11.000", page, "the siren stays")
        # a foreign «volver» is ignored
        res = self.url_open("/clientes/%s/tiene-cuenta" % self.deudor.id, allow_redirects=False,
                            data={"csrf_token": csrf, "marcar": "0",
                                  "volver": "https://evil.example/x"})
        self.assertEqual(res.status_code, 303)
        self.assertNotIn("evil", res.headers["Location"])
        self.env.invalidate_all()
        self.assertFalse(self.deudor.distri_tiene_cuenta)

    def test_fetch_from_nueva_venta_and_review_card(self):
        self._login(self.vendedor)
        res = self.url_open("/nueva-venta/catalogo?cliente_id=%s" % self.deudor.id)
        deuda = res.json()["cliente"]["deuda"]
        self.assertIsNone(deuda["tiene_cuenta"])
        csrf, _page = self._csrf("/nueva-venta")
        res = self.url_open(deuda["cuenta_url"], data={"csrf_token": csrf, "marcar": "1"},
                            headers=FETCH)
        self.assertEqual(res.status_code, 200, res.text[:300])
        j = res.json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["deuda"]["estado"], "debe")
        self.assertEqual(j["deuda"]["tiene_cuenta"]["quien"], "Vendedor T81")
        res = self.url_open("/nueva-venta/catalogo?cliente_id=%s" % self.deudor.id)
        self.assertEqual(res.json()["cliente"]["deuda"]["tiene_cuenta"]["quien"], "Vendedor T81")
        # the review card shows the chip
        order = self._order(self.deudor)
        self._login(self.admin)
        page = self.url_open("/revisar").text
        card = page.split('data-id="%s"' % order.id, 1)[1].split("</article>", 1)[0]
        self.assertIn("Debe $ 11.000", card)
        self.assertIn("Tiene cuenta · Vendedor T81", card)
        self.assertIn("data-dn-cuenta", card)

    # ------------------------------------------------------------ 4. record only

    def test_record_only_siren_and_auto_approval_unchanged(self):
        self._marcar(self.admin)
        self.env.invalidate_all()
        self.assertTrue(self.deudor.distri_tiene_cuenta)
        d = deuda_alerta(self.env, self.deudor)
        self.assertEqual(d["estado"], "debe", "the siren stays red")
        self.assertEqual(d["importe"], "$ 11.000")
        self.assertEqual(d["comprobantes"], 2)
        self.assertTrue(d["wa_url"])
        # the auto-approval still skips the debtor
        order = self._order(self.deudor)
        self.assertFalse(order._distri_aprobar_sin_deuda())
        self.assertEqual(order.state, "draft")
        self.assertNotIn("Aprobado solo", " ".join(order.message_ids.mapped("body")))
        # and a /pedido order of his still waits for the approval
        self._login(self.vendedor)
        before = self.env["sale.order"].search([]).ids
        res = post_pedido(self, {
            "renglones": json.dumps([{"id": self.producto.id, "cantidad": 3}]),
            "cliente_id": str(self.deudor.id), "nombre": self.deudor.name,
            "telefono": self.deudor.distri_whatsapp, "domicilio": "Mitre 81, Neuquén",
            "entrega": "domicilio"})
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.env.invalidate_all()
        nuevo = self.env["sale.order"].search([("id", "not in", before)])
        self.assertEqual(len(nuevo), 1)
        self.assertEqual(nuevo.state, "draft")
        # a customer without debt is approved alone, marked or not
        self._marcar(self.admin, self.al_dia)
        order = self._order(self.al_dia)
        self.assertTrue(order._distri_aprobar_sin_deuda())
        self.assertEqual(order.state, "sale")

    # ------------------------------------------------------------ backend list

    def test_backend_list(self):
        self._marcar(self.vendedor)
        action = self.env.ref("distri_pedido.action_partner_tiene_cuenta")
        Partner = self.env["res.partner"].with_user(self.admin)
        marcados = Partner.search(eval(action.domain))  # noqa: S307 (fixed XML domain)
        self.assertIn(self.deudor, marcados)
        self.assertNotIn(self.al_dia, marcados)
        self.assertAlmostEqual(Partner.browse(self.deudor.id).distri_tiene_cuenta_saldo, 11000.0)
        self.assertTrue(self.env.ref("distri_pedido.menu_cobros_tiene_cuenta"))

    # ------------------------------------------------------------ dn.js

    def test_dn_js_draws_the_mark(self):
        """DN.deudaHtml (static/src/kit/dn.js), run in node with the block
        alone: the button when not marked, the chip with «Quitar» when
        marked, nothing of it when nothing is owed."""
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        script = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1] + "/static/src/kit/dn.js", "utf8");
const a = src.indexOf("  function cuentaHtml(d)");
const b = src.indexOf("  DN.deuda = function (el, d)");
const DN = {h: (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";")};
const $ = () => ({content: "TOKEN"});
new Function("DN", "$", src.slice(a, b))(DN, $);
const debe = {estado: "debe", importe: "$ 11.000", detalle: "", wa_url: "", cuenta_url: "/clientes/7/tiene-cuenta"};
console.log(JSON.stringify({
  marcar: DN.deudaHtml(Object.assign({tiene_cuenta: null}, debe)),
  marcado: DN.deudaHtml(Object.assign({tiene_cuenta: {quien: "Ana <b>", cuando: "30/11"}}, debe)),
  al_dia: DN.deudaHtml({estado: "al_dia", importe: "$ 0", cuenta_url: ""}),
}));
"""
        res = subprocess.run([node, "-e", script, root], capture_output=True, text=True,
                             timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertIn("Marcar: tiene cuenta", out["marcar"])
        self.assertIn('name="marcar" value="1"', out["marcar"])
        self.assertIn('action="/clientes/7/tiene-cuenta"', out["marcar"])
        self.assertIn('name="csrf_token" value="TOKEN"', out["marcar"])
        self.assertIn("Tiene cuenta · Ana &#60;b&#62; 30/11", out["marcado"])
        self.assertIn(">Quitar<", out["marcado"])
        self.assertIn('name="marcar" value="0"', out["marcado"])
        self.assertIn("dn-deuda--debe", out["marcado"], "the siren stays")
        self.assertNotIn("cuenta", out["al_dia"])
