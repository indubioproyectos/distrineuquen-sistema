"""19.0.1.129.111: «Caja gerencia» (models/caja_gerencia.py).

The manager's cash is the business's final cash: his collections go straight
into Caja gerencia (no daily caja, no «No tenés la caja abierta»), his depot
boxes settle into it, and the cash taken out at any other cashier's closing
waits in «Efectivo a entregar a gerencia» until he marks «Recibir en
gerencia» (who, when; undo with a reason). Other cashiers keep working as
before, and nothing changes for a company with nobody in the group.
"""
import re
from datetime import timedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.models.caja import PARAM_INVOICE_CASH_SINCE, CajaQuestion
from odoo.addons.distri_pedido.models.caja_contabilidad import (
    ACCOUNTS, PARAM_JOURNAL, caja_account, open_outstanding_lines)
from odoo.addons.distri_pedido.models.caja_gerencia import (
    GRUPO_CAJA_GERENCIA, PARAM_GERENCIA_SINCE, gerencia_journal, gerencia_on,
    gerencia_transit_account)
from odoo.addons.distri_pedido.models.caja_pago import NO_OPEN_CAJA_NOTICE
from odoo.addons.distri_pedido.models.caja_v2 import PARAM_CAJA_V2
from odoo.addons.distri_pedido.models.factura_directa import DIRECTA_INTERNA
from odoo.addons.distri_pedido.models.gasto import EXPENSE_ACCOUNTS
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_caja import CajaMixin

GERENCIA_GROUPS = ("base.group_user,distri_pedido.grupo_cajero,distri_pedido.grupo_gerencia,"
                   "distri_pedido.grupo_caja_gerencia")


