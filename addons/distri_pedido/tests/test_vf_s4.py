"""venta-flexible S4a (19.0.1.129.64): the paid sale. The payment knows its
sale, settled money is never reopened, and the writer puts back what was
applied to the voucher, own voucher first (openspec/changes/venta-flexible:
sale-single-writer R5.6, R6; payment-allocation-rule R2-R4; sale-backdating
S9). The amount of a payment in an open box is S4b. Synthetic data only.
"""
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.tests.test_vf_s2b import VfS2bCommon

TAGS = ("post_install", "-at_install", "distri_vf_s4", "distri_vf_s4a")


class VfS4Common(VfS2bCommon):

    def _paid(self, cash=12500, user=None, settled=True):
        """A packed order delivered at the depot with `cash`; its box settled."""
        order = self._packed()
        action = (order.with_user(user) if user else order).action_distri_depot_delivery()
        self.env[action["res_model"]].with_user(user or self.env.user).with_context(
            action["context"]).create({"returns_answer": "none", "code_option": "without_code",
                                       "cash": cash}).action_confirm()
        box = order.distri_stop_ids.route_id.sudo()
        payment = box.payment_ids.filtered(lambda p: p.memo.endswith(order.name))
        self.assertEqual((len(payment), payment.amount), (1, cash))
        if settled:
            box.state = "settled"
        return order, payment

    def _pago(self, amount, journal=None):
        payment = self.env["account.payment"].sudo().create({
            "payment_type": "inbound", "partner_type": "customer", "amount": amount,
            "partner_id": self.cliente.id, "journal_id": (journal or self.cash_journal).id})
        payment.with_context(distri_caja_no_instant=True).action_post()
        return payment

    @property
    def cash_journal(self):
        return self.env["distri.route"]._depot_route_for(company=self.env.company).journal_id

    def _owed(self, *orders):
        self.env.invalidate_all()
        return [order.invoice_ids.amount_residual for order in orders]

    def _applied(self, order):
        """What is applied to the voucher: [(entry, amount)]."""
        lines = order.invoice_ids.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable")
        return sorted((p.credit_move_id.move_id.name, p.amount) for p in lines.matched_credit_ids)

    def _state(self, order):
        """Also the money: payments, what is applied, boxes and stops."""
        pagos = self.env["account.payment"].sudo().search([("partner_id", "=", self.cliente.id)])
        stops = order.distri_stop_ids.sudo()
        return dict(
            super()._state(order), aplicado=self._applied(order),
            # core shows «paid» or «in process» as its vouchers are settled or not
            pagos=pagos.sorted("id").mapped(lambda p: (
                p.name, p.state in ("in_process", "paid"), p.amount, p.date, p.move_id.name,
                p.move_id.state)),
            cajas=stops.route_id.mapped(lambda r: (
                r.state, r.cash_collected, r.cash_expected, r.payment_ids.ids)),
            visitas=stops.mapped(lambda s: (s.state, s.cash_amount, s.order_amount)))


