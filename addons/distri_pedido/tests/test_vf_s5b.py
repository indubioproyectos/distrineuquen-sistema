"""venta-flexible S5b (19.0.1.129.77): the old correction paths go through
the writer (models/venta_flexible_anular.py; openspec/changes/venta-flexible:
correction-path-retirement R1, R3, R4; design decision 10). Flag OFF: 129.60.
Synthetic data only.
"""
import re
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.tests.test_vf_su import VfSuCommon
from odoo.addons.distri_pedido.tests.test_vf_su2 import CSRF_RE, FETCH, VfSu2Case

TAGS = ("post_install", "-at_install", "distri_vf_s5b")
MOTIVO = "Venta de prueba"


class VfS5bMixin:

    def _anular(self, order, user=None, **kw):
        return order.with_user(user or self.duena).distri_anular_venta(MOTIVO, **kw)

    def _documents(self, order):
        """Vouchers and pickings of the customer: nothing new may appear."""
        partner = order.partner_id.commercial_partner_id
        return (self.env["account.move"].sudo().search(
            [("partner_id", "=", partner.id), ("move_type", "in", ("out_invoice", "out_refund"))]),
            order.sudo().picking_ids, self.env["sale.order"].sudo().search(
                [("partner_id", "=", partner.id)]))


@tagged(*TAGS)
class TestVfS5bAnular(VfS5bMixin, VfSuCommon):
    """Tasks 8.3, 8.4, 8.6."""

    def test_an_unpaid_sale_is_voided_as_an_edit_to_zero(self):
        """CPR R4.1, S11, R1.2."""
        order = self._packed()
        voucher, name, before = order.invoice_ids, order.invoice_ids.name, self._documents(order)
        self.assertEqual((self._on_hand(self.p1), self._on_hand(self.p2)), (90, 95))
        plan = order.with_user(self.duena)._distri_anular_plan()
        pasos = " ".join(plan["steps"])
        self.assertEqual(plan["refusals"], [])
        self.assertIn("%s se anula y conserva su número" % name, pasos)
        self.assertNotIn("nota de crédito", pasos)
        with self.assertRaisesRegex(UserError, "motivo"):
            order.with_user(self.duena).distri_anular_venta("")
        with self.assertRaisesRegex(UserError, "cambió"):
            self._anular(order, huella="otra")
        calls, real = [], type(order).distri_editar_venta

        def spy(orders, cambios, motivo="", huella=""):
            calls.append(cambios)
            return real(orders, cambios, motivo=motivo, huella=huella)

        with patch.object(type(order), "distri_editar_venta", spy):
            self._anular(order, huella=plan["huella"])
        self.assertEqual(calls, [{"anular": True}], "one call to the writer")
        self.env.invalidate_all()
        self.assertEqual((self._on_hand(self.p1), self._on_hand(self.p2)), (100, 100))
        self.assertEqual(self._documents(order), before, "no credit note, no DEV, no copy")
        remito = order.picking_ids
        self.assertEqual((remito.state, remito.move_ids.mapped("quantity")), ("done", [0, 0]))
        self.assertEqual((voucher.state, voucher.name, order.state), ("cancel", name, "cancel"))
        self.assertEqual(order.order_line.mapped("product_uom_qty"), [10, 5], "what was loaded")
        self.assertEqual((order.distri_anulada_motivo, order.distri_anulada_por_id),
                         (MOTIVO, self.duena))
        self.assertEqual(self.cliente.credit, 0)
        aviso = order.message_ids.filtered("distri_venta_editada").sorted("id")[-1:]
        self.assertIn("anulada", aviso.body.striptags())
        self.assertIn(MOTIVO, aviso.body.striptags())
        with self.assertRaisesRegex(UserError, "ya está anulada"):
            self._anular(order)

    def test_a_sale_paid_into_an_open_box_voids_its_payment(self):
        """CPR S12, R4.3."""
        order, payment, _caja = self._counter()
        name = payment.name
        self._anular(order)
        self.env.invalidate_all()
        stop = order.distri_stop_ids.sudo()
        self.assertEqual((payment.state, payment.name), ("canceled", name))
        self.assertFalse(self._movement(payment), "out of the box")
        self.assertEqual((stop.cash_amount, stop.order_amount, stop.route_id.cash_collected),
                         (0, 0, 0))
        self.assertEqual((order.invoice_ids.state, order.state, self.cliente.credit),
                         ("cancel", "cancel", 0))

    def test_settled_money_stays_with_the_customer_and_what_refuses(self):
        """CPR R4.3, R1.3, R1.4; owner #1992: the oldest voucher, then credit."""
        old = self._packed()
        order, payment = self._paid(cash=15000)  # settled box: frozen
        self.assertEqual(self._owed(old, order), [10000, 0])
        plan = order.with_user(self.duena)._distri_anular_plan()
        self.assertIn("no se reabre", " ".join(plan["steps"]))
        self._anular(order)
        self.env.invalidate_all()
        self.assertEqual((payment.amount, payment.state in ("in_process", "paid")), (15000, True))
        self.assertEqual((order.state, order.invoice_ids.state), ("cancel", "cancel"))
        self.assertEqual((self._owed(old), self.cliente.credit), ([0], -2500))
        # the same permission as any edit; nothing changes on a refusal
        hers = self._packed()
        before = self._state(hers)
        self.assertIn("edición total", hers.with_user(self.cajera)._distri_anular_plan()["refusals"][0])
        with self.assertRaisesRegex(UserError, "edición total"):
            self._anular(hers, user=self.cajera)
        self.assertEqual(self._state(hers), before)
        # a visit still to make: not a sale that never happened
        self._route([hers])
        before = self._state(hers)
        with self.assertRaisesRegex(UserError, "sacalo de la ruta"):
            self._anular(hers)
        self.assertEqual(self._state(hers), before)
        # something came back: that sale happened («Devolver» is its path)
        back = self._packed()
        action = back.action_distri_depot_delivery()
        wizard = self.env[action["res_model"]].with_context(action["context"]).create({
            "returns_answer": "yes", "code_option": "without_code", "returns_received": True,
            "cash": 0, "no_payment": True})
        self.env["distri.depot.delivery.return"].create({
            "wizard_id": wizard.id, "order_line_id": self._line(back, self.p2).id,
            "quantity": 1, "reason": "Roto"})
        wizard.action_confirm()
        with self.assertRaisesRegex(UserError, "devolución"):
            self._anular(back)
        self.assertEqual((back.state, sorted(back.invoice_ids.mapped("state"))),
                         ("sale", ["posted", "posted"]))

    def test_flag_off_and_a_sale_with_no_voucher_are_129_60(self):
        """CPR R3.1, S1, S9."""
        pending = self._quotation()
        pending.action_confirm()
        self._anular(pending)
        self.assertEqual(pending.state, "cancel", "no voucher: nothing to edit")
        self._flag("0")
        order = self._packed()
        voucher = order.invoice_ids
        self._anular(order)
        self.env.invalidate_all()
        self.assertEqual((order.state, voucher.state, voucher.payment_state),
                         ("cancel", "posted", "reversed"))
        self.assertEqual(voucher.reversal_move_ids.state, "posted", "129.60: its credit note")
        self.assertTrue(order.picking_ids.filtered(lambda p: p.picking_type_code == "incoming"))


