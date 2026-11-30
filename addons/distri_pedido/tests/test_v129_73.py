"""19.0.1.129.73 (users' complaints, 30/11/2026).

1. «Cuentas»: a voucher opened from the statement shows WHAT WAS SOLD first
   (products, quantities, unit prices, line subtotals, total), drawn by the
   order/invoice screens' shared template (views/fichas.xml ficha_lineas),
   with the price-list headings only for who sees the hidden lists. The
   accounting details go under «Más datos». Credit notes too.
2. Parcels: «Pago en destino» - the customer pays the goods when picking the
   parcel up; the amount to collect travels with the order, the driver's
   app and the dispatched parcel, which tracks «Cobrado en destino» and
   «Rendido» (models/encomienda.py).
Synthetic data only.
"""
import os
import re

from odoo import Command
from odoo.exceptions import UserError
from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.tests.common_pedido import ensure_company_chart
from odoo.addons.distri_pedido.tests.test_encomiendas import EncomiendaMixin
from odoo.addons.distri_pedido.tests.test_origen_precio import OrigenMixin
from odoo.addons.distri_pedido.tests.test_v129_53_planilla import PlanillaCase

TAGS = ("post_install", "-at_install", "distri_v129_73")


def _text(html):
    """The visible text of an html fragment, one space between words."""
    return " ".join(re.sub(r"<[^>]+>", " ", html or "").split())


@tagged(*TAGS)
class TestV12973CuentasComprobante(OrigenMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_company_chart(cls.env)
        cls._fixtures_origen()
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}
        cls.admin = new_test_user(cls.env, login="admin_v173", name="Admin V173",
                                  groups="base.group_user,distri_pedido.grupo_administracion",
                                  **company)
        cls.seller = new_test_user(cls.env, login="vendedor_v173", name="Vendedor V173",
                                   groups="base.group_user,distri_pedido.grupo_vendedor",
                                   **company)

    def _invoice(self, order, move_type="out_invoice"):
        move = self.env["account.move"].create({
            "move_type": move_type, "partner_id": order.partner_id.id,
            "invoice_line_ids": [Command.create({
                "product_id": line.product_id.id, "quantity": line.product_uom_qty,
                "price_unit": line.price_unit, "tax_ids": [Command.clear()],
                "sale_line_ids": [Command.set(line.ids)]}) for line in order.order_line]})
        move.action_post()
        return move

    def _detail(self, user, move):
        partner = move.partner_id.commercial_partner_id
        row = next(r for r in partner._distri_statement_rows()
                   if r["res_model"] == "account.move" and r["res_id"] == move.id)
        return self.env["distri.account.app"].with_user(user).app_line(partner.id, row["line_key"])

    def test_invoice_shows_what_was_sold_grouped_for_administracion(self):
        order = self._order(self.listas["c_s3_1"], [(self.p, 3), (self.kiel, 2), (self.f, 1)])
        invoice = self._invoice(order)
        detail = self._detail(self.admin, invoice)
        venta = detail["vendido"]
        self.assertEqual(venta["total"], 26700.0)
        self.assertEqual(venta["total_text"], "$ 26.700")
        text = _text(venta["lineas_html"])
        for name, qty, price, sub in ((self.kiel.display_name, "2", "$ 9.000", "$ 18.000"),
                                      (self.f.display_name, "1", "$ 2.700", "$ 2.700"),
                                      (self.p.display_name, "3", "$ 2.000", "$ 6.000")):
            self.assertIn(name, text)
            self.assertIn("%s %s" % (qty, name), text, "quantity before the product")
            self.assertIn(price, text)
            self.assertIn(sub, text)
        # the price-list headings of 129.71, in their order, with subtotals
        self.assertIn('class="fi-lines"', venta["lineas_html"], "the shared ficha_lineas")
        self.assertLess(text.index("Lista distribuidora"), text.index("Lista general"))
        self.assertIn("Subtotal Lista distribuidora $ 20.700", text)
        # the accounting details are still there (under «Más datos» in the app)
        self.assertIn("journal", detail)

    def test_seller_sees_the_lines_without_the_hidden_list_headings(self):
        order = self._order(self.listas["c_s3_1"], [(self.p, 3), (self.kiel, 2)])
        detail = self._detail(self.seller, self._invoice(order))
        text = _text(detail["vendido"]["lineas_html"])
        self.assertIn(self.kiel.display_name, text)
        self.assertIn("$ 18.000", text)
        self.assertNotIn("Lista distribuidora", text)
        self.assertNotIn("Lista general", text)

    def test_credit_note_shows_its_lines_the_same_way(self):
        order = self._order(self.listas["general"], [(self.p, 2)])
        refund = self._invoice(order, "out_refund")
        detail = self._detail(self.admin, refund)
        text = _text(detail["vendido"]["lineas_html"])
        self.assertIn("2 %s" % self.p.display_name, text)
        self.assertIn("$ 4.000", text)
        self.assertEqual(detail["vendido"]["titulo"], "Qué se devolvió")
        self.assertEqual(self._detail(self.admin, self._invoice(order))["vendido"]["titulo"],
                         "Qué se vendió")

    def test_a_payment_has_no_lines(self):
        journal = self.env["account.journal"].search(
            [("type", "=", "cash"), ("company_id", "=", self.env.company.id)], limit=1)
        payment = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": self.cliente.id,
            "amount": 500.0, "journal_id": journal.id, "memo": "Pago V173"})
        payment.action_post()
        self.assertNotIn("vendido", self._detail(self.admin, payment.move_id))

    def test_app_draws_the_lines_first_and_the_rest_under_mas_datos(self):
        path = os.path.join(get_module_path("distri_pedido"), "static", "src", "cuentas",
                            "cuentas_app.js")
        with open(path, encoding="utf-8") as handle:
            js = handle.read()
        body = js[js.index("function viewLine()"):js.index("function cashView(")]
        self.assertIn("L.vendido", body)
        self.assertIn("Más datos", body)
        self.assertLess(body.index("L.vendido"), body.index('["Diario"'),
                        "what was sold comes before the accounting details")
        self.assertLess(body.index("<details"), body.index('["Diario"'))


