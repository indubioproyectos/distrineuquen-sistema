"""19.0.1.129.107 (owner, 03/12/2026): quotations, sale orders and customer
invoices print with the look of the remito and the route sheet
(views/hoja_ruta.xml, views/documentos.xml).

- Presupuesto / orden de venta (sale.action_report_saleorder and
  sale_pdf_quote_builder's «raw» action, both on sale.report_saleorder_raw):
  the remito's header, Cliente and Entrega boxes, one plain list of the
  order lines with the price tax included, the total, the stock legend and
  the transfer alias. Never the previous debt, the other pending orders or
  an invoice number (the customer never sees the invoice).
- Factura / nota de crédito (out_invoice / out_refund through
  account.report_invoice): the same look with every fiscal element the
  Argentine template prints (l10n_ar, when installed and the journal uses
  documents): the letter box with the document code, point of sale and
  number, the company's CUIT, IIBB, start of activities and VAT condition,
  the customer's identification and VAT condition, VAT discriminated only
  on «A» documents, the totals, the amount in words, the payment terms and
  the CAE when the electronic invoicing fields exist. Vendor bills and the
  pre-printed point of sale keep their original template.

All of them on the remito's A4 paper format (8 mm margins) instead of the
company's (52 mm top for the external header these documents do not use).
"""
from odoo import models
from odoo.tools import formatLang, html2plaintext, is_html_empty

from .hoja_ruta import _address, _ar_date, _phone, _qty, company_lines, transfer_account
from .reparto import _money

INVOICE_TEMPLATE = "distri_pedido.factura_documento"
SALE_REPORTS = ("sale.report_saleorder", "sale.report_saleorder_raw")
INVOICE_REPORTS = ("account.report_invoice", "account.report_invoice_with_payments")
PAPERFORMAT = "distri_pedido.paperformat_a4_hoja_ruta"
# l10n_ar: MiPyME credit invoice / debit / credit notes (amount in words, CBU)
MIPYME_WORDS = ("201", "202", "203", "206", "207", "208", "211", "212", "213")
MIPYME_CBU = ("201", "206", "211", "202", "207", "212")


def _date(value):
    return value.strftime("%d/%m/%Y") if value else ""


def _plain(html):
    """An html field as one paragraph of text, or ""."""
    if not html or is_html_empty(html):
        return ""
    return " ".join(html2plaintext(html, include_references=False).split())


class SaleOrderDocumento(models.Model):
    _inherit = "sale.order"

    def _distri_presupuesto_values(self):
        """The quotation / sale order printed in the remito's design."""
        self.ensure_one()
        order = self.sudo()
        quotation = order.state in ("draft", "sent", "cancel")
        lines = []
        for line in order.order_line.sorted(lambda l: (l.sequence, l.id)):
            if line.display_type in ("line_section", "line_subsection"):
                lines.append({"kind": "section", "text": line.name or ""})
            elif line.display_type == "line_note":
                lines.append({"kind": "note", "text": line.name or ""})
            elif not line.display_type and line.product_uom_qty and not line.is_downpayment:
                unit = line.price_total / line.product_uom_qty
                lines.append({
                    "kind": "product",
                    "qty_text": _qty(line.product_uom_qty),
                    "product": line.product_id.with_context(display_default_code=False).display_name,
                    "price_text": _money(unit),
                    "subtotal_text": _money(line.price_total),
                })
        partner = order.partner_id
        phone = _phone(order)
        client = [_address(order), "Tel. %s" % phone if phone else ""]
        stop = order._distri_active_stop()
        return {
            "kind": "PRESUPUESTO" if quotation else "ORDEN DE VENTA",
            "cancelled": order.state == "cancel",
            "number": order.name,
            "date": _date(_ar_date(order.date_order)) if order.date_order else "",
            "valid_until": _date(order.validity_date) if quotation and order.validity_date else "",
            "client_name": partner._distri_app_name(),
            "client": " · ".join(x for x in client if x),
            "delivery": order._distri_delivery_line(stop, parcels=bool(order.distri_bultos)),
            "lines": lines,
            "total_label": "Total del presupuesto" if quotation else "Total del pedido",
            "total": _money(order.amount_total),
            "stock_notice": order._distri_stock_notice(short=True),
            "account": transfer_account(self.env),
            "company": company_lines(self.env),
        }


