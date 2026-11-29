"""venta-flexible S2b (19.0.1.129.63): the writer regenerates the voucher on
the same record, changes the sale date, refuses what cannot be edited and
leaves the diff in the chatter (openspec/changes/venta-flexible:
sale-single-writer R2, R4, R7, R8; sale-backdating R3). Synthetic data only.
"""
from datetime import date, timedelta
from unittest.mock import patch

from markupsafe import Markup

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.tests.test_vf_s2a import VfS2aCommon


class VfS2bCommon(VfS2aCommon):

    def _dates(self, order):
        picking = order.picking_ids
        return set(picking.mapped("date_done") + picking.move_ids.mapped("date")
                   + picking.move_line_ids.mapped("date"))

    def _state(self, order):
        """Also the dates, the balance and the chatter."""
        voucher = order.invoice_ids
        return dict(super()._state(order), dates=(
            voucher.invoice_date, voucher.date, voucher.invoice_date_due, self._dates(order)),
            vlines=voucher.invoice_line_ids.mapped(lambda l: (l.id, l.quantity, l.price_unit)),
            credit=(voucher.amount_residual, order.partner_id.credit),
            stops=order.distri_stop_ids.mapped("order_amount"),
            chatter=[len(r.message_ids) for r in (order, voucher, order.partner_id)])

    def _same(self, order):
        """Order, remito and voucher show the same goods (SSW R4.3)."""
        self.env.invalidate_all()
        voucher = order.invoice_ids
        lines = sorted((l.product_id.id, l.product_uom_qty, l.price_unit)
                       for l in order.order_line if l.product_uom_qty)
        self.assertEqual(sorted(voucher.invoice_line_ids.mapped(
            lambda l: (l.product_id.id, l.quantity, l.price_unit))), lines)
        self.assertEqual(sorted((m.product_id.id, m.quantity) for m in
                                order.picking_ids.move_ids if m.quantity),
                         [line[:2] for line in lines])
        self.assertEqual(voucher.amount_total, order.amount_total)
        return voucher


@tagged("post_install", "-at_install", "distri_vf_s2b")
class TestVfS2bComprobante(VfS2bCommon):
    """Tasks 4.1-4.3, 4.6: the same voucher, regenerated; the sale date."""

    def test_voucher_order_and_remito_match_on_the_same_records(self):
        """SSW R4.1-R4.3, R4.5, S8-S10; VNW S7."""
        self._flag()
        order = self._packed()
        voucher, moves = order.invoice_ids, self.env["account.move"].search_count([])
        name, debt = voucher.name, self.cliente.credit
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        self._edit(order, [{"line_id": l1.id, "cantidad": 12, "precio": 900.0},
                           {"line_id": l2.id, "cantidad": 0},
                           {"product_id": self.p3.id, "cantidad": 10, "precio": 250.0}])
        self.assertEqual(self._same(order), voucher, "the same record")
        self.assertEqual((voucher.name, voucher.state, voucher.amount_total,
                          voucher.amount_residual), (name, "posted", 13300, 13300))
        self.assertEqual(len(voucher.invoice_line_ids), 2, "the removed line is off the voucher")
        self.assertEqual(self.cliente.credit, debt + 800, "the balance is the new total")
        self._edit(order, [{"line_id": l2.id, "cantidad": 5}])  # back from 0
        self.assertEqual((self._same(order).amount_total, voucher.name), (15800, name))
        self.assertEqual(self.env["account.move"].search_count([]), moves,
                         "no credit note, no second document")
        self.assertEqual(order.invoice_ids, voucher)

    def test_a_voucher_step_error_rolls_everything_back(self):
        """SSW S4, R2.2."""
        self._flag()
        order = self._packed()
        swap = [{"line_id": self._line(order, self.p1).id, "cantidad": 0},
                {"product_id": self.p3.id, "cantidad": 10}]
        with patch.object(type(self.env["account.move"]), "action_post",
                          side_effect=UserError("falla el comprobante")):
            self._refused(order, "falla el comprobante", swap)
        self.assertEqual(order.invoice_ids.state, "posted")

    def test_date_only_change_inside_the_year(self):
        """BKD S7, S4, S6, R3.2-R3.4; SSW S5 (unpaid)."""
        self._flag()
        order = self._packed()
        voucher, before = order.invoice_ids, self._state(order)
        dia, start = self.hoy - timedelta(days=2), fields.Datetime.now()
        self._refused(order, "posterior a hoy", [], fecha=str(self.hoy + timedelta(days=1)))
        with patch.object(type(order), "_distri_fechar_remito",
                          side_effect=UserError("no toma la fecha")):
            self._refused(order, "no toma la fecha", [], fecha=str(dia))
        self.assertEqual(self._edit(order, [], fecha=str(dia)), {"ok": True, "cambios": 1})
        after = self._state(order)
        self.assertEqual(after["dates"], (dia, dia, dia, {self._noon(dia)}))
        for key in ("lines", "moves", "pickings", "voucher", "vlines", "stock", "credit"):
            self.assertEqual(after[key], before[key], key)
        # nothing to change: the voucher is not even reopened
        with patch.object(type(voucher), "button_draft", side_effect=AssertionError("reopened")):
            self.assertEqual(self._edit(order, [{"line_id": self._line(order, self.p1).id,
                                                 "cantidad": 10}], fecha=dia),
                             {"ok": True, "cambios": 0})
        self.assertEqual(self._state(order), after)
        # a product added to a backdated sale leaves on the day of the sale
        self._edit(order, [{"product_id": self.p3.id, "cantidad": 1}])
        self.assertEqual(self._dates(order), {self._noon(dia)})
        self.assertEqual(self._same(order).invoice_date, dia)
        self._edit(order, [], fecha=self.hoy)  # back to today: this moment, not noon
        self.assertEqual((voucher.invoice_date, voucher.date), (self.hoy, self.hoy))
        self.assertGreaterEqual(min(self._dates(order)), start)

    def test_another_year_is_refused_before_any_write(self):
        """BKD S10, R3.6; SSW R7.7; K6 (owner, #1992)."""
        self._flag()
        order = self._packed()
        lineas = [{"line_id": self._line(order, self.p1).id, "cantidad": 12}]
        written = AssertionError("something was written")
        with patch.object(type(self.env["sale.order.line"]), "write", side_effect=written), \
                patch.object(type(self.env["stock.move"]), "write", side_effect=written), \
                patch.object(type(order.invoice_ids), "button_draft", side_effect=written):
            for dia in (date(self.hoy.year - 1, 12, 30), date(self.hoy.year - 3, 6, 1)):
                self._refused(order, "(?s)otro año.*anul.*de nuevo", lineas, fecha=str(dia))
        self._edit(order, lineas, fecha=str(date(self.hoy.year, 1, 1)))
        self.assertEqual(self._same(order).invoice_date, date(self.hoy.year, 1, 1))


