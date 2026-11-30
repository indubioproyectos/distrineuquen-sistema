"""venta-flexible S4b (19.0.1.129.65): the paid sale whose cash is still in
an open box. The same payment is rewritten to what was really collected, and
its box movement and its visit follow (openspec/changes/venta-flexible:
sale-single-writer R5, R7.6, S11-S13, S18; payment-allocation-rule S10;
design decision 5). Run with caja v2 on, as production. Synthetic data only.
"""
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.distri_pedido.models.caja_v2 import PARAM_CAJA_V2
from odoo.addons.distri_pedido.tests.test_vf_s1a import GRUPO
from odoo.addons.distri_pedido.tests.test_vf_s4 import VfS4Common

TAGS = ("post_install", "-at_install", "distri_vf_s4", "distri_vf_s4b")


class VfS4bCommon(VfS4Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # she sells at the counter, keeps her own box and edits sales
        cls.duena = new_test_user(
            cls.env, login="duena_vf_s4b", name="Dueña VF S4b",
            groups="base.group_user,distri_pedido.grupo_administracion,"
                   "distri_pedido.grupo_cajero," + GRUPO,
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAM_CAJA_V2, "1")
        self._flag()

    def _counter(self, cash=12500, session=True):
        """A sale of 12.500 delivered at the counter by her and paid with
        `cash` into her box of today; her session open and up to date."""
        Caja = self.env["distri.caja"]
        caja = Caja.with_user(self.duena).open_session("0").sudo() if session else Caja
        order, payment = self._paid(cash=cash, user=self.duena, settled=False)
        caja._sync_own_collections()
        return order, payment, caja

    def _movement(self, payment):
        return self.env["distri.caja.movimiento"].sudo().search(
            [("payment_id", "=", payment.id)])

    def _cash(self, order, payment):
        """The amount everywhere it is written: payment, its entry, its box
        movement, the visit and the box."""
        self.env.invalidate_all()
        stop = order.distri_stop_ids.sudo()
        return (payment.amount, payment.move_id.amount_total, self._movement(payment).amount,
                stop.cash_amount, stop.route_id.cash_collected)

    def _own(self, order, lineas, **cambios):
        return self._edit(order, lineas, user=self.duena, **cambios)


@tagged(*TAGS)
class TestVfS4bCaja(VfS4bCommon):
    """Task 6.7a (K11): the movement of the open session."""

    def test_the_box_movement_follows_the_payment(self):
        """SSW S12, S13, R5.3, R5.5."""
        order, payment, caja = self._counter()
        movement, name, entry = self._movement(payment), payment.name, payment.move_id.name
        self.assertEqual((movement.amount, caja.total_cobros), (12500, 12500))
        self.assertEqual(self._own(order, [], cobrado=9000), {"ok": True, "cambios": 1})
        self.assertEqual(self._movement(payment), movement, "the same movement, only one")
        self.assertEqual(self._cash(order, payment), (9000,) * 5)
        self.assertEqual((caja.total_cobros, payment.name, payment.move_id.name),
                         (9000, name, entry))
        said = " ".join(caja.message_ids.mapped(lambda m: m.body.striptags()))
        self.assertIn("12.500", said)
        self.assertIn("9.000", said)
        self.assertEqual(order.invoice_ids.amount_residual, 3500)
        # a movement that is settled is never rewritten
        Caja = self.env["distri.caja"]
        caja.state = "closed"
        with self.assertRaisesRegex(UserError, "no se cambia"):
            Caja._refresh_own_collection(payment)
        caja.state = "open"
        movement.statement_line_ids = self.env["account.bank.statement.line"].sudo().create({
            "journal_id": payment.journal_id.id, "amount": 9000, "payment_ref": "VF S4b"})
        with self.assertRaisesRegex(UserError, "no se cambia"):
            Caja._refresh_own_collection(payment)
        movement.statement_line_ids = False
        self.assertEqual(movement.amount, 9000)
        # S13: nothing was paid. The payment is voided with its number
        self.assertEqual(self._own(order, [], cobrado=0), {"ok": True, "cambios": 1})
        self.assertFalse(self._movement(payment), "its movement left the box")
        self.assertEqual((payment.state, payment.name, payment.move_id.name,
                          payment.move_id.state), ("canceled", name, entry, "cancel"))
        stop = order.distri_stop_ids.sudo()
        self.assertEqual((stop.cash_amount, stop.route_id.cash_collected, caja.total_cobros),
                         (0, 0, 0))
        self.assertEqual((order.invoice_ids.amount_residual, self.cliente.credit),
                         (12500, 12500))

    def test_without_an_open_session_the_next_one_takes_the_new_amount(self):
        order, payment, _caja = self._counter(session=False)
        self._own(order, [], cobrado=9000)
        self.assertFalse(self._movement(payment), "no session, no movement, no error")
        self.assertEqual(self._cash(order, payment), (9000, 9000, 0, 9000, 9000))
        caja = self.env["distri.caja"].with_user(self.duena).open_session("0").sudo()
        self.assertEqual((self._movement(payment).amount, caja.total_cobros), (9000, 9000))


@tagged(*TAGS)
class TestVfS4bVenta(VfS4bCommon):
    """Tasks 6.3, 6.5, 6.10: the writer on a sale paid into an open box."""

    def test_the_same_payment_is_rewritten_with_the_sale(self):
        """Owner (#1994): paid, the customer adds something, the same payment
        takes the new total. SSW S11, R5.1-R5.4."""
        order, payment, caja = self._counter()
        voucher, stop = order.invoice_ids, order.distri_stop_ids.sudo()
        Payment, Move = self.env["account.payment"].sudo(), self.env["account.move"].sudo()

        def same():
            return (payment.exists().id, payment.name, payment.move_id.id, payment.move_id.name,
                    order.invoice_ids.id, voucher.name, self._movement(payment).id,
                    Payment.search_count([]), Move.search_count([]))

        before = same()
        res = self._own(order, [{"product_id": self.p3.id, "cantidad": 10, "precio": 200.0}],
                        cobrado=14500)
        self.assertEqual(res, {"ok": True, "cambios": 2}, "an open payment needs no warning")
        self.assertEqual(self._same(order), voucher)
        self.assertEqual((voucher.state, voucher.amount_total, voucher.amount_residual),
                         ("posted", 14500, 0))
        self.assertIn(voucher.payment_state, ("paid", "in_payment"))
        self.assertEqual(self._cash(order, payment), (14500,) * 5)
        self.assertEqual(self._applied(order), [(payment.move_id.name, 14500)])
        self.assertEqual((stop.state, stop.order_amount, caja.total_cobros, self.cliente.credit),
                         ("paid", 14500, 14500, 0))
        self.assertEqual(same(), before, "no new payment, entry, voucher or movement")
        aviso = " ".join(order.message_ids.filtered("distri_venta_editada").sorted(
            "id")[-1].body.striptags().split())
        self.assertIn("Cobrado: $ 12.500 → $ 14.500", aviso)
        self.assertIn("%s: $ 12.500 → $ 14.500" % payment.name, aviso)
        # she takes it out again: the payment comes down with the sale
        self._own(order, [{"line_id": self._line(order, self.p3).id, "cantidad": 0}],
                  cobrado=12500)
        self.assertEqual(self._cash(order, payment), (12500,) * 5)
        self.assertEqual((self._same(order).amount_residual, stop.order_amount,
                          self.cliente.credit), (0, 12500, 0))
        # S11: a lower total and the same money. The payment is not touched
        with patch.object(type(payment), "action_draft", side_effect=AssertionError("reopened")):
            res = self._own(order, [{"line_id": self._line(order, self.p1).id, "cantidad": 9}])
        self.assertEqual(res, {"ok": True, "cambios": 1})
        self.assertEqual(self._cash(order, payment), (12500,) * 5)
        self.assertEqual(self._applied(order), [(payment.move_id.name, 11500)])
        self.assertEqual((voucher.amount_residual, stop.order_amount, self.cliente.credit),
                         (0, 11500, -1000))
        self.assertEqual(same(), before)

    def test_a_rewritten_payment_goes_to_its_own_voucher_first(self):
        """PAR S10."""
        self._flag("0")  # collected before the flag
        old = self._packed()
        order, _payment, _caja = self._counter(cash=15000)
        self._flag()
        self.assertEqual(self._owed(old, order), [0, 10000], "129.60: oldest first")
        self._own(order, [], cobrado=16000)
        self.assertEqual(self._owed(old, order), [9000, 0])
        self.assertEqual(self.cliente.credit, 9000)

    def test_whose_box_it_is_and_flag_off(self):
        """Tasks 6.5, 6.10; SSW S18. Another person's box: test_vf_s4c.py."""
        order, payment, _caja = self._counter()
        lineas = [{"line_id": self._line(order, self.p1).id, "cantidad": 9}]
        self.assertEqual(order.distri_stop_ids.state, "paid", "the visit is done")
        self._refused(order, "negativo", [], user=self.duena, cobrado=-1)
        self._flag("0")
        self._refused(order, "no está habilitada", [], user=self.duena, cobrado=9000)
        self._flag()
        otro = self._pago(100)
        otro.memo = "Depósito · %s" % order.name
        order.distri_stop_ids.route_id.sudo().payment_ids = [Command.link(otro.id)]
        self._refused(order, "más de un cobro", [], user=self.duena, cobrado=9000)
        otro.memo = False
        self._own(order, lineas)
        self.assertEqual((order.invoice_ids.amount_total, payment.amount), (11500, 12500))
        # her box settled: anybody of the group edits, and the payment is frozen
        order.distri_stop_ids.route_id.sudo().state = "settled"
        self._refused(order, "(?s)no se reabre.*rendida", [], cobrado=9000)
        self.assertIn("no se reabrió", self._edit(
            order, [{"line_id": lineas[0]["line_id"], "cantidad": 8}])["avisos"][0])
