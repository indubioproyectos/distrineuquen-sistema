"""venta-flexible SU (19.0.1.129.67): one button, one screen. «Volver a
borrador» on the voucher or the order opens `distri.venta.editar.wizard`;
«Confirmar» is one call to the writer, «Descartar» leaves nothing
(openspec/changes/venta-flexible: sale-single-writer R9, S21, R2.3, R2.4,
R6.5, S4, S11, S12). Run with caja v2 on, as production. Synthetic data only.
"""
from unittest.mock import patch

from lxml import etree

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from odoo.addons.distri_pedido.models.bloqueo_factura import REABRIR_OK
from odoo.addons.distri_pedido.tests.test_vf_s2a import FACTURA_MSG
from odoo.addons.distri_pedido.tests.test_vf_s4b import VfS4bCommon

WIZARD = "distri.venta.editar.wizard"
TAGS = ("post_install", "-at_install", "distri_vf_su")


class VfSuCommon(VfS4bCommon):

    def _open(self, order, user=None):
        """«Volver a borrador» on the voucher: the screen, as that user."""
        user = user or self.duena
        action = order.invoice_ids.with_user(user).button_draft()
        self.assertEqual((action["res_model"], action["target"]), (WIZARD, "new"))
        return self.env[WIZARD].with_user(user).browse(action["res_id"])

    def _shown(self, wizard):
        return wizard.line_ids.mapped(lambda l: (l.product_id, l.cantidad, l.precio))


@tagged(*TAGS)
class TestVfSuBoton(VfSuCommon):
    """Tasks U.1, U.3: the button."""

    def test_volver_a_borrador_opens_the_screen_and_resets_nothing(self):
        """SSW S21, R2.3, R7.5, S1, S2."""
        order, _payment, _caja = self._counter()
        voucher, before = order.invoice_ids.with_user(self.duena), self._state(order)
        self.assertTrue(voucher.distri_volver_a_borrador)
        self.assertTrue(order.with_user(self.duena).distri_volver_a_borrador)
        wizard = self._open(order)
        self.assertEqual((wizard.order_id, wizard.create_uid), (order, self.duena))
        on_order = order.with_user(self.duena).action_distri_editar_venta()
        self.assertEqual(self.env[WIZARD].browse(on_order["res_id"]).order_id, order)
        self.assertEqual(self._state(order), before, "posted, done and confirmed as before")
        # a sale that cannot be edited now says why
        busy = self._packed()
        busy.sudo().distri_armado = "en_armado"
        with self.assertRaisesRegex(UserError, "lo están armando"):
            busy.invoice_ids.with_user(self.duena).button_draft()
        self.assertEqual(busy.invoice_ids.state, "posted")
        # 129.76: the old key is the screen too and the superuser resets nothing
        self.assertIsInstance(voucher.with_context(**{REABRIR_OK: True}).button_draft(), dict)
        with self.assertRaisesRegex(UserError, "Editar venta"):
            voucher.sudo().with_user(self.env.ref("base.user_root")).button_draft()
        self.assertEqual(voucher.state, "posted")
        # outside the group: the guard; with the flag OFF: the 129.60 refusal
        order = self._packed()
        cashier, hers = order.invoice_ids.with_user(self.cajera), order.with_user(self.cajera)
        self.assertFalse(cashier.distri_volver_a_borrador or hers.distri_volver_a_borrador)
        with self.assertRaisesRegex(UserError, "Editar venta"):
            cashier.button_draft()
        with self.assertRaisesRegex(UserError, "Solo quienes están en"):
            hers.action_distri_editar_venta()
        with self.assertRaises(AccessError):
            self.env[WIZARD].with_user(self.cajera).create({"order_id": order.id})
        self._flag("0")
        mine = order.invoice_ids.with_user(self.duena)
        self.assertFalse(mine.distri_volver_a_borrador
                         or order.with_user(self.duena).distri_volver_a_borrador)
        with self.assertRaisesRegex(UserError, FACTURA_MSG):
            mine.button_draft()
        with self.assertRaisesRegex(UserError, "no está habilitada"):
            order.with_user(self.duena).action_distri_editar_venta()
        self.assertEqual(order.invoice_ids.state, "posted")


