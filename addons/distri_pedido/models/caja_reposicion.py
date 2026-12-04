"""«Reposición de empleado»: an employee pays back his debt in the cashier's
open caja (/caja/reposicion).

Until now the only way in was «Lo trajo» (`bring_shortage`), and only for a
whole «Lo trae mañana» shortage; anything else was typed by hand. This
produces exactly that hand-made movement: an «ajuste», positive, `who` = the
employee, `debt_partner_id` = his own res.users partner (`employee_partner`)
and no case. The closing (models/caja_contabilidad.py `_closing_plan`, the
«ajuste» branch) books it against «Deudores varios» of that partner.

When the amount is exactly one open charge of his (a distri.route.case of
kind «cash» or «expense» booked as his debt, open, not replenished, with no
«ajuste» yet), the movement takes that case and the case is marked
«Repuesto», like «Lo trajo», so «Deudas de empleados» shows it settled. Any
other amount is a partial repayment on his account: no case.

His current debt is the posted balance of «Deudores varios» under his
partner plus what the open cajas will book there at their closing (a
shortfall received today, a repayment already typed). A repayment above it
is refused: a surplus is not a debt cancellation.

Behind the «Caja v2» flag like the rest of «Deudores varios»
(models/caja_v2.py).
"""
from odoo import api, fields, models
from odoo.exceptions import UserError

from .caja import NOTE_MAX, OUTFLOW_TWIN_SECONDS, DuplicateOutflow, parse_amount
from .caja_v2 import DEBT_LABEL, caja_v2_on, debt_account_ids, employee_partner
from .reparto import _money

REPAYMENT_NOTE = "Reposición de empleado"
CHARGE_KINDS = ("cash", "expense")


class DuplicateRepayment(DuplicateOutflow):
    """The same «Reposición de empleado» was just saved (a double tap, a
    resent form): the first one counts."""

    def __init__(self, movement):
        UserError.__init__(
            self, "Esa reposición ya se guardó recién (%s, %s). Si es otra igual, poné algo "
                  "distinto en la nota." % (movement.who or "", _money(movement.amount)))
        self.movement = movement


