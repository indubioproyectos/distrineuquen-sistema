"""19.0.1.129.95: «Entrega en depósito», the cash field (S00582).

The cashier typed the customer's whole balance in «Efectivo» instead of the
cash received, and the page rewarded it with a green «Queda al día». Now:
- three quick answers, «Pagó el pedido de hoy ($ X)», «Pagó todo el saldo
  ($ Y)» and «Otro importe», fill «Efectivo» (still editable) and are
  recorded in the order's chatter (cash_mode);
- any difference between what is paid and today's order shows an amber
  warning that explains it, and never blocks the save;
- «Queda al día» (green) only with «Pagó todo el saldo»;
- «Deuda anterior» reads «Deuda anterior (no es de este pedido)».
Depot only: the driver's app (/reparto) is unchanged."""
from odoo.tests import tagged

from odoo.addons.distri_pedido.models.deposito import (
    CASH_MODES, DEBT_LABEL, depot_cash_status, depot_cash_warning)

from . import test_v109_deposito as t109


class _DepotBase(t109.TestDepositoApp):
    """The 109 depot setup and helpers, without its tests."""


for _name in [n for n in dir(t109.TestDepositoApp)
              if n.startswith("test_") and callable(getattr(t109.TestDepositoApp, n))]:
    setattr(_DepotBase, _name, None)


