"""«Caja gerencia» (19.0.1.129.111, owner's rule of 04/12/2026).

The manager's cash is the business's FINAL cash: it is never handed to
anyone. Until 129.110 the system treated the manager as one more cashier:
his cash collections waited in «Recibos pendientes» for a daily caja he
never opened, and his own depot boxes waited for a cashier to receive them.

Who: the users of the group «Caja gerencia: efectivo final»
(GRUPO_CAJA_GERENCIA, a privilege of its own like «Caja»;
migrations/19.0.1.129.111 puts the user «gonzalo» in it). With nobody in it
for a company, nothing here changes anything for that company.

Ledger: a cash journal «Caja gerencia» (code CGER, one per company, created
the first time; its default account, created by Odoo under the cash group,
is the final cash balance) and a reconcilable transit account «Efectivo a
entregar a gerencia» (PARAM_TRANSIT, default TRANSIT_DEFAULT_CODE, created
the first time). Every entry is a statement line of CGER, like the closing
of a daily caja (models/caja_contabilidad.py):

- A cash collection of a «gerencia final» user (his «Cobrar» / «Registrar
  pago» cash in the caja's journal, the 19.0.1.118.0 rule; his /cobro cash
  and depot deliveries, his own «Caja depósito» box) enters Caja gerencia
  at once: a CGER line reconciles the payment's «Recibos pendientes» line
  (the payment becomes «paid»; the customer's receivable is not touched).
  No daily caja takes it and no «No tenés la caja abierta» warning is
  given. His depot boxes of past days close by themselves once all their
  cash entered. The hooks never block the collection: a failure is logged
  and the hourly cron (`_cron_sync`) retries. Only payments dated from
  PARAM_GERENCIA_SINCE on (set by the migration to the upgrade day): the
  older ones are moved once, explicitly, by
  scripts/caja-gerencia-migrar.py.
- The closing of any other cashier's caja books what is taken out («se
  retira») to the transit account instead of the owner's withdrawal account,
  and the caja is «Sin recibir por gerencia». «Recibir en gerencia» (only a
  gerencia-final user) books transit -> Caja gerencia, reconciled with the
  closing's line, and records who and when. Undoing it needs a reason
  (chatter); a received caja cannot be reopened until the reception is
  undone. A gerencia-final user's own daily caja (if he opens one) is
  received by himself at its closing.
- Outflows of Caja gerencia (suppliers, expenses, partner withdrawals) are
  not built yet: they will be CGER statement lines against their accounts
  (`_book`), like the daily caja's outflows.
"""
import logging
import unicodedata

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .caja import REOPEN_REASON_MAX, CajaQuestion
from .caja_contabilidad import PARAM_ACCOUNT, open_outstanding_lines, session_journal
from .reparto import _money
from .reparto_cliente import today_ar

_logger = logging.getLogger(__name__)

GRUPO_CAJA_GERENCIA = "distri_pedido.grupo_caja_gerencia"
GERENCIA_JOURNAL_CODE = "CGER"
GERENCIA_JOURNAL_NAME = "Caja gerencia"
# after CSH1, CDEP and the drivers' journals in any journal list
GERENCIA_JOURNAL_SEQUENCE = 95
PARAM_TRANSIT = PARAM_ACCOUNT % "gerencia_transito"
TRANSIT_DEFAULT_CODE = "1.1.1.01.090"
TRANSIT_NAME = "Efectivo a entregar a gerencia"
# ISO date: the hooks take the payments and boxes of this day on
PARAM_GERENCIA_SINCE = "distri_pedido.caja_gerencia_desde"
LIVE_STATES = ("in_process", "paid")
GERENCIA_STATES = [
    ("pending", "Sin recibir por gerencia"),
    ("received", "Recibida por gerencia"),
]
GERENCIA_HINT = "Este efectivo entra directo en la Caja gerencia."
HISTORIC_NOTE = "recepción histórica, migración 129.111"