class AccountMoveDocumento(models.Model):
    _inherit = "account.move"

    def _distri_ar_documents(self):
        """Whether l10n_ar prints this move with its Argentine document
        (its own condition in l10n_ar's _get_name_invoice_report)."""
        self.ensure_one()
        return bool(hasattr(self, "_l10n_ar_include_vat") and self.l10n_latam_use_documents
                    and self.company_id.account_fiscal_country_id.code == "AR")

    def _get_name_invoice_report(self):
        self.ensure_one()
        # a pre-printed point of sale prints on the paper's own header
        pre_printed = self._distri_ar_documents() \
            and self.journal_id.l10n_ar_afip_pos_system == "II_IM"
        if self.move_type in ("out_invoice", "out_refund") and not pre_printed:
            return INVOICE_TEMPLATE
        return super()._get_name_invoice_report()

    def _distri_factura_values(self, with_payments=False):
        """The customer invoice / credit note printed in the remito's design,
        with what l10n_ar's report_invoice_document prints."""
        self.ensure_one()
        move = self
        company = move.company_id
        ar = move._distri_ar_documents()
        doc_type = move.l10n_latam_document_type_id if ar else None
        code = (doc_type.code or "") if ar else ""
        include_vat = move._l10n_ar_include_vat() if ar else False
        foreign = move.currency_id != company.currency_id

        def money(amount):
            if foreign:
                return formatLang(self.env, amount, currency_obj=move.currency_id)
            return _money(amount)

        # ------------------------------------------------------------ title
        if move.move_type == "out_refund":
            kind = "NOTA DE CRÉDITO"
        elif ar and doc_type.internal_type == "debit_note":
            kind = "NOTA DE DÉBITO"
        else:
            kind = "FACTURA"
        number = (move.l10n_latam_document_number if ar else "") or \
            (move.name if move.name and move.name != "/" else "")

        # ----------------------------------------------------- the issuer
        has_ar_fields = "l10n_ar_afip_responsibility_type_id" in company._fields
        issuer = []
        address = (move.journal_id.l10n_ar_afip_pos_partner_id if ar else None) or company.partner_id
        address_text = " - ".join(x for x in (
            ", ".join(x for x in (address.street, address.street2) if x),
            address.city, address.state_id.name, address.zip) if x)
        if has_ar_fields:
            gross = "Exento" if company.l10n_ar_gross_income_type == "exempt" \
                else (company.l10n_ar_gross_income_number or "")
            fiscal = [
                ("Condición frente al IVA", company.l10n_ar_afip_responsibility_type_id.name or ""),
                ("CUIT", company.partner_id.l10n_ar_formatted_vat or company.vat or ""),
                ("Ingresos Brutos", gross),
                ("Inicio de actividades", _date(company.l10n_ar_afip_start_date)),
            ]
        else:
            fiscal = [("CUIT", company.vat or "")]
        for label, value in fiscal:
            # l10n_ar prints all of them on a document; otherwise what is set
            if value or ar:
                issuer.append((label, value or "—"))

        # --------------------------------------------------- the customer
        partner = move.partner_id
        commercial = partner.commercial_partner_id
        customer = []
        if "l10n_ar_afip_responsibility_type_id" in partner._fields and (
                ar or partner.l10n_ar_afip_responsibility_type_id):
            customer.append(("Condición frente al IVA",
                             partner.l10n_ar_afip_responsibility_type_id.name or "—"))
        id_type = partner.l10n_latam_identification_type_id \
            if "l10n_latam_identification_type_id" in partner._fields else None
        if partner.vat:
            if id_type is not None and "l10n_ar_afip_code" in id_type._fields:
                if id_type and id_type.l10n_ar_afip_code != "99":
                    customer.append((id_type.name or company.account_fiscal_country_id.vat_label
                                     or "CUIT", partner.l10n_ar_formatted_vat
                                     if partner.l10n_ar_vat else partner.vat))
            else:
                customer.append((company.account_fiscal_country_id.vat_label or "CUIT/DNI",
                                 partner.vat))

        # ------------------------------------------------------- the lines
        lines = []
        bond = ar and move.journal_id.l10n_ar_afip_pos_system in ("BFERCEL", "BFEWS")
        products = move.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        show_discount = any(products.mapped("discount"))
        if ar:
            show_taxes = not include_vat
        else:
            show_taxes = bool(products.tax_ids)
        price_included = move.company_price_include == "tax_included"
        for line in move.invoice_line_ids.sorted(
                key=lambda l: (-l.sequence, l.date, l.move_name, -l.id), reverse=True):
            if line.display_type in ("line_section", "line_subsection"):
                lines.append({"kind": "section", "text": line.name or ""})
                continue
            if line.display_type == "line_note":
                lines.append({"kind": "note", "text": line.name or ""})
                continue
            if line.display_type != "product":
                continue
            if ar:
                prices = line._l10n_ar_prices_and_taxes()
                unit, subtotal = prices["price_unit"], prices["price_subtotal"]
                taxes = ", ".join(t.tax_label for t in line.tax_ids
                                  if t.tax_label and t.tax_group_id.l10n_ar_vat_afip_code)
            else:
                unit = line.price_unit
                subtotal = line.price_total if price_included else line.price_subtotal
                taxes = ", ".join(t.tax_label or t.name for t in line.tax_ids)
            lines.append({
                "kind": "product",
                "qty_text": _qty(line.quantity),
                "product": line.name or line.product_id.display_name or "",
                "ncm": (line.product_id.l10n_ar_ncm_code or "") if bond else "",
                "price_text": money(unit),
                "discount_text": ("%s %%" % _qty(line.discount)) if line.discount else "",
                "taxes": taxes,
                "subtotal_text": money(subtotal),
            })

        # ------------------------------------------------------ the totals
        totals = move._l10n_ar_get_invoice_totals_for_report() if ar else move.tax_totals
        rows = []
        if totals:
            same_base = totals.get("same_tax_base")
            for sub in totals.get("subtotals", ()):
                # l10n_ar.document_tax_totals: no «untaxed» row when VAT is included
                if sub["tax_groups"] and not include_vat:
                    rows.append((sub["name"], money(sub["base_amount_currency"])))
                for group in sub["tax_groups"]:
                    label = group["group_name"]
                    if not (same_base or group["display_base_amount_currency"] is False):
                        label = "%s sobre %s" % (label, money(group["display_base_amount_currency"]))
                    rows.append((label, money(group["tax_amount_currency"])))
            if "cash_rounding_base_amount_currency" in totals:
                rows.append(("Redondeo", money(totals["cash_rounding_base_amount_currency"])))
            total = totals["total_amount_currency"]
        else:
            total = move.amount_total
        payments = []
        if with_payments and move.payment_state != "invoicing_legacy":
            widget = move.sudo().invoice_payments_widget
            # 19.0.1.129.121: credit the customer already had says so
            credito = set(move._distri_partials_saldo_a_favor().ids)
            for pay in (widget and widget["content"]) or ():
                if pay["is_exchange"] == 0:
                    verbo = ("Revertido" if pay["is_refund"]
                             else "Pagado con saldo a favor" if pay.get("partial_id") in credito
                             else "Pagado")
                    payments.append(("%s el %s" % (verbo, _date(pay["date"])),
                                     money(pay["amount"])))
        due = money(move.amount_residual) if payments else ""

        # ------------------------------------------------------- the notes
        notes = []
        if ar and move.l10n_ar_afip_concept in ("2", "3", "4") \
                and move.l10n_ar_afip_service_start and move.l10n_ar_afip_service_end:
            notes.append("Período facturado: %s al %s" % (_date(move.l10n_ar_afip_service_start),
                                                          _date(move.l10n_ar_afip_service_end)))
        if ar and foreign:
            notes.append("Moneda: %s - %s · 1 %s = %s %s" % (
                move.currency_id.name, move.currency_id.currency_unit_label or "",
                move.currency_id.name,
                formatLang(self.env, 1 / move.invoice_currency_rate, digits=2),
                company.currency_id.name))
        if ar and code in MIPYME_CBU and move.partner_bank_id:
            notes.append("CBU para el pago: %s" % (
                move.partner_bank_id.acc_number if move.partner_bank_id.acc_type == "cbu" else ""))
        words = ""
        if company.display_invoice_amount_total_words or code in MIPYME_WORDS:
            words = move.currency_id.amount_to_text(move.amount_total)
        if ar and doc_type.l10n_ar_letter == "A" \
                and partner.l10n_ar_afip_responsibility_type_id.code in ("6", "13"):
            notes.append("El crédito fiscal discriminado en el presente comprobante, sólo podrá "
                         "ser computado a efectos del Régimen de Sostenimiento e Inclusión Fiscal "
                         "para Pequeños Contribuyentes de la Ley Nº 27.618.")
        terms = []
        if move.invoice_payment_term_id:
            note = _plain(move.invoice_payment_term_id.note)
            if note:
                terms.append(note)
            details = move.payment_term_details if move.invoice_payment_term_id.display_on_invoice \
                else None
            if details and move.show_payment_term_details:
                if move._is_eligible_for_early_payment_discount(move.currency_id, move.invoice_date):
                    terms.append("%s si paga antes del %s" % (
                        money(move.invoice_payment_term_id._get_amount_due_after_discount(
                            move.amount_total, move.amount_tax)),
                        move.invoice_payment_term_id._get_last_discount_date_formatted(
                            move.invoice_date)))
                if len(details) > 1:
                    for i, term in enumerate(details, start=1):
                        terms.append("Cuota %d: %s, vence el %s" % (
                            i, money(term.get("amount") or 0.0), term.get("date") or ""))
        legal = [x for x in (_plain(move.fiscal_position_id.note), _plain(move.taxes_legal_notes),
                             _plain(move.narration)) if x]
        transparency = move._l10n_ar_get_invoice_custom_tax_summary_for_report() if ar else []
        cae = ""
        if "l10n_ar_afip_auth_code" in move._fields and move.l10n_ar_afip_auth_code:
            cae = "CAE: %s" % move.l10n_ar_afip_auth_code
            if "l10n_ar_afip_auth_code_due" in move._fields and move.l10n_ar_afip_auth_code_due:
                cae += " · Vto. CAE: %s" % _date(move.l10n_ar_afip_auth_code_due)

        meta = [("Fecha de emisión", _date(move.invoice_date) or "—")]
        if move.invoice_date_due:
            meta.append(("Vencimiento", _date(move.invoice_date_due)))
        if move.invoice_payment_term_id:
            meta.append(("Condición de pago", move.invoice_payment_term_id.name))
        if move.invoice_origin:
            meta.append(("Origen", move.invoice_origin))
        if move.ref and move.ref != move.invoice_origin:
            meta.append(("Referencia", move.ref))
        return {
            "kind": kind,
            "banner": {"draft": "BORRADOR", "cancel": "ANULADA"}.get(move.state, ""),
            "letter": (doc_type.l10n_ar_letter or "") if ar else "",
            "code": ("Cód. %02d" % int(code)) if code.isdigit() else "",
            "number": number,
            "date": _date(move.invoice_date),
            "issuer_name": company.partner_id.name or company.name,
            "issuer_address": address_text,
            "issuer": issuer,
            "client_name": commercial.name or partner.name or "",
            "client_address": " - ".join(x for x in (
                ", ".join(x for x in (partner.street, partner.street2) if x),
                partner.city, partner.state_id.name) if x),
            "client": customer,
            "meta": meta,
            "lines": lines,
            "show_discount": show_discount,
            "show_taxes": show_taxes,
            "show_ncm": bond,
            "rows": rows,
            "total": money(total),
            "payments": payments,
            "due": due,
            "words": words,
            "notes": notes,
            "terms": terms,
            "legal": legal,
            "transparency": transparency,
            "cae": cae,
            "company": company_lines(self.env),
        }


class IrActionsReportDocumentos(models.Model):
    """The new documents print on the remito's paper format: the company's
    leaves 52 mm on top for the external header they do not use."""
    _inherit = "ir.actions.report"

    def get_paperformat(self):
        if self.env.context.get("distri_documento_a4"):
            paper = self.env.ref(PAPERFORMAT, raise_if_not_found=False)
            if paper:
                return paper
        return super().get_paperformat()

    def _render_qweb_pdf_prepare_streams(self, report_ref, data, res_ids=None):
        report = self._get_report(report_ref)
        ours = False
        if res_ids and report.report_name in SALE_REPORTS:
            ours = True
        elif res_ids and report.report_name in INVOICE_REPORTS:
            moves = self.env["account.move"].browse(res_ids)
            ours = all(m._get_name_invoice_report() == INVOICE_TEMPLATE for m in moves)
        reports = self.with_context(distri_documento_a4=True) if ours else self
        return super(IrActionsReportDocumentos, reports)._render_qweb_pdf_prepare_streams(
            report_ref, data, res_ids=res_ids)

