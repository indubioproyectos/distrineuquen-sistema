"""19.0.1.129.84 (owner, 30/11): S00595. A packed and invoiced sale voided
with «Anular venta» (voucher cancelled with its number, remito zeroed, order
cancelled), set back to quotation, given another customer and confirmed
again:

- the confirmation invoices it as the end of packing does (its new remito
  validated, a new voucher posted), because the voided sale's cancelled
  voucher no longer blocks it; a live voucher still does;
- the zeroed remito is not listed: not in the printed number, nor in the
  remito text; an order with only that one prints its lines as asked.

Run with venta-flexible on, as production. Synthetic data only.
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.models.bloqueo_factura import REABRIR_OK
from odoo.addons.distri_pedido.models.factura_anulada import SKIP_CONTEXT
from odoo.addons.distri_pedido.models.remito import numero_de_remito
from odoo.addons.distri_pedido.models.reparto import _money
from odoo.addons.distri_pedido.tests.test_vf_s5b import VfS5bMixin
from odoo.addons.distri_pedido.tests.test_vf_su import VfSuCommon


@tagged("post_install", "-at_install", "distri_v129_84")
class TestV12984Reconfirmar(VfS5bMixin, VfSuCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.otro = cls.env["res.partner"].create({
            "name": "Kiosco V129 84", "company_type": "company",
            "distri_whatsapp": "2995008400", "street": "Belgrano 84", "city": "Neuquén"})

    def _voided(self):
        """S00595 up to «Anular venta»: packed, invoiced and voided."""
        order = self._packed()
        remito, voucher = order.picking_ids, order.invoice_ids
        self._anular(order)
        self.env.invalidate_all()
        self.assertEqual((order.state, voucher.state, remito.state), ("cancel", "cancel", "done"))
        self.assertEqual(remito.move_ids.mapped("quantity"), [0, 0])
        return order, remito, voucher

    def _live(self, order):
        return order.invoice_ids.filtered(lambda f: f.state != "cancel")

    def _reconfirm(self, order):
        order.action_draft()
        self.assertEqual(order.state, "draft")
        order.partner_id = self.otro
        order.action_confirm()
        self.env.invalidate_all()

    def test_reconfirmed_sale_is_invoiced_once_by_what_was_delivered(self):
        order, old_remito, old_voucher = self._voided()
        name = old_voucher.name
        self._reconfirm(order)
        new_remito = order.picking_ids - old_remito
        self.assertEqual(order.state, "sale")
        self.assertEqual(len(new_remito), 1)
        self.assertEqual(new_remito.state, "done", "validated as at the end of packing")
        self.assertEqual(sorted(new_remito.move_ids.mapped("quantity")), [5, 10])
        self.assertEqual((self._on_hand(self.p1), self._on_hand(self.p2)), (90, 95))
        live = self._live(order)
        self.assertEqual(len(live), 1)
        self.assertEqual(live.state, "posted")
        self.assertEqual(live.partner_id, self.otro)
        self.assertEqual(live.amount_total, 12500)
        self.assertEqual(order.distri_factura_auto_id, live)
        self.assertEqual((old_voucher.state, old_voucher.name), ("cancel", name),
                         "the voided voucher keeps its number")
        self.assertFalse(order.distri_factura_error)
        # never a second one: every trigger skips a live voucher
        order._distri_facturar_armado(contar_canceladas=False)
        order._distri_facturar_armado()
        # 129.85: flag ON, the customer of an invoiced order changes only in
        # «Editar venta»; the partner-write trigger is checked with it OFF
        with self.assertRaisesRegex(UserError, "Editar venta"):
            order.partner_id = self.cliente
        self._flag("0")
        order.partner_id = self.cliente
        self._flag()
        self.env.invalidate_all()
        self.assertEqual(self._live(order), live)
        with self.assertRaisesRegex(UserError, "ya tiene factura"):
            order.action_distri_facturar_armado()
        # the remito printed: only the new one, with what was delivered
        self.assertEqual(order._distri_remitos(), new_remito)
        self.assertEqual(order._distri_remitos_texto(), numero_de_remito(new_remito))
        self.assertNotIn(numero_de_remito(old_remito), order._distri_remitos_texto())
        self.assertEqual(live._distri_remito_texto(), numero_de_remito(new_remito))
        values = order._distri_remito_values()
        self.assertEqual(values["number"], numero_de_remito(new_remito))
        self.assertEqual(values["total"], _money(12500))

    def test_zeroed_remito_prints_the_order_lines_until_the_new_one_is_done(self):
        order, old_remito, _voucher = self._voided()
        # voided: the zeroed remito is not listed, the remito is not $0
        self.assertFalse(order._distri_remitos())
        self.assertEqual(order._distri_remitos_texto(), "")
        values = order._distri_remito_values()
        self.assertEqual(values["number"], "")
        self.assertEqual(sorted(line["qty"] for line in values["lines"]), [5, 10])
        self.assertEqual(values["total"], _money(12500))
        # confirmed again, its invoicing not run yet: the new remito is ready,
        # not done, and the order still prints as it was asked
        with patch.object(type(order), "_distri_facturar_armado", lambda self, **kw: None):
            self._reconfirm(order)
        new_remito = order.picking_ids - old_remito
        self.assertNotEqual(new_remito.state, "done")
        self.assertFalse(self._live(order))
        values = order._distri_remito_values()
        self.assertEqual(values["number"], "")
        self.assertNotIn(numero_de_remito(old_remito), values["number"])
        self.assertEqual(values["total"], _money(12500))
        self.assertEqual(len(values["lines"]), 2)

    def test_a_cancelled_voucher_on_a_confirmed_order_still_blocks_the_automatic_one(self):
        """Unchanged outside a new confirmation: an invoice cancelled on a
        packed order (models/factura_anulada.py) is not redone by a customer
        change; «Facturar lo armado» is the way."""
        self._flag("0")
        order = self._packed()
        voucher = order.invoice_ids.with_context(**{REABRIR_OK: True, SKIP_CONTEXT: True})
        voucher.button_draft()
        voucher.button_cancel()
        order.partner_id = self.otro
        self.env.invalidate_all()
        self.assertEqual((order.state, voucher.state), ("sale", "cancel"))
        self.assertFalse(self._live(order))
        order.action_distri_facturar_armado()
        self.assertEqual(len(self._live(order)), 1)