@tagged(*TAGS)
class TestVfSuPantalla(VfSuCommon):
    """Tasks U.2, U.4: the screen."""

    def test_one_screen_one_call(self):
        """Owner (#1994): paid, the customer adds something at the last
        minute. SSW S11, S12, R9.4."""
        order, payment, _caja = self._counter()
        voucher, name = order.invoice_ids, order.invoice_ids.name
        wizard = self._open(order)
        self.assertEqual(self._shown(wizard), [(self.p1, 10, 1000), (self.p2, 5, 500)])
        self.assertEqual((wizard.fecha, wizard.total, wizard.cobrado, wizard.cobrado_fijo,
                          wizard.saldo), (self.hoy, 12500, 12500, False, False))
        self.assertEqual(wizard.huella, order.sudo()._distri_editar_plan({})["huella"])
        with Form(wizard) as form:
            with form.line_ids.new() as line:
                line.product_id = self.p3
                self.assertEqual(line.precio, 200, "the price of the order's list")
                line.cantidad = 10
            self.assertEqual(form.total, 14500)
            self.assertEqual((form.cobrado, form.saldo), (14500, False), "paid in full: follows")
            form.motivo = "Se llevó yerba"
        calls, real = [], type(order).distri_editar_venta

        def spy(orders, cambios, motivo="", huella=""):
            calls.append((cambios, motivo, huella))
            return real(orders, cambios, motivo=motivo, huella=huella)

        with patch.object(type(order), "distri_editar_venta", spy):
            res = wizard.action_confirmar()
        self.assertEqual(res, {"type": "ir.actions.act_window_close"}, "back to the voucher")
        self.assertEqual(len(calls), 1)
        cambios, motivo, huella = calls[0]
        self.assertEqual((cambios["fecha"], cambios["cobrado"], motivo, huella),
                         (self.hoy, 14500, "Se llevó yerba", wizard.huella))
        self.assertIn({"product_id": self.p3.id, "cantidad": 10, "precio": 200}, cambios["lineas"])
        self.assertEqual((self._same(order), voucher.name, voucher.state, voucher.amount_residual),
                         (voucher, name, "posted", 0))
        self.assertEqual(self._cash(order, payment), (14500,) * 5)
        self.assertIn("Motivo: Se llevó yerba", order.message_ids.filtered(
            "distri_venta_editada").sorted("id")[-1].body.striptags())
        # the row taken out of the screen leaves the sale; yesterday's date
        ayer = self.hoy.replace(day=self.hoy.day - 1) if self.hoy.day > 1 else self.hoy
        wizard = self._open(order)
        with Form(wizard) as form:
            form.line_ids.remove(2)
            form.cobrado = 12500
            form.fecha = ayer
        wizard.action_confirmar()
        self.assertEqual(self._line(order, self.p3).product_uom_qty, 0)
        self.assertEqual((self._same(order).amount_total, voucher.invoice_date), (12500, ayer))
        self.assertEqual(self._cash(order, payment), (12500,) * 5)

    def test_descartar_and_a_writer_error_change_nothing(self):
        """SSW R2.4, S4: «Descartar» is the form's own cancel; nothing is
        written until «Confirmar», and a refusal is shown as it is."""
        order, _payment, _caja = self._counter()
        before = self._state(order)
        wizard = self._open(order)
        with Form(wizard) as form:
            with form.line_ids.edit(0) as line:
                line.cantidad = 3
            form.cobrado = 1
        self.assertEqual(self._state(order), before, "the screen writes nothing by itself")
        footer = etree.fromstring(wizard.get_view(view_type="form")["arch"]).xpath(
            "//footer/button")
        self.assertEqual([(b.get("string"), b.get("name"), b.get("special")) for b in footer],
                         [("Confirmar", "action_confirmar", None), ("Descartar", None, "cancel")])
        wizard.unlink()
        self.assertEqual(self._state(order), before)
        # nothing left to sell: the writer's own words, and nothing changed
        wizard = self._open(order)
        with Form(wizard) as form:
            form.line_ids.remove(1)
            form.line_ids.remove(0)
        with self.assertRaisesRegex(UserError, "Anular venta"):
            wizard.action_confirmar()
        self.assertEqual(self._state(order), before)
        # the sale changed while the screen was open
        wizard = self._open(order)
        self._own(order, [{"line_id": self._line(order, self.p1).id, "cantidad": 11}])
        with self.assertRaisesRegex(UserError, "cambió mientras la editabas"):
            wizard.action_confirmar()
        # and that is said before anything about the lines of the stale screen
        wizard.line_ids[0].cantidad = -1
        with self.assertRaisesRegex(UserError, "cambió mientras la editabas"):
            wizard.action_confirmar()

    def test_cobrado_follows_the_total_of_a_sale_paid_in_full(self):
        """Task U.6 (owner, 29/11): paid 100, adds 20 at the last minute:
        the payment is rewritten for the total, with nothing else to type."""
        order, payment, _caja = self._counter()
        wizard = self._open(order)
        self.assertTrue(wizard.cobrado_sigue)
        with Form(wizard) as form:
            with form.line_ids.new() as line:
                line.product_id = self.p3
                line.cantidad = 10
            self.assertEqual((form.total, form.cobrado, form.saldo), (14500, 14500, False))
            with form.line_ids.edit(0) as line:
                line.precio = 1100
            self.assertEqual((form.total, form.cobrado, form.saldo), (15500, 15500, False))
        wizard.action_confirmar()
        self.assertEqual(self._cash(order, payment), (15500,) * 5)
        self.assertEqual(order.invoice_ids.amount_residual, 0)
        # typed by hand: from there on it is what the user says
        wizard = self._open(order)
        with Form(wizard) as form:
            form.line_ids.remove(2)
            self.assertEqual((form.total, form.cobrado), (13500, 13500))
            form.cobrado = 13000
            self.assertIn("debiendo $ 500", form.saldo)
            with form.line_ids.edit(0) as line:
                line.cantidad = 11
            self.assertEqual((form.total, form.cobrado), (14600, 13000))
            self.assertIn("debiendo $ 1.600", form.saldo)
        self.assertFalse(wizard.cobrado_sigue)
        wizard.action_confirmar()
        self.assertEqual(self._cash(order, payment), (13000,) * 5)
        self.assertEqual(order.invoice_ids.amount_residual, 1600)
        # paid in part: as before, the difference is shown and nothing follows
        wizard = self._open(order)
        self.assertFalse(wizard.cobrado_sigue)
        with Form(wizard) as form:
            with form.line_ids.edit(0) as line:
                line.cantidad = 12
            self.assertEqual((form.total, form.cobrado), (15700, 13000))
            self.assertIn("debiendo $ 2.700", form.saldo)

    def test_cobrado_does_not_follow_a_frozen_or_missing_payment(self):
        """Task U.6: paid in full, but its box is settled; and on account."""
        order, _payment = self._paid()
        for order, cobrado in ((order, 12500), (self._packed(), 0)):
            wizard = self._open(order)
            self.assertFalse(wizard.cobrado_sigue)
            with Form(wizard) as form:
                with form.line_ids.edit(0) as line:
                    line.cantidad = 12
                self.assertEqual((form.total, form.cobrado), (14500, cobrado))
                self.assertIn("debiendo", form.saldo)

    def test_frozen_or_missing_payment_is_read_only_with_its_reason(self):
        """SSW R6.5, S14."""
        order, payment = self._paid()
        wizard = self._open(order)
        self.assertEqual((wizard.cobrado, wizard.cobrado_fijo),
                         (12500, "Lo cobrado no se cambia: su caja ya está rendida."))
        with Form(wizard) as form:
            with self.assertRaises(AssertionError, msg="read-only on the screen"):
                form.cobrado = 14500
            with form.line_ids.edit(0) as line:
                line.cantidad = 12
        res = wizard.action_confirmar()
        self.assertEqual((res["tag"], res["params"]["next"]),
                         ("display_notification", {"type": "ir.actions.act_window_close"}))
        self.assertIn("no se reabrió", res["params"]["message"])
        self.assertEqual((payment.amount, order.invoice_ids.amount_total,
                          order.invoice_ids.amount_residual), (12500, 14500, 2000))
        # a forged amount on a frozen payment never reaches the writer as a change
        wizard = self._open(order)
        wizard.sudo().cobrado = 1
        with Form(wizard) as form:
            with form.line_ids.edit(0) as line:
                line.cantidad = 10
        wizard.action_confirmar()
        self.assertEqual((payment.amount, order.invoice_ids.amount_residual), (12500, 0))
        # on account: there is no payment of its own to rewrite
        wizard = self._open(self._packed())
        self.assertEqual((wizard.cobrado, wizard.cobrado_fijo), (
            0, "Lo cobrado no se cambia desde acá: la venta no tiene un cobro propio."))
