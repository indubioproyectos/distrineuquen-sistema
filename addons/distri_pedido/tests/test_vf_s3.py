"""venta-flexible S3 (19.0.1.129.75): one allocation rule for every caller
(openspec/changes/venta-flexible: payment-allocation-rule R1-R5). A payment
collected for a sale goes to that sale's voucher first, then to the oldest
open ones, then stays as credit; with the flag OFF everything is as 129.60.
Synthetic data only.
"""
from datetime import datetime
from unittest.mock import patch

from odoo.tests import tagged

from odoo.addons.distri_pedido.tests.test_vf_s4 import VfS4Common

TAGS = ("post_install", "-at_install", "distri_vf_s3")
# depot delivery and the driver's cash name a sale; «cobrar» and a card name a voucher
CON_VENTA, CON_COMPROBANTE = ("deposito", "repartidor"), ("cobrar", "tarjeta")


class VfS3Common(VfS4Common):

    def _cobrar(self, canal, importe):
        """A customer of its own with an older open voucher and a newer sale,
        12.500 each; `importe` is collected for the newer one through
        `canal`. Returns (older, newer, the payment)."""
        self.cliente = self.cliente.copy({"name": "Cliente VF S3 %s %s" % (canal, importe)})
        vieja = self._packed()
        if canal == "deposito":
            nueva, pago = self._paid(cash=importe, settled=False)
            return vieja, nueva, pago
        nueva = self._packed()
        if canal == "repartidor":
            route = self._route([nueva])
            route.stop_ids.sudo().cash_amount = importe
            pago = route.sudo()._distri_create_driver_cash(route.stop_ids)
        elif canal == "cobrar":
            pago = self.env["distri.cash.collection"].cash_register(
                self.cliente.id, importe, invoice_id=nueva.invoice_ids.id, confirmed=True,
                route_ok=True, force=True, over_ok=True).payment_id
        else:  # «acreditar» and the collections board: the voucher chosen on the card
            card = self.env["distri.mp.collection"].sudo().create({
                "source_id": "97%010d" % nueva.id, "date": datetime(2026, 11, 2, 15, 0),
                "amount": importe, "method_type": "bank_transfer", "method": "cvu_transfer",
                "payer_name": "VF S3", "partner_id": self.cliente.id, "proposal": "manual",
                "pay_move_id": nueva.invoice_ids.id})
            pago = self._pago(importe)
            card._reconcile_chosen_invoice(pago)
            self.env["distri.route"].sudo()._apply_oldest_first(pago, self.cliente)
        return vieja, nueva, pago

    def _regla(self):
        """Counts the payments applied through the rule."""
        Payment, calls = type(self.env["account.payment"]), []
        real = Payment._distri_aplicar

        def spy(payments, partner, propios=None):
            calls.append(payments)
            return real(payments, partner, propios=propios)
        return patch.object(Payment, "_distri_aplicar", spy), calls


@tagged(*TAGS)
class TestVfS3Regla(VfS3Common):
    """Tasks 5.1-5.8."""

    def test_flag_on_every_caller_applies_to_the_own_voucher_first(self):
        """PAR R1.1, R1.2, S2, S3, S5, S8."""
        self._flag()
        for canal in CON_VENTA + CON_COMPROBANTE:
            for importe, debe in ((12500, [12500, 0]), (3000, [12500, 9500])):
                with self.subTest(canal=canal, importe=importe):
                    spy, calls = self._regla()
                    with spy:
                        vieja, nueva, pago = self._cobrar(canal, importe)
                    self.assertEqual(self._owed(vieja, nueva), debe)
                    self.assertIn(pago, calls, "applied by the one rule")
                    self.assertEqual((pago.amount, pago.date, pago.partner_id),
                                     (importe, self.hoy, self.cliente), "S8: as recorded")

    def test_flag_on_the_remainder_goes_to_the_oldest_then_is_credit(self):
        """PAR R2.2, R2.3, S4."""
        self._flag()
        for canal in ("repartidor", "tarjeta"):
            for importe, debe, saldo in ((20000, [5000, 0], 5000), (30000, [0, 0], -5000)):
                with self.subTest(canal=canal, importe=importe):
                    vieja, nueva, _pago = self._cobrar(canal, importe)
                    self.assertEqual(self._owed(vieja, nueva), debe)
                    self.assertEqual(self.cliente.credit, saldo)

    def test_flag_off_is_129_60_and_history_stays(self):
        """PAR R1.3, R4.1, S1, S9."""
        self._flag("0")
        for canal, debe in (("repartidor", [0, 12500]), ("cobrar", [12500, 0]),
                            ("tarjeta", [12500, 0]), ("deposito", [0, 12500])):
            with self.subTest(canal=canal):
                vieja, nueva, pago = self._cobrar(canal, 12500)
                self.assertEqual(self._owed(vieja, nueva), debe)
        # the flag goes ON: what was applied before is where it was
        self._flag()
        otra, pago2 = self._paid(cash=12500, settled=False)
        self.assertEqual(self._owed(vieja, nueva, otra), [0, 12500, 0])
        self.assertEqual(self._applied(vieja), [(pago.move_id.name, 12500)])
        self.assertEqual(self._applied(otra), [(pago2.move_id.name, 12500)])

    def test_no_sale_context_is_oldest_first_and_the_statement_does_not_change(self):
        """PAR R2.6, S7, S11; task 5.7: «a cuenta», a customer merge and a
        supplier payment name no sale."""
        for flag in ("0", "1"):
            with self.subTest(flag=flag):
                self._flag(flag)
                self.cliente = self.cliente.copy({"name": "A cuenta VF S3 %s" % flag})
                a, b, c = self._packed(), self._packed(), self._packed()
                self.env["distri.cash.collection"].cash_register(
                    self.cliente.id, 15000, confirmed=True, route_ok=True, force=True,
                    over_ok=True)
                self.assertEqual(self._owed(a, b, c), [0, 10000, 12500])
                self.env["distri.route"].sudo()._apply_oldest_first(self._pago(12500), self.cliente)
                self.assertEqual(self._owed(a, b, c), [0, 0, 10000])
                shown = repr(self.cliente._distri_statement())
                self._flag("1" if flag == "0" else "0")
                self.env.invalidate_all()
                self.assertEqual(repr(self.cliente._distri_statement()), shown, "S11")