def is_gerencia_final(user, company=None):
    """`user` keeps the final cash (of `company`, when given). An archived
    member still counts: his old payments and boxes are his."""
    if not user or user.share:
        return False
    if company and company not in user.company_ids:
        return False
    return user.has_group(GRUPO_CAJA_GERENCIA)


def gerencia_users(env, company):
    group = env.ref(GRUPO_CAJA_GERENCIA, raise_if_not_found=False)
    if not group:
        return env["res.users"]
    return group.sudo().with_context(active_test=False).user_ids.filtered(
        lambda u: not u.share and company in u.company_ids)


def _fold(text):
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def is_gerencia_recipient(move, user=None):
    """A «Retiro del dueño» movement whose recipient is a gerencia-final
    user (`user`, or any of the company's): its partner, or the «A quién»
    text naming his login or first name as a word («GONZALO», «Gonzalo
    (Gerencia)»)."""
    if move.kind != "retiro":
        return False
    users = user or gerencia_users(move.env, move.caja_id.company_id)
    for member in users:
        if move.partner_id and move.partner_id == member.partner_id:
            return True
        words = set("".join(c if c.isalnum() else " " for c in _fold(move.who)).split())
        names = {_fold(member.login)} | {_fold((member.name or "").split(" ")[0])}
        if words & {n for n in names if len(n) >= 3}:
            return True
    return False


def gerencia_on(env, company):
    """Caja gerencia is in use in `company`: somebody keeps its final cash."""
    return bool(gerencia_users(env, company))


def gerencia_journal(env, company, create=True):
    """«Caja gerencia» of the company, created the first time (`create`)."""
    Journal = env["account.journal"].sudo().with_context(active_test=False)
    journal = Journal.search([("distri_caja_gerencia", "=", True),
                              ("company_id", "=", company.id)], limit=1)
    if journal or not create:
        return journal
    taken = set(Journal.search([("company_id", "=", company.id)]).mapped("code"))
    code = next(c for c in [GERENCIA_JOURNAL_CODE] + ["CG%d" % n for n in range(1, 1000)]
                if c not in taken)
    journal = Journal.create({
        "name": GERENCIA_JOURNAL_NAME,
        "code": code,
        "type": "cash",
        "company_id": company.id,
        "sequence": GERENCIA_JOURNAL_SEQUENCE,
        "distri_caja_gerencia": True,
    })
    # like CSH1 and CDEP: a payment in it would wait in «Recibos pendientes»
    (journal.inbound_payment_method_line_ids
     | journal.outbound_payment_method_line_ids).write({"payment_account_id": False})
    return journal


def gerencia_transit_account(env, company):
    """«Efectivo a entregar a gerencia»: reconcilable, created the first time."""
    Account = env["account.account"].sudo().with_company(company)
    code = env["ir.config_parameter"].sudo().get_param(PARAM_TRANSIT) or TRANSIT_DEFAULT_CODE
    account = Account.search([("company_ids", "in", company.ids), ("code", "=", code)], limit=1)
    if not account:
        account = Account.create({"name": TRANSIT_NAME, "code": code,
                                  "account_type": "asset_current", "reconcile": True,
                                  "company_ids": [(6, 0, company.ids)]})
    if not account.reconcile:
        raise UserError("La cuenta %s (%s) tiene que permitir conciliación: es el efectivo a "
                        "entregar a gerencia." % (account.code, account.name))
    return account


class AccountJournalGerencia(models.Model):
    _inherit = "account.journal"

    distri_caja_gerencia = fields.Boolean(
        string="Caja gerencia", readonly=True, copy=False,
        help="El efectivo final de la empresa: lo que cobra gerencia y lo que recibe de las "
             "cajas cerradas.")