@tagged(*TAGS)
class TestVfS4Aplicar(VfS4Common):
    """Tasks 6.0-6.2: the rule, the link and the frozen payment."""

    def test_own_voucher_first_then_oldest_then_credit(self):
        """PAR R2, R3, S1, S3-S6, S8."""
        self._flag()
        old, new, last = self._packed(), self._packed(), self._packed()
        mine, self.cliente = self.cliente, self.cliente.copy({"name": "Otro VF S4"})
        other, self.cliente = self._packed(), mine
        void = self._packed().invoice_ids
        self._flag("0")  # 129.76: with the flag ON nobody cancels it outside the writer
        void.sudo().with_context(distri_skip_cancel_notice=True).button_cancel()
        self._flag()
        self.assertEqual(void.state, "cancel")
        pago = self._pago(12500)
        pago._distri_aplicar(self.cliente, propios=new.invoice_ids)  # S3: exact
        self.assertEqual(self._owed(old, new, last), [12500, 0, 12500])
        self.env["distri.route"]._apply_oldest_first(self._pago(5000), self.cliente)
        self.assertEqual(self._owed(old, new, last), [7500, 0, 12500], "S1: callers as before")
        self._pago(3000)._distri_aplicar(self.cliente, propios=last.invoice_ids)  # S5: partial
        self.assertEqual(self._owed(old, new, last), [7500, 0, 9500])
        pago = self._pago(20000)  # S4, S6: own already settled, the rest oldest first
        pago._distri_aplicar(self.cliente, propios=new.invoice_ids)
        self.assertEqual(self._owed(old, new, last, other), [0, 0, 0, 12500])
        self.assertEqual((pago.amount, pago.state in ("in_process", "paid")), (20000, True))
        self.assertEqual(self.cliente.credit, -3000, "what is left is credit")
        self.assertEqual((void.state, void.line_ids.matched_credit_ids.ids), ("cancel", []))

    def test_stop_cash_and_driver_cash_carry_their_sale(self):
        """Task 6.1."""
        self._flag()
        old = self._packed()
        order, payment = self._paid()
        self.assertEqual(payment.distri_sale_order_id, order)
        self.assertEqual(self._owed(old, order), [12500, 0], "129.75: its own voucher first")
        self.assertEqual(order._distri_editar_pagos(), payment)
        self.assertFalse(old._distri_editar_pagos())
        payment.distri_sale_order_id = False  # a payment from before 129.64
        self.assertEqual(order._distri_editar_pagos(), payment, "found by its memo")
        payment.memo = "Depósito · %s1" % order.name
        self.assertFalse(order._distri_editar_pagos())
        # the driver's cash, and the linked voucher as own voucher
        sent = self._packed()
        route = self._route([sent])
        route.stop_ids.sudo().cash_amount = 5000
        cash = route.sudo()._distri_create_driver_cash(route.stop_ids)
        self.assertEqual(cash.distri_sale_order_id, sent)
        self.assertEqual(self._owed(old, sent), [12500, 7500], "129.75: the linked voucher first")
        cash.move_id.line_ids.remove_move_reconcile()
        self._flag("0")
        cash._distri_aplicar(self.cliente)
        self.assertEqual(self._owed(old, sent), [7500, 12500], "flag OFF: oldest first")

    def test_settled_money_is_frozen(self):
        """Task 6.2 (design decision 6)."""
        caja = self.env["distri.caja"].with_user(self.cajera).open_session("0").sudo()
        order, payment = self._paid(user=self.cajera, settled=False)
        caja._sync_own_collections()
        movement = caja.movement_ids.filtered(lambda m: m.payment_id == payment)
        self.assertEqual(movement.amount, 12500)
        self.assertEqual(payment._distri_pago_rendido(), "", "an open box is not frozen")
        caja.state = "closed"
        self.assertIn("caja cerrada", payment._distri_pago_rendido())
        caja.state = "open"
        movement.statement_line_ids = self.env["account.bank.statement.line"].sudo().create({
            "journal_id": payment.journal_id.id, "amount": 12500, "payment_ref": "VF S4"})
        self.assertIn("contabilidad", payment._distri_pago_rendido())
        movement.statement_line_ids = False
        order.distri_stop_ids.route_id.sudo().state = "settled"
        self.assertIn("rendida", payment._distri_pago_rendido())
        self.assertIn("no es efectivo", self._pago(
            100, self.company_data["default_journal_bank"])._distri_pago_rendido())
        route = self._route([self._packed()])
        route.stop_ids.sudo().cash_amount = 5000
        self.assertIn("repartidor", route.sudo()._distri_create_driver_cash(
            route.stop_ids)._distri_pago_rendido())


