"""venta-flexible S4c (19.0.1.129.66): every sale is edited (owner, 29/11:
«que se pueda editar todo»). Delivered on a route, settled or not; paid by
transfer or Mercado Pago; with a return or a credit note; sent as a parcel;
collected into another person's open box. Money that is frozen is never
changed, only put back on the vouchers (openspec/changes/venta-flexible:
sale-single-writer R6, R7). Run with caja v2 on. Synthetic data only.
"""
import uuid
from datetime import timedelta
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.tests.test_vf_s4b import VfS4bCommon

TAGS = ("post_install", "-at_install", "distri_vf_s4", "distri_vf_s4c")


class VfS4cCommon(VfS4bCommon):

    def _visited(self, order, **visit):
        """The order on a route on the road, visited by its driver."""
        route = self._route([order], on_road=True)
        res = self._sync([self._event(route, "visit", self._visit(route.stop_ids, **visit))])
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertNotEqual(route.stop_ids.state, "pending")
        return route.sudo()

    def _settle(self, route, cash):
        self._sync([self._event(route, "close", {})])
        route.cash_counted = cash
        route.journal_id = self.cash_journal
        route.action_settle()
        self.assertEqual(route.state, "settled")

    def _money(self, order):
        state = self._state(order)
        return {key: state[key] for key in ("pagos", "cajas", "visitas")}


@tagged(*TAGS)
class TestVfS4cReparto(VfS4cCommon):
    """Task 6.9: a visited stop of a delivery route, settled or not."""

    def test_a_sale_delivered_on_a_route_is_edited_and_its_money_stays(self):
        order = self._packed()
        route = self._visited(order, cash=12500)
        payment, l1 = order._distri_editar_pagos(), self._line(order, self.p1)
        self.assertEqual((payment.amount, payment.distri_driver_cash_state), (12500, "a_rendir"))
        before, voucher = self._money(order), order.invoice_ids
        self._refused(order, "(?s)no se reabre.*repartidor", [], cobrado=9000)
        res = self._edit(order, [{"line_id": l1.id, "cantidad": 9}])
        self.assertIn("repartidor", res["avisos"][0])
        self.assertEqual(self._money(order), before, "the driver's cash and the route stay")
        self.assertEqual((self._same(order), voucher.state, voucher.amount_residual,
                          self.cliente.credit), (voucher, "posted", 0, -1000))
        # the route is settled as if nothing had been edited
        self._settle(route, 12500)
        self.assertEqual((payment.amount, payment.distri_driver_cash_state, route.payment_ids),
                         (12500, "verificado", payment))
        before = self._money(order)
        self._refused(order, "(?s)no se reabre.*repartidor", [], cobrado=9000)
        self._edit(order, [{"line_id": l1.id, "cantidad": 12}])
        self.assertEqual(self._money(order), before, "a settled route keeps its totals")
        self.assertEqual((self._same(order).amount_total, voucher.amount_residual,
                          self.cliente.credit), (14500, 2000, 2000))
        self.assertEqual(self._applied(order), [(payment.move_id.name, 12500)])

    def test_a_sale_with_a_return_keeps_its_credit_note(self):
        """The voucher is the order's lines; the return stays in its credit
        note and its stock return, both untouched and still applied."""
        order = self._packed()
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        route = self._visited(order, cash=10500, returns_answer="yes", returns=[
            {"uuid": str(uuid.uuid4()), "line_id": l1.id, "qty": 2, "reason": "Vencido"}])
        ret = route.return_ids
        ret.action_received()
        self._settle(route, 10500)
        note, back, voucher = ret.credit_note_id, ret.return_picking_id, \
            order._distri_editar_comprobante()
        self.assertEqual((note.state, note.amount_total, back.state, voucher.amount_residual),
                         ("posted", 2000, "done", 0))

        def untouched():
            self.env.invalidate_all()
            return (note.state, note.name, note.amount_total, back.state,
                    back.move_ids.mapped("quantity"), back.date_done, ret.credit_note_id,
                    order._distri_editar_pagos().amount, route.cash_collected)

        before, hand = untouched(), self._on_hand(self.p1)
        self._edit(order, [{"line_id": l2.id, "cantidad": 4}])
        self.assertEqual((voucher.state, voucher.amount_total, voucher.amount_residual),
                         ("posted", 12000, 0))
        self.assertEqual(dict(self._applied_to(voucher))[note.name], 1500,
                         "the credit note is back on the voucher, after the payment")
        self.assertEqual(self.cliente.credit, -500)
        # the returned line: more than what came back may still be changed
        self._edit(order, [{"line_id": l1.id, "cantidad": 8}])
        self.assertEqual((voucher.amount_total, self._move_out(order, self.p1).quantity,
                          self._on_hand(self.p1), self.cliente.credit),
                         (10000, 8, hand + 2, -2500))
        self.assertEqual(untouched(), before)
        self.assertEqual(len(order._distri_remitos()), 1)
        # below what came back, or at another price, the credit note would
        # no longer be that return
        for cambio in ({"cantidad": 1}, {"cantidad": 8, "precio": 900.0}):
            with self.assertRaisesRegex(UserError, "devolución"):
                self._edit(order, [dict(cambio, line_id=l1.id)])
        self.assertEqual((untouched(), voucher.amount_total), (before, 10000))
        # the day of the sale moves its remito, not the day the goods came back
        dia = self.hoy - timedelta(days=2)
        self._edit(order, [], fecha=str(dia))
        self.assertEqual((untouched(), voucher.invoice_date,
                          order._distri_remitos().date_done), (before, dia, self._noon(dia)))

    def _applied_to(self, voucher):
        lines = voucher.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
        return [(p.credit_move_id.move_id.name, p.amount) for p in lines.matched_credit_ids]

    def _move_out(self, order, product):
        return order._distri_remitos().move_ids.filtered(lambda m: m.product_id == product)