class AccountPaymentGerencia(models.Model):
    _inherit = "account.payment"

    distri_gerencia_line_id = fields.Many2one(
        "account.bank.statement.line", string="Entró a la Caja gerencia", readonly=True,
        copy=False, index="btree_not_null", ondelete="set null")

    def _distri_caja_on_post(self):
        """A gerencia-final user's cash goes to Caja gerencia, never to a
        daily caja (and never warns that no caja is open)."""
        mine = self.filtered(
            lambda p: p.payment_type == "inbound" and p.journal_id.type == "cash"
            and is_gerencia_final(p.create_uid, p.company_id))
        Gerencia = self.env["distri.caja.gerencia"]
        for payment in mine:
            Gerencia._sync(payment.create_uid, payment.company_id)
        return super(AccountPaymentGerencia, self - mine)._distri_caja_on_post()


class DistriCajaGerencia(models.AbstractModel):
    """The engine of Caja gerencia (see the module docstring)."""
    _name = "distri.caja.gerencia"
    _description = "Caja gerencia"

    # ------------------------------------------------------------ ledger

    @api.model
    def _book(self, company, amount, label, account, partner=None, to_reconcile=None):
        """One posted CGER statement line: `amount` > 0 enters Caja
        gerencia against `account`; `to_reconcile` (items of `account`) are
        reconciled with its counterpart."""
        journal = gerencia_journal(self.env, company)
        line = self.env["account.bank.statement.line"].sudo().with_company(company).create({
            "journal_id": journal.id,
            "date": today_ar(),
            "payment_ref": label[:250],
            "amount": amount,
            "partner_id": partner.id if partner else False,
            "counterpart_account_id": account.id,
        })
        if to_reconcile:
            counterpart = line.move_id.line_ids.filtered(lambda l: l.account_id == account)
            (counterpart | to_reconcile).reconcile()
        return line

    @api.model
    def _unbook(self, line):
        """Undo a CGER line: unreconciled and deleted."""
        line = line.sudo().exists()
        if line:
            line.move_id.line_ids.remove_move_reconcile()
            line.unlink()

    @api.model
    def balance(self, company=None):
        """What Caja gerencia holds: the balance of its cash account."""
        company = company or self.env.company
        journal = gerencia_journal(self.env, company, create=False)
        if not journal.default_account_id:
            return 0.0
        groups = self.env["account.move.line"].sudo()._read_group(
            [("account_id", "=", journal.default_account_id.id),
             ("company_id", "=", company.id), ("parent_state", "=", "posted")],
            aggregates=["balance:sum"])
        return (groups[0][0] or 0.0) if groups else 0.0

    @api.model
    def pending_cajas(self, company=None):
        """The closed cajas whose cash has not reached gerencia, oldest first."""
        company = company or self.env.company
        return self.env["distri.caja"].sudo().search(
            [("gerencia_state", "=", "pending"), ("company_id", "=", company.id)],
            order="date, id")

    # ------------------------------------------------------------ history
    # 19.0.1.129.111 (owner, 04/12): the «se retira» of every closing before
    # this version went to the manager too. scripts/caja-gerencia-migrar.py
    # reclassifies them from «Cta particular socio» into Caja gerencia.

    @api.model
    def _historical_closings(self, company=None):
        """[(caja, line)]: the closed cajas not marked for gerencia whose
        closing statement booked «se retira» to the owner's withdrawal
        account. Found by origin (the closing's own statement line «Se
        retira al cerrar la caja»: in the caja's statement, linked to no
        movement, amount = -withdrawn), never by account alone: «Retiro del dueño» outflows and
        manual entries on that account are not here."""
        from .caja_contabilidad import caja_account
        company = company or self.env.company
        retiro = caja_account(self.env, company, "retiro")
        result = []
        cajas = self.env["distri.caja"].sudo().search([
            ("state", "=", "closed"), ("gerencia_state", "=", False),
            ("statement_id", "!=", False), ("company_id", "=", company.id)], order="date, id")
        for caja in cajas:
            if caja.currency_id.is_zero(caja.withdrawn):
                continue
            # the caja's own statement, the one line of the closing that is
            # no movement's («Retiro del dueño» and every other outflow is
            # linked to its movement) for exactly -withdrawn. Not by label:
            # the practice copy rewrites the labels, and the name in front
            # follows the cashier's name.
            st_lines = caja.statement_id.line_ids.filtered(
                lambda l, c=caja: l not in c.movement_ids.statement_line_ids
                and not c.currency_id.compare_amounts(l.amount, -c.withdrawn))
            lines = st_lines.move_id.line_ids.filtered(
                lambda l: l.account_id == retiro and l.parent_state == "posted")
            if len(lines) == 1 and not caja.currency_id.compare_amounts(lines.debit, caja.withdrawn):
                result.append((caja, lines))
        return result

    @api.model
    def _receive_historical(self, caja, line, user):
        """One CGER line dated the closing day: Caja gerencia against the
        owner's withdrawal account (not reconcilable: the entry itself
        cancels the closing's debit), and the caja marked received by
        `user` at its closing moment."""
        caja = caja.sudo()
        caja._gerencia_lock()
        if caja.gerencia_state:
            return self.env["account.bank.statement.line"]
        company = caja.company_id
        journal = gerencia_journal(self.env, company)
        cger = self.env["account.bank.statement.line"].sudo().with_company(company).create({
            "journal_id": journal.id,
            "date": caja.date,
            "payment_ref": "Recibida por gerencia · %s · %s" % (caja.name, HISTORIC_NOTE),
            "amount": line.debit,
            "counterpart_account_id": line.account_id.id,
        })
        caja.write({"gerencia_state": "received", "gerencia_received_by_id": user.id,
                    "gerencia_received_at": caja.closed_at or fields.Datetime.now(),
                    "gerencia_line_id": cger.id, "gerencia_note": HISTORIC_NOTE})
        caja.message_post(body=Markup(
            "Recibida por gerencia (%s): %s, %s pasa de «%s» a la Caja gerencia (asiento %s).")
            % (HISTORIC_NOTE, user.name, _money(line.debit), line.account_id.name,
               cger.move_id.name))
        return cger

    @api.model
    def _historical_withdrawals(self, user, company=None):
        """[(movement, line)]: «Retiro del dueño» outflows of closed cajas
        given to `user` (is_gerencia_recipient: the movement's recipient,
        not the entry's label) whose closing booked them to the owner's
        withdrawal account, not yet moved to Caja gerencia."""
        from .caja_contabilidad import caja_account
        company = company or self.env.company
        retiro = caja_account(self.env, company, "retiro")
        moves = self.env["distri.caja.movimiento"].sudo().search([
            ("kind", "=", "retiro"), ("gerencia_line_id", "=", False),
            ("caja_id.state", "=", "closed"), ("caja_id.company_id", "=", company.id)],
            order="moment, id")
        result = []
        for move in moves.filtered(lambda m: is_gerencia_recipient(m, user)):
            lines = move.statement_line_ids.move_id.line_ids.filtered(
                lambda l: l.account_id == retiro and l.parent_state == "posted")
            if len(lines) == 1 and not move.currency_id.compare_amounts(lines.debit, -move.amount):
                result.append((move, lines))
        return result

    @api.model
    def _receive_historical_withdrawal(self, move, line, user):
        """One CGER line dated the outflow's day: Caja gerencia against the
        owner's withdrawal account; the movement keeps it (idempotent)."""
        move = move.sudo()
        self.env.cr.execute("SELECT id FROM distri_caja_movimiento WHERE id = %s FOR UPDATE",
                            [move.id])
        move.invalidate_recordset(["gerencia_line_id"])
        if move.gerencia_line_id:
            return self.env["account.bank.statement.line"]
        company = move.caja_id.company_id
        cger = self.env["account.bank.statement.line"].sudo().with_company(company).create({
            "journal_id": gerencia_journal(self.env, company).id,
            "date": line.date,
            "payment_ref": "Retiro del dueño recibido por gerencia · %s · %s · %s" % (
                move.caja_id.name, move.who or "", HISTORIC_NOTE),
            "amount": line.debit,
            "counterpart_account_id": line.account_id.id,
        })
        move.gerencia_line_id = cger
        move.caja_id.message_post(body=Markup(
            "«Retiro del dueño» de %s a %s pasa de «%s» a la Caja gerencia (%s, asiento %s).")
            % (_money(line.debit), move.who or user.name, line.account_id.name,
               HISTORIC_NOTE, cger.move_id.name))
        return cger

    # ------------------------------------------------------------ collections

    @api.model
    def _since(self):
        value = self.env["ir.config_parameter"].sudo().get_param(PARAM_GERENCIA_SINCE)
        try:
            return fields.Date.to_date(value) if value else None
        except ValueError:
            return None

    @api.model
    def _boxes(self, user, company, since=None):
        """The user's own «Caja depósito» boxes still open."""
        domain = [("kind", "=", "depot"), ("driver_id", "=", user.id),
                  ("state", "!=", "settled"), ("company_id", "=", company.id)]
        if since:
            domain.append(("date", ">=", since))
        return self.env["distri.route"].sudo().search(domain, order="date, id")

    @api.model
    def _pending(self, user, company, since=None):
        """(payments, boxes): the user's cash payments still waiting in
        «Recibos pendientes» that belong in Caja gerencia, and his open
        boxes. A payment some daily caja already counts stays out (that
        caja's closing books it)."""
        boxes = self._boxes(user, company, since)
        payments = boxes.payment_ids.filtered(lambda p: p.state in LIVE_STATES)
        journal = session_journal(self.env, company)
        draft = self.env["distri.caja"].sudo().new({
            "user_id": user.id, "journal_id": journal.id, "company_id": company.id})
        invoice_cash = draft.with_context(distri_gerencia_bypass=True)._pending_invoice_cash()
        if since:
            invoice_cash = invoice_cash.filtered(lambda p: p.date >= since)
        payments |= invoice_cash
        if payments:
            payments -= self.env["distri.caja.movimiento"].sudo().search(
                [("payment_id", "in", payments.ids)]).payment_id
        payments = payments.filtered(
            lambda p: not p.distri_gerencia_line_id and open_outstanding_lines(p))
        return payments.sorted("id"), boxes

    @api.model
    def _take(self, payments):
        """Each payment's open «Recibos pendientes» line into Caja gerencia."""
        lines = self.env["account.bank.statement.line"]
        for payment in payments.sudo().sorted("id"):
            if payment.distri_gerencia_line_id:
                continue
            open_lines = open_outstanding_lines(payment)
            if not open_lines or len(open_lines.account_id) != 1:
                continue
            amount = sum(open_lines.mapped("amount_residual"))
            line = self._book(
                payment.company_id, amount, "Caja gerencia · %s · %s" % (
                    payment.name, payment.memo or payment.partner_id.name or ""),
                open_lines.account_id, partner=payment.partner_id, to_reconcile=open_lines)
            payment.distri_gerencia_line_id = line
            payment.message_post(body=Markup("Entró a la Caja gerencia: %s (asiento %s).") % (
                _money(amount), line.move_id.name))
            lines |= line
        return lines

    @api.model
    def _drop_void(self, company):
        """A payment in Caja gerencia that was reset or cancelled afterwards
        leaves it: its line is undone, so the cash is not counted twice."""
        void = self.env["account.payment"].sudo().search([
            ("distri_gerencia_line_id", "!=", False), ("company_id", "=", company.id),
            ("state", "not in", LIVE_STATES)])
        for payment in void:
            amount = payment.distri_gerencia_line_id.amount
            self._unbook(payment.distri_gerencia_line_id)
            payment.distri_gerencia_line_id = False
            payment.message_post(body=Markup("Salió de la Caja gerencia (%s): el pago quedó %s.") % (
                _money(amount), dict(payment._fields["state"].selection).get(
                    payment.state, payment.state)))
        return void

    @api.model
    def _close_old_boxes(self, boxes):
        """The boxes of past days whose cash all entered close by themselves
        (counted = expected; returns still to mark keep one open)."""
        closed = self.env["distri.route"]
        today = today_ar()
        for box in boxes.filtered(lambda b: b.date and b.date < today and b.state != "settled"):
            live = box.payment_ids.filtered(lambda p: p.state in LIVE_STATES)
            if any(open_outstanding_lines(p) for p in live):
                continue
            if box.return_ids.filtered(lambda r: r.settlement_state == "pending"):
                continue
            box.cash_counted = box.cash_expected
            box._close_depot_box()
            box.message_post(body="Cerrada en la Caja gerencia: su efectivo ya entró (%s)."
                             % _money(box.cash_expected))
            closed |= box
        return closed

    @api.model
    def _sync_user(self, user, company, all_dates=False):
        """Brings the user's pending cash into Caja gerencia; `all_dates`
        ignores PARAM_GERENCIA_SINCE (the migration script)."""
        self = self.sudo()
        self._drop_void(company)
        payments, boxes = self._pending(user, company, None if all_dates else self._since())
        lines = self._take(payments)
        closed = self._close_old_boxes(boxes)
        return payments, lines, closed

    @api.model
    def _sync(self, user, company):
        """The hooks: never raise (the collection itself is already saved;
        the cron retries)."""
        if not is_gerencia_final(user, company):
            return False
        try:
            with self.env.cr.savepoint():
                self.with_company(company)._sync_user(user, company)
        except Exception:  # noqa: BLE001 - logged, the cron retries
            _logger.exception("Caja gerencia: could not bring the cash of %s in", user.login)
            return False
        return True

    @api.model
    def _cron_sync(self):
        for company in self.env["res.company"].sudo().search([]):
            for user in gerencia_users(self.env, company):
                self._sync(user, company)


