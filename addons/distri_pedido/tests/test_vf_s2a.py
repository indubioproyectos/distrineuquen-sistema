"""venta-flexible S2a (19.0.1.129.62): the writer of a sale that already has
its voucher, for an unpaid sale, and the remito adjusted by the difference
(openspec/changes/venta-flexible: sale-single-writer R1-R4). The voucher and
the date are in test_vf_s2b.py. Synthetic data only.
"""
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.distri_pedido.models import bloqueo_factura
from odoo.addons.distri_pedido.models.bloqueo_factura import LINEAS_OK, REABRIR_OK
from odoo.addons.distri_pedido.tests.test_vf_s1a import GRUPO, VfS1aCommon

FACTURA_MSG = "no se puede reabrir ni cancelar"
LINEAS_MSG = "ya está confirmado: no se le agregan, sacan ni cambian productos"


class VfS2aCommon(VfS1aCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.editor = new_test_user(
            cls.env, login="editor_vf_s2a", name="Editor VF S2a",
            groups="base.group_user,distri_pedido.grupo_administracion," + GRUPO,
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])

    def _edit(self, order, lineas, user=None, **cambios):
        return order.with_user(user or self.editor).distri_editar_venta(
            dict(cambios, lineas=lineas))

    def _state(self, order):
        """Everything an edit could touch."""
        self.env.invalidate_all()
        voucher, picking = order.invoice_ids, order.picking_ids
        return {
            "lines": [(l.id, l.product_id.id, l.product_uom_qty, l.price_unit, l.qty_delivered)
                      for l in order.order_line],
            "moves": [(m.id, m.product_id.id, m.quantity, m.state) for m in picking.move_ids],
            "pickings": [(p.id, p.state) for p in picking],
            "move_lines": sorted(picking.move_line_ids.mapped(lambda ml: (ml.id, ml.quantity))),
            "voucher": [(voucher.id, voucher.name, voucher.state, voucher.amount_total)],
            "stock": [self._on_hand(p) for p in (self.p1, self.p2, self.p3)],
            "partner": order.partner_id.id, "state": order.state,
        }

    def _refused(self, order, error, lineas, **kw):
        before = self._state(order)
        with self.assertRaisesRegex(UserError, error):
            self._edit(order, lineas, **kw)
        self.assertEqual(self._state(order), before, "nothing changed")


