"""19.0.1.129.96: «Aplicar a cuenta». A customer's loose credit goes to his
real invoices.

`imputar` (models/imputacion.py) runs only when a payment is created: credit
that arrived before the invoice (a transfer sent before the order was
invoiced, the money of a voided sale) or that a backend «Restablecer a
borrador» unreconciled stayed loose forever, and the invoice stayed open
while the customer's balance was right.

Owner, 30/11/2026: loose credit is applied ONLY to real invoices, never to an
«Ajuste de cuentas» (AJC), and credit tied to the Odoo Online history is never
applied by itself. Applying is a reconciliation only: no move is created, so
`res.partner._distri_account_balance()` of every customer stays the same.

Eligible credit (`_distri_a_cuenta_motivo` says why a line is not): a loose
receivable credit line of the customer (posted, not reconciled, not
«Deudores varios», not the generic customer) that is

- a customer payment that is not Online money: no history invoice
  (`distri_history_invoice_id`, /cobro of an Online invoice), no history row
  archived as the same payment (distri.cuenta.movimiento.lab_payment_id), and
  no memo naming an invoice that is not in this Odoo (estado_cuenta._memo_refs:
  a full number not in Odoo, or a 5-digit tail of none of his invoices, is
  an Online invoice); and not the money of another sale still waiting for its
  voucher (`distri_sale_order_id`): that one goes to its own voucher;
- or a credit note of a real sales journal (never AJC, never VSR).

Cap: what the customer's Online history still owes (its net, the documents
already in Odoo left out as in the balance) and his open AJC debits («Sube la
deuda», which management set against the same history) are paid first by
his loose credit, whatever it is. Only what is left over may reach his real
invoices: min(eligible credit, all loose credit - max(Online net + open AJC
debits, 0)). A payment matched by an AJC debit of the same amount (it was
taken back by the adjustment) therefore never pays a real invoice.

Real invoice: a posted out_invoice of the circuit (a goods line from an
order, bloqueo_factura._distri_factura_circuito), never AJC or VSR.

- Posting a real invoice with venta_flexible ON applies the credit to it
  (the sale's own payments first, then the oldest) and leaves a chatter
  line. Not inside the sale writer (venta_flexible.escribiendo): it takes the
  voucher's payments off and puts them back itself.
- `distri.a.cuenta` builds the plan for the cleanup script
  (scripts/correcciones/aplicar_a_cuenta.py) and the /tablero alert «Pagos sin
  aplicar» (administración).

19.0.1.129.97: one account per customer with several shops
(models/cuenta_local.py). Everything above is read over the customer's
account family: his items and those of every contact whose commercial
partner he is, archived ones included. Loose credit anywhere in the family
pays real invoices anywhere in it, the cap is the family's Online net and
open AJC debits (as `_distri_account_balance` counts them), and the alert
lists the customer, never a shop apart. A customer without contacts reads
exactly the same items as before.
"""
import logging

import psycopg2
from markupsafe import Markup

from odoo import SUPERUSER_ID, api, models
from odoo.tools import float_compare, float_is_zero

from .ajuste_cuenta import AJC_JOURNAL_CODE
from .cuenta import clave_documento
from .cuenta_local import account_family_ids
from .estado_cuenta import _memo_refs
from .venta_flexible import en_el_escritor, venta_flexible_on

_logger = logging.getLogger(__name__)

RECEIVABLE = "asset_receivable"
# journals of the module's own account tools: never a real invoice nor its credit
INTERNAL_JOURNALS = (AJC_JOURNAL_CODE, "VSR")
# context key: posting without applying the credit (a script that applies it itself)
NO_APLICAR = "distri_no_aplicar_a_cuenta"
# {database: (signature, count)} of the /tablero banner (_pendientes_count)
_COUNT_CACHE = {}


def _money(amount):
    from .reparto import _money as money
    return money(amount)