@tagged("post_install", "-at_install", "distri_v129_95")
class TestV12995EntregaDeposito(_DepotBase):

    # ------------------------------------------------------------ the rules

    def test_warning_on_any_difference_never_on_exact(self):
        # order 1.000, previous debt 500 -> balance 1.500
        self.assertEqual(depot_cash_warning(1000, 1500, 1000, "order"), "")
        self.assertEqual(depot_cash_warning(1000, 1500, 1000, "other"), "")
        self.assertEqual(depot_cash_warning(1000, 1500, 1500, "all"), "")
        self.assertEqual(depot_cash_warning(1000, 1500, 0, False), "", "nothing typed yet")
        self.assertEqual(
            depot_cash_warning(1000, 1500, 1500, "other"),
            "Cobrás $ 1.500 y el pedido es $ 1.000: $ 500 van a la deuda anterior.")
        self.assertEqual(
            depot_cash_warning(1000, 1500, 1500, "order"),
            "Cobrás $ 1.500 y el pedido es $ 1.000: $ 500 van a la deuda anterior.")
        self.assertEqual(
            depot_cash_warning(1000, 1500, 600, "order"),
            "Cobrás $ 600 y el pedido es $ 1.000: quedan $ 400 sin pagar.")
        self.assertEqual(
            depot_cash_warning(1000, 1500, 600, "all"),
            "Cobrás $ 600 y el pedido es $ 1.000: quedan $ 400 sin pagar.")
        self.assertEqual(
            depot_cash_warning(1000, 1500, 1800, "all"),
            "Cobrás $ 1.800 y el pedido es $ 1.000: $ 500 van a la deuda anterior "
            "y $ 300 quedan a favor del cliente.")
        self.assertEqual(
            depot_cash_warning(1000, 1000, 1200, "other"),
            "Cobrás $ 1.200 y el pedido es $ 1.000: $ 200 quedan a favor del cliente.")
        self.assertEqual(
            depot_cash_warning(1000, 1500, 0, False, no_payment=True),
            "No cobrás nada y el pedido es $ 1.000: quedan $ 1.000 sin pagar.")
        self.assertEqual(
            depot_cash_warning(1000, 1500, 700.5, "other", transfer=True),
            "Cobrás $ 700,50 entre efectivo y transferencia y el pedido es $ 1.000: "
            "quedan $ 299,50 sin pagar.")

    def test_queda_al_dia_only_in_all_mode(self):
        self.assertEqual(depot_cash_status(1500, 1500, "all"), ("Queda al día", 0.0, True))
        for mode in ("order", "other", False):
            label, amount, green = depot_cash_status(1500, 1500, mode)
            self.assertFalse(green, mode)
            self.assertNotEqual(label, "Queda al día", mode)
        self.assertEqual(depot_cash_status(1500, 1000, "all"), ("Queda debiendo", 500.0, False))
        self.assertEqual(depot_cash_status(1500, 1700, "all"), ("Queda a favor", 200.0, False))

    # ------------------------------------------------------------ backend wizard

    def _wizard(self, order, **values):
        action = order.action_distri_depot_delivery()
        Wizard = self.env["distri.depot.delivery"].with_context(action["context"])
        return Wizard.create(dict({"returns_answer": "none", "code_option": "without_code",
                                   "transfer": "no"}, **values))

    def _debt_then_order(self):
        """A first order delivered unpaid (debt 1.200), then today's (1.200)."""
        first = self._packed()
        self._wizard(first, no_payment=True).action_confirm()
        order = self._packed()
        return order

    def test_backend_buttons_fill_cash_and_warning(self):
        order = self._debt_then_order()
        wizard = self._wizard(order)
        self.assertEqual(wizard.order_amount, 1200)
        self.assertEqual(wizard.previous_debt, 1200)
        self.assertEqual(wizard.expected_balance, 2400)
        self.assertEqual(wizard._fields["previous_debt"].string, DEBT_LABEL)
        self.assertEqual(DEBT_LABEL, "Deuda anterior (no es de este pedido)")
        self.assertEqual(dict(CASH_MODES), {
            "order": "Pagó el pedido de hoy", "all": "Pagó todo el saldo",
            "other": "Otro importe"})

        wizard.cash_mode = "order"
        wizard._onchange_cash_mode()
        self.assertEqual(wizard.cash, 1200)
        self.assertFalse(wizard.cash_warning)
        self.assertFalse(wizard.cash_settled)
        self.assertEqual(wizard.cash_status, "Queda debiendo $ 1.200")

        wizard.cash_mode = "all"
        wizard._onchange_cash_mode()
        self.assertEqual(wizard.cash, 2400)
        self.assertFalse(wizard.cash_warning)
        self.assertTrue(wizard.cash_settled)
        self.assertEqual(wizard.cash_status, "Queda al día $ 0")

        wizard.cash_mode = "other"
        wizard._onchange_cash_mode()
        self.assertEqual(wizard.cash, 0)
        wizard.cash = 2400  # the S00582 mistake: the whole balance typed by hand
        self.assertFalse(wizard.cash_settled, "green only with «Pagó todo el saldo»")
        self.assertEqual(wizard.cash_warning, "Cobrás $ 2.400 y el pedido es $ 1.200: "
                                              "$ 1.200 van a la deuda anterior.")

        # the order button still editable: a different amount warns and saves
        wizard.cash_mode = "order"
        wizard.cash = 1000
        self.assertEqual(wizard.cash_warning, "Cobrás $ 1.000 y el pedido es $ 1.200: "
                                              "quedan $ 200 sin pagar.")
        wizard.action_confirm()
        stop = self._stop(order)
        self.assertEqual(stop.cash_amount, 1000)
        body = order.message_ids[:1].body
        self.assertIn("Cobro: «Pagó el pedido de hoy».", body)
        self.assertIn("Aviso: Cobrás $ 1.000 y el pedido es $ 1.200: quedan $ 200 sin pagar.",
                      body)

    def test_backend_returns_lower_the_order_amount(self):
        order = self._packed()
        line = order.order_line.filtered(lambda l: l.product_id == self.product_a)
        wizard = self._wizard(order, returns_answer="yes", return_ids=[
            (0, 0, {"order_line_id": line.id, "quantity": 2, "reason": "roto"})])
        self.assertEqual(wizard.returns_amount, 200)
        self.assertEqual(wizard.order_due, 1000)
        wizard.cash_mode = "order"
        wizard._onchange_cash_mode()
        self.assertEqual(wizard.cash, 1000)
        self.assertFalse(wizard.cash_warning)

    # ------------------------------------------------------------ the page

    def test_page_buttons_label_and_saving_with_any_difference(self):
        order = self._debt_then_order()
        self._login(self.admin)
        page = self.url_open("/deposito/entrega/%s" % order.id).text
        self.assertIn("Deuda anterior (no es de este pedido)", page)
        self.assertNotIn("<dt>Deuda anterior</dt>", page)
        self.assertRegex(page, r'name="modo_efectivo" value="order"/><span>Pagó el pedido de hoy\s*'
                               r'<b class="dn-num" data-dp-modo-monto="order">\(\$ 1\.200\)</b>')
        self.assertRegex(page, r'name="modo_efectivo" value="all"/><span>Pagó todo el saldo\s*'
                               r'<b class="dn-num" data-dp-modo-monto="all">\(\$ 2\.400\)</b>')
        self.assertIn('value="other"/><span>Otro importe</span>', page)
        self.assertIn("data-dp-cashwarn", page)
        self.assertNotIn("Queda al día", page)

        # sent back with an error: the warning and the box as typed
        res = self._post("/deposito/entrega/%s" % order.id, {
            "devolvio": "none", "codigo_op": "code", "codigo": "0000", "transferencia": "no",
            "modo_efectivo": "other", "efectivo": "2.400"}, fetch=False)
        self.assertEqual(res.status_code, 400)
        self.assertIn("Cobrás $ 2.400 y el pedido es $ 1.200: $ 1.200 van a la deuda anterior.",
                      res.text)
        self.assertNotIn("Queda al día", res.text)
        self.assertIn('value="other" checked="checked"', res.text)
        res = self._post("/deposito/entrega/%s" % order.id, {
            "devolvio": "none", "codigo_op": "code", "codigo": "0000", "transferencia": "no",
            "modo_efectivo": "all", "efectivo": "2.400"}, fetch=False)
        self.assertIn("Queda al día", res.text)
        self.assertNotIn("van a la deuda anterior", res.text)

        # any amount is saved; the mode and the difference go to the chatter
        res = self._deliver(order, modo_efectivo="other", efectivo="2.400")
        self.assertTrue(res.json()["ok"], res.text)
        self.assertEqual(self._stop(order).cash_amount, 2400)
        body = order.message_ids[:1].body
        self.assertIn("Cobro: «Otro importe».", body)
        self.assertIn("$ 1.200 van a la deuda anterior", body)

    def test_page_all_mode_records_no_warning(self):
        order = self._debt_then_order()
        self._login(self.admin)
        res = self._deliver(order, modo_efectivo="all", efectivo="2400")
        self.assertTrue(res.json()["ok"], res.text)
        body = order.message_ids[:1].body
        self.assertIn("Cobro: «Pagó todo el saldo».", body)
        self.assertNotIn("Aviso:", body)

    def test_page_without_mode_and_bad_mode(self):
        order = self._packed()
        self._login(self.admin)
        res = self._deliver(order, modo_efectivo="hack", efectivo="1200")
        self.assertTrue(res.json()["ok"], res.text)
        body = order.message_ids[:1].body
        self.assertIn("Cobro: «Otro importe».", body)
        self.assertNotIn("Aviso:", body)

    def test_assets_and_driver_app_unchanged(self):
        self._login(self.admin)
        js = self.url_open("/distri_pedido/static/src/deposito/deposito.js").text
        self.assertIn("function cashWarning", js)
        self.assertIn("van a la deuda anterior", js)
        self.assertIn("'Queda al día', 0, true", js)
        css = self.url_open("/distri_pedido/static/src/deposito/deposito.css").text
        self.assertIn(".dp-cashwarn{", css)
        reparto = self.url_open("/distri_pedido/static/src/reparto/app.js")
        if reparto.status_code == 200:
            self.assertNotIn("cashWarning", reparto.text)