@tagged(*TAGS)
class TestVfS4Venta(VfS4Common):
    """Tasks 6.4, 6.6, 6.8, 6.10a: the writer on a paid sale."""

    def test_frozen_payment_lower_and_higher_total(self):
        """SSW S14, S14b, S15, R6; PAR S10."""
        self._flag()
        order, payment = self._paid()
        l1, voucher, name = self._line(order, self.p1), order.invoice_ids, order.invoice_ids.name
        before = self._state(order)
        self._refused(order, "(?s)no se reabre.*rendida", [{"line_id": l1.id, "cantidad": 9}],
                      cobrado=11500)
        res = self._edit(order, [{"line_id": l1.id, "cantidad": 9}], cobrado=12500)
        self.assertIn("no se reabrió", res["avisos"][0])
        self.assertIn(payment.name, res["avisos"][0])
        after = self._state(order)
        for key in ("pagos", "cajas", "visitas"):
            self.assertEqual(after[key], before[key], key)  # R6.1, R6.4
        self.assertEqual((self._same(order), voucher.name, voucher.state),
                         (voucher, name, "posted"))
        self.assertEqual(self._applied(order), [(payment.move_id.name, 11500)])
        self.assertEqual((voucher.amount_residual, self.cliente.credit), (0, -1000), "S14")
        aviso = order.message_ids.filtered("distri_venta_editada").sorted("id")[-1].body
        self.assertIn("no se reabrió", aviso)
        self.assertIn("Cobrado: $ 12.500", " ".join(aviso.striptags().split()))
        # S14b: the remainder goes to the customer's other open voucher first
        otra = self._packed()
        self._edit(order, [{"line_id": l1.id, "cantidad": 8}])
        self.assertEqual(self._owed(order, otra), [0, 10500])
        self.assertEqual(self.cliente.credit, 10500, "nothing is left as credit")
        # S15: a higher total is owed on that voucher; the other one keeps its part
        self._edit(order, [{"line_id": l1.id, "cantidad": 12}])
        self.assertEqual(self._owed(order, otra), [4000, 10500])
        self.assertEqual(self._applied(order), [(payment.move_id.name, 10500)])
        after = self._state(order)
        for key in ("pagos", "cajas", "visitas"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual((voucher.name, self.env["account.payment"].sudo().search_count(
            [("partner_id", "=", self.cliente.id)])), (name, 1), "R4.1, R4.2")

    def test_paid_sale_date_only_and_no_change(self):
        """BKD S9; SSW S5, R5.6; PAR R4.2."""
        self._flag("0")  # collected before the flag: 12.500 went to the old voucher
        old = self._packed()
        order, payment = self._paid(cash=15000)
        self._flag()
        self.assertEqual(self._owed(old, order), [0, 10000])
        before, l1 = self._state(order), self._line(order, self.p1)
        self.assertEqual(self._edit(order, [{"line_id": l1.id, "cantidad": 10}], cobrado=15000),
                         {"ok": True, "cambios": 0})
        self.assertEqual(self._state(order), before)
        dia = self.hoy - timedelta(days=2)
        self._edit(order, [], fecha=str(dia))
        after = self._state(order)
        self.assertEqual(after["dates"][0], dia)
        for key in ("pagos", "aplicado", "cajas", "visitas", "credit", "voucher", "stock"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(self._owed(old, order), [0, 10000], "the other application stays")
        # a voucher paid by the payment of another sale: put back the same way
        self._edit(old, [{"line_id": self._line(old, self.p1).id, "cantidad": 9}])
        self.assertEqual(self._applied(old), [(payment.move_id.name, 11500)])
        self.assertEqual(self._owed(old, order), [0, 9000], "and its remainder, oldest first")

    def test_open_box_and_flag_off(self):
        """Tasks 6.6, 6.10a."""
        self._flag()
        self.env["distri.caja"].with_user(self.cajera).open_session("0")
        order, payment = self._paid(user=self.cajera, settled=False)
        lineas = [{"line_id": self._line(order, self.p1).id, "cantidad": 9}]
        self._edit(order, lineas)  # 129.66: her open box, edited by the group
        self.assertEqual((order.invoice_ids.amount_total, payment.amount), (11500, 12500))
        order.distri_stop_ids.route_id.sudo().state = "settled"
        self._flag("0")
        self._refused(order, "no está habilitada", lineas)
        old = self._packed()
        new, linked = self._paid()
        self.assertEqual(self._owed(old, new), [0, 12500], "flag OFF: oldest first, as 129.60")
        self.assertEqual(linked.distri_sale_order_id, new, "the link is written all the same")
        linked.move_id.line_ids.remove_move_reconcile()
        linked._distri_aplicar(self.cliente, propios=new.invoice_ids)
        self.assertEqual(self._owed(old, new), [0, 12500], "flag OFF: no own-voucher step")
        with self.assertRaisesRegex(UserError, "no está habilitada"):
            self._edit(new, [{"line_id": self._line(new, self.p1).id, "cantidad": 9}])