class GerenciaMixin(CajaMixin):

    @classmethod
    def _setup_gerencia(cls, company):
        cls.gonzalo = new_test_user(
            cls.env, login="gonzalo_v111", name="Gonzalo V111", groups=GERENCIA_GROUPS,
            company_id=company.id, company_ids=[Command.set(company.ids)])
        Param = cls.env["ir.config_parameter"].sudo()
        Param.set_param(PARAM_INVOICE_CASH_SINCE, "")
        Param.set_param(PARAM_GERENCIA_SINCE, "")
        Param.set_param(PARAM_CAJA_V2, "0")

    def _gerencia_balance(self):
        return self.env["distri.caja.gerencia"].balance(self.env.company)

    def _closed_caja(self, user=None, amount=50000):
        """A caja of `user` (default the cashier) with one depot collection,
        closed with everything taken out."""
        user = user or self.cashier
        caja = self._caja(user).open_session("0")
        self.env["distri.cash.collection"].with_user(user).cash_register(
            self.partner.id, str(amount), confirmed=True, route_ok=True, over_ok=True)
        caja.with_user(user).close_session(
            self._count(b10000=amount // 10000), left="0")
        return caja


@tagged("post_install", "-at_install", "distri_v129_111", "distri_caja")
class TestV129111CajaGerencia(GerenciaMixin, AccountTestInvoicingCommon):

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_reparto()
        company = cls.env.company
        cls._setup_caja(company)
        cls.cash_journal = cls.company_data["default_journal_cash"]
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_JOURNAL, cls.cash_journal.code)
        cls.depot_journal = cls.env["distri.route"]._depot_journal(company)
        cls._like_production(cls.cash_journal | cls.depot_journal)
        Account = cls.env["account.account"]
        for code, kind in [(c, t[0]) for c, t, _l in ACCOUNTS.values() if c] + [
                (c, "expense") for c in EXPENSE_ACCOUNTS.values()]:
            if not Account.search([("code", "=", code)], limit=1):
                Account.create({"name": "Caja %s" % code, "code": code, "account_type": kind,
                                "reconcile": kind == "liability_payable"})
        cls.partner = cls.partner_a
        cls._setup_gerencia(company)

    # ------------------------------------------------------------ helpers

    def _register(self, amount, user):
        """«Registrar pago» in the caja's cash journal on a new invoice."""
        invoice = self.init_invoice("out_invoice", partner=self.partner, amounts=[2000000])
        invoice.with_context(**{DIRECTA_INTERNA: True}).action_post()
        payments = self.env["account.payment.register"].with_user(user).sudo().with_context(
            active_model="account.move", active_ids=invoice.ids).create({
                "journal_id": self.cash_journal.id, "amount": amount,
                "payment_difference_handling": "open"})._create_payments()
        return self.env["account.payment"].browse(payments.ids)

    def _notices(self, payment):
        return payment.message_ids.filtered(lambda m: NO_OPEN_CAJA_NOTICE in (m.body or ""))

    # ------------------------------------------------------------ collections

    def test_1_gerencia_collection_lands_in_caja_gerencia(self):
        balance = self._gerencia_balance()
        payment = self._register(120000, self.gonzalo)
        self.assertTrue(payment.distri_gerencia_line_id)
        self.assertEqual(payment.distri_gerencia_line_id.journal_id,
                         gerencia_journal(self.env, self.env.company))
        self.assertFalse(open_outstanding_lines(payment.sudo()))
        self.assertEqual(payment.state, "paid")
        self.assertEqual(self._gerencia_balance(), balance + 120000)
        # no warning: he never opens a daily caja for it
        self.assertFalse(self._notices(payment))
        self.assertFalse(payment._distri_waits_for_caja())
        # and no daily caja of his takes it
        caja = self._caja(self.gonzalo).open_session("0")
        self.assertFalse(caja.movement_ids)

    def test_2_other_cashier_unchanged(self):
        payment = self._register(80000, self.cashier)
        self.assertFalse(payment.distri_gerencia_line_id)
        self.assertTrue(self._notices(payment))
        self.assertTrue(open_outstanding_lines(payment.sudo()))
        caja = self._caja().open_session("0")
        self.assertEqual(caja.movement_ids.payment_id, payment)

    def test_3_depot_box_settles_into_caja_gerencia(self):
        collection = self.env["distri.cash.collection"].with_user(self.gonzalo).cash_register(
            self.partner.id, "45000", confirmed=True, route_ok=True, over_ok=True)
        box = collection.route_id
        self.assertTrue(collection.payment_id.distri_gerencia_line_id)
        # another cashier never receives his box
        _routes, boxes = self.env["distri.caja"].with_user(self.cashier).pending_receptions()
        self.assertNotIn(box, boxes)
        caja = self._caja().open_session("0")
        with self.assertRaisesRegex(UserError, "Caja gerencia"):
            caja.with_user(self.cashier).receive_route(box, "45000")
        # today's box stays open; a past day's closes by itself
        Gerencia = self.env["distri.caja.gerencia"]
        Gerencia._sync_user(self.gonzalo, self.env.company)
        self.assertNotEqual(box.state, "settled")
        box.sudo().date = today_ar() - timedelta(days=1)
        Gerencia._cron_sync()
        self.assertEqual(box.state, "settled")
        self.assertEqual(box.cash_counted, 45000)

    def test_4_since_bound_and_migration_idempotent(self):
        """Older cash is left to the migration script (`all_dates`), which
        finds nothing the second time and changes no customer balance."""
        self.gonzalo.sudo().group_ids = [Command.unlink(self.env.ref(GRUPO_CAJA_GERENCIA).id)]
        old = self._register(70000, self.gonzalo)
        self.assertTrue(self._notices(old))  # as before the version
        old.sudo().date = today_ar() - timedelta(days=3)
        self.gonzalo.sudo().group_ids = [Command.link(self.env.ref(GRUPO_CAJA_GERENCIA).id)]
        self.env["ir.config_parameter"].sudo().set_param(
            PARAM_GERENCIA_SINCE, today_ar().isoformat())
        Gerencia = self.env["distri.caja.gerencia"]
        Partner = self.env["res.partner"]
        partner = self.partner.commercial_partner_id
        before = Partner._distri_account_balances([partner.id])
        Gerencia._sync_user(self.gonzalo, self.env.company)
        self.assertFalse(old.distri_gerencia_line_id)
        payments, lines, _closed = Gerencia._sync_user(
            self.gonzalo, self.env.company, all_dates=True)
        self.assertEqual(payments, old)
        self.assertEqual(sum(lines.mapped("amount")), 70000)
        self.assertEqual(Partner._distri_account_balances([partner.id]), before)
        again, lines, _closed = Gerencia._sync_user(self.gonzalo, self.env.company,
                                                    all_dates=True)
        self.assertFalse(again)
        self.assertFalse(lines)

    def test_5_void_payment_leaves_caja_gerencia(self):
        balance = self._gerencia_balance()
        payment = self._register(30000, self.gonzalo)
        self.assertEqual(self._gerencia_balance(), balance + 30000)
        payment.sudo()._distri_cancel_keep_number()
        self.env["distri.caja.gerencia"]._cron_sync()
        self.assertFalse(payment.distri_gerencia_line_id)
        self.assertEqual(self._gerencia_balance(), balance)

    # ------------------------------------------------------------ reception

    def test_6_receive_closed_caja(self):
        company = self.env.company
        caja = self._closed_caja()
        self.assertEqual(caja.withdrawn, 50000)
        self.assertEqual(caja.gerencia_state, "pending")
        transit = gerencia_transit_account(self.env, company)
        self.assertTrue(caja._gerencia_transit_lines())
        self.assertIn(caja, self.env["distri.caja.gerencia"].pending_cajas(company))
        # neither the cashier nor plain gerencia receive it
        for user in (self.cashier, self.manager):
            with self.assertRaises(AccessError):
                caja.with_user(user).action_gerencia_receive()
        balance = self._gerencia_balance()
        caja.with_user(self.gonzalo).action_gerencia_receive()
        self.assertEqual(caja.gerencia_state, "received")
        self.assertEqual(caja.gerencia_received_by_id, self.gonzalo)
        self.assertTrue(caja.gerencia_received_at)
        self.assertEqual(self._gerencia_balance(), balance + 50000)
        self.assertFalse(caja._gerencia_transit_lines())
        self.assertEqual(caja.gerencia_line_id.move_id.line_ids.filtered(
            lambda l: l.account_id == transit).reconciled, True)
        self.assertNotIn(caja, self.env["distri.caja.gerencia"].pending_cajas(company))
        with self.assertRaisesRegex(UserError, "ya recibió"):
            caja.with_user(self.gonzalo).action_gerencia_receive()
        # received: it cannot be reopened until the reception is undone
        self.assertIn("deshacer la recepción", caja.reopen_block(self.manager))
        with self.assertRaises(AccessError):
            caja.with_user(self.manager).action_gerencia_undo("no")
        with self.assertRaises(CajaQuestion):
            caja.with_user(self.gonzalo).action_gerencia_undo("  ")
        caja.with_user(self.gonzalo).action_gerencia_undo("me equivoqué de caja")
        self.assertEqual(caja.gerencia_state, "pending")
        self.assertFalse(caja.gerencia_received_by_id)
        self.assertEqual(self._gerencia_balance(), balance)
        self.assertTrue(caja._gerencia_transit_lines())
        self.assertTrue(caja.message_ids.filtered(
            lambda m: "me equivoqué de caja" in (m.body or "")))
        self.assertFalse(caja.reopen_block(self.manager))
        # reopening a pending one drops the mark; the next closing sets it again
        caja.with_user(self.manager).action_reopen("faltó un pago")
        self.assertFalse(caja.gerencia_state)
        caja.with_user(self.cashier).close_session(self._count(b10000=5), left="0")
        self.assertEqual(caja.gerencia_state, "pending")

    def test_7_gerencia_own_caja_is_received_at_its_closing(self):
        # he may still keep a daily caja (e.g. to receive a driver): its
        # cash taken out is already in his hands
        caja = self._caja(self.gonzalo).open_session("0")
        box = self.env["distri.cash.collection"].with_user(self.cashier).cash_register(
            self.partner.id, "20000", confirmed=True, route_ok=True, over_ok=True).route_id
        caja.with_user(self.gonzalo).receive_route(box, "20000")
        caja.with_user(self.gonzalo).close_session(self._count(b10000=2), left="0")
        self.assertEqual(caja.gerencia_state, "received")
        self.assertEqual(caja.gerencia_received_by_id, self.gonzalo)

    def test_9_historical_closings_reclassified(self):
        """The script's step 2: a closing of before the version (its «se
        retira» in «Cta particular socio») moves to Caja gerencia, marked
        received at its closing; a «Retiro del dueño» outflow stays."""
        company = self.env.company
        group = self.env.ref(GRUPO_CAJA_GERENCIA)
        self.gonzalo.sudo().group_ids = [Command.unlink(group.id)]
        self.assertFalse(gerencia_on(self.env, company))
        old = self._caja().open_session("0")
        self.env["distri.cash.collection"].with_user(self.cashier).cash_register(
            self.partner.id, "30000", confirmed=True, route_ok=True, over_ok=True)
        old.with_user(self.cashier).add_outflow("retiro", "10000", who="Socio")
        old.with_user(self.cashier).close_session(self._count(b10000=2), left="0")
        self.assertEqual(old.withdrawn, 20000)
        self.assertFalse(old.gerencia_state)
        old.sudo().date = today_ar() - timedelta(days=2)
        self.gonzalo.sudo().group_ids = [Command.link(group.id)]
        Gerencia = self.env["distri.caja.gerencia"]
        found = Gerencia._historical_closings(company)
        self.assertEqual([c for c, _l in found], [old])
        retiro = caja_account(self.env, company, "retiro")
        self.assertEqual(found[0][1].account_id, retiro)
        self.assertEqual(found[0][1].debit, 20000)  # not the 10000 outflow

        def retiro_balance():
            return sum(self.env["account.move.line"].search([
                ("account_id", "=", retiro.id), ("parent_state", "=", "posted")]).mapped("balance"))

        partner = self.partner.commercial_partner_id
        before = self.env["res.partner"]._distri_account_balances([partner.id])
        retiro_before, cger_before = retiro_balance(), self._gerencia_balance()
        line = Gerencia._receive_historical(old, found[0][1], self.gonzalo)
        self.assertEqual(line.date, old.date)
        self.assertEqual(line.amount, 20000)
        self.assertEqual(retiro_before - retiro_balance(), 20000)
        self.assertEqual(self._gerencia_balance() - cger_before, 20000)
        self.assertEqual(self.env["res.partner"]._distri_account_balances([partner.id]), before)
        self.assertEqual(old.gerencia_state, "received")
        self.assertEqual(old.gerencia_received_by_id, self.gonzalo)
        self.assertEqual(old.gerencia_received_at, old.closed_at)
        self.assertIn("histórica", old.gerencia_note)
        self.assertNotIn(old, Gerencia.pending_cajas(company))
        # idempotent; and not undone from the screens
        self.assertFalse(Gerencia._historical_closings(company))
        self.assertFalse(Gerencia._receive_historical(old, found[0][1], self.gonzalo))
        with self.assertRaisesRegex(UserError, "histórica"):
            old.with_user(self.gonzalo).action_gerencia_undo("no")

    def test_10_withdrawals_to_gerencia(self):
        """Step 3: a «Retiro del dueño» given to the manager before the
        version moves to Caja gerencia (by its recipient, once); one to
        somebody else stays. From now on such an outflow is booked straight
        to Caja gerencia's cash at the closing."""
        company = self.env.company
        group = self.env.ref(GRUPO_CAJA_GERENCIA)
        retiro = caja_account(self.env, company, "retiro")
        self.gonzalo.sudo().group_ids = [Command.unlink(group.id)]
        old = self._caja().open_session("0")
        self.env["distri.cash.collection"].with_user(self.cashier).cash_register(
            self.partner.id, "50000", confirmed=True, route_ok=True, over_ok=True)
        to_him = old.with_user(self.cashier).add_outflow("retiro", "30000", who="GONZALO")
        to_other = old.with_user(self.cashier).add_outflow("retiro", "5000", who="Socio Pedro")
        old.with_user(self.cashier).close_session(self._count(b10000=1, b1000=5), left="15000")
        old.sudo().date = today_ar() - timedelta(days=1)
        self.gonzalo.sudo().group_ids = [Command.link(group.id)]
        Gerencia = self.env["distri.caja.gerencia"]
        found = Gerencia._historical_withdrawals(self.gonzalo, company)
        self.assertEqual([m for m, _l in found], [to_him])
        self.assertEqual(found[0][1].account_id, retiro)
        cger_before = self._gerencia_balance()
        line = Gerencia._receive_historical_withdrawal(found[0][0], found[0][1], self.gonzalo)
        self.assertEqual(line.amount, 30000)
        self.assertEqual(line.date, found[0][1].date)
        self.assertEqual(self._gerencia_balance() - cger_before, 30000)
        self.assertEqual(to_him.gerencia_line_id, line)
        self.assertFalse(to_other.gerencia_line_id)
        self.assertFalse(Gerencia._historical_withdrawals(self.gonzalo, company))
        self.assertFalse(Gerencia._receive_historical_withdrawal(to_him, found[0][1], self.gonzalo))
        # after the version: straight to Caja gerencia's cash at the closing
        cash = gerencia_journal(self.env, company).default_account_id
        caja = self._caja().open_session("15000")
        self.env["distri.cash.collection"].with_user(self.cashier).cash_register(
            self.partner.id, "30000", confirmed=True, route_ok=True, over_ok=True)
        new = caja.with_user(self.cashier).add_outflow("retiro", "20000",
                                                       who="Gonzalo (Gerencia)")
        other = caja.with_user(self.cashier).add_outflow("retiro", "5000", who="Socio Pedro")
        caja.with_user(self.cashier).close_session(self._count(b10000=2), left="0")
        self.assertEqual(new.statement_line_ids.move_id.line_ids.filtered(
            lambda l: l.debit).account_id, cash)
        self.assertEqual(other.statement_line_ids.move_id.line_ids.filtered(
            lambda l: l.debit).account_id, retiro)
        self.assertEqual(self._gerencia_balance() - cger_before, 50000)

    def test_8_left_for_tomorrow_only_no_mark(self):
        caja = self._caja().open_session("0")
        self.env["distri.cash.collection"].with_user(self.cashier).cash_register(
            self.partner.id, "10000", confirmed=True, route_ok=True, over_ok=True)
        caja.with_user(self.cashier).close_session(self._count(b10000=1), left="10000")
        self.assertFalse(caja.withdrawn)
        self.assertFalse(caja.gerencia_state)


@tagged("post_install", "-at_install", "distri_v129_111", "distri_caja")
class TestV129111SinGerencia(CajaMixin, AccountTestInvoicingCommon):
    """Nobody in the group for the company: the closing is as before."""

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_reparto()
        company = cls.env.company
        cls._setup_caja(company)
        cls.cash_journal = cls.company_data["default_journal_cash"]
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_JOURNAL, cls.cash_journal.code)
        cls.depot_journal = cls.env["distri.route"]._depot_journal(company)
        cls._like_production(cls.cash_journal | cls.depot_journal)
        Account = cls.env["account.account"]
        for code, kind in [(c, t[0]) for c, t, _l in ACCOUNTS.values() if c] + [
                (c, "expense") for c in EXPENSE_ACCOUNTS.values()]:
            if not Account.search([("code", "=", code)], limit=1):
                Account.create({"name": "Caja %s" % code, "code": code, "account_type": kind,
                                "reconcile": kind == "liability_payable"})
        cls.partner = cls.partner_a
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_CAJA_V2, "0")

    def test_withdrawn_goes_to_the_owner_account(self):
        company = self.env.company
        self.assertFalse(gerencia_on(self.env, company))
        caja = self._caja().open_session("0")
        self.env["distri.cash.collection"].with_user(self.cashier).cash_register(
            self.partner.id, "10000", confirmed=True, route_ok=True, over_ok=True)
        caja.with_user(self.cashier).close_session(self._count(b10000=1), left="0")
        self.assertFalse(caja.gerencia_state)
        retiro = caja_account(self.env, company, "retiro")
        self.assertTrue(caja.statement_id.line_ids.move_id.line_ids.filtered(
            lambda l: l.account_id == retiro and l.debit == 10000))
        self.assertFalse(gerencia_journal(self.env, company, create=False))