class DistriCaja(models.Model):
    _inherit = "distri.caja"

    gerencia_state = fields.Selection(
        GERENCIA_STATES, string="Gerencia", readonly=True, copy=False, index=True,
        tracking=True, help="Si el efectivo que se retiró al cerrar ya llegó a la Caja gerencia.")
    gerencia_received_by_id = fields.Many2one("res.users", string="Recibida por",
                                              readonly=True, copy=False)
    gerencia_received_at = fields.Datetime(string="Recibida por gerencia el", readonly=True,
                                           copy=False)
    gerencia_line_id = fields.Many2one("account.bank.statement.line",
                                       string="Asiento de la Caja gerencia", readonly=True,
                                       copy=False, ondelete="set null")
    gerencia_note = fields.Char(string="Nota de gerencia", readonly=True, copy=False)
    can_receive_gerencia = fields.Boolean(compute="_compute_can_receive_gerencia")

    @api.depends_context("uid")
    def _compute_can_receive_gerencia(self):
        allowed = is_gerencia_final(self.env.user)
        for caja in self:
            caja.can_receive_gerencia = allowed

    # ------------------------------------------------------------ closing

    def _outflow_account(self, move, account):
        """A «Retiro del dueño» given to a gerencia-final user goes straight
        to Caja gerencia's cash account: it is his cash, not a withdrawal."""
        account = super()._outflow_account(move, account)
        if is_gerencia_recipient(move):
            journal = gerencia_journal(self.env, self.company_id)
            return journal.default_account_id or account
        return account

    def _withdrawn_item(self):
        item = super()._withdrawn_item()
        if gerencia_on(self.env, self.company_id):
            item.update({"account": gerencia_transit_account(self.env, self.company_id),
                         "label": "Se entrega a gerencia al cerrar la caja"})
        return item

    def _gerencia_transit_lines(self):
        """The closing's open line on the transit account."""
        self.ensure_one()
        if not self.statement_id:
            return self.env["account.move.line"]
        transit = gerencia_transit_account(self.env, self.company_id)
        return self.statement_id.line_ids.move_id.line_ids.filtered(
            lambda l: l.account_id == transit and not l.reconciled
            and not l.company_currency_id.is_zero(l.amount_residual))

    def close_session(self, *args, **kwargs):
        caja = super().close_session(*args, **kwargs)
        caja.sudo()._gerencia_after_closing()
        return caja

    def _gerencia_after_closing(self):
        self.ensure_one()
        if not gerencia_on(self.env, self.company_id) or not self._gerencia_transit_lines():
            self.gerencia_state = False
            return
        self.gerencia_state = "pending"
        if is_gerencia_final(self.user_id, self.company_id):
            # his own caja: the cash is already in his hands
            self._gerencia_receive(self.user_id)

    def _undo_closing(self):
        super()._undo_closing()
        self.write({"gerencia_state": False, "gerencia_received_by_id": False,
                    "gerencia_received_at": False, "gerencia_line_id": False,
                    "gerencia_note": False})

    def reopen_block(self, user=None):
        block = super().reopen_block(user)
        if not block and self.sudo().gerencia_state == "received":
            return ("Gerencia ya recibió el efectivo de esta caja: para reabrirla, primero hay "
                    "que deshacer la recepción.")
        return block

    # ------------------------------------------------------------ inflows

    def _own_boxes(self):
        # a gerencia-final user's boxes close into Caja gerencia
        if is_gerencia_final(self.user_id, self.company_id):
            return self.env["distri.route"]
        return super()._own_boxes()

    def _pending_invoice_cash(self, only=None):
        if is_gerencia_final(self.user_id, self.company_id) \
                and not self.env.context.get("distri_gerencia_bypass"):
            return self.env["account.payment"]
        return super()._pending_invoice_cash(only=only)

    @api.model
    def pending_receptions(self):
        routes, boxes = super().pending_receptions()
        return routes, boxes.filtered(lambda b: not is_gerencia_final(b.driver_id, b.company_id))

    def receive_route(self, route, *args, **kwargs):
        box = route.sudo()
        if box.kind == "depot" and is_gerencia_final(box.driver_id, box.company_id):
            raise UserError("Esa es la caja depósito de %s: su efectivo entra directo en la Caja "
                            "gerencia." % box.driver_id.name)
        return super().receive_route(route, *args, **kwargs)

    # ------------------------------------------------------------ reception

    @api.model
    def _check_gerencia(self):
        user = self.env.user
        if not is_gerencia_final(user):
            raise AccessError("Solo gerencia recibe el efectivo de las cajas cerradas.")
        return user

    def _gerencia_lock(self):
        self.env.cr.execute("SELECT id FROM distri_caja WHERE id IN %s FOR UPDATE",
                            [tuple(self.ids)])
        self.invalidate_recordset(["gerencia_state", "gerencia_line_id"])

    def action_gerencia_receive(self):
        """«Recibir en gerencia»: the caja's cash physically reached gerencia."""
        user = self._check_gerencia()
        for caja in self.sudo():
            caja._gerencia_receive(user)
        return True

    def _gerencia_receive(self, user):
        self.ensure_one()
        self._gerencia_lock()
        if self.state != "closed":
            raise UserError("%s está abierta: gerencia la recibe cuando se cierra." % self.name)
        if self.gerencia_state == "received":
            raise UserError("Gerencia ya recibió %s (%s, %s)." % (
                self.name, self.gerencia_received_by_id.name,
                fields.Datetime.context_timestamp(self, self.gerencia_received_at).strftime(
                    "%d/%m %H:%M")))
        if self.gerencia_state != "pending":
            raise UserError("%s no tiene efectivo para gerencia." % self.name)
        transit = self._gerencia_transit_lines()
        if not transit:
            raise UserError("No se encontró el asiento del cierre de %s: revisalo con "
                            "administración." % self.name)
        amount = sum(transit.mapped("amount_residual"))
        line = self.env["distri.caja.gerencia"]._book(
            self.company_id, amount, "Recibida por gerencia · %s" % self.name,
            transit.account_id, to_reconcile=transit)
        self.write({"gerencia_state": "received", "gerencia_received_by_id": user.id,
                    "gerencia_received_at": fields.Datetime.now(), "gerencia_line_id": line.id})
        self.message_post(body=Markup("Recibida por gerencia: %s recibió %s (asiento %s).") % (
            user.name, _money(amount), line.move_id.name))
        return line

    def action_gerencia_undo(self, reason):
        """Undo «Recibir en gerencia» (only gerencia, with a reason)."""
        self.ensure_one()
        user = self._check_gerencia()
        reason = " ".join((reason or "").split())[:REOPEN_REASON_MAX]
        if not reason:
            raise CajaQuestion("Escribí el motivo para deshacer la recepción.", "motivo")
        caja = self.sudo()
        caja._gerencia_lock()
        if caja.gerencia_state != "received":
            raise UserError("Gerencia todavía no recibió %s." % caja.name)
        if caja.gerencia_note == HISTORIC_NOTE:
            raise UserError("Es una recepción histórica de la migración 129.111: se corrige "
                            "con administración, no desde acá.")
        before = (caja.gerencia_received_by_id.name, caja.gerencia_received_at)
        amount = caja.gerencia_line_id.amount
        self.env["distri.caja.gerencia"]._unbook(caja.gerencia_line_id)
        caja.write({"gerencia_state": "pending", "gerencia_received_by_id": False,
                    "gerencia_received_at": False, "gerencia_line_id": False})
        caja.message_post(body=Markup(
            "%s deshizo la recepción de gerencia (%s, la había recibido %s el %s). Motivo: %s.")
            % (user.name, _money(amount), before[0],
               fields.Datetime.context_timestamp(caja, before[1]).strftime("%d/%m %H:%M")
               if before[1] else "", reason))
        return True

    def action_open_gerencia_undo(self):
        self.ensure_one()
        self._check_gerencia()
        return {
            "type": "ir.actions.act_window",
            "name": "Deshacer la recepción de gerencia",
            "res_model": "distri.caja.gerencia.deshacer",
            "view_mode": "form",
            "target": "new",
            "context": {"default_caja_id": self.id},
        }