@tagged(*TAGS)
class TestV12973PagoEnDestino(EncomiendaMixin, AccountTestInvoicingCommon):

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_encomiendas()

    def test_amount_defaults_to_the_order_total(self):
        order = self._parcel_order()
        self.assertFalse(order.distri_pago_destino)
        self.assertEqual(order._distri_pago_destino_importe(), 0.0)
        order.distri_pago_destino = True
        self.assertEqual(order._distri_pago_destino_importe(), order.amount_total)
        order.distri_pago_destino_monto = 45000
        self.assertEqual(order._distri_pago_destino_importe(), 45000)
        self.assertIn("Pago en destino: $ 45.000", order.distri_encomienda_resumen)

    def test_driver_app_and_dispatched_parcel_carry_the_amount(self):
        order = self._parcel_order()
        order.write({"distri_pago_destino": True, "distri_pago_destino_monto": 60000})
        route = self._route(order)
        stop = route._app_payload()["stops"][0]
        self.assertEqual(stop["parcel"]["cod"], 60000)
        self.assertEqual(stop["parcel"]["cod_label"], "Pago en destino: cobrar $ 60.000")
        res = self._dispatch(route, route.stop_ids)
        self.assertEqual(res[0]["status"], "ok", res)
        parcel = route.stop_ids.parcel_id
        self.assertEqual(parcel.cod_amount, 60000)
        self.assertEqual(parcel.cod_state, "pending")
        self.assertIn("Pago en destino: $ 60.000", parcel.message_text)
        # an order without it: nothing to collect, no state
        other = self._parcel_order(partner=self.env["res.partner"].create(
            {"name": "Z - KIOSCO SIN COD"}))
        route2 = self._route(other)
        self.assertFalse(route2._app_payload()["stops"][0]["parcel"]["cod"])
        self._dispatch(route2, route2.stop_ids)
        self.assertFalse(route2.stop_ids.parcel_id.cod_state)
        self.assertNotIn("Pago en destino", route2.stop_ids.parcel_id.message_text)

    def test_collected_then_settled_by_administracion_only(self):
        order = self._parcel_order()
        order.distri_pago_destino = True
        route = self._route(order)
        self._dispatch(route, route.stop_ids)
        parcel = route.stop_ids.parcel_id
        with self.assertRaises(UserError):
            parcel.with_user(self.seller).action_cod_collected()
        with self.assertRaisesRegex(UserError, "cobrado"):
            parcel.action_cod_settled()
        parcel.action_cod_collected()
        self.assertEqual(parcel.cod_state, "collected")
        self.assertTrue(parcel.cod_collected_at)
        parcel.action_cod_settled()
        self.assertEqual(parcel.cod_state, "settled")
        self.assertEqual(parcel.cod_settled_by_id, self.env.user)
        self.assertTrue(parcel.cod_settled_at)
        # the chatter keeps the history (AccountTestInvoicingCommon disables
        # tracking in its environment: the field's own flag is checked)
        self.assertTrue(parcel._fields["cod_state"].tracking)
        self.assertEqual(self.env["distri.parcel"].search_count(
            [("id", "=", parcel.id), ("cod_state", "in", ("pending", "collected"))]), 0)


@tagged(*TAGS)
class TestV12973NuevaVentaPagoEnDestino(PlanillaCase):

    def test_nueva_venta_parcel_with_pago_en_destino(self):
        self._flags()
        self._login(self.admin)
        res = self._crear("armar", encomienda="1", enc_nombre="Rosa Quiroga",
                          enc_dni="30111222", enc_localidad="Zapala",
                          enc_pago_destino="1", enc_pago_destino_monto="9.500")
        order = self._order_of(res)
        self.assertTrue(order.distri_encomienda)
        self.assertTrue(order.distri_pago_destino)
        self.assertEqual(order.distri_pago_destino_monto, 9500)
        # blank amount: the order's total
        res = self._crear("armar", encomienda="1", enc_nombre="Rosa Quiroga",
                          enc_dni="30111222", enc_localidad="Zapala", enc_pago_destino="1")
        order = self._order_of(res)
        self.assertTrue(order.distri_pago_destino)
        self.assertEqual(order._distri_pago_destino_importe(), order.amount_total)
        # the screen offers it inside the parcel block
        page = self.url_open("/nueva-venta/planilla").text
        self.assertIn('name="enc_pago_destino"', page)
        self.assertIn("Pago en destino", page)
        self.assertIn('name="enc_pago_destino"', self.url_open("/nueva-venta").text)