@tagged(*TAGS)
class TestVfS5bCorregirRearmar(VfS5bMixin, VfSu2Case):
    """Tasks 8.1, 8.2, 8.5."""

    def test_rearmar_is_refused_and_hidden(self):
        """CPR S3, R1.2."""
        order = self._packed()
        before, docs = self._state(order), self._documents(order)
        wizard = self.env["distri.rearmar.wizard"].with_user(self.duena).create(
            {"order_id": order.id, "motivo": "Cambio del cliente"})
        for call in (order.with_user(self.duena).action_distri_rearmar, wizard.action_rearmar,
                     order.sudo().with_context(distri_rearmar_motivo="x").action_distri_rearmar):
            with self.assertRaisesRegex(UserError, "Editar venta"):
                call()
        self.assertEqual((self._state(order), self._documents(order)), (before, docs))
        arch = self.env["sale.order"].get_view(self.env.ref("sale.view_order_form").id, "form")["arch"]
        boton = re.search(r'<button name="action_distri_rearmar"[^>]*>', arch).group(0)
        self.assertIn("distri_venta_flexible", boton)
        self.assertTrue(order.distri_venta_flexible)
        self._flag("0")
        order.invalidate_recordset()
        self.assertFalse(order.distri_venta_flexible)
        order.with_context(distri_rearmar_motivo="Cambio").action_distri_rearmar()
        self.assertEqual(order.state, "cancel", "129.60")

    def test_corregir_la_venta_is_for_the_editors(self):
        """CPR S2 (the editors: test_vf_su2.py), S5, R1.3."""
        order = self._packed()
        self._login(self.cajera)
        before = self._before(order)
        venta = self.url_open("/nueva-venta/planilla/venta/%s" % order.id).json()
        self.assertEqual(venta["corregir"]["pasos"], [])
        self.assertIn("edición total", venta["corregir"]["motivo"])
        csrf = CSRF_RE.search(self._get("/nueva-venta/planilla")).group(1)
        res = self.url_open("/nueva-venta/planilla/corregir/%s" % order.id,
                            data={"csrf_token": csrf}, headers=FETCH, timeout=90)
        self.assertEqual((res.status_code, res.json()["ok"]), (403, False))
        self.assertIn("edición total", res.json()["error"])
        self.assertIn("edición total", self._get("/pedidos/%s/anular" % order.id))
        self.env.invalidate_all()
        self.assertEqual(self._state(order), before, "nothing changed")
        # the editor's «Cancelar venta»: the plan, then the writer
        self._login(self.duena)
        html = self._get("/pedidos/%s/anular" % order.id)
        self.assertIn("conserva su número", html)
        res = self.url_open("/pedidos/%s/anular" % order.id, data={
            "csrf_token": CSRF_RE.search(html).group(1), "motivo": MOTIVO,
            "huella": re.search(r'name="huella" value="([^"]+)"', html).group(1)},
            allow_redirects=False, timeout=90)
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.env.invalidate_all()
        self.assertEqual((order.state, order.invoice_ids.state), ("cancel", "cancel"))
        self._flag("0")
        self._login(self.cajera)
        other = self._packed()
        venta = self.url_open("/nueva-venta/planilla/venta/%s" % other.id).json()
        self.assertTrue(venta["corregir"]["pasos"], "flag OFF: the 129.56 plan")