@tagged("post_install", "-at_install", "distri_v129_111", "distri_caja")
class TestV129111CajaGerenciaHttp(GerenciaMixin, HttpCase):
    """The pages: «Historial de cajas» lists the cajas not received, the
    closed caja shows «Recibir en gerencia» only to the gerencia-final user."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_reparto()
        company = cls.env.company
        cls._setup_caja(company)
        cls._setup_gerencia(company)
        cls.partner = cls.env["res.partner"].create({"name": "Cliente V111", "customer_rank": 1})

    def _csrf(self, path):
        page = self.url_open(path)
        self.assertEqual(page.status_code, 200, page.text[:300])
        return re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)

    def test_receive_from_the_page(self):
        caja = self._closed_caja()
        self.assertEqual(caja.gerencia_state, "pending")
        detail = "/caja/cerradas/%s" % caja.id
        # plain gerencia sees the state, not the button
        self.authenticate("gerente_test", "gerente_test")
        page = self.url_open("/caja/historial?ver=gerencia")
        self.assertEqual(page.status_code, 200)
        self.assertIn(detail, page.text)
        self.assertIn("Sin recibir por gerencia", page.text)
        page = self.url_open(detail)
        self.assertIn("Sin recibir por gerencia", page.text)
        self.assertNotIn(detail + "/gerencia", page.text)
        token = self._csrf(detail)
        res = self.url_open(detail + "/gerencia", data={"csrf_token": token})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(caja.gerencia_state, "pending")
        # the gerencia-final user receives it
        self.authenticate("gonzalo_v111", "gonzalo_v111")
        page = self.url_open(detail)
        self.assertIn(detail + "/gerencia", page.text)
        self.assertIn("Recibir en gerencia", page.text)
        token = self._csrf(detail)
        res = self.url_open(detail + "/gerencia", data={"csrf_token": token},
                            allow_redirects=False)
        self.assertEqual(res.status_code, 303)
        self.assertEqual(caja.gerencia_state, "received")
        self.assertEqual(caja.gerencia_received_by_id, self.gonzalo)
        page = self.url_open("/caja/historial?ver=gerencia")
        self.assertNotIn(detail, page.text)
        page = self.url_open(detail)
        self.assertIn("Recibida por gerencia", page.text)
        self.assertIn("Gonzalo V111", page.text)
        res = self.url_open(detail + "/gerencia/deshacer", data={
            "csrf_token": self._csrf(detail), "motivo": "era otra"}, allow_redirects=False)
        self.assertEqual(res.status_code, 303)
        self.assertEqual(caja.gerencia_state, "pending")