@tagged("post_install", "-at_install", "distri_vf_s2a")
class TestVfS2aPermiso(VfS2aCommon):
    """Tasks 3.1, 3.3: who may call the writer and what it refuses."""

    def test_flag_off_and_unauthorized_user_are_refused(self):
        """SSW S1, S2: by direct call, nothing changed."""
        order = self._packed()
        line = self._line(order, self.p1)
        lineas = [{"line_id": line.id, "cantidad": 12}]
        self._flag("0")
        self._refused(order, "no está habilitada", lineas)
        self._flag()
        for user in (self.cajera, self.manager, self.env.ref("base.user_root")):
            self._refused(order, "edición total", lineas, user=user)
        with self.assertRaisesRegex(UserError, "edición total"):
            order.sudo().distri_editar_venta({"lineas": lineas})  # the superuser does not pass
        self.assertEqual(line.product_uom_qty, 10)
        self.assertEqual(self._edit(order, lineas), {"ok": True, "cambios": 1})

    def test_customer_negative_quantity_and_no_goods_are_refused(self):
        """SSW S6, S7, R3.5."""
        self._flag()
        order = self._packed()
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        otro = self.cliente.copy({"name": "Otro VF S2a"})
        self._refused(order, "cliente", [], partner_id=otro.id)
        self._refused(order, "negativ", [{"line_id": l1.id, "cantidad": -5}])
        self._refused(order, "negativ", [{"line_id": l1.id, "cantidad": 3, "precio": -1}])
        self._refused(order, "Anular venta", [{"line_id": l1.id, "cantidad": 0},
                                              {"line_id": l2.id, "cantidad": 0}])
        self._refused(order, "Anular venta", [], anular=True)
        self._refused(order, "no tiene un cobro propio", [{"line_id": l1.id, "cantidad": 3}],
                      cobrado=100.0)
        foreign = self._line(self._packed(), self.p1)
        self._refused(order, "no es de este pedido", [{"line_id": foreign.id, "cantidad": 3}])
        self._refused(order, "producto", [{"product_id": 0, "cantidad": 3}])

    def test_only_a_circuit_sale_is_edited(self):
        """SSW R7.1. A payment applied to the voucher that is not the sale's
        own goes back on it after the edit (129.64; test_vf_s4.py)."""
        self._flag()
        quotation = self._quotation()
        self._refused(quotation, "no está confirmado", [])
        order = self._packed()
        lineas = [{"line_id": self._line(order, self.p1).id, "cantidad": 12}]
        voucher = order.invoice_ids
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=voucher.ids).create(
            {"amount": 500.0})._create_payments()
        self.assertEqual(voucher.amount_residual, 12000)
        self._edit(order, lineas)
        self.assertEqual((voucher.amount_total, voucher.amount_residual), (14500, 14000))

    def test_the_writer_mark_lives_only_inside_the_writer(self):
        """Design decision 2: a ContextVar, not a context key."""
        from odoo.addons.distri_pedido.models.venta_flexible import en_el_escritor, escribiendo
        self._flag()
        order = self._packed()
        seen = []
        Line = type(self.env["sale.order.line"])
        write = Line.write

        def spy(lines, vals):
            seen.append(en_el_escritor())
            raise UserError("falla la línea")

        self.assertIs(en_el_escritor(), False)
        with patch.object(Line, "write", spy):
            self._refused(order.with_context(distri_escribiendo_venta=True), "falla la línea",
                          [{"line_id": self._line(order, self.p1).id, "cantidad": 12}])
        self.assertEqual(seen, [True])
        self.assertIs(en_el_escritor(), False, "reset after an error")
        self.assertIs(Line.write, write)
        with escribiendo():
            self.assertIs(en_el_escritor(), True)
        self.assertIs(order.with_context(distri_escribiendo_venta=True) and en_el_escritor(), False)