class DistriCajaRepayment(models.Model):
    _inherit = "distri.caja"

    # ------------------------------------------------------------ debt

    @api.model
    def _employee_ledger_debts(self, partners=None):
        """{partner id: posted balance of «Deudores varios»} in this
        company (positive: he owes); every partner on it when `partners`
        is None."""
        accounts = debt_account_ids(self.env)
        if not accounts or partners is not None and not partners:
            return {}
        domain = [("account_id", "in", accounts), ("partner_id", "!=", False),
                  ("parent_state", "=", "posted"), ("company_id", "=", self.env.company.id)]
        if partners is not None:
            domain.append(("partner_id", "in", partners.ids))
        groups = self.env["account.move.line"].sudo()._read_group(
            domain, ["partner_id"], ["balance:sum"])
        return {partner.id: balance for partner, balance in groups}

    @api.model
    def _employee_pending_debts(self, partners):
        """{partner id: what the open cajas will book on his «Deudores
        varios» at their closing} (positive: more debt)."""
        pending = {}
        if not partners:
            return pending
        cajas = self.sudo().search([("state", "=", "open"),
                                    ("company_id", "=", self.env.company.id)])
        for caja in cajas:
            for item in caja._closing_plan()[0]:
                partner = item.get("partner")
                if item.get("debt") and partner and partner in partners:
                    # cash in (positive line) credits his debt
                    pending[partner.id] = pending.get(partner.id, 0.0) - item["amount"]
        return pending

    @api.model
    def _employee_debts(self, partners):
        ledger = self._employee_ledger_debts(partners)
        pending = self._employee_pending_debts(partners)
        return {p.id: ledger.get(p.id, 0.0) + pending.get(p.id, 0.0) for p in partners}

    @api.model
    def _employee_open_charges(self, partner):
        """His open charges booked in «Deudores varios» that nobody brought
        yet (oldest first)."""
        cases = self.env["distri.route.case"].sudo().search([
            ("kind", "in", CHARGE_KINDS), ("debt_partner_id", "=", partner.id),
            ("state", "=", "open"), ("replenished", "=", False), ("amount", "<", 0)],
            order="id")
        brought = set(self.env["distri.caja.movimiento"].sudo().search([
            ("kind", "=", "ajuste"), ("case_id", "in", cases.ids)]).case_id.ids)
        return cases.filtered(lambda c: c.id not in brought)

    @api.model
    def repayment_employees(self):
        """The employees a cashier can take a repayment from: internal users
        who drive or keep a caja, or who owe something («Deudas de
        empleados» or «Deudores varios»). Each one with his current debt
        and open charges; the ones who owe first."""
        company = self.env.company
        Users = self.env["res.users"].sudo()
        groups = [self.env.ref(x, raise_if_not_found=False)
                  for x in ("distri_pedido.grupo_reparto", "distri_pedido.grupo_cajero")]
        users = Users.search([("share", "=", False), ("company_ids", "in", company.ids),
                              ("all_group_ids", "in", [g.id for g in groups if g])])
        users |= self.env["distri.employee.debt"].sudo().search([
            ("state", "=", "owed"), ("company_id", "=", company.id)]).employee_id
        currency = company.currency_id
        owing = [pid for pid, debt in self._employee_ledger_debts().items()
                 if currency.round(debt) > 0]
        users |= Users.search([("partner_id", "in", owing), ("share", "=", False),
                               ("company_ids", "in", company.ids)])
        users = users.filtered(lambda u: not u.share and u.partner_id and u.active)
        debts = self._employee_debts(users.partner_id)
        rows = []
        for user in users:
            partner = user.partner_id
            rows.append({
                "user": user,
                "debt": debts.get(partner.id, 0.0),
                "charges": self._employee_open_charges(partner),
            })
        return sorted(rows, key=lambda r: (currency.round(r["debt"]) <= 0,
                                           (r["user"].name or "").lower()))

    # ------------------------------------------------------------ repayment

    def add_employee_repayment(self, user_id, amount, note=""):
        """«Reposición de empleado»: `amount` of `user_id`'s debt enters this
        open caja as an «ajuste» on his «Deudores varios»."""
        if not caja_v2_on(self.env):
            raise UserError("La reposición de empleado todavía no está habilitada.")
        caja = self._check_mine_open()
        try:
            user = self.env["res.users"].sudo().browse(int(user_id or 0)).exists()
        except (TypeError, ValueError):
            user = self.env["res.users"]
        if not user:
            raise UserError("Elegí el empleado.")
        partner = employee_partner(user)
        value = parse_amount(self.env, amount)
        note = " ".join((note or "").split())[:NOTE_MAX] or REPAYMENT_NOTE
        # the same «Guardar» twice is one repayment: the session row is
        # written first, so two requests at once serialize (add_outflow)
        self.env.cr.execute("UPDATE distri_caja SET write_date = write_date WHERE id = %s",
                            [caja.id])
        Movement = self.env["distri.caja.movimiento"].sudo()
        twin = Movement.search([
            ("caja_id", "=", caja.id), ("kind", "=", "ajuste"),
            ("debt_partner_id", "=", partner.id), ("amount", "=", value),
            ("note", "=", note), ("user_id", "=", self.env.user.id),
            ("moment", ">=", fields.Datetime.subtract(fields.Datetime.now(),
                                                      seconds=OUTFLOW_TWIN_SECONDS))], limit=1)
        if twin:
            raise DuplicateRepayment(twin)
        debt = self._employee_debts(partner)[partner.id]
        currency = caja.currency_id
        if currency.compare_amounts(value, debt) > 0:
            raise UserError(
                "%s debe %s en %s y querés reponer %s. Solo se puede reponer hasta lo que debe: "
                "si trajo de más, eso no es una reposición." % (
                    user.name, _money(max(debt, 0.0)), DEBT_LABEL, _money(value)))
        case = self._employee_open_charges(partner).filtered(
            lambda c: not currency.compare_amounts(-c.amount, value))[:1]
        movement = Movement.create({
            "caja_id": caja.id,
            "kind": "ajuste",
            "amount": value,
            "who": user.name,
            "note": note,
            "case_id": case.id or False,
            "debt_partner_id": partner.id,
        })
        if case:
            case.write({"replenished": True})
            case.message_post(body="Repuesto por %s: %s, en %s." % (
                user.name, _money(value), caja.name))
        caja.message_post(body="Reposición de empleado: %s repuso %s%s%s." % (
            user.name, _money(value), " (%s)" % case.name if case else " a cuenta",
            ": %s" % note if note != REPAYMENT_NOTE else ""))
        return movement
