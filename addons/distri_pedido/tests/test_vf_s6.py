"""venta-flexible S6 (19.0.1.129.78): with the flag ON the voucher of a sale
is called «Comprobante» on the screens of the sale (order, voucher, customer)
and in the refusals, its number untouched; «Venta sin registrar» and «Ajustar
saldo» are not offered for new cases (openspec/changes/venta-flexible:
voucher-numbering-and-wording R1, R5; correction-path-retirement R6).
Flag OFF: the wording and the buttons of 129.60. Synthetic data only.
"""
import re

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.tests.test_vf_su2 import VfSu2Case

TAGS = ("post_install", "-at_install", "distri_vf_s6")
SUELTA = re.compile(r">\s*Facturas?( a cobrar)?\s*<")
# the page's own headings and labels (the kit menu has a «Comprobantes» of its own)
NUEVA = re.compile(r'class="dn-label">Comprobantes|>\s*Comprobante\s*<')
VISTAS = (("res.partner", "base.view_partner_form", "action_distri_balance_adjustment"),
          ("distri.mp.collection", "distri_pedido.view_mp_collection_form", "action_unrecorded_sale"),
          ("distri.mp.collection", "distri_pedido.view_mp_collection_kanban",
           "action_unrecorded_sale"),
          ("distri.balance.review", "distri_pedido.view_balance_review_form",
           "action_balance_adjustment"),
          ("distri.balance.review.line", "distri_pedido.view_balance_review_line_list",
           "action_unrecorded_sale"))


@tagged(*TAGS)
class TestVfS6(VfSu2Case):
    """Tasks 9.2-9.4."""

    def _paginas(self, order):
        return [self._get(url) for url in (
            "/pedidos/%s" % order.id, "/facturas/%s" % order.invoice_ids.id,
            "/clientes/%s" % order.partner_id.id)]

    def test_the_voucher_of_a_sale_is_called_comprobante(self):
        """VNW R1.1, R5, S9, S10, S11."""
        from odoo.addons.distri_pedido.models.venta_flexible_texto import rotular
        order = self._packed()
        voucher, name = order.invoice_ids, order.invoice_ids.name
        self.assertRegex(name, r"^0001/\d{4}/\d{5}$")
        suelta = self.env["account.move"].create(
            {"move_type": "out_invoice", "partner_id": self.cliente.id})
        self._login(self.duena)
        for html in self._paginas(order):
            self.assertTrue(NUEVA.search(html), "«Comprobante»")
            self.assertIn(name, html, "the number as it is")
            self.assertFalse(SUELTA.search(html), "no «Factura» for it")
        self.assertEqual((voucher._distri_tipo(), suelta._distri_tipo()),
                         ("Comprobante", "Factura"), "R5.3: not of the circuit, as before")
        self.assertEqual(rotular(self.env, "este pedido y su factura no se modifican. Facturas"),
                         "este pedido y su comprobante no se modifican. Comprobantes")
        with self.assertRaises(UserError) as refusal:
            voucher.with_user(self.cajera).button_cancel()
        self.assertRegex(str(refusal.exception), "(?s)comprobante.*Editar venta")
        self.assertNotIn("actura", str(refusal.exception))
        self._flag("0")
        for html in self._paginas(order):
            self.assertTrue(SUELTA.search(html), "flag OFF: «Factura», as 129.60")
            self.assertFalse(NUEVA.search(html))
        self.assertEqual((voucher._distri_tipo(), voucher.name), ("Factura", name))
        self.assertEqual(rotular(self.env, "su factura"), "su factura")

    def test_vsr_and_ajc_are_not_offered_for_new_cases(self):
        """CPR R6, S15."""
        admin = self.env.ref("base.user_admin")
        journal = self.env["account.journal"]._distri_ajc_journal(self.env.company)
        old = self.env["account.move"].search_count([("journal_id", "=", journal.id)])
        credit = self.cliente.credit

        def botones(flag):
            self._flag(flag)
            return [bool(re.search('<button[^>]*name="%s"' % boton, self.env[model].with_user(
                admin).get_view(self.env.ref(xmlid).id)["arch"])) for model, xmlid, boton in VISTAS]

        self.assertEqual(botones("0"), [True] * len(VISTAS), "flag OFF: offered, as 129.60")
        self.assertEqual(botones("1"), [False] * len(VISTAS))
        card = self.env["distri.mp.collection"].sudo().create({
            "source_id": "960000000601", "date": "2026-11-02 15:00:00", "amount": 1000,
            "method_type": "bank_transfer", "method": "cvu_transfer", "payer_name": "VF S6",
            "partner_id": self.cliente.id, "proposal": "manual"})
        for call in (self.cliente.with_user(admin).action_distri_balance_adjustment,
                     card.with_user(admin).action_unrecorded_sale):
            with self.assertRaisesRegex(UserError, "casos nuevos"):
                call()
        # what exists stays: its list, its documents, the balance
        self.assertTrue(self.env.ref("distri_pedido.menu_cobros_balance_adjustment").active)
        self.assertEqual(self.env["account.move"].search_count(
            [("journal_id", "=", journal.id)]), old)
        self.assertEqual(self.cliente.credit, credit)
        self._flag("0")
        self.assertEqual(self.cliente.with_user(admin).action_distri_balance_adjustment()["name"],
                         "Ajustar saldo")
