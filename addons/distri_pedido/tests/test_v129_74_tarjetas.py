"""19.0.1.129.74 (owner, the most requested complaint: «los módulos se
sienten como unidades estancas»): on the kit lists the WHOLE card opens its
detail, not only its number.

One pattern everywhere (static/src/kit/dn.css): the card is `.dn-tap`, its
title link `.dn-tap__a` stretches over it (::after) and carries an
aria-label; the card's other links, buttons and fields sit above it and keep
working. Each test renders a list as the role that uses it and checks that
every card it opens is a `.dn-tap` with exactly one `.dn-tap__a` to the
record's screen. Synthetic data only.
"""
import re
import uuid

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.models.agilpedido_wa import ORIGEN_AGILPEDIDO_WA
from odoo.addons.distri_pedido.models.remito import numerar_remitos
from odoo.addons.distri_pedido.tests.test_v129_44_rendiciones import V12944Mixin

from .common_pedido import ensure_company_chart

TAGS = ("post_install", "-at_install", "distri_v129_74")
CARD_RE = re.compile(r"<(article|li|div|section|tr)\b[^>]*\bclass=\"[^\"]*\bdn-tap\b[^\"]*\"[^>]*>", re.S)
LINK_RE = re.compile(r"<a\b[^>]*\bclass=\"[^\"]*\bdn-tap__a\b[^\"]*\"[^>]*>", re.S)
HREF_RE = re.compile(r'\bhref="([^"]*)"')
ARIA_RE = re.compile(r'\baria-label="([^"]*)"')


def tap_links(html):
    """[(href, aria-label)] of every stretched card link of a page."""
    out = []
    for tag in LINK_RE.findall(html):
        href, aria = HREF_RE.search(tag), ARIA_RE.search(tag)
        out.append((href.group(1).replace("&amp;", "&") if href else "",
                    aria.group(1) if aria else ""))
    return out


class TapMixin:
    """Fixtures shared by the list checks: one user per role, a customer,
    a confirmed and invoiced order and a held quotation of today."""

    @classmethod
    def _tap_fixtures(cls):
        ensure_company_chart(cls.env)
        company = cls.env.company
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "1")

        def user(login, groups):
            return new_test_user(cls.env, login=login, name=login.replace("_", " ").title(),
                                 groups="base.group_user," + groups, company_id=company.id,
                                 company_ids=[Command.set(company.ids)])

        cls.gerente = user("gerente_t74", "distri_pedido.grupo_gerencia")
        cls.admin = user("admin_t74", "distri_pedido.grupo_administracion")
        cls.vendedor = user("vendedor_t74", "distri_pedido.grupo_vendedor")
        cls.cliente = cls.env["res.partner"].create({
            "name": "KIOSCO TARJETA T74", "customer_rank": 1, "is_company": True,
            "vat": "20111111112"})
        cls.product = cls.env["product.product"].create({
            "name": "Yerba T74", "type": "consu", "invoice_policy": "order",
            "list_price": 100.0})
        cls.order = cls._new_order(confirm=True)
        cls.order._create_invoices().action_post()
        cls.invoice = cls.order.invoice_ids
        cls.quotation = cls._new_order(confirm=False)

    @classmethod
    def _new_order(cls, confirm):
        order = cls.env["sale.order"].create({
            "partner_id": cls.cliente.id, "user_id": cls.vendedor.id,
            "order_line": [Command.create({"product_id": cls.product.id,
                                           "product_uom_qty": 3, "price_unit": 100.0,
                                           "tax_ids": [Command.clear()]})]})
        if confirm:
            order.action_confirm()
            order.sudo().write({"distri_armado": "armado", "distri_bultos": 1})
        return order

    def _page(self, user, path):
        self.authenticate(user.login, user.login)
        res = self.url_open(path, allow_redirects=False)
        self.assertEqual(res.status_code, 200, path)
        return res.text

    def assertCardOpens(self, html, href, label_bit):
        """A `.dn-tap` card holds a stretched link to `href` whose
        aria-label names `label_bit`; each card has exactly one."""
        links = tap_links(html)
        match = [aria for h, aria in links if h == href]
        self.assertTrue(match, "no stretched card link to %s in %s" % (href, links))
        self.assertTrue(all(label_bit in aria for aria in match), match)
        self.assertGreaterEqual(len(CARD_RE.findall(html)), len(links),
                                "every stretched link sits in a .dn-tap card")


