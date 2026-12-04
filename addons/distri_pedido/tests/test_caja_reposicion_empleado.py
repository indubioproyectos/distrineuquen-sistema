"""«Reposición de empleado» (models/caja_reposicion.py): an employee pays
back his «Deudores varios» debt in the cashier's open caja. The movement is
the hand-made one (an «ajuste» with `debt_partner_id`, no case) unless the
amount is exactly one open charge, which it then replenishes."""
from urllib.parse import unquote_plus

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.models.caja_contabilidad import caja_account
from odoo.addons.distri_pedido.models.caja_reposicion import DuplicateRepayment
from odoo.addons.distri_pedido.models.caja_v2 import PARAM_CAJA_V2, debt_account
from odoo.addons.distri_pedido.tests.test_caja import CajaMixin
from odoo.addons.distri_pedido.tests.test_v129_27_caja import CajaV2Mixin, flag_absent


@tagged("post_install", "-at_install", "distri_caja_reposicion")
class TestCajaReposicionEmpleado(CajaV2Mixin, AccountTestInvoicingCommon):

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_v2()
        flag_absent(cls.env)

    def setUp(self):
        super().setUp()
        self._v2()

    def _driver_owes(self, shortfall=10000):
        """The driver hands `shortfall` less, «a cargo»; the cashier closes:
        his debt is posted in «Deudores varios». Returns the case."""
        caja = self._caja().open_session("0")
        route = self._closed_route(cash=100000)
        movement = caja.with_user(self.cashier).receive_route(
            route, str(100000 - shortfall), difference_mode="cargo")
        case = movement.case_id
        self.assertEqual(case.debt_partner_id, self.driver.partner_id)
        self._close(caja, 100000 - shortfall)
        self.assertEqual(self._debt(), shortfall)
        return case

    def _debt(self):
        return round(sum(self._debt_lines(self.driver.partner_id).mapped("balance")), 2)

    def _other_caja(self, opening="0"):
        caja = self._caja(self.cashier2).open_session(opening)
        return caja, caja.with_user(self.cashier2)

    def test_partial_repayment_is_an_ajuste_on_his_account(self):
        case = self._driver_owes(10000)
        caja, Caja = self._other_caja()
        movement = Caja.add_employee_repayment(self.driver.id, "4.000", note="primera cuota")
        self.assertEqual(movement.kind, "ajuste")
        self.assertEqual(movement.amount, 4000)
        self.assertEqual(movement.who, self.driver.name)
        self.assertEqual(movement.debt_partner_id, self.driver.partner_id)
        self.assertEqual(movement.note, "primera cuota")
        self.assertFalse(movement.case_id, "a partial repayment has no case")
        self.assertFalse(case.replenished)
        self.assertEqual(caja.expected, 4000)
        self.assertIn("Reposición de empleado", caja.message_ids[0].body)
        rows = {r["user"]: r for r in Caja.repayment_employees()}
        self.assertEqual(rows[self.driver]["debt"], 6000, "the typed repayment counts already")
        self.assertEqual(rows[self.driver]["charges"], case)

    def test_closing_books_it_on_deudores_varios_of_the_employee(self):
        self._driver_owes(10000)
        caja, Caja = self._other_caja()
        movement = Caja.add_employee_repayment(self.driver.id, "4000")
        debts = debt_account(self.env, self.env.company)
        item = [i for i in caja._closing_plan()[0] if i.get("movement") == movement][0]
        self.assertEqual((item["account"], item["partner"], item["amount"]),
                         (debts, self.driver.partner_id, 4000))
        self._close(caja, 4000, user=self.cashier2)
        line = self._lines(caja, debts)
        self.assertEqual(line.balance, -4000)
        self.assertEqual(line.partner_id, self.driver.partner_id)
        self.assertFalse(self._lines(caja, caja_account(self.env, self.env.company,
                                                        "diferencias")))
        self.assertEqual(self._debt(), 6000)

    def test_exact_amount_replenishes_the_charge(self):
        case = self._driver_owes(10000)
        caja, Caja = self._other_caja()
        movement = Caja.add_employee_repayment(self.driver.id, "10.000")
        self.assertEqual(movement.case_id, case)
        self.assertTrue(case.replenished)
        debt = self.env["distri.employee.debt"].search([("case_id", "=", case.id)])
        self.assertEqual(debt.state, "settled")
        self.assertFalse(Caja._employee_open_charges(self.driver.partner_id))
        self._close(caja, 10000, user=self.cashier2)
        self.assertEqual(self._debt(), 0)
        lines = self._debt_lines(self.driver.partner_id)
        self.assertTrue(all(lines.mapped("reconciled")), "cancelled against the shortfall")

    def test_same_day_shortfall_can_be_repaid_before_the_closing(self):
        caja = self._caja().open_session("0")
        Caja = caja.with_user(self.cashier)
        route = self._closed_route(cash=100000)
        short = Caja.receive_route(route, "95000", difference_mode="cargo")
        with self.assertRaisesRegex(UserError, "debe .* y querés reponer"):
            Caja.add_employee_repayment(self.driver.id, "6000")
        movement = Caja.add_employee_repayment(self.driver.id, "5000")
        self.assertEqual(movement.case_id, short.case_id)
        with self.assertRaisesRegex(UserError, "debe"):
            Caja.add_employee_repayment(self.driver.id, "1", note="otra")
        self._close(caja, 100000)
        self.assertEqual(self._debt(), 0)

    def test_rejections(self):
        self._driver_owes(10000)
        caja, Caja = self._other_caja()
        for amount in ("0", "", "-500"):
            with self.assertRaises(UserError):
                Caja.add_employee_repayment(self.driver.id, amount)
        with self.assertRaisesRegex(UserError, "debe .*10.000.* reponer .*12.000"):
            Caja.add_employee_repayment(self.driver.id, "12.000")
        with self.assertRaisesRegex(UserError, "Elegí el empleado"):
            Caja.add_employee_repayment("", "1000")
        portal = new_test_user(self.env, login="portal_repo", groups="base.group_portal")
        with self.assertRaisesRegex(UserError, "empleado con usuario interno"):
            Caja.add_employee_repayment(portal.id, "1000")
        # not a cashier
        with self.assertRaises(AccessError):
            caja.with_user(self.seller).add_employee_repayment(self.driver.id, "1000")
        # someone else's caja
        with self.assertRaisesRegex(AccessError, "otro cajero"):
            caja.with_user(self.cashier).add_employee_repayment(self.driver.id, "1000")
        # flag off
        self._v2(False)
        with self.assertRaisesRegex(UserError, "no está habilitada"):
            Caja.add_employee_repayment(self.driver.id, "1000")
        self._v2()
        # a closed caja
        self._close(caja, 0, user=self.cashier2)
        with self.assertRaisesRegex(UserError, "ya se cerró"):
            Caja.add_employee_repayment(self.driver.id, "1000")
        self.assertFalse(self.env["distri.caja.movimiento"].search([
            ("kind", "=", "ajuste"), ("debt_partner_id", "=", self.driver.partner_id.id)]))

    def test_double_submit_is_one_movement(self):
        self._driver_owes(10000)
        caja, Caja = self._other_caja()
        first = Caja.add_employee_repayment(self.driver.id, "3000", note="cuota")
        with self.assertRaisesRegex(DuplicateRepayment, "ya se guardó"):
            Caja.add_employee_repayment(self.driver.id, "3.000", note="cuota")
        ajustes = caja.movement_ids.filtered(lambda m: m.kind == "ajuste")
        self.assertEqual(ajustes, first)
        # another note is another repayment
        Caja.add_employee_repayment(self.driver.id, "3000", note="cuota 2")
        self.assertEqual(len(caja.movement_ids.filtered(lambda m: m.kind == "ajuste")), 2)

    def test_employee_list(self):
        self._driver_owes(10000)
        rows = {r["user"]: r for r in self._caja(self.cashier2).repayment_employees()}
        self.assertIn(self.cashier, rows, "cashiers are listed")
        self.assertIn(self.other_driver, rows, "drivers are listed")
        self.assertNotIn(self.seller, rows)
        self.assertEqual(rows[self.driver]["debt"], 10000)
        owes = [r["debt"] > 0 for r in rows.values()]
        self.assertEqual(owes, sorted(owes, reverse=True), "who owes comes first")


