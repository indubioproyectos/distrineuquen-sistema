"""19.0.1.129.107 (owner, 03/12/2026): quotations, sale orders and customer
invoices print in the design of the remito (models/documentos.py,
views/documentos.xml)."""
import re
from unittest.mock import patch

from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.models.documentos import INVOICE_TEMPLATE


def _text(html):
    html = html.decode() if isinstance(html, bytes) else html
    body = html.split("<body", 1)[1]
    return " ".join(re.sub(r"<[^>]+>", " ", body).split())


@tagged("post_install", "-at_install", "distri_v129_107")
class TestV129107Documentos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.partner = cls.env["res.partner"].create({
            "name": "Kiosco Documentos 107", "company_type": "company",
            "street": "Belgrano 107", "city": "Neuquén", "vat": "20123456786"})
        cls.agua = cls.env["product.product"].create({
            "name": "Agua Documentos 107", "type": "consu", "list_price": 100.0})
        cls.soda = cls.env["product.product"].create({
            "name": "Soda Documentos 107", "type": "consu", "list_price": 50.0})
        cls.iva = cls.env["account.tax"].create({
            "name": "IVA 21% doc107", "amount": 21.0, "amount_type": "percent",
            "type_tax_use": "sale", "company_id": cls.company.id})

    def _order(self, taxes=None):
        return self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "validity_date": "2026-12-20",
            "order_line": [
                Command.create({"display_type": "line_section", "name": "Bebidas sin gas"}),
                Command.create({"product_id": self.agua.id, "product_uom_qty": 3,
                                "price_unit": 100.0,
                                "tax_ids": [Command.set(taxes.ids)] if taxes else [Command.clear()]}),
                Command.create({"display_type": "line_note", "name": "Entregar por la tarde"}),
                Command.create({"product_id": self.soda.id, "product_uom_qty": 2,
                                "price_unit": 50.0, "tax_ids": [Command.clear()]}),
            ],
        })

    def _sale_html(self, order, report="sale.action_report_saleorder"):
        return _text(self.env["ir.actions.report"]._render_qweb_html(report, order.ids)[0])

    def _invoice_html(self, move, report="account.account_invoices"):
        return _text(self.env["ir.actions.report"]._render_qweb_html(report, move.ids)[0])

    def _invoice(self, order):
        if order.state in ("draft", "sent"):
            order.action_confirm()
        invoice = order._create_invoices()
        invoice.invoice_date = "2026-12-03"
        invoice.action_post()
        return invoice

    # ---------------------------------------------------------- sale order

    def test_quotation_in_the_remito_design(self):
        order = self._order()
        text = self._sale_html(order)
        for piece in ("PRESUPUESTO", order.name, "Cliente", "Kiosco Documentos 107", "Entrega",
                      "Cant.", "Producto", "Precio", "Subtotal",
                      "Bebidas sin gas", "Entregar por la tarde",
                      "Agua Documentos 107", "$ 300", "Soda Documentos 107", "$ 100",
                      "Total del presupuesto", "$ 400", "Válido hasta el 20/12/2026",
                      "PARA TRANSFERIR", "Documento no válido como factura.",
                      order._distri_stock_notice(short=True)):
            self.assertIn(piece, text)
        for absent in ("ORDEN DE VENTA", "Lista distribuidora", "Lista general",
                       "Otros pedidos pendientes", "CANCELADO", "debía", "bultos"):
            self.assertNotIn(absent, text)
        # one plain list: the section is a simple row, never a price-list
        # heading with its own subtotal
        self.assertEqual(text.count("$ 400"), 1)
        # the raw action of sale_pdf_quote_builder prints the same document
        raw = self.env.ref("sale_pdf_quote_builder.action_report_saleorder_raw",
                           raise_if_not_found=False)
        if raw:
            self.assertIn("Total del presupuesto", self._sale_html(order, raw.report_name))

    def test_price_with_tax_included_like_the_remito(self):
        order = self._order(taxes=self.iva)
        text = self._sale_html(order)
        self.assertIn("$ 121", text)        # 100 + 21%
        self.assertIn("$ 363", text)        # 3 x 121
        self.assertIn("$ 463", text)        # 363 + 100

    def test_confirmed_order_never_shows_the_invoice(self):
        order = self._order()
        invoice = self._invoice(order)
        text = self._sale_html(order)
        for piece in ("ORDEN DE VENTA", "Total del pedido", "$ 400"):
            self.assertIn(piece, text)
        for absent in ("PRESUPUESTO", "Total del presupuesto", "Válido hasta", invoice.name):
            self.assertNotIn(absent, text)

    def test_cancelled_order_has_the_banner(self):
        order = self._order()
        order._action_cancel()
        self.assertIn("CANCELADO", self._sale_html(order))

    # ------------------------------------------------------------- invoice

    def test_customer_invoice_in_the_remito_design_with_its_fiscal_data(self):
        self.company.vat = "30712345671"
        order = self._order(taxes=self.iva)
        invoice = self._invoice(order)
        self.assertEqual(invoice._get_name_invoice_report(), INVOICE_TEMPLATE)
        text = self._invoice_html(invoice)
        # the CUITs, formatted (30-71234567-1) when the partner's identification
        # is a CUIT, as on a production copy (l10n_ar_formatted_vat)
        self.assertRegex(text, r"30-?71234567-?1")
        self.assertRegex(text, r"20-?12345678-?6")
        for piece in ("FACTURA", invoice.name, "Fecha 03/12/2026", "Emisor", "Cliente",
                      "CUIT", "Kiosco Documentos 107",
                      "Fecha de emisión", "Origen", order.name, "% IVA",
                      "Agua Documentos 107", "Bebidas sin gas", "Entregar por la tarde",
                      "Total", "$ 463"):
            self.assertIn(piece, text)
        for absent in ("NOTA DE CRÉDITO", "Lista distribuidora", "BORRADOR",
                       "Documento no válido como factura."):
            self.assertNotIn(absent, text)
        # VAT discriminated (no Argentine document): the tax row in the totals
        values = invoice._distri_factura_values()
        self.assertTrue(any(v == "$ 63" for _label, v in values["rows"]), values["rows"])
        self.assertIn("dd-factura", self.env["ir.actions.report"]._render_qweb_html(
            "account.account_invoices_without_payment", invoice.ids)[0].decode())

    def test_payments_and_the_amount_due(self):
        order = self._order()
        invoice = self._invoice(order)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids).create({
                "amount": 150.0, "payment_date": "2026-12-04"})._create_payments()
        text = self._invoice_html(invoice)
        self.assertIn("Pagado el 04/12/2026", text)
        self.assertIn("Saldo adeudado", text)
        self.assertIn("$ 250", text)
        self.assertNotIn("Pagado el", self._invoice_html(
            invoice, "account.account_invoices_without_payment"))

    def test_credit_note_title(self):
        invoice = self._invoice(self._order())
        refund = invoice._reverse_moves()
        refund.action_post()
        self.assertEqual(refund._get_name_invoice_report(), INVOICE_TEMPLATE)
        text = self._invoice_html(refund)
        self.assertIn("NOTA DE CRÉDITO", text)
        self.assertNotIn("FACTURA", text)

    def test_vendor_bill_keeps_its_template(self):
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.partner.id,
            "invoice_date": "2026-12-03",
            "invoice_line_ids": [Command.create({"name": "Flete", "price_unit": 10.0,
                                                 "tax_ids": [Command.clear()]})]})
        self.assertNotEqual(bill._get_name_invoice_report(), INVOICE_TEMPLATE)
        self.assertNotIn("dd-factura", self.env["ir.actions.report"]._render_qweb_html(
            "account.account_invoices", bill.ids)[0].decode())

    # ---------------------------------------------------------- paper format

    def test_documents_print_on_the_remito_paper_format(self):
        paper = self.env.ref("distri_pedido.paperformat_a4_hoja_ruta")
        seen = []
        Report = type(self.env["ir.actions.report"])

        def fake_run(report_self, bodies, report_ref=False, **kwargs):
            seen.append(report_self._get_report(report_ref).get_paperformat())
            return b"%PDF-1.4"

        order = self._order()
        invoice = self._invoice(self._order())
        with patch.object(Report, "_run_wkhtmltopdf", fake_run):
            for ref, ids in (("sale.action_report_saleorder", order.ids),
                             ("account.account_invoices", invoice.ids)):
                try:
                    self.env["ir.actions.report"].with_context(
                        force_report_rendering=True)._render_qweb_pdf_prepare_streams(
                        ref, {}, res_ids=ids)
                except Exception:  # the fake PDF is not a real one: only the format matters
                    pass
        self.assertEqual(seen, [paper, paper])
        self.assertNotEqual(self.env["ir.actions.report"]._get_report(
            "account.account_invoices").get_paperformat(), paper)