class DistriCajaGerenciaDeshacer(models.TransientModel):
    _name = "distri.caja.gerencia.deshacer"
    _description = "Deshacer la recepción de gerencia"

    caja_id = fields.Many2one("distri.caja", required=True)
    reason = fields.Text(string="Motivo", required=True)

    def action_confirm(self):
        self.ensure_one()
        self.caja_id.action_gerencia_undo(self.reason)
        return {"type": "ir.actions.act_window_close"}


class DistriCajaMovimientoGerencia(models.Model):
    _inherit = "distri.caja.movimiento"

    gerencia_line_id = fields.Many2one(
        "account.bank.statement.line", string="Pasó a la Caja gerencia", readonly=True,
        copy=False, ondelete="set null",
        help="Retiro del dueño a gerencia de antes de 129.111, movido a la Caja gerencia.")


class DistriCashCollectionGerencia(models.Model):
    _inherit = "distri.cash.collection"

    def cash_register(self, *args, **kwargs):
        collection = super().cash_register(*args, **kwargs)
        self.env["distri.caja.gerencia"]._sync(collection.user_id, collection.route_id.company_id)
        return collection


class DistriRouteGerencia(models.Model):
    _inherit = "distri.route"

    def _register_stop_cash(self, stop):
        payment = super()._register_stop_cash(stop)
        if self.kind == "depot":
            self.env["distri.caja.gerencia"]._sync(self.driver_id, self.company_id)
        return payment


class DistriCobrarWizardGerencia(models.TransientModel):
    _inherit = "distri.cobrar.wizard"

    @api.depends("cash_amount")
    @api.depends_context("uid")
    def _compute_caja_hint(self):
        super()._compute_caja_hint()
        if is_gerencia_final(self.env.user):
            for wizard in self:
                wizard.caja_hint = GERENCIA_HINT if wizard.cash_amount else False
