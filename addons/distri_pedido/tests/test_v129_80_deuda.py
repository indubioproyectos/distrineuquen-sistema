"""19.0.1.129.80: the customer's debt where the sale is decided
(models/deuda_alerta.py).

1. «Sirena roja»: the customer's net balance (res.partner.
   _distri_account_balance, unapplied payments already netted), the open
   documents (FIFO) and the oldest one, in «Nueva venta» (the catalog JSON
   of the phone and PC layouts), on the order screen (/pedidos/<id>) and on
   the cards of «Pedidos para revisar» (/revisar). Nothing red when the
   balance is zero or in favour. Every daily role sees it; packers and
   drivers do not (they do not use those screens).
2. «Reclamar por WhatsApp»: wa.me to the customer's WhatsApp with the text
   of «Ajustes de deuda» ({cliente} {importe} {comprobantes} {desde}
   {empresa}); without a WhatsApp the button says so.
3. «Aprobar solo pedidos sin deuda» (default ON): a /pedido order (web or
   seller) of a customer at zero or in favour is confirmed on arrival, as
   «Aprobar», with «Aprobado solo: sin deuda» in the chatter. With debt, or
   the setting off, it waits for the approval as before.
4. «Pausar» / «Liberar» on the order screen (administración, gerencia): the
   existing hold (models/revisar.py distri_retenido), so a paused order
   nobody took leaves the packer's queue; the screen says «Pausado» with
   who, when and why. Opening an order in /armado does not take it (129.74).

Synthetic data only."""
import json
import re
from datetime import date
from urllib.parse import unquote

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.controllers.main import LISTA_GENERAL
from odoo.addons.distri_pedido.models.deuda_alerta import (
    PARAM_APROBAR_SIN_DEUDA, PARAM_RECLAMO_TEXTO, TEXTO_RECLAMO, aprobar_sin_deuda_on,
    deuda_alerta, ve_deuda)
from odoo.addons.distri_pedido.models.nueva_venta import PARAM_NUEVA_VENTA
from odoo.addons.distri_pedido.tests.common_pedido import (
    PedidoAbiertoMixin, ensure_company_chart, post_pedido)

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


