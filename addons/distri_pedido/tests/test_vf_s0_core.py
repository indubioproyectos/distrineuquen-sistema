"""venta-flexible S0: characterization of the Odoo 19 core and module
behaviour the design relies on (claims K1-K11 of
openspec/changes/venta-flexible/design.md). Tests only: they pin what the
system does today, nothing here changes production code. A failing claim is
a finding for the design, never something to fix in this slice.

This file: the common setup and S0-i, remito and order (K1-K4, K7). The
voucher and the payment (K5, K6, K11) are in
test_vf_s0_comprobante.py. Synthetic data only.
"""
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.models.factura_anulada import SKIP_CONTEXT
from odoo.addons.distri_pedido.models.factura_numeracion import PARAMETRO
from odoo.addons.distri_pedido.models.nueva_venta import PARAM_NUEVA_VENTA
from odoo.addons.distri_pedido.models.pedido_whatsapp import PARAM_REQUIRE
from odoo.addons.distri_pedido.models.remito import numerar_remitos
from odoo.addons.distri_pedido.tests.common_pedido import PedidoAbiertoMixin
from odoo.addons.distri_pedido.tests.test_caja import CajaMixin


class VfS0Common(PedidoAbiertoMixin, CajaMixin, AccountTestInvoicingCommon):
    """Company like production (journal 0001, Online floor), three storable
    products with 100 on hand, a customer and a packed order."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_reparto()
        cls._setup_caja(cls.env.company)
        cls.cajera = new_test_user(
            cls.env, login="cajera_vf_s0", name="Cajera VF S0",
            groups="base.group_user,distri_pedido.grupo_administracion,"
                   "distri_pedido.grupo_cajero",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])
        Tmpl = cls.env["product.template"]
        cls.p1, cls.p2, cls.p3 = (Tmpl.create({
            "name": "%s VF S0" % name, "type": "consu", "is_storable": True,
            "list_price": price, "sale_ok": True, "invoice_policy": "order",
            "taxes_id": [Command.clear()]}).product_variant_id
            for name, price in (("Gaseosa", 1000.0), ("Galletitas", 500.0), ("Yerba", 200.0)))
        cls.stock = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1).lot_stock_id
        for product in (cls.p1, cls.p2, cls.p3):
            cls.env["stock.quant"]._update_available_quantity(product, cls.stock, 100.0)
        cls.cliente = cls.env["res.partner"].create({
            "name": "Almacen VF S0", "company_type": "company",
            "distri_whatsapp": "2995001900", "street": "Mitre 1900", "city": "Neuquén"})
        cls.pricelist = cls.env["product.pricelist"].create({
            "name": "VF S0", "company_id": cls.env.company.id,
            "currency_id": cls.env.company.currency_id.id})
        # like production's «Ventas Preimpreso»: 0001/YYYY/NNNNN, credit notes
        # in the same series, going on after the last number of Odoo Online
        cls.diario = cls.company_data["default_journal_sale"]
        cls.diario.write({"code": "0001", "refund_sequence": False})
        numerar_remitos(cls.env)

    def setUp(self):
        super().setUp()
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param(PARAM_NUEVA_VENTA, "1")
        Param.set_param(PARAM_REQUIRE, "0")
        # OFF unless a test turns it on (`_flag`): a production clone has it
        # ON, and since 129.76 the guard then refuses what S0 does to core
        Param.set_param("distri_pedido.venta_flexible", "0")
        Param.set_param(PARAMETRO, "0001/%s/08468" % fields.Date.context_today(self.env.user).year)
        self.hoy = fields.Date.context_today(self.env.user)

    # ------------------------------------------------------------ helpers

    def _packed(self):
        """Confirmed and packed: done remito, posted circuit voucher of 12.500."""
        order = self.env["sale.order"].create({
            "partner_id": self.cliente.id, "pricelist_id": self.pricelist.id,
            "order_line": [Command.create({
                "product_id": product.id, "product_uom_qty": qty, "price_unit": price,
                "tax_ids": [Command.clear()]})
                for product, qty, price in ((self.p1, 10, 1000.0), (self.p2, 5, 500.0))]})
        order.action_confirm()
        self.assertEqual(order.distri_tomar(), "")
        self.assertEqual(order.distri_terminar(1), "")
        self.assertEqual(order.picking_ids.state, "done")
        self.assertEqual(order.invoice_ids.state, "posted")
        self.assertTrue(order.invoice_ids._distri_factura_circuito())
        return order

    def _on_hand(self, product):
        self.env.invalidate_all()
        return product.with_context(location=self.stock.id).qty_available

    def _line(self, order, product):
        return order.order_line.filtered(lambda l: l.product_id == product)

    def _move(self, order, product):
        return order.picking_ids.move_ids.filtered(lambda m: m.product_id == product)


@tagged("post_install", "-at_install", "distri_vf_s0")
class TestVfS0Core(VfS0Common):
    """S0-i: remito and order (K1-K4, K7)."""

    def test_k1_done_move_quantity_moves_quants_by_the_difference(self):
        order = self._packed()
        move = self._move(order, self.p1)
        moves = len(order.picking_ids.move_ids)
        self.assertEqual(self._on_hand(self.p1), 90)
        for quantity, on_hand in ((12, 88), (7, 93), (0, 100)):
            move.quantity = quantity
            self.assertEqual(self._on_hand(self.p1), on_hand)
            self.assertEqual(move.state, "done")
            self.assertEqual(self._line(order, self.p1).qty_delivered, quantity)
        self.assertEqual(self._on_hand(self.p2), 95, "the other line did not move")
        self.assertEqual(len(order.picking_ids), 1, "no return, no second picking")
        self.assertEqual(order.picking_ids.state, "done")
        self.assertEqual(len(order.picking_ids.move_ids), moves, "no new move")

    def test_k2_move_added_to_a_done_picking_ends_done(self):
        order = self._packed()
        picking = order.picking_ids
        line = self.env["sale.order.line"].with_context(skip_procurement=True).create({
            "order_id": order.id, "product_id": self.p3.id, "product_uom_qty": 4,
            "price_unit": 200.0, "tax_ids": [Command.clear()]})
        self.assertEqual(order.picking_ids, picking, "skipped procurement: no picking")
        move = self.env["stock.move"].create({
            "product_id": self.p3.id, "product_uom": self.p3.uom_id.id,
            "product_uom_qty": 4, "quantity": 4, "picking_id": picking.id,
            "location_id": picking.location_id.id,
            "location_dest_id": picking.location_dest_id.id, "sale_line_id": line.id})
        self.assertEqual(move.state, "done")
        self.assertEqual(move.picking_id, picking)
        self.assertEqual(picking.state, "done")
        self.assertEqual(self._on_hand(self.p3), 96)
        self.assertEqual(line.qty_delivered, 4)
        move.quantity = 6
        self.assertEqual(self._on_hand(self.p3), 94, "and it is corrected like any done move")

    def test_k3_raising_a_line_makes_a_picking_unless_procurement_is_skipped(self):
        order = self._packed()
        line = self._line(order, self.p1)
        Line = type(self.env["sale.order.line"])
        with patch.object(Line, "_action_launch_stock_rule", lambda self, **kw: True):
            line.product_uom_qty = 12
        self.assertEqual(len(order.picking_ids), 1, "patched out: no picking")
        line.with_context(skip_procurement=True).product_uom_qty = 13
        self.assertEqual(len(order.picking_ids), 1, "core's own context key: no picking")
        line.product_uom_qty = 15
        self.assertEqual(len(order.picking_ids), 2, "core launches a second picking")
        extra = order.picking_ids.filtered(lambda p: p.state != "done")
        self.assertEqual(extra.move_ids.product_uom_qty, 5, "for all that is not delivered")
        with self.assertRaisesRegex(UserError, "below the amount already delivered"):
            line.with_context(lang="en_US").product_uom_qty = 9
        self.assertEqual(line.product_uom_qty, 15)

    def test_k4_confirmed_line_is_not_unlinked_but_takes_quantity_zero(self):
        order = self._packed()
        line = self._line(order, self.p2)
        with self.assertRaisesRegex(UserError, "Set the quantity to 0 instead"):
            line.with_context(lang="en_US").unlink()
        self.assertTrue(line.exists())
        with self.assertRaises(UserError, msg="not below what the remito delivered"):
            line.product_uom_qty = 0
        self._move(order, self.p2).quantity = 0  # design decision 3: the remito first
        line.with_context(skip_procurement=True).product_uom_qty = 0
        self.assertEqual(line.product_uom_qty, 0)
        self.assertEqual(len(order.order_line), 2)
        self.assertEqual(len(order.picking_ids), 1)

    # ------------------------------------------------------------ K7: cancel

    def test_k7_order_with_remito_at_zero_and_cancelled_voucher_cancels(self):
        order = self._packed()
        voucher, picking = order.invoice_ids, order.picking_ids
        name = voucher.name
        picking.move_ids.write({"quantity": 0})
        self.assertEqual(self._on_hand(self.p1), 100)
        voucher.sudo().with_context(**{SKIP_CONTEXT: True}).button_cancel()
        self.assertEqual((voucher.state, voucher.name), ("cancel", name))
        order.with_context(**{SKIP_CONTEXT: True})._action_cancel()
        self.assertEqual(order.state, "cancel")
        self.assertEqual(picking.state, "done", "the remito stays as the record")
        self.assertEqual(voucher.name, name)
        self.assertEqual(order.order_line.mapped("product_uom_qty"), [10, 5])
        self.assertEqual(self.cliente.credit, 0)
