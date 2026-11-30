"""19.0.1.129.87 (owner, 30/11): the screen of the customer change in
«Editar venta». The kit page and the backend dialog pick the customer, the
delivery points follow it, and before «Confirmar» the user sees why not,
the route warning, the money that moves and the new price list, whose prices
only fill the screen when asked. «Ver / editar contacto ›» goes to Contactos
and comes back to the sale. Synthetic data only.
"""
import re
from urllib.parse import quote

from odoo import Command
from odoo.tests import Form, tagged

from odoo.addons.distri_pedido.models.venta_flexible_cliente import EN_RUTA, TRASPASO_CODIGO
from odoo.addons.distri_pedido.models.venta_flexible_pantalla import WIZARD
from odoo.addons.distri_pedido.tests.test_v129_86_editar_cliente import ClienteCommon
from odoo.addons.distri_pedido.tests.test_vf_su2 import VfSu2Case

TAGS = ("post_install", "-at_install", "distri_v129_87")
CONFIRMAR = 'data-barra="confirmar"'


class PantallaCommon(ClienteCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lista.item_ids = [Command.create({
            "applied_on": "0_product_variant", "product_id": cls.p1.id,
            "compute_price": "fixed", "fixed_price": 900.0})]

    def _local(self):
        """A delivery point of the new customer, made after the orders. In
        the test company a new child puts the parent back on the general list
        (not so on the real company), so its list is set again."""
        local = self.env["res.partner"].create({
            "name": "Local Nuevo VF 87", "parent_id": self.nuevo.id, "type": "delivery",
            "street": "Mitre 9", "city": "Neuquén"})
        self.nuevo.property_product_pricelist = self.lista
        return local


@tagged(*TAGS)
class TestPantallaKit(PantallaCommon, VfSu2Case):

    def _form(self, html):
        data = self._fields(html)
        for name in ("cliente", "visto"):
            data[name] = re.search(r'name="%s"[^>]*? value="([^"]*)"' % name, html).group(1)
        data["entrega"] = re.search(
            r'<select id="fi-entrega".*?<option value="(\d+)" selected', html, re.S).group(1)
        return data

    def _pick(self, order, partner, html=None):
        """The customer tapped on the screen: the form comes back to review."""
        html = html or self._get(self._url(order))
        res = self._post(order, self._form(html), cliente=str(partner.id))
        self.assertEqual(res.status_code, 200, res.text[:300])
        return res.text

    def test_the_pickers_are_for_the_editors(self):
        order = self._packed()
        generico = self.env["res.partner"].create({
            "name": "Kiosco Generico VF 87", "distri_generic_partner": True})
        self._login(self.duena)
        html = self._get(self._url(order))
        self.assertIn('id="fi-cliente-q"', html)
        self.assertRegex(html, r'name="cliente" id="fi-cliente" value="%s"' % self.cliente.id)
        self.assertIn('<select id="fi-entrega"', html)
        self.assertIn("Ver / editar contacto ›", html)
        found = self.url_open(self._url(order) + "/clientes?q=Kiosco Nuevo VF").json()["clientes"]
        nombres = [c["nombre"] for c in found]
        self.assertIn("Kiosco Nuevo VF", nombres)
        self.assertNotIn(generico.name, nombres)
        self.assertNotIn(self.cliente.name, self.url_open(
            self._url(order) + "/clientes?q=Almacen VF").text, "not the sale's own")
        # the others: no screen, no search
        self._login(self.cajera)
        self._get(self._url(order), status=403)
        self.assertEqual(self.url_open(self._url(order) + "/clientes?q=Kiosco").status_code, 403)

    def test_customer_and_delivery_point_round_trip(self):
        order = self._packed()
        local = self._local()
        order._distri_link_token_ensure()
        order._distri_generate_receipt_code()
        token, code, seller = order.distri_link_token, order.distri_receipt_code, order.user_id
        self._login(self.duena)
        html = self._pick(order, self.nuevo)
        select = re.search(r'<select id="fi-entrega".*?</select>', html, re.S).group(0)
        self.assertEqual(re.findall(r'<option value="(\d+)"', select),
                         [str(self.nuevo.id), str(local.id)])
        self.assertRegex(select, r'<option value="%s" selected' % local.id)
        self.assertIn("(antes: Almacen VF S0)", html)
        self.assertIn(CONFIRMAR, html)
        self.assertEqual(order.partner_id, self.cliente, "nothing written yet")
        # «Confirmar» with what the review showed
        res = self._post(order, self._form(html))
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertEqual((order.partner_id, order.partner_shipping_id,
                          order.invoice_ids.partner_id), (self.nuevo, local, self.nuevo))
        self.assertEqual((order.distri_link_token, order.distri_receipt_code, order.user_id),
                         (token, code, seller))

    def test_the_route_and_the_money_are_told_before_confirming(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        self._login(self.duena)
        html = self._pick(order, self.nuevo)
        aviso = EN_RUTA % route.driver_id.name
        self.assertRegex(html, r'data-fi-aviso=""><span>%s</span>' % re.escape(aviso))
        self.assertIn(CONFIRMAR, html, "a warning does not block")
        self.assertLess(html.index("data-fi-aviso"), html.index("Productos</h2>"), "on top")
        counter, payment, _caja = self._counter()
        html = self._pick(counter, self.nuevo)
        dinero = re.search(r'data-fi-dinero="">(.*?)</ul>', html, re.S).group(1)
        self.assertIn("El cobro %s" % payment.name, dinero)
        self.assertIn("pasa a Kiosco Nuevo VF", dinero)

    def test_a_refusal_blocks_confirm(self):
        order = self._packed()
        generico = self.env["res.partner"].create({
            "name": "Pedidos web VF 87", "distri_generic_partner": True})
        before = self._before(order)
        self._login(self.duena)
        html = self._pick(order, generico)
        self.assertRegex(html, r'data-fi-motivo=""><span>[^<]*genérico')
        self.assertNotIn(CONFIRMAR, html)
        res = self._post(order, self._form(html))
        self.assertEqual(res.status_code, 400)
        self.assertIn("genérico", res.text)
        self.assertEqual(self._state(order), before)

    def test_the_price_button_fills_the_screen_only(self):
        order = self._packed()
        precios = order.order_line.mapped("price_unit")
        self._login(self.duena)
        html = self._pick(order, self.nuevo)
        self.assertIn("El cliente nuevo tiene otra lista (Mayorista VF 86).", html)
        self.assertIn("Usar precios de la lista de Mayorista VF 86", html)
        res = self._post(order, self._form(html), accion="precios")
        self.assertEqual(res.status_code, 200, res.text[:300])
        row = re.search(r'value="%s"/>.*?name="precio"[^>]*? value="([^"]*)"'
                        % self._line(order, self.p1).id, res.text, re.S)
        self.assertEqual(row.group(1), "900")
        self.assertEqual(order.order_line.mapped("price_unit"), precios, "not saved")
        self.assertEqual(order.partner_id, self.cliente)
        # confirmed: the screen's prices are the sale's
        self.assertEqual(self._post(order, self._form(res.text)).status_code, 303)
        self.assertEqual(self._line(order, self.p1).price_unit, 900.0)

    def test_the_contact_link_comes_back_to_the_sale(self):
        order = self._packed()
        self._login(self.duena)
        html = self._pick(order, self.nuevo)
        volver = "/pedidos/%s/editar?cliente=%s" % (order.id, self.nuevo.id)
        link = "/clientes/%s/editar?volver=%s" % (self.nuevo.id, quote(volver, safe="/"))
        self.assertIn('href="%s"' % link, html)
        page = self._get(link)
        self.assertIn('name="volver" value="%s"' % volver, page)
        self.assertIn('href="%s"' % volver, page, "«Volver sin guardar» goes back too")
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        res = self.url_open(link, allow_redirects=False, data={
            "csrf_token": csrf, "volver": volver, "nombre": self.nuevo.name,
            "calle": "Alem 40", "ciudad": "Neuquén", "lista": str(self.lista.id),
            "entrega_calle": "Mitre 9", "entrega_ciudad": "Neuquén"})
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertTrue(res.headers["Location"].endswith(volver))
        local = self.nuevo.child_ids.filtered(lambda c: c.type == "delivery")
        self.assertTrue(local, "a new punto de venta")
        html = self._get(volver)
        self.assertRegex(html, r'name="cliente" id="fi-cliente" value="%s"' % self.nuevo.id)
        self.assertRegex(html, r'<option value="%s" selected' % local.id)
        # only «Editar venta» is a way back
        for malo in ("https://otro.com/pedidos/1/editar", "/pedidos/1/editar/../../web",
                     "//otro.com"):
            page = self._get("/clientes/%s/editar?volver=%s" % (self.nuevo.id, quote(malo)))
            self.assertNotIn('name="volver" value="%s"' % malo, page)
            self.assertNotIn('href="%s"' % malo, page)


@tagged(*TAGS)
class TestPantallaBackend(PantallaCommon):

    def test_the_dialog_reloads_addresses_and_previews(self):
        order = self._packed()
        local = self._local()
        route = self._route([order], on_road=True)
        wizard = self.env[WIZARD].with_user(self.duena).browse(
            order.with_user(self.duena).action_distri_editar_venta()["res_id"])
        self.assertEqual((wizard.cliente_id, wizard.cliente_avisos), (self.cliente, False))
        with Form(wizard) as form:
            form.cliente_id = self.nuevo
            self.assertEqual(form.entrega_id, local)
            self.assertIn(EN_RUTA % route.driver_id.name, form.cliente_avisos)
            self.assertEqual(form.lista_aviso, "El cliente nuevo tiene otra lista (Mayorista VF 86).")
            self.assertFalse(form.cliente_motivos)
        wizard.action_usar_precios()
        self.assertEqual(wizard.line_ids.filtered(
            lambda l: l.product_id == self.p1).precio, 900.0)
        self.assertEqual(self._line(order, self.p1).price_unit, 1000.0, "not saved")
        wizard.action_confirmar()
        self.assertEqual((order.partner_id, order.partner_shipping_id), (self.nuevo, local))
        self.assertEqual(self._line(order, self.p1).price_unit, 900.0)


@tagged(*TAGS)
class TestPlataSigueALaVenta(PantallaCommon):
    """Owner, 30/11: what was applied to the voucher follows the sale, but
    a payment of another sale of the old customer goes back to him."""

    def _transferencia(self, amount, memo):
        bank = self.env["account.journal"].sudo().search(
            [("type", "=", "bank"), ("company_id", "=", self.env.company.id)], limit=1)
        payment = self.env["account.payment"].sudo().create({
            "payment_type": "inbound", "partner_type": "customer", "amount": amount,
            "partner_id": self.cliente.id, "journal_id": bank.id, "memo": memo})
        payment.with_context(distri_caja_no_instant=True).action_post()
        return payment

    def test_an_unlinked_transfer_follows_the_sale(self):
        order = self._packed()
        pago = self._transferencia(12500, "Transferencia sin pedido")
        pago._distri_aplicar(self.cliente)
        self.assertEqual(self._owed(order), [0])
        dinero = order.with_user(self.editor).distri_editar_cliente_previa(
            self.nuevo.id)["dinero"]
        self.assertEqual(len(dinero), 1)
        self.assertIn("aplicado a esta venta pasa a Kiosco Nuevo VF", dinero[0])
        self._cambiar(order)
        self.env.invalidate_all()
        traspaso = self.env["account.move"].sudo().search(
            [("journal_id.code", "=", TRASPASO_CODIGO), ("ref", "ilike", order.name)])
        self.assertEqual((len(traspaso), traspaso.amount_total), (1, 12500))
        self.assertEqual(self._applied(order), [(traspaso.name, 12500)])
        self.assertEqual((order.invoice_ids.partner_id, order.invoice_ids.amount_residual),
                         (self.nuevo, 0))
        self.assertEqual(pago.partner_id, self.cliente, "the payment is not touched")
        self.assertEqual(self._saldos(), (0, 0), "old customer nets zero")

    def test_a_payment_of_another_sale_goes_back(self):
        older, order = self._packed(), self._packed()
        pago = self._transferencia(20000, "Transferencia · %s" % older.name)
        pago._distri_aplicar(self.cliente)
        self.assertEqual(self._owed(older, order), [0, 5000])
        dinero = order.with_user(self.editor).distri_editar_cliente_previa(
            self.nuevo.id)["dinero"]
        self.assertTrue(dinero and "es de otra venta: vuelve a la cuenta de Almacen VF S0"
                        in dinero[0], dinero)
        self._cambiar(order)
        self.assertEqual(self._owed(older, order), [0, 12500])
        self.assertEqual(self._saldos(), (-7500, 12500))
        self.assertFalse(self.env["account.move"].sudo().search(
            [("journal_id.code", "=", TRASPASO_CODIGO), ("ref", "ilike", order.name)]))