@tagged(*TAGS)
class TestVfS4cPlata(VfS4cCommon):
    """Money that is not cash of an open box, and another person's box."""

    def test_transfer_mercado_pago_and_parcel_do_not_refuse(self):
        order = self._packed()
        l1 = self._line(order, self.p1)
        transfer = self._pago(12500, self.company_data["default_journal_bank"])
        transfer.memo = "Transferencia · %s" % order.name  # from before 129.64: no link
        transfer._distri_aplicar(self.cliente, propios=order.invoice_ids)
        self.env["distri.parcel"].sudo().create(
            {"stop_id": self._route([order], on_road=False).stop_ids.id})
        self.assertTrue(order.distri_parcel_ids)
        before = self._money(order)
        with patch.object(type(order), "_distri_mp_approved_payments", lambda self: True):
            self._refused(order, "(?s)no se reabre.*no es efectivo", [], cobrado=9000)
            res = self._edit(order, [{"line_id": l1.id, "cantidad": 9}])
        self.assertIn("no es efectivo", res["avisos"][0])
        self.assertEqual(self._money(order), before)
        self.assertEqual((self._same(order).amount_residual, self.cliente.credit,
                          self._applied(order)), (0, -1000, [(transfer.move_id.name, 11500)]))
        self.assertEqual(transfer.distri_sale_order_id, order, "the writer links what it finds")
        # what is left are the moments when somebody else is writing the sale
        order.sudo().distri_armado = "en_armado"
        self._refused(order, "armando", [{"line_id": l1.id, "cantidad": 8}])
        order.sudo().distri_armado = "armado"
        self._flag("0")
        self._refused(order, "no está habilitada", [{"line_id": l1.id, "cantidad": 8}])

    def test_another_persons_open_box_is_edited_by_the_group(self):
        """Owner (#1997): the editors also change a sale whose cash is in
        somebody else's open box; her box follows and says who did it."""
        order, payment, caja = self._counter()
        payment.distri_sale_order_id = False  # from before 129.64
        movement, name = self._movement(payment), payment.name
        res = self._edit(order, [{"product_id": self.p3.id, "cantidad": 10, "precio": 200.0}],
                         cobrado=14500)  # the editor: not her box
        self.assertEqual(res, {"ok": True, "cambios": 2})
        self.assertEqual(self._cash(order, payment), (14500,) * 5)
        self.assertEqual((self._movement(payment), payment.name, caja.total_cobros,
                          self._same(order).amount_residual), (movement, name, 14500, 0))
        self.assertEqual(payment.distri_sale_order_id, order)
        said = caja.message_ids.sorted("id")[-1].body.striptags()
        for text in ("Editor VF S2a", order.name, "12.500", "14.500"):
            self.assertIn(text, said)
        # only the goods: her money is not touched
        with patch.object(type(payment), "action_draft", side_effect=AssertionError("reopened")):
            self._edit(order, [{"line_id": self._line(order, self.p1).id, "cantidad": 9}])
        self.assertEqual(self._cash(order, payment), (14500,) * 5)
        self.assertEqual(self.cliente.credit, -1000)
