"""19.0.1.129.59.1 (#10): opening an order in /armado only shows it.

Since 19.0.1.98.0 (audit 3b) GET /armado/pedido/<id> took a pending order
for whoever opened it («en armado», distri_armador_id): a packer looking
at an order took it without meaning to. Now the page is read only and the
order is taken only by «Empezar a armar» (POST .../tomar)."""
import re

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

FETCH = {"X-Distri-Fetch": "1"}


@tagged("post_install", "-at_install", "distri_v129_59_1")
class TestV129591Armado(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        groups = "base.group_user,distri_pedido.grupo_armador"
        cls.packer = new_test_user(cls.env, login="armador_1591", name="Armador 1591",
                                   groups=groups, company_id=company.id,
                                   company_ids=[Command.set(company.ids)])
        partner = cls.env["res.partner"].create({"name": "Kiosco Armado 1591"})
        product = cls.env["product.product"].create({
            "name": "Producto 1591", "list_price": 10, "type": "consu",
            "taxes_id": [Command.clear()]})
        pricelist = cls.env["product.pricelist"].create({
            "name": "Lista 1591", "company_id": company.id,
            "currency_id": company.currency_id.id})
        cls.order = cls.env["sale.order"].create({
            "partner_id": partner.id, "pricelist_id": pricelist.id,
            "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 2,
                                           "price_unit": 10, "tax_ids": [Command.clear()]})]})
        cls.order.action_confirm()

    def test_opening_does_not_take_and_empezar_does(self):
        self.authenticate(self.packer.login, self.packer.login)
        for vista in ("tradicional", "tarjetas"):
            self.packer.sudo().distri_armado_vista = vista
            page = self.url_open("/armado/pedido/%s" % self.order.id)
            self.assertEqual(page.status_code, 200, page.text[:300])
            self.env.invalidate_all()
            self.assertEqual(self.order.distri_armado, "pendiente", vista)
            self.assertFalse(self.order.distri_armador_id, vista)
            self.assertIn("Empezar a armar", page.text)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        res = self.url_open("/armado/pedido/%s/tomar" % self.order.id,
                            data={"csrf_token": csrf}, headers=FETCH, allow_redirects=False)
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.env.invalidate_all()
        self.assertEqual((self.order.distri_armado, self.order.distri_armador_id),
                         ("en_armado", self.packer))