@tagged("post_install", "-at_install", "distri_vf_s2b")
class TestVfS2bElegibilidad(VfS2bCommon):
    """Tasks 4.4, 4.7 (SSW R7, S16, S17)."""

    def test_refused_sales_name_their_reason(self):
        self._flag()
        Order = type(self.env["sale.order"])
        order, other = self._packed(), self._packed()
        voucher = other.invoice_ids
        lineas = [{"line_id": self._line(order, self.p1).id, "cantidad": 12}]
        with patch.object(Order, "_distri_pase_en_curso", lambda self: True):
            self._refused(order, "pasando a otro reparto", lineas)
        self.assertIs(order._distri_pase_en_curso(), False)
        order.sudo().distri_armado = "en_armado"
        self._refused(order, "armando", lineas)
        order.sudo().distri_armado = "armado"
        order.invoice_ids.invoice_line_ids[0].sudo().sale_line_ids = [
            Command.link(self._line(other, self.p1).id)]
        self._refused(order, "también es de %s" % other.name, lineas)
        # 129.66: Mercado Pago, a credit note, a return, a parcel and a visited
        # stop no longer refuse (test_vf_s4c.py)
        free = self._packed()
        with patch.object(Order, "_distri_mp_approved_payments", lambda self: True):
            self._edit(free, [{"line_id": self._line(free, self.p1).id, "cantidad": 12}])
        self.assertEqual((free.invoice_ids.amount_total, voucher.amount_total), (14500, 12500))

    def test_a_pending_stop_follows_and_a_visited_one_keeps_what_it_showed(self):
        """SSW S17, R7.3, R7.4."""
        self._flag()
        order = self._packed()
        stop = self._route([order]).stop_ids
        self.assertEqual((stop.state, stop.order_amount), ("pending", 12500))
        l1 = self._line(order, self.p1)
        self._edit(order, [{"line_id": l1.id, "cantidad": 12}])
        self.assertEqual(stop.order_amount, 14500)
        stop.sudo().state = "not_paid"
        self._edit(order, [{"line_id": l1.id, "cantidad": 9}])
        self.assertEqual((order.invoice_ids.amount_total, stop.order_amount), (11500, 14500))


