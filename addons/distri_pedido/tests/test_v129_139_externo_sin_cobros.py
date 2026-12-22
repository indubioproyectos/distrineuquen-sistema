"""19.0.1.129.139 (owner, 22/12/2026): an external seller (res.users
distri_tipo_vendedor «externo», seller group) only sells: he never collects,
neither cash nor transfers. The seller group alone no longer opens «Subir
comprobante» (comprobante_subir.can_upload), «Acreditar» (acreditar.
can_credit) nor «Cobrar» (cobrar.can_collect); the server refuses and the
entry points are not drawn (Inicio tiles and bottom bar, «Subir comprobante»
of «Mis comprobantes a reclamar», «Cobro en efectivo» of the accounts app).
An internal seller keeps everything, and an external seller with another
role keeps what that role gives (res.users._distri_money_role)."""
import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.models.acreditar import can_credit
from odoo.addons.distri_pedido.models.cobrar import can_collect
from odoo.addons.distri_pedido.models.comprobante_subir import can_upload
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_reparto import RepartoMixin

# 1x1 transparent PNG
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


@tagged("post_install", "-at_install", "distri_v129_139")
class TestExternoSinCobros(RepartoMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls._setup_reparto()
        company = {"company_id": env.company.id, "company_ids": [Command.set(env.company.ids)]}

        def user(login, groups, tipo="interno"):
            new = new_test_user(env, login=login, name=login.replace("_", " ").title(),
                                groups="base.group_user," + groups, **company)
            new.distri_tipo_vendedor = tipo
            return new

        seller = "distri_pedido.grupo_vendedor"
        cls.externo = user("externo_e139", seller, "externo")
        cls.interno = user("interno_e139", seller)
        cls.externo_cajero = user("ext_cajero_e139", seller + ",distri_pedido.grupo_cajero",
                                  "externo")
        cls.externo_reparto = user("ext_reparto_e139", seller + ",distri_pedido.grupo_reparto",
                                   "externo")
        cls.externo_armador = user("ext_armador_e139", seller + ",distri_pedido.grupo_armador",
                                   "externo")
        cls.externo_admin = user("ext_admin_e139", "distri_pedido.grupo_administracion",
                                 "externo")
        cls.customer = env["res.partner"].create({
            "name": "Almacen E139", "company_type": "company", "customer_rank": 1,
            "distri_whatsapp": "2995013901"})
        cls.product = env["product.product"].create({
            "name": "Producto v129.139", "list_price": 100, "type": "consu",
            "taxes_id": [Command.clear()]})

    # ------------------------------------------------------------ the rule

    def test_external_seller_alone_neither_uploads_credits_nor_collects(self):
        self.assertTrue(self.externo._distri_is_external_seller())
        for check in (can_upload, can_credit, can_collect):
            self.assertFalse(check(self.externo), check.__name__)
            self.assertTrue(check(self.interno), check.__name__)

    def test_another_role_wins(self):
        for user in (self.externo_cajero, self.externo_reparto, self.externo_admin):
            for check in (can_upload, can_credit, can_collect):
                self.assertTrue(check(user), (user.login, check.__name__))
        # a packer uploads (19.0.1.115.0) but never collected
        self.assertTrue(can_upload(self.externo_armador))
        self.assertFalse(can_credit(self.externo_armador))
        self.assertFalse(can_collect(self.externo_armador))

    def test_switching_type_applies_at_once(self):
        self.externo.distri_tipo_vendedor = "interno"
        self.assertTrue(can_upload(self.externo))
        self.assertTrue(can_collect(self.externo))
        self.externo.distri_tipo_vendedor = "externo"
        self.assertFalse(can_upload(self.externo))

    # ------------------------------------------------------------ the server refuses

    def test_routes_refused_to_the_external_seller(self):
        self.authenticate(self.externo.login, self.externo.login)
        for url in ("/comprobantes", "/comprobantes/mios", "/comprobantes/hoy",
                    "/comprobantes/clientes?q=E139", "/cobro"):
            res = self.url_open(url, allow_redirects=False)
            self.assertEqual(res.status_code, 403, url)
        before = self.env["distri.receipt.share"].sudo().search_count([])
        res = self.url_open("/comprobantes/compartir", data={"titulo": "x"},
                            files=[("archivos", ("e139.png", PNG, "image/png"))],
                            allow_redirects=False)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.env["distri.receipt.share"].sudo().search_count([]), before)

    def test_routes_open_for_the_internal_seller(self):
        self.authenticate(self.interno.login, self.interno.login)
        for url in ("/comprobantes", "/comprobantes/mios", "/cobro"):
            self.assertEqual(self.url_open(url, allow_redirects=False).status_code, 200, url)

    # ------------------------------------------------------------ entry points

    def test_inicio_has_no_money_tiles(self):
        self.authenticate(self.externo.login, self.externo.login)
        page = self.url_open("/tablero", allow_redirects=False)
        self.assertEqual(page.status_code, 200)
        for href in ('href="/cobro"', 'href="/comprobantes"'):
            self.assertNotIn(href, page.text, href)
        self.authenticate(self.interno.login, self.interno.login)
        page = self.url_open("/tablero", allow_redirects=False)
        for href in ('href="/cobro"', 'href="/comprobantes"'):
            self.assertIn(href, page.text, href)

    def test_accounts_app_hides_cash_collection(self):
        App = self.env["distri.account.app"]
        self.assertFalse(App.with_user(self.externo).app_debtors()["can_collect"])
        self.assertFalse(App.with_user(self.externo).app_list()["can_collect"])
        self.assertTrue(App.with_user(self.interno).app_debtors()["can_collect"])
        self.assertTrue(App.with_user(self.interno).app_list()["can_collect"])

    def test_claim_row_without_upload_for_the_external_seller(self):
        order = self._order(self.customer, self.product, qty=1, price=500)
        route = self.env["distri.route"].sudo().create(
            {"driver_id": self.driver.id, "date": today_ar()})
        stop = route._add_orders(order)
        promise = self.env["distri.promised.transfer"].sudo().create({
            "stop_id": stop.id, "kind": "done", "amount": 500,
            "captured_at": fields.Datetime.now() - timedelta(days=1)})
        Promise = self.env["distri.promised.transfer"]
        row = Promise.with_user(self.externo)._distri_inicio_row("vendedor", promise)
        self.assertEqual(row["subir_url"], "")
        self.assertTrue(row["wa_post"], "claiming by WhatsApp is not collecting")
        row = Promise.with_user(self.interno)._distri_inicio_row("vendedor", promise)
        self.assertEqual(row["subir_url"], "/comprobantes?cliente_id=%d" % self.customer.id)