@tagged("post_install", "-at_install", "distri_v129_80")
class TestV12980Deuda(PedidoAbiertoMixin, HttpCase):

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

        cls.admin = user("admin_t80", "distri_pedido.grupo_administracion")
        cls.gerente = user("gerente_t80", "distri_pedido.grupo_gerencia")
        cls.vendedor = user("vendedor_t80", "distri_pedido.grupo_vendedor")
        cls.armador = user("armador_t80", "distri_pedido.grupo_armador")
        cls.repartidor = user("repartidor_t80", "distri_pedido.grupo_reparto")
        cls.producto = cls.env["product.template"].create({
            "name": "Gaseosa T80", "type": "consu", "list_price": 30000.0,
            "is_published": True, "sale_ok": True, "invoice_policy": "order",
            "taxes_id": [Command.clear()]})
        Partner = cls.env["res.partner"]
        cls.deudor = Partner.create({"name": "Almacen Deudor T80", "company_type": "company",
                                     "distri_whatsapp": "2995001180", "city": "Neuquén",
                                     "user_id": cls.vendedor.id})
        cls.al_dia = Partner.create({"name": "Kiosco Al Dia T80", "company_type": "company",
                                     "distri_whatsapp": "2995001181", "city": "Neuquén",
                                     "user_id": cls.vendedor.id})
        cls.a_favor = Partner.create({"name": "Super A Favor T80", "company_type": "company",
                                      "distri_whatsapp": "2995001182", "city": "Neuquén"})
        cls.sin_wa = Partner.create({"name": "Despensa Sin WA T80", "company_type": "company",
                                     "city": "Neuquén"})
        mov = cls.env["distri.cuenta.movimiento"].sudo()

        def row(partner, fecha, comprobante, debe=0.0, haber=0.0, n=0):
            mov.create({"partner_id": partner.id, "fecha": fecha, "comprobante": comprobante,
                        "concepto": "Factura" if debe else "Pago",
                        "tipo": "factura" if debe else "pago",
                        "debe": debe, "haber": haber, "origen_id": 8000 + n})

        # 10.000 + 5.000 - 4.000 paid: 11.000 in two open documents (FIFO)
        row(cls.deudor, "2026-09-01", "0001/2026/80001", debe=10000.0, n=1)
        row(cls.deudor, "2026-10-01", "0001/2026/80002", debe=5000.0, n=2)
        row(cls.deudor, "2026-10-05", "REC/2026/80003", haber=4000.0, n=3)
        # an invoice and its payment, not applied to it: no false alert
        row(cls.al_dia, "2026-10-01", "0001/2026/80004", debe=7000.0, n=4)
        row(cls.al_dia, "2026-10-02", "REC/2026/80005", haber=7000.0, n=5)
        row(cls.a_favor, "2026-10-02", "REC/2026/80006", haber=3000.0, n=6)
        row(cls.sin_wa, "2026-10-03", "0001/2026/80007", debe=2500.0, n=7)

    def setUp(self):
        super().setUp()
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(PARAM_UI_V2, "1")
        params.set_param(PARAM_NUEVA_VENTA, "1")
        params.set_param(PARAM_APROBAR_SIN_DEUDA, "1")
        params.set_param(PARAM_RECLAMO_TEXTO, "")

    # ------------------------------------------------------------ helpers

    def _login(self, user):
        self.authenticate(user.login, user.login)

    def _order(self, partner, confirm=False, **vals):
        order = self.env["sale.order"].create(dict({
            "partner_id": partner.id,
            "order_line": [Command.create({"product_id": self.producto.product_variant_id.id,
                                           "product_uom_qty": 2, "price_unit": 1000.0})]},
            **vals))
        if confirm:
            order.action_confirm()
        return order

    def _csrf(self, url):
        page = self.url_open(url)
        self.assertEqual(page.status_code, 200, page.text[:300])
        return CSRF_RE.search(page.text).group(1), page.text

    def _post_pedido(self, partner):
        before = self.env["sale.order"].search([]).ids
        res = post_pedido(self, {
            "renglones": json.dumps([{"id": self.producto.id, "cantidad": 3}]),
            "cliente_id": str(partner.id), "nombre": partner.name,
            "telefono": partner.distri_whatsapp or "", "domicilio": "Mitre 80, Neuquén",
            "entrega": "domicilio"})
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.env.invalidate_all()
        return self.env["sale.order"].search([("id", "not in", before)])

    # ------------------------------------------------------------ 1. the alert

    def test_alert_of_a_debtor(self):
        d = deuda_alerta(self.env, self.deudor)
        self.assertEqual(d["estado"], "debe")
        self.assertAlmostEqual(d["saldo"], self.deudor._distri_account_balance())
        self.assertAlmostEqual(d["saldo"], 11000.0)
        self.assertEqual(d["importe"], "$ 11.000")
        self.assertEqual(d["comprobantes"], 2)
        self.assertEqual(d["desde"], "01/09/2026")
        self.assertIn("2 comprobantes", d["detalle"])
        self.assertIn("01/09/2026", d["detalle"])

    def test_no_alert_when_paid_or_in_favour(self):
        d = deuda_alerta(self.env, self.al_dia)
        self.assertEqual(d["estado"], "al_dia")
        self.assertEqual(d["comprobantes"], 0)
        self.assertFalse(d["wa_url"], "nothing to claim")
        d = deuda_alerta(self.env, self.a_favor)
        self.assertEqual(d["estado"], "a_favor")
        self.assertEqual(d["importe"], "$ 3.000")
        self.assertFalse(d["wa_url"])

    def test_who_sees_it(self):
        for user in (self.vendedor, self.admin, self.gerente):
            self.assertTrue(ve_deuda(user), user.login)
        for user in (self.armador, self.repartidor):
            self.assertFalse(ve_deuda(user), user.login)
        self.assertFalse(ve_deuda(self.env.ref("base.public_user")))

    # ------------------------------------------------------------ 2. WhatsApp claim

    def test_claim_link_default_text(self):
        d = deuda_alerta(self.env, self.deudor)
        self.assertTrue(d["wa_url"].startswith("https://wa.me/5492995001180?text="), d["wa_url"])
        texto = unquote(d["wa_url"].split("?text=", 1)[1])
        self.assertEqual(texto, d["mensaje"])
        self.assertIn("Almacen Deudor T80", texto)
        self.assertIn("$ 11.000", texto)
        self.assertIn("2 comprobantes", texto)
        self.assertNotIn("{", texto, "every placeholder filled")
        # voseo, kind
        self.assertIn("tenés", TEXTO_RECLAMO)
        self.assertIn("gracias", TEXTO_RECLAMO.lower())

    def test_claim_link_custom_text_and_no_whatsapp(self):
        self.env["ir.config_parameter"].sudo().set_param(
            PARAM_RECLAMO_TEXTO, "Hola {cliente}: debés {importe} ({comprobantes}) desde el "
                                 "{desde}. {otra}")
        d = deuda_alerta(self.env, self.deudor)
        self.assertEqual(d["mensaje"], "Hola Almacen Deudor T80: debés $ 11.000 (2 comprobantes) "
                                       "desde el 01/09/2026. {otra}")
        d = deuda_alerta(self.env, self.sin_wa)
        self.assertEqual(d["estado"], "debe")
        self.assertFalse(d["wa_url"])
        self.assertTrue(d["sin_whatsapp"])

    def test_settings_wizard(self):
        Config = self.env["distri.deuda.config"]
        wizard = Config.with_user(self.admin).create({})
        self.assertTrue(wizard.aprobar_sin_deuda)
        self.assertEqual(wizard.reclamo_texto, TEXTO_RECLAMO)
        wizard.write({"aprobar_sin_deuda": False, "reclamo_texto": "Hola {cliente}"})
        wizard.action_save()
        self.assertFalse(aprobar_sin_deuda_on(self.env))
        self.assertEqual(deuda_alerta(self.env, self.deudor)["mensaje"],
                         "Hola Almacen Deudor T80")
        with self.assertRaises(AccessError):
            Config.with_user(self.vendedor).create({}).action_save()

    # ------------------------------------------------------------ 1. on the screens

    def test_nueva_venta_shows_it_to_the_seller(self):
        self._login(self.vendedor)
        res = self.url_open("/nueva-venta/catalogo?cliente_id=%s" % self.deudor.id)
        self.assertEqual(res.status_code, 200, res.text[:300])
        deuda = res.json()["cliente"]["deuda"]
        self.assertEqual(deuda["estado"], "debe")
        self.assertEqual(deuda["importe"], "$ 11.000")
        self.assertEqual(deuda["comprobantes"], 2)
        self.assertIn("wa.me/5492995001180", deuda["wa_url"])
        res = self.url_open("/nueva-venta/catalogo?cliente_id=%s" % self.al_dia.id)
        self.assertEqual(res.json()["cliente"]["deuda"]["estado"], "al_dia")
        # the page carries the alert box the script fills
        self.assertIn('id="nv-deuda"', self.url_open("/nueva-venta").text)

    def test_order_screen_and_review_cards(self):
        order = self._order(self.deudor)
        clean = self._order(self.al_dia)
        self._login(self.admin)
        page = self.url_open("/pedidos/%s" % order.id).text
        self.assertIn("dn-deuda--debe", page)
        self.assertIn("Debe $ 11.000", page)
        self.assertIn("Reclamar por WhatsApp", page)
        page = self.url_open("/pedidos/%s" % clean.id).text
        self.assertNotIn("dn-deuda--debe", page)
        self.assertIn("Al día", page)
        page = self.url_open("/revisar").text
        card = page.split('data-id="%s"' % order.id, 1)[1].split("</article>", 1)[0]
        self.assertIn("Debe $ 11.000", card)
        card = page.split('data-id="%s"' % clean.id, 1)[1].split("</article>", 1)[0]
        self.assertNotIn("dn-deuda--debe", card)
        # the seller of the customer sees it on the order screen too
        self._login(self.vendedor)
        order.sudo().user_id = self.vendedor
        self.assertIn("Debe $ 11.000", self.url_open("/pedidos/%s" % order.id).text)

    # ------------------------------------------------------------ 3. auto-approval

    def test_order_without_debt_is_approved_on_arrival(self):
        self._login(self.vendedor)
        order = self._post_pedido(self.al_dia)
        self.assertEqual(len(order), 1)
        self.assertEqual(order.state, "sale")
        self.assertTrue(order._distri_para_armar(), "straight to the packing queue")
        self.assertIn("Aprobado solo: sin deuda", " ".join(order.message_ids.mapped("body")))
        order = self._post_pedido(self.a_favor)
        self.assertEqual(order.state, "sale", "in favour counts as up to date")

    def test_order_with_debt_waits_for_approval(self):
        self._login(self.vendedor)
        order = self._post_pedido(self.deudor)
        self.assertEqual(order.state, "draft")
        self.assertNotIn("Aprobado solo", " ".join(order.message_ids.mapped("body")))

    def test_setting_off_keeps_today_flow(self):
        self.env["ir.config_parameter"].sudo().set_param(PARAM_APROBAR_SIN_DEUDA, "0")
        self._login(self.vendedor)
        self.assertEqual(self._post_pedido(self.al_dia).state, "draft")

    def test_auto_approval_rules(self):
        order = self._order(self.al_dia)
        self.assertTrue(order._distri_aprobar_sin_deuda())
        self.assertEqual(order.state, "sale")
        # a line without a price is never approved alone
        order = self._order(self.al_dia)
        order.order_line[0].price_unit = 0.0
        self.assertFalse(order._distri_aprobar_sin_deuda())
        self.assertEqual(order.state, "draft")
        # a generic customer (anonymous web order) is never approved alone
        generic = self.env["res.partner"].search([("distri_generic_partner", "=", True)], limit=1)
        if generic:
            order = self._order(generic)
            self.assertFalse(order._distri_aprobar_sin_deuda())
            self.assertEqual(order.state, "draft")

    # ------------------------------------------------------------ 4. pause

    def _armado_names(self):
        self._login(self.armador)
        res = self.url_open("/armado")
        self.assertEqual(res.status_code, 200)
        return res.text

    def test_pause_and_release(self):
        order = self._order(self.al_dia, confirm=True)
        # 129.74: opening it in /armado does not take it
        self._login(self.armador)
        self.assertEqual(self.url_open("/armado/pedido/%s" % order.id).status_code, 200)
        self.env.invalidate_all()
        self.assertEqual(order.distri_armado, "pendiente")
        self.assertIn(order.name, self._armado_names())
        self._login(self.admin)
        csrf, page = self._csrf("/pedidos/%s" % order.id)
        self.assertIn("/pedidos/%s/pausar" % order.id, page)
        res = self.url_open("/pedidos/%s/pausar" % order.id, allow_redirects=False,
                            data={"csrf_token": csrf, "motivo": "Debe plata"})
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.env.invalidate_all()
        self.assertTrue(order.distri_retenido)
        self.assertEqual(order.distri_retenido_por_id, self.admin)
        self.assertEqual(order.distri_retenido_motivo, "Debe plata")
        self.assertNotIn(order.name, self._armado_names())
        self._login(self.armador)
        self.assertEqual(self.url_open("/armado/pedido/%s" % order.id).status_code, 404)
        self._login(self.admin)
        csrf, page = self._csrf("/pedidos/%s" % order.id)
        self.assertIn("Pausado", page)
        self.assertIn("Admin T80", page)
        self.assertIn("Debe plata", page)
        res = self.url_open("/revisar/%s/liberar" % order.id, allow_redirects=False,
                            data={"csrf_token": csrf, "volver": "/pedidos/%s" % order.id})
        self.assertEqual(res.status_code, 303)
        self.assertTrue(res.headers["Location"].endswith("/pedidos/%s?hecho=liberado" % order.id),
                        res.headers["Location"])
        self.env.invalidate_all()
        self.assertFalse(order.distri_retenido)
        self.assertIn(order.name, self._armado_names())

    def test_pause_only_for_administration(self):
        order = self._order(self.deudor, confirm=True, user_id=self.vendedor.id)
        self._login(self.vendedor)
        page = self.url_open("/pedidos/%s" % order.id).text
        self.assertNotIn("/pausar", page)
        csrf, _page = self._csrf("/nueva-venta")
        res = self.url_open("/pedidos/%s/pausar" % order.id, allow_redirects=False,
                            data={"csrf_token": csrf, "motivo": "x"})
        self.assertEqual(res.status_code, 403)
        self.env.invalidate_all()
        self.assertFalse(order.distri_retenido)
        # the reason is mandatory
        self._login(self.gerente)
        csrf, _page = self._csrf("/pedidos/%s" % order.id)
        res = self.url_open("/pedidos/%s/pausar" % order.id, allow_redirects=False,
                            data={"csrf_token": csrf, "motivo": " "})
        self.assertEqual(res.status_code, 400)
        self.env.invalidate_all()
        self.assertFalse(order.distri_retenido)

    def test_dates(self):
        # the oldest document's date is the FIFO one of «Deudores»
        from odoo.addons.distri_pedido.models.deudores import debtor_balances
        data = debtor_balances(self.env, self.deudor)[self.deudor.id]
        self.assertEqual(data["oldest_owed"], date(2026, 9, 1))
        self.assertEqual(data["owed_count"], 2)