@tagged("post_install", "-at_install", "distri_vf_s2b")
class TestVfS2bAuditoria(VfS2bCommon):
    """Tasks 4.5, 4.8, 4.9 (SSW R8, S19, S20; BKD R3.5)."""

    def _write(self, order, cambios, **kw):
        return order.with_user(self.editor).distri_editar_venta(cambios, **kw)

    def _audit(self, record):
        """The messages of the edits (tracking adds its own after them)."""
        return record.message_ids.filtered("distri_venta_editada").sorted("id")

    def test_a_stale_fingerprint_is_refused(self):
        self._flag()
        order = self._packed()
        lineas = [{"line_id": self._line(order, self.p1).id, "cantidad": 12}]
        huella = order._distri_editar_plan({})["huella"]
        self.assertEqual(order._distri_editar_plan({"lineas": lineas})["huella"], huella,
                         "it is the sale as it was shown, not the change")
        self._write(order, {"lineas": lineas}, huella=huella)
        self.assertNotEqual(order._distri_editar_plan({})["huella"], huella)
        before = self._state(order)
        with self.assertRaisesRegex(UserError, "cambió mientras"):
            self._write(order, {"lineas": [{"line_id": lineas[0]["line_id"], "cantidad": 9}]},
                        huella=huella)
        self.assertEqual(self._state(order), before)

    def test_the_diff_is_on_order_voucher_and_customer_and_stays(self):
        self._flag()
        order = self._packed()
        voucher, dia = order.invoice_ids, self.hoy - timedelta(days=2)
        self._write(order, {"fecha": str(dia), "lineas": [
            {"line_id": self._line(order, self.p1).id, "cantidad": 12, "precio": 900.0},
            {"product_id": self.p3.id, "cantidad": 10, "precio": 250.0}]},
            motivo="Se cargó mal")
        for record in (order, voucher, self.cliente):
            message = self._audit(record)
            self.assertEqual(message.author_id, self.env.ref("base.partner_root"))
            body = " ".join(Markup(message.body).striptags().split())
            for text in ("Editor VF S2a", "Gaseosa VF S0: 10 × $ 1.000 → 12 × $ 900",
                         "Yerba VF S0: no estaba → 10 × $ 250", "Total: $ 12.500 → $ 15.800",
                         "Fecha: %s → %s" % (self.hoy.strftime("%d/%m/%Y"),
                                             dia.strftime("%d/%m/%Y")),
                         "Cobrado: $ 0", "Motivo: Se cargó mal", voucher.name):
                self.assertIn(text, body)
            self.assertNotIn("Galletitas", body, "an unchanged line is not in the diff")
            for user in (self.editor, self.manager):
                with self.assertRaisesRegex(UserError, "no se cambia ni se borra"):
                    message.with_user(user).write({"body": "otra cosa"})
                with self.assertRaisesRegex(UserError, "no se cambia ni se borra"):
                    message.with_user(user).unlink()
        # no reason (OQ3, default optional): accepted, and the diff is written
        self._write(order, {"lineas": [{"line_id": self._line(order, self.p2).id, "cantidad": 4}]})
        self.assertEqual(len(self._audit(order)), 2)
        last = Markup(self._audit(order)[-1].body).striptags()
        self.assertIn("Galletitas VF S0: 5 × $ 500 → 4 × $ 500", last)
        self.assertNotIn("Motivo", last)

    def test_flag_off(self):
        """Task 4.9: nothing is edited; what was edited stays locked; any
        other message and «Ya entregado» are as before."""
        self._flag()
        order = self._packed()
        self._edit(order, [{"line_id": self._line(order, self.p1).id, "cantidad": 12}])
        audit = self._audit(order)
        self.assertEqual(len(audit), 1)
        self._flag("0")
        self._refused(order, "no está habilitada", [], fecha=str(self.hoy - timedelta(days=2)))
        with self.assertRaisesRegex(UserError, "no se cambia ni se borra"):
            audit.with_user(self.editor).write({"body": "otra cosa"})
        note = order.sudo().with_user(self.env.user).message_post(body="una nota")
        note.write({"body": "otra nota"})
        self.assertEqual(note.body, "<p>otra nota</p>")
        note.unlink()
        remito = self._entregado(self.hoy - timedelta(days=2)).picking_ids
        self.assertIn("por «Ya entregado»", remito.message_ids.sorted("id")[-1].body)