@tagged("post_install", "-at_install", "distri_caja_reposicion")
class TestCajaReposicionEmpleadoHttp(CajaMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_reparto()
        cls._setup_caja(cls.env.company)
        flag_absent(cls.env)

    def _csrf(self, path):
        import re
        page = self.url_open(path)
        self.assertEqual(page.status_code, 200, page.text[:300])
        return re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)

    def _book_debt(self, partner, amount):
        """A posted debt of `partner` on «Deudores varios» (an opening
        entry, like scripts/correcciones/v129_27_deudas_iniciales.sh)."""
        company = self.env.company
        journal = self.env["account.journal"].search([
            ("type", "=", "general"), ("company_id", "=", company.id)], limit=1)
        move = self.env["account.move"].create({
            "journal_id": journal.id, "date": fields.Date.today(), "line_ids": [
                Command.create({"account_id": debt_account(self.env, company).id,
                                "partner_id": partner.id, "debit": amount}),
                Command.create({"account_id": caja_account(self.env, company,
                                                           "diferencias").id,
                                "credit": amount}),
            ]})
        move.action_post()

    def test_page_and_double_submit(self):
        self.env["ir.config_parameter"].sudo().set_param(PARAM_CAJA_V2, "1")
        caja = self._caja().open_session("1000")
        self._book_debt(self.driver.partner_id, 5000)
        self.authenticate("cajero_test", "cajero_test")
        self.assertIn("Reposición de empleado", self.url_open("/caja").text)
        page = self.url_open("/caja/reposicion").text
        self.assertIn(self.driver.name, page)
        self.assertIn("debe $ 5.000", page)
        token = self._csrf("/caja/reposicion")
        data = {"csrf_token": token, "empleado": str(self.driver.id), "importe": "2.000",
                "nota": "a cuenta"}
        for _attempt in range(2):
            res = self.url_open("/caja/reposicion", data=data, headers={"X-Distri-Fetch": "1"})
            self.assertEqual(res.json()["ok"], True, res.text)
        self.assertIn("ya se guardó", unquote_plus(res.json()["url"]))
        ajustes = caja.movement_ids.filtered(lambda m: m.kind == "ajuste")
        self.assertEqual(len(ajustes), 1)
        self.assertEqual(ajustes.debt_partner_id, self.driver.partner_id)
        self.assertEqual(caja.expected, 3000)
        res = self.url_open("/caja/reposicion", data=dict(data, importe="9.000"),
                            headers={"X-Distri-Fetch": "1"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("si trajo de más", res.json()["error"])

    def test_hidden_with_the_flag_off(self):
        self._caja().open_session("1000")
        self.authenticate("cajero_test", "cajero_test")
        self.assertNotIn("Reposición de empleado", self.url_open("/caja").text)
        res = self.url_open("/caja/reposicion", allow_redirects=False)
        self.assertEqual(res.status_code, 303)