@tagged("post_install", "-at_install", "distri_vf_s2a")
class TestVfS2aRemito(VfS2aCommon):
    """Tasks 3.2, 3.4, 3.4a: the same remito, stock by the difference."""

    def _same_documents(self, order, before, moves=2):
        after = self._state(order)
        self.assertEqual(after["pickings"], before["pickings"], "same remito, still done")
        self.assertEqual([v[:3] for v in after["voucher"]], [v[:3] for v in before["voucher"]],
                         "same voucher, same number, posted (its total: test_vf_s2b)")
        self.assertEqual(len(after["moves"]), moves)
        self.assertEqual({m[3] for m in after["moves"]}, {"done"})
        self.assertEqual(self.env["stock.picking"].search_count(
            [("origin", "ilike", order.name)]), 1, "no return, no second remito")
        return after

    def test_raise_and_lower_move_stock_by_the_difference(self):
        """SSW S8, S9, R4.2, R4.4."""
        self._flag()
        order = self._packed()
        before = self._state(order)
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        self.assertEqual(before["stock"], [90, 95, 100])
        self._edit(order, [{"line_id": l1.id, "cantidad": 12}])
        after = self._same_documents(order, before)
        self.assertEqual(after["stock"], [88, 95, 100])
        self.assertEqual((l1.product_uom_qty, l1.qty_delivered, l1.price_unit), (12, 12, 1000))
        self.assertEqual(self._move(order, self.p1).quantity, 12)
        self.assertEqual(after["lines"][1], before["lines"][1], "the other line is untouched")
        self._edit(order, [{"line_id": l1.id, "cantidad": 6}, {"line_id": l2.id, "cantidad": 5}])
        after = self._same_documents(order, before)
        self.assertEqual(after["stock"], [94, 95, 100])
        self.assertEqual((l1.product_uom_qty, l1.qty_delivered), (6, 6))
        self.assertEqual(self._move(order, self.p1).quantity, 6)
        self.assertEqual(order.amount_total, 8500)

    def test_swap_is_quantity_zero_plus_a_new_line(self):
        """SSW S10, R3.4: the removed line stays at 0, it is never unlinked."""
        self._flag()
        order = self._packed()
        before = self._state(order)
        l1 = self._line(order, self.p1)
        self._edit(order, [{"line_id": l1.id, "cantidad": 0},
                           {"product_id": self.p3.id, "cantidad": 10, "precio": 250.0}])
        after = self._same_documents(order, before, moves=3)
        self.assertEqual(after["stock"], [100, 95, 90])
        self.assertTrue(l1.exists())
        self.assertEqual((l1.product_uom_qty, l1.qty_delivered), (0, 0))
        self.assertEqual(self._move(order, self.p1).quantity, 0)
        l3, m3 = self._line(order, self.p3), self._move(order, self.p3)
        self.assertEqual((l3.product_uom_qty, l3.price_unit, l3.qty_delivered), (10, 250, 10))
        self.assertEqual((m3.quantity, m3.state, m3.picking_id, m3.sale_line_id),
                         (10, "done", order.picking_ids, l3))
        self.assertEqual(order.amount_total, 5000)
        # the line at 0 comes back on the same record and the same move
        self._edit(order, [{"line_id": l1.id, "cantidad": 4}])
        after = self._same_documents(order, before, moves=3)
        self.assertEqual(after["stock"], [96, 95, 90])

    def test_unchanged_lines_and_a_price_change_move_no_stock(self):
        """SSW R4.4, R2.4."""
        self._flag()
        order = self._packed()
        before = self._state(order)
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        Move = type(self.env["stock.move"])
        with patch.object(Move, "write", side_effect=AssertionError("a move was written")), \
                patch.object(Move, "create", side_effect=AssertionError("a move was created")):
            same = [{"line_id": l1.id, "cantidad": 10, "precio": 1000.0},
                    {"line_id": l2.id, "cantidad": 5}]
            self.assertEqual(self._edit(order, same), {"ok": True, "cambios": 0})
            self.assertEqual(self._edit(order, []), {"ok": True, "cambios": 0})
            self.assertEqual(self._state(order), before)
            self.assertEqual(self._edit(order, [{"line_id": l2.id, "precio": 450.0}]),
                             {"ok": True, "cambios": 1})
        after = self._state(order)
        self.assertEqual(l2.price_unit, 450)
        self.assertEqual((after["moves"], after["move_lines"], after["stock"]),
                         (before["moves"], before["move_lines"], before["stock"]))

    def test_a_price_change_on_a_line_packed_short_keeps_the_remito(self):
        """Packing lowers the line to what was delivered (models/armado.py),
        so the quantity the writer keeps is the delivered one."""
        self._flag()
        order = self._quotation()
        order.action_confirm()
        self.assertEqual(order.distri_tomar(), "")
        l1 = self._line(order, self.p1)
        order.distri_marcar(l1, 2)
        self.assertEqual(order.distri_terminar(1), "")
        self.assertEqual((l1.product_uom_qty, l1.distri_faltante,
                          self._move(order, self.p1).quantity), (8, 2, 8))
        before = self._state(order)
        self._edit(order, [{"line_id": l1.id, "precio": 900.0}])
        after = self._state(order)
        self.assertEqual((after["moves"], after["stock"]), (before["moves"], before["stock"]))
        self.assertEqual((l1.product_uom_qty, l1.distri_faltante, l1.price_unit), (8, 2, 900))

    def test_an_error_in_the_remito_step_rolls_everything_back(self):
        """SSW S4, R2.2: one move is already at 0 and one line raised when it fails."""
        self._flag()
        order = self._packed()
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        swap = [{"line_id": l1.id, "cantidad": 0}, {"line_id": l2.id, "cantidad": 9},
                {"product_id": self.p3.id, "cantidad": 10}]
        with patch.object(type(self.env["stock.move"]), "create",
                          side_effect=UserError("falla el remito")):
            self._refused(order, "falla el remito", swap)
        self._edit(order, swap)
        self.assertEqual(self._state(order)["stock"], [100, 91, 90])

    def test_lowering_writes_the_done_move_first_and_raising_the_line_first(self):
        """Task 3.4a, K4, design decision 3."""
        self._flag()
        order = self._packed()
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        with self.assertRaises(UserError, msg="core: not below what the remito delivered"), \
                self.env.cr.savepoint():
            l2.with_context(skip_procurement=True).product_uom_qty = 0
        calls = []
        Line, Move = type(self.env["sale.order.line"]), type(self.env["stock.move"])
        line_write, move_write = Line.write, Move.write

        def line_spy(lines, vals):
            if "product_uom_qty" in vals:
                calls.append(("line", lines.product_id.id, bool(lines.env.context.get(
                    "skip_procurement"))))
            return line_write(lines, vals)

        def move_spy(moves, vals):
            if "quantity" in vals and moves.picking_id == order.picking_ids:
                calls.append(("move", moves.product_id.id, True))
            return move_write(moves, vals)

        with patch.object(Line, "write", line_spy), patch.object(Move, "write", move_spy):
            self._edit(order, [{"line_id": l1.id, "cantidad": 13},
                               {"line_id": l2.id, "cantidad": 0}])
        self.assertEqual(calls, [("line", self.p1.id, True), ("move", self.p1.id, True),
                                 ("move", self.p2.id, True), ("line", self.p2.id, True)])
        self.assertEqual((l2.product_uom_qty, len(order.order_line), len(order.picking_ids)),
                         (0, 2, 1))
        self.assertEqual(self._state(order)["stock"], [87, 100, 100])