class DistriACuenta(models.AbstractModel):
    _name = "distri.a.cuenta"
    _description = "Aplicar saldo a favor a facturas"

    # ------------------------------------------------------------ what is eligible

    @api.model
    def _family(self, partner):
        """The ids of `partner`'s account (itself first), 19.0.1.129.97."""
        return account_family_ids(partner)

    @api.model
    def _receivable_lines(self, partner, family=None):
        from .caja_v2 import debt_account_ids
        return self.env["account.move.line"].sudo().search([
            ("partner_id", "in", family or self._family(partner)),
            ("parent_state", "=", "posted"),
            ("account_id.account_type", "=", RECEIVABLE),
            ("account_id", "not in", debt_account_ids(self.env)),
        ])

    @api.model
    def _online_net(self, partner, lines, family=None):
        """The net of the customer's Online history that is not in Odoo, as
        `_distri_account_balance` counts it (clave_documento), over his
        account family."""
        seen = {clave_documento(line.move_id.name, line.debit, line.credit) for line in lines}
        seen.discard(None)
        net = 0.0
        for mov in self.env["distri.cuenta.movimiento"].sudo().with_context(
                active_test=True).search([("partner_id", "in", family or self._family(partner))]):
            if clave_documento(mov.comprobante, mov.debe, mov.haber) not in seen:
                net += (mov.debe or 0.0) - (mov.haber or 0.0)
        return net

    @api.model
    def _es_factura_real(self, move):
        return (move.move_type == "out_invoice" and move.state == "posted"
                and move.journal_id.code not in INTERNAL_JOURNALS
                and move._distri_factura_circuito())

    @api.model
    def _memo_online(self, payment, partner, family=None):
        """The first invoice the payment's memo names that is not in this Odoo
        (nor of his account family)."""
        text = " ".join(filter(None, [payment.memo, payment.move_id.ref]))
        if not text:
            return None
        Move = self.env["account.move"].sudo()
        for kind, ref in _memo_refs(text):
            if kind == "full":
                if not Move.search_count([("name", "=", ref)], limit=1):
                    return ref
            elif not Move.search_count([
                    ("commercial_partner_id", "in", family or self._family(partner)),
                    ("move_type", "in", ("out_invoice", "out_refund")),
                    ("name", "=like", "%/" + ref)], limit=1):
                return ref
        return None

    @api.model
    def _motivo(self, line, partner, orders=None, online_payments=None, family=None):
        """Why `line` (a loose credit of `partner`) is not applied by itself;
        None when it is eligible. `orders`: the sales of the invoice being
        paid (their own payments are always theirs)."""
        move = line.move_id
        payment = move.origin_payment_id
        if payment:
            if payment.distri_history_invoice_id:
                return "paga la factura %s del sistema anterior" % (
                    payment.distri_history_invoice_id.comprobante or "")
            if online_payments is None:
                online_payments = self._online_payment_ids([payment.id])
            if payment.id in online_payments:
                return "es un cobro que ya está en el sistema anterior"
            ref = self._memo_online(payment, partner, family)
            if ref:
                return "nombra la factura %s, que no está en este sistema" % ref
            order = payment.distri_sale_order_id
            if order and order not in (orders or order.browse()) and order.state == "sale" \
                    and not order.invoice_ids.filtered(
                        lambda m: m.move_type == "out_invoice" and m.state == "posted"):
                return "es el cobro de %s, que todavía no tiene comprobante" % order.name
            return None
        if move.move_type == "out_refund" and move.journal_id.code not in INTERNAL_JOURNALS:
            return None
        if move.journal_id.code == AJC_JOURNAL_CODE:
            return "es un ajuste de cuenta (%s)" % move.name
        return "no es un cobro ni una nota de crédito de venta (%s)" % move.name

    @api.model
    def _online_payment_ids(self, payment_ids):
        if not payment_ids:
            return set()
        rows = self.env["distri.cuenta.movimiento"].sudo().with_context(
            active_test=False).search_read(
            [("lab_payment_id", "in", list(payment_ids))], ["lab_payment_id"])
        return {row["lab_payment_id"][0] for row in rows}

    # ------------------------------------------------------------ the plan

    @api.model
    def _plan(self, partner, invoices=None):
        """What applying would do now for `partner` (a commercial partner):
        {"partner", "pairs": [(credit line, invoice line, amount)], "applied",
        "eligible", "loose", "online", "ajc", "cap", "excluded": [(line, why)]}.
        `invoices`: only these invoices (default: every open real invoice of
        his, oldest first). Nothing is written. 19.0.1.129.97: credits,
        invoices, Online net and AJC of his whole account family."""
        partner = partner.commercial_partner_id
        empty = {"partner": partner, "pairs": [], "applied": 0.0, "eligible": 0.0,
                 "loose": 0.0, "online": 0.0, "ajc": 0.0, "cap": 0.0, "excluded": []}
        if not partner or partner.distri_generic_partner:
            return empty
        family = self._family(partner)
        lines = self._receivable_lines(partner, family)
        currency = partner.env.company.currency_id
        open_lines = lines.filtered(lambda l: not l.reconciled)
        credits = open_lines.filtered(lambda l: l.amount_residual < 0)
        debits = open_lines.filtered(
            lambda l: l.amount_residual > 0 and self._es_factura_real(l.move_id))
        if invoices is not None:
            debits = debits.filtered(lambda l: l.move_id in invoices)
        if not credits or not debits:
            return dict(empty, loose=-sum(credits.mapped("amount_residual")))
        online = self._online_net(partner, lines, family)
        loose = -sum(credits.mapped("amount_residual"))
        ajc = sum(open_lines.filtered(
            lambda l: l.amount_residual > 0 and l.move_id.move_type == "out_invoice"
            and l.move_id.journal_id.code == AJC_JOURNAL_CODE).mapped("amount_residual"))
        cap = max(0.0, loose - max(online + ajc, 0.0))
        orders = debits.move_id.invoice_line_ids.sale_line_ids.order_id
        online_payments = self._online_payment_ids(credits.move_id.origin_payment_id.ids)
        eligible, excluded = [], []
        for line in credits.sorted(lambda l: (l.date, l.id)):
            why = self._motivo(line, partner, orders, online_payments, family)
            if why:
                excluded.append((line, why))
            else:
                eligible.append(line)
        result = dict(empty, loose=loose, online=online, ajc=ajc, cap=cap, excluded=excluded,
                      eligible=-sum(l.amount_residual for l in eligible))
        budget = min(cap, result["eligible"])
        left = {line: -line.amount_residual for line in eligible}
        pairs = []
        for debit in debits.sorted(lambda l: (l.date_maturity or l.date, l.date, l.id)):
            own = debit.move_id.invoice_line_ids.sale_line_ids.order_id
            due = debit.amount_residual
            ordered = sorted(eligible, key=lambda l: (
                l.move_id.origin_payment_id.distri_sale_order_id not in own
                or not l.move_id.origin_payment_id.distri_sale_order_id, l.date, l.id))
            for credit in ordered:
                if float_compare(budget, 0.0, precision_rounding=currency.rounding) <= 0 \
                        or float_compare(due, 0.0, precision_rounding=currency.rounding) <= 0:
                    break
                amount = currency.round(min(left[credit], due, budget))
                if float_is_zero(amount, precision_rounding=currency.rounding):
                    continue
                pairs.append((credit, debit, amount))
                left[credit] -= amount
                due -= amount
                budget -= amount
        result.update(pairs=pairs, applied=currency.round(sum(p[2] for p in pairs)))
        return result

    @api.model
    def _aplicar(self, plan, origen=""):
        """Runs the pairs of `plan`: a reconciliation per pair, nothing else.
        A pair that settles one of its lines is core's reconcile(); a pair
        that leaves both open (the cap) is one partial reconcile of exactly
        its amount. Each invoice paid gets a chatter line (`origen` names who
        applied it). Returns the amount applied."""
        Partial = self.env["account.partial.reconcile"].sudo()
        total, done = 0.0, {}
        for credit, debit, amount in plan["pairs"]:
            currency = debit.company_currency_id
            if credit.reconciled or debit.reconciled:
                continue
            rem_credit, rem_debit = -credit.amount_residual, debit.amount_residual
            amount = min(amount, rem_credit, rem_debit)
            if float_is_zero(amount, precision_rounding=currency.rounding):
                continue
            if float_compare(amount, min(rem_credit, rem_debit),
                             precision_rounding=currency.rounding) >= 0:
                (credit + debit).reconcile()
            else:
                if credit.currency_id != currency or debit.currency_id != currency:
                    continue
                partial = Partial.create({
                    "debit_move_id": debit.id, "credit_move_id": credit.id, "amount": amount,
                    "debit_amount_currency": amount, "credit_amount_currency": amount,
                })
                if any(partial.company_id.mapped("tax_exigibility")):
                    partial._create_tax_cash_basis_moves()
            # 19.0.1.129.121: «Pagada con saldo a favor» (models/saldo_a_favor.py)
            debit.matched_credit_ids.filtered(
                lambda p, c=credit: p.credit_move_id == c).write({"distri_saldo_a_favor": True})
            total += amount
            done.setdefault(debit.move_id, []).append((credit.move_id, amount))
        for invoice, items in done.items():
            applied = _money(sum(amount for _m, amount in items))
            invoice.with_user(SUPERUSER_ID).message_post(body=Markup(
                "<b>Saldo a favor aplicado</b>%s: %s del cliente pagan esta factura (%s). "
                "El saldo de la cuenta no cambia.") % (
                origen and Markup(" (%s)") % origen or "",
                applied,
                Markup(", ").join(Markup("%s %s") % (move.name, _money(amount))
                                  for move, amount in items)))
            # 19.0.1.129.121: the sale says it too, where staff look first
            for order in invoice.invoice_line_ids.sale_line_ids.order_id:
                order.with_user(SUPERUSER_ID).message_post(body=Markup(
                    "<b>Pagada con saldo a favor</b>: %s de la factura %s se pagaron con saldo "
                    "a favor que el cliente ya tenía. No es un cobro nuevo de esta venta.") % (
                    applied, invoice.name))
        return total

    # ------------------------------------------------------------ the alert

    @api.model
    def _candidatos(self):
        """Customers with loose credit AND an open real invoice (cheap, SQL):
        the only ones a plan can give something to. 19.0.1.129.97: by account
        family, i.e. by the commercial partner of the line's partner (a shop's
        credit and its customer's invoice make him a candidate)."""
        from .caja_v2 import debt_account_ids
        self.env["account.move.line"].flush_model()
        self.env["account.move"].flush_model()
        self.env["res.partner"].flush_model(["commercial_partner_id"])
        self.env.cr.execute("""
            SELECT p.commercial_partner_id
              FROM account_move_line l
              JOIN res_partner p ON p.id = l.partner_id
              JOIN account_move m ON m.id = l.move_id
              JOIN account_account a ON a.id = l.account_id
              JOIN account_journal j ON j.id = m.journal_id
             WHERE a.account_type = 'asset_receivable' AND l.parent_state = 'posted'
               AND NOT l.reconciled AND NOT (l.account_id = ANY(%s))
               AND p.commercial_partner_id IS NOT NULL
             GROUP BY p.commercial_partner_id
            HAVING bool_or(l.amount_residual < 0)
               AND bool_or(l.amount_residual > 0 AND m.move_type = 'out_invoice'
                           AND NOT (j.code = ANY(%s)))""",
                            [debt_account_ids(self.env) or [0], list(INTERNAL_JOURNALS)])
        return self.env["res.partner"].sudo().browse([row[0] for row in self.env.cr.fetchall()])

    @api.model
    def _pendientes_count(self):
        """How many customers `_pendientes` lists, for the /tablero banner. A
        plan reads every candidate's account, so the count is kept per
        database until anything it reads changes (new or rewritten entries,
        reconciliations, the Online history, a contact linked to a customer)."""
        self.env.flush_all()
        self.env.cr.execute("""
            SELECT (SELECT max(id) FROM account_move_line),
                   (SELECT max(write_date) FROM account_move),
                   (SELECT count(*) FROM account_partial_reconcile),
                   (SELECT max(id) FROM account_partial_reconcile),
                   (SELECT max(write_date) FROM distri_cuenta_movimiento),
                   (SELECT max(write_date) FROM res_partner)""")
        signature = self.env.cr.fetchone()
        key = self.env.cr.dbname
        cached = _COUNT_CACHE.get(key)
        if cached and cached[0] == signature:
            return cached[1]
        count = len(self._pendientes())
        _COUNT_CACHE[key] = (signature, count)
        return count

    @api.model
    def _pendientes(self):
        """[plan] of the customers whose eligible credit can pay a real invoice now."""
        plans = []
        for partner in self._candidatos():
            if partner.commercial_partner_id != partner:
                continue
            plan = self._plan(partner)
            if plan["pairs"]:
                plans.append(plan)
        return plans


class AccountMoveACuenta(models.Model):
    _inherit = "account.move"

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        if en_el_escritor() or self.env.context.get(NO_APLICAR) \
                or not venta_flexible_on(self.env):
            return posted
        ACuenta = self.env["distri.a.cuenta"]
        for move in posted.sudo().filtered(lambda m: m.move_type == "out_invoice"):
            if not ACuenta._es_factura_real(move):
                continue
            # never in the way of the invoice: a failure leaves the credit loose
            try:
                with self.env.cr.savepoint():
                    move._distri_aplicar_a_cuenta()
            except psycopg2.OperationalError:
                raise  # a concurrent update: the request is retried as a whole
            except Exception:  # noqa: BLE001
                _logger.exception("Aplicar a cuenta: %s quedó sin aplicar", move.name)
        return posted

    def _distri_aplicar_a_cuenta(self):
        """The customer's eligible loose credit goes to this real invoice."""
        self.ensure_one()
        ACuenta = self.env["distri.a.cuenta"]
        plan = ACuenta._plan(self.commercial_partner_id, invoices=self)
        if not plan["pairs"]:
            return 0.0
        return ACuenta._aplicar(plan)
