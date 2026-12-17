"""19.0.1.129.59.1 (#13 + #14): the driver's visit shows each line's price
and opens the order's remito.

- /reparto/api/remito?stop=<id>: the remito (distri_pedido.remito_pedido_
  documento) of that stop's order, for the route's driver or administración
  only; another driver gets 404, a wholesale customer's stays with
  administración (the report's own check);
- the remito shows what was delivered: the quantities the driver reported
  as returned on the stop are taken off its lines, its total and what is
  left to pay;
- the order card (/pedidos/<id>) offers «Remito PDF» to who may print it.
Tests run without wkhtmltopdf output: the report renders as HTML."""
from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.tests.test_reparto import RepartoMixin, _uuid


@tagged("post_install", "-at_install", "distri_v129_59_1")
class TestV129591RemitoReparto(RepartoMixin, HttpCase):

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_reparto()
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}
        cls.admin = new_test_user(cls.env, login="admin_1591r", name="Admin 1591r",
                                  groups="base.group_user,distri_pedido.grupo_administracion",
                                  **company)
        cls.vendedor = new_test_user(cls.env, login="vendedor_1591r", name="Vendedor 1591r",
                                     groups="base.group_user,distri_pedido.grupo_vendedor",
                                     **company)
        cls.product = cls.env["product.product"].create({
            "name": "Agua Remito 1591", "type": "consu", "list_price": 100.0})
        cls.cliente = cls.env["res.partner"].create({
            "name": "Kiosco Remito 1591", "company_type": "company", "street": "Roca 1591"})

    def setUp(self):
        super().setUp()
        self.order = self._order(self.cliente, self.product, qty=10, price=100.0)
        self.route = self._route(self.order)
        self.stop = self.route.stop_ids

    def _remito(self, stop=None):
        return self.url_open("/reparto/api/remito?stop=%s" % (stop or self.stop).id)

    def test_visit_payload_has_the_line_price(self):
        line = self.stop._app_payload()["lines"][0]
        self.assertEqual(line["unit_price"], 100.0)
        self.assertEqual(line["qty"], 10)

    def test_route_driver_and_admin_open_it(self):
        self.authenticate(self.driver.login, self.driver.login)
        res = self._remito()
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertIn(self.order.name, res.text)
        self.assertIn("Agua Remito 1591", res.text)
        self.authenticate(self.admin.login, self.admin.login)
        self.assertEqual(self._remito().status_code, 200)

    def test_other_driver_seller_and_bad_ids_are_refused(self):
        self.authenticate(self.other_driver.login, self.other_driver.login)
        self.assertEqual(self._remito().status_code, 404)
        self.assertEqual(self.url_open("/reparto/api/remito?stop=abc").status_code, 404)
        self.authenticate(self.vendedor.login, self.vendedor.login)
        self.assertIn(self._remito().status_code, (403, 404))

    def test_wholesale_remito_stays_with_administracion(self):
        self.cliente.sudo().distri_lista_oculta = True
        self.authenticate(self.driver.login, self.driver.login)
        self.assertEqual(self._remito().status_code, 403)
        self.authenticate(self.admin.login, self.admin.login)
        self.assertEqual(self._remito().status_code, 200)

    def test_remito_shows_the_delivered_quantities(self):
        line = self.order.order_line
        visit = self._visit(self.stop, returns_answer="yes", returns=[
            {"uuid": _uuid(), "line_id": line.id, "qty": 2, "reason": "Vencido"}], cash=800)
        self.assertEqual(self._sync([self._event(self.route, "visit", visit)])[0]["status"], "ok")
        values = self.order._distri_remito_values()
        self.assertEqual([l["qty"] for l in values["lines"]], [8])
        self.assertEqual(values["lines"][0]["subtotal"], 800.0)
        self.assertEqual(values["total"], "$ 800")
        self.authenticate(self.driver.login, self.driver.login)
        res = self._remito()
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("$ 1.000", res.text)

    def test_order_card_offers_the_remito_to_who_may_print_it(self):
        self.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "1")
        # a production copy has venta_flexible on; this is the order card with it off
        self.env["ir.config_parameter"].sudo().set_param("distri_pedido.venta_flexible", "0")
        url = "/report/pdf/distri_pedido.remito_pedido_documento/%s" % self.order.id
        self.authenticate(self.admin.login, self.admin.login)
        page = self.url_open("/pedidos/%s" % self.order.id)
        self.assertEqual(page.status_code, 200)
        self.assertIn('href="%s"' % url, page.text)
        self.assertIn("Remito PDF", page.text)