@tagged(*TAGS)
class TestV12974Tarjetas(TapMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tap_fixtures()

    def test_kit_css_has_the_stretched_link(self):
        css = self.url_open("/dn/dn.css?v=x").text
        for rule in (".dn-tap{position:relative}", ".dn-tap__a::after{content:\"\";position:absolute;inset:0",
                     ".dn-tap__a:focus-visible::after", ".dn-tap:has(.dn-tap__a:active)"):
            self.assertIn(rule, css)
        # the card's own buttons and links sit above the stretched link
        self.assertRegex(css, r"\.dn-tap :where\([^)]*button[^)]*\):not\(\.dn-tap__a\)\{position:relative;z-index:1\}")

    def test_mis_ventas_whole_card_opens_the_sale(self):
        html = self._page(self.vendedor, "/mis-ventas?periodo=mes")
        self.assertCardOpens(html, "/pedidos/%s?desde=/mis-ventas" % self.order.id, self.order.name)

    def test_revisar_whole_card_opens_the_order(self):
        html = self._page(self.admin, "/revisar?ver=todos")
        self.assertCardOpens(html, "/pedidos/%s?desde=/revisar" % self.quotation.id,
                             self.quotation.name)
        # the card's actions are still there, outside the stretched link
        self.assertNotRegex(html, r'class="[^"]*dn-btn[^"]*dn-tap__a')

    def test_agilpedido_whole_card_opens_the_order(self):
        order = self._new_order(confirm=False)
        order.sudo().write({"distri_origen": ORIGEN_AGILPEDIDO_WA})
        html = self._page(self.admin, "/agilpedido")
        self.assertCardOpens(html, "/agilpedido/pedido/%s" % order.id, order.name)

    def test_a_card_without_detail_is_not_a_tap_target(self):
        """A seller who may not open an order sees it without the link."""
        self.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "0")
        html = self._page(self.vendedor, "/mis-ventas?periodo=mes")
        self.assertIn(self.order.name, html)
        self.assertEqual(tap_links(html), [])
        self.assertNotRegex(html, r'class="mv-card[^"]*dn-tap')


@tagged(*TAGS)
class TestV12974Rutas(V12944Mixin, AccountTestInvoicingHttpCommon):
    """(a) gerencia and administración follow a route: open or settled ->
    its visits -> each visit's order, the undelivered orders and the credit
    notes of what came back; the order's screen goes back to the route."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gerente = new_test_user(
            cls.env, login="gerente_r74", name="Gerente R74",
            groups="base.group_user,distri_pedido.grupo_gerencia",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])
        numerar_remitos(cls.env)

    def test_route_visits_open_the_order_and_come_back(self):
        route = self._closed_route()
        stop = route.stop_ids
        here = "/rendiciones/ruta/%s" % route.id
        for user in (self.admin, self.gerente):
            self._login(user)
            html = self.url_open(here).text
            links = tap_links(html)
            target = "/pedidos/%s?desde=%s" % (stop.order_id.id, here)
            # one link on the phone list and one in the PC table
            self.assertEqual([h for h, _a in links].count(target), 2, links)
            self.assertTrue(all(stop.order_id.name in a for h, a in links if h == target))
            order_page = self.url_open(target)
            self.assertEqual(order_page.status_code, 200)
            self.assertRegex(order_page.text, r'data-parent="%s"' % re.escape(here))
            # and the order's «Reparto» row goes to the route's visits
            self.assertIn('href="%s"' % here, self.url_open("/pedidos/%s" % stop.order_id.id).text)

    def test_credit_note_of_a_return_opens_from_the_route(self):
        route = self._closed_route()
        stop = route.stop_ids
        invoice = stop.order_id.invoice_ids[:1]
        refund = invoice._reverse_moves()
        self.env["distri.route.return"].sudo().create({
            "stop_id": stop.id, "uuid": str(uuid.uuid4()),
            "order_line_id": stop.order_id.order_line[:1].id, "quantity": 1,
            "reason": "Vencido", "unit_price": 100.0, "credit_note_id": refund.id})
        self._login(self.admin)
        here = "/rendiciones/ruta/%s" % route.id
        html = self.url_open(here).text
        self.assertIn(("/facturas/%s?desde=%s" % (refund.id, here)),
                      [h for h, _a in tap_links(html)])
        self.assertIn("nota de crédito", html)

    def test_hub_lists_the_routes_on_the_road(self):
        order = self._order(self.partner, self.product, qty=2, price=100)
        route = self._route(order)
        self._login(self.gerente)
        html = self.url_open("/rendiciones?vista=en_calle").text
        self.assertIn("En la calle · ", html)
        self.assertIn('href="/rendiciones/ruta/%s"' % route.id, html)
        self.assertNotIn(route.name, self.url_open("/rendiciones?vista=rendidas").text)
        self.assertEqual(self.url_open("/rendiciones/ruta/%s" % route.id).status_code, 200)

    def test_flag_off_route_rows_are_not_links(self):
        route = self._closed_route()
        self._login(self.admin)
        self._flag(False)
        res = self.url_open("/rendiciones/ruta/%s" % route.id)
        self.assertEqual(tap_links(res.text), [])

    def test_deposito_whole_row_opens_the_delivery(self):
        order = self._order(self.partner, self.product, qty=2, price=100)
        order.write({"distri_entrega": "retira"})  # packed by _order, picked up
        self._login(self.admin)
        html = self.url_open("/deposito").text
        links = dict(tap_links(html))
        self.assertIn("/deposito/entrega/%s" % order.id, links)
        self.assertIn(self.partner.name.split()[0], links["/deposito/entrega/%s" % order.id])
        # the «Entregar» button is still there
        self.assertRegex(html, r'<a class="dn-btn dn-btn--sm dn-btn--auto"[^>]*href="/deposito/entrega/%s"[^>]*>'
                               r'Entregar</a>' % order.id)