@tagged("post_install", "-at_install", "distri_vf_s2a")
class TestVfS2aBloqueo(VfS2aCommon):
    """Task 3.5: outside the writer the lock answers, with the flag OFF and
    ON; the writer works from a backend route. 129.76: with the flag ON the
    answer is the guard's (test_vf_s5a.py), which no key passes."""

    def test_the_129_49_lock_is_as_before_outside_the_writer(self):
        for flag, lineas, factura in (("0", LINEAS_MSG, FACTURA_MSG),
                                      ("1", "Editar venta", "Editar venta")):
            self._flag(flag)
            order = self._packed()
            line = self._line(order, self.p1).with_user(self.editor)
            voucher = order.invoice_ids.with_user(self.editor)
            with patch.object(bloqueo_factura, "desde_el_sistema", lambda: True):
                for vals in ({"product_uom_qty": 12}, {"price_unit": 900.0}):
                    with self.assertRaisesRegex(UserError, lineas):
                        line.write(vals)
                with self.assertRaisesRegex(UserError, lineas):
                    line.unlink()
                if flag == "0":
                    line.with_context(**{LINEAS_OK: True}).write({"price_unit": 900.0})
                    self.assertEqual(line.price_unit, 900)
                if flag == "1":
                    self._edit(order, [{"line_id": line.id, "cantidad": 12}])
                    self.assertEqual(self._move(order, self.p1).quantity, 12)
                else:
                    self._refused(order, "no está habilitada",
                                  [{"line_id": line.id, "cantidad": 12}])
            # 129.67: with the flag ON her «Volver a borrador» is the screen
            self.assertEqual(flag == "1" and voucher.button_draft()["res_model"],
                             flag == "1" and "distri.venta.editar.wizard")
            for action in ("button_cancel",) + ("button_draft",) * (flag == "0"):
                with self.assertRaisesRegex(UserError, factura):
                    getattr(voucher, action)()
            self.assertEqual(voucher.state, "posted")
            with self.assertRaisesRegex(UserError, factura):
                voucher.write({"state": "draft"})
            if flag == "0":
                voucher.with_context(**{REABRIR_OK: True}).button_draft()
                self.assertEqual((voucher.state, voucher.name[:5]), ("draft", "0001/"))
