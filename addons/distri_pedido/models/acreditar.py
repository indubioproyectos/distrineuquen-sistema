"""Instant crediting of payment receipts (19.0.1.126.0).

Decision D11 «sin reporte no hay pago» is replaced (manager, 21/11/2026,
docs cobros/analisis-cobro-un-paso-2026-11-21.md): a receipt checked by the
staff credits the customer's account at once; the Mercado Pago report
becomes a later check.

Who credits («Acreditar comprobantes», `can_credit`): cajero, reparto,
administración contable, vendedores, gerencia and the system administrators. It is a check
over those groups, not a group of its own: nobody has to be added anywhere
and grupo_cobros is not needed. 19.0.1.129.139: the seller group does not
count for an external seller (res.users._distri_money_role). Who receives the receipt decides who may
credit it (`_distri_credit_flow`):

- «staff»: a receipt the staff uploaded themselves (/comprobantes/subir,
  a seller's WhatsApp number): anyone who may credit;
- «customer»: sent by the customer (WhatsApp, his order page, the chat): it
  never credits itself, it waits in «Para acreditar» for administración,
  gerencia or the admin (`can_approve`);
- «driver»: registered in the driver's flow (the photo of the driver app,
  linked to a stop of his route). Parameter PARAM_DRIVER_RULE:
  «inmediato» (default, manager 21/11/2026): credits by itself, in the
  driver's name, as soon as the photo is read (the background reading of
  the app photos), with every defense of the staff; what would need a
  person to confirm (an amount not read, read with doubt or different from
  the one he typed, an old date...) waits in «Para acreditar» for anyone
  who may credit. «rendicion»: never by itself, it waits for an approver,
  usually at the route settlement. «coincide»: by itself only when the
  amount the driver typed is the one read with high confidence, else it
  waits for an approver (`_distri_auto_credit_driver`).
  A user who is both driver and seller follows the driver rule for what he
  registers in the driver's flow and the seller rule elsewhere: the flow is
  decided by the receipt, never by the user's groups.

`action_credit` (the card, `distri.mp.collection` kind «verify») opens the
wizard `distri.mp.credit`; the upload screen calls `_distri_credit` directly.
Crediting:

- creates the payment in the «Mercado Pago» journal, dated on the receipt's
  day, with the memo of `_payment_memo`; an invoice of the Odoo Online
  history chosen on the card is paid the v125 way (unreconciled payment,
  `distri_history_invoice_id`, the number in the memo, never oldest first);
  a lab invoice is reconciled first; «a cuenta» goes oldest first;
- sets the card «confirmed» with `credited_by_id`, `credited_at` and
  `audit_state` «pendiente»; the receipt is «matched» to it, so no transfer
  takes it by amount and the report ties to the card instead;
- fulfils the customer's pending receipts like a confirmation does.

Defenses, before anything is written (`_distri_credit_review`): errors stop
it, warnings need the person to confirm them («¿Acreditar igual?»):

- errors: the operation already credited (or authorized) on another card,
  the same image on another receipt, a repeated receipt, a transfer already
  in the report, a destination that is not the own account, a receipt older
  than yesterday credited by someone who is not an approver;
- warnings: an amount not read, read with doubt or different from the one
  typed; the receipt older than yesterday (approvers); a manual payment in
  «Banco» that may be the same transfer; the customer left with a credit
  balance above PARAM_CREDIT_WARNING (default $ 100.000, no cap).

The report (`_match_hand_verified`): a new income ties to a credited card
(no new payment, `audit_state` «verificado») by the exact operation (the
D10 machinery, `_tie_hand_verified`), then by the operation with one OCR
slip and the same amount, then the same amount and the receipt's time
within RECEIPT_TIME_CLOSE (and the payer's CUIT when both were read), then
the same amount, the customer of the payer's known CUIT and the same day
when the candidate is unique, then (19.0.1.129.100, «bank») the same
amount on an income with no other customer or payer dated up to 24 hours
before the credit (3 days when it names the same customer), only when the
income and the card are each other's only candidate (`_distri_bank_unique`).
A tie between several goes to «Revisar»
(proposal «credited») and confirming it is refused until a person ties it
(«Es un comprobante acreditado») or says it is another payment. The v124
guard (`_bank_twin_payments`) looks only at manual payments outside the
«Mercado Pago» journal, and an income tied here is confirmed before any
confirmation runs: the two never tie the same income.

The audit of every credited receipt against the report is v129 (owner, 22/11/2026).

19.0.1.129.119 (owner, 14/12/2026, «acreditar siempre»): every receipt the
staff uploads is credited at once and lowers the balance. What does not add
up no longer stops it: the warnings above (an old date, an amount not read
or doubtful, a twin to check, a customer left in favor...) and the
«older than yesterday» error of who is not an approver become the card's
`credit_mark`, a review mark with its reasons, shown on the board and
listed in «Acreditados con marca» (sin verificar contra el reporte). Only the
errors that keep a payment from being registered twice or for what is not
ours still stop it: the operation already credited or authorized, the same
image or receipt already linked or registered, a transfer already in the
report, another destination account, no customer or the generic one, no
amount. The board wizard and «Cobrar» still show the warnings before
crediting (a person is there); the marks are written the same.
"""
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .cobros import (
    AMOUNT_TOLERANCE, BANK_TWIN_DAYS, RECEIPT_TIME_CLOSE, _check_cobros, digits, local_day,
    local_when, operation_close, operation_key, own_account,
)
from .ocr_comprobante import CONFIDENCE_HIGH, CONFIDENCE_LOW, ocr_deadline, ocr_seconds
from .reparto import _money
from .reparto_cliente import today_ar

_logger = logging.getLogger(__name__)

# «Acreditar comprobantes»: who credits a receipt the staff uploaded
CREDIT_GROUPS = (
    "distri_pedido.grupo_cajero",
    "distri_pedido.grupo_reparto",
    "distri_pedido.grupo_administracion",
    "distri_pedido.grupo_vendedor",
    "distri_pedido.grupo_gerencia",
    "base.group_system",
)
# who approves the receipts the customer sent (and the drivers', «rendicion»)
APPROVE_GROUPS = (
    "distri_pedido.grupo_administracion",
    "distri_pedido.grupo_gerencia",
    "base.group_system",
)
PARAM_CREDIT_WARNING = "distri_pedido.acreditar_aviso_saldo_a_favor"
DEFAULT_CREDIT_WARNING = 100000.0
PARAM_DRIVER_RULE = "distri_pedido.acreditar_repartidor"
DRIVER_RULES = ("inmediato", "rendicion", "coincide")
DEFAULT_DRIVER_RULE = "inmediato"

AUDIT_STATES = [
    ("pendiente", "A verificar con MP"),
    ("verificado", "Verificado con MP"),
    ("diferencia", "Diferencia con MP"),
    ("sin_transferencia", "Sin transferencia en MP"),
    ("revertido", "Revertido en MP"),
    ("anulado", "Anulado"),
]

CREDIT_REMINDER = "Se acredita en el momento: revisá importe, cliente y que el comprobante sea real."
CREDIT_NOTICE = (
    "Atención: cambió la carga de comprobantes. Desde ahora, cada comprobante que acreditás baja "
    "el saldo del cliente en el momento. El control con Mercado Pago se hace después. Antes de "
    "acreditar, revisá bien el importe, el cliente y que el comprobante sea real.")
CREDIT_DENIED = "Tu usuario no acredita comprobantes."
APPROVE_DENIED = {
    "customer": "Este comprobante lo mandó el cliente: lo acreditan administración, gerencia o el "
                "admin.",
    "driver": "Este comprobante lo registró el repartidor en su reparto y la regla vigente "
              "(«rendicion» o «coincide») pide que lo acrediten administración, gerencia o el "
              "admin, en la rendición.",
    # 19.0.1.126.1: uploaded with «No está en el sistema»
    "unknown": "Este comprobante se subió sin cliente («No está en el sistema»): lo asignan y lo "
               "acreditan administración, gerencia o el admin.",
}
# 19.0.1.129.119: a date read this long before the arrival is a misreading
READ_DATE_MAX_BEFORE = timedelta(days=7)
# 19.0.1.129.119: the review marks written without a warning text
FAVOR_MARK = "El cliente queda con %s a favor"
CUIT_MARK = "El CUIT de quien pagó es de otro cliente (%s): se acreditó al elegido"
TIE_NOTE = "Puede ser el comprobante acreditado %s (%s): vinculalo o, si es otro pago, " \
           "confirmalo como otro pago."
# 19.0.1.129.0: «same customer and amount (±$1) within ±2 days»
NEAR_DAYS = 2
# 19.0.1.129.100: «bank», a transfer of the report with no payer that says
# otherwise (bank «cvu» transfers carry no name, no CUIT and another
# operation id). The receipt is credited after the transfer is made (minutes
# to the next morning): the income is dated up to BANK_BEFORE before the
# credit, a little after it at most (BANK_AFTER, the report clock and the
# upload rarely differ by more), BANK_BEFORE_CUSTOMER when the report already
# names the same customer. Tied only when the pair is unique both ways.
BANK_BEFORE = timedelta(hours=24)
BANK_BEFORE_CUSTOMER = timedelta(days=3)
BANK_AFTER = timedelta(minutes=15)
LEVEL_LABELS = {
    "operation": "mismo número de operación",
    "operation_close": "número de operación con un dígito distinto y mismo importe",
    "time": "mismo importe y hora del comprobante",
    "customer": "mismo importe, cliente y día",
    "bank": "mismo importe, única transferencia sin otro cliente en las 24 horas antes de "
            "acreditarlo (3 días si el reporte trae el mismo cliente)",
    "near": "mismo cliente e importe con hasta dos días de diferencia",
}
# the cascade of the report against the credited cards (operation first)
CREDITED_LEVELS = ("operation", "operation_close", "time", "customer", "bank", "near")


def _in_groups(user, groups):
    # 19.0.1.129.139: the seller group does not count for an external seller
    # (res.users._distri_money_role): he neither credits nor collects
    return bool(user) and not user.share and user._distri_money_role(groups)


def can_credit(user):
    """«Acreditar comprobantes»: may credit a receipt the staff uploaded."""
    return bool(user) and (user._is_superuser() or _in_groups(user, CREDIT_GROUPS))


def can_approve(user):
    """May credit the receipts the customer sent and the drivers'."""
    return bool(user) and (user._is_superuser() or _in_groups(user, APPROVE_GROUPS))


def credit_warning_threshold(env):
    value = env["ir.config_parameter"].sudo().get_param(PARAM_CREDIT_WARNING)
    try:
        return float(value) if value not in (None, False, "") else DEFAULT_CREDIT_WARNING
    except ValueError:
        return DEFAULT_CREDIT_WARNING


def driver_rule(env):
    value = (env["ir.config_parameter"].sudo().get_param(PARAM_DRIVER_RULE) or "").strip()
    return value if value in DRIVER_RULES else DEFAULT_DRIVER_RULE


class CreditWarning(UserError):
    """The crediting needs the person to confirm `warnings` first."""

    def __init__(self, warnings):
        super().__init__("\n".join(warnings))
        self.warnings = list(warnings)


class Warn(str):
    """19.0.1.129.119: a warning of `_distri_credit_review` that carries the
    short reason it leaves as the card's review mark (`mark`). A plain str
    warning added by another module is its own mark."""

    def __new__(cls, text, mark=None):
        obj = super().__new__(cls, text)
        obj.mark = mark or text
        return obj


def mark_of(warning):
    return getattr(warning, "mark", None) or str(warning)


class DistriMpCollectionCredit(models.Model):
    _inherit = "distri.mp.collection"

    credited_by_id = fields.Many2one("res.users", string="Acreditó", readonly=True, copy=False)
    credited_at = fields.Datetime(string="Acreditado el", readonly=True, copy=False)
    audit_state = fields.Selection(
        AUDIT_STATES, string="Control con MP", readonly=True, copy=False,
        help="El control del comprobante acreditado contra el reporte de Mercado Pago. «A "
             "verificar» hasta que el reporte trae la transferencia.")
    credit_flow = fields.Selection(
        [("staff", "Subido por el personal"), ("customer", "Enviado por el cliente"),
         ("driver", "Registrado por el repartidor")],
        string="Origen del comprobante", compute="_compute_credit_flags")
    can_credit = fields.Boolean(string="Puede acreditar", compute="_compute_credit_flags")
    credit_reminder = fields.Char(compute="_compute_credit_flags")
    credited_label = fields.Char(string="Acreditación", compute="_compute_credit_flags")
    credited_candidate_count = fields.Integer(
        string="Acreditados posibles", compute="_compute_credited_candidate_count")
    # 19.0.1.129.119 (owner, 14/12/2026): credited anyway, to review later
    credit_mark = fields.Text(
        string="Marcado para revisar", readonly=True, copy=False,
        help="Se acreditó igual, pero algo no cerraba al acreditarlo (fecha vieja, importe a "
             "verificar, cliente en duda, cliente a favor...). Cada línea es un motivo. El "
             "reporte de Mercado Pago lo confirma o lo corrige.")

    # ------------------------------------------------------------ flags

    @api.depends("kind", "state", "receipt_id")
    @api.depends_context("uid")
    def _compute_credit_flags(self):
        user = self.env.user
        for card in self:
            flow = card._distri_credit_flow() if card.kind == "verify" else False
            card.credit_flow = flow
            card.credit_reminder = CREDIT_REMINDER
            card.can_credit = card._distri_user_can_credit(user)
            sudo = card.sudo()
            card.credited_label = (
                "Acreditado por %s el %s" % (sudo.credited_by_id.name or "",
                                             local_when(sudo.credited_at))
                if card.kind == "verify" and sudo.credited_at else False)

    @api.depends("kind", "state", "amount", "source_id", "date")
    def _compute_credited_candidate_count(self):
        for card in self:
            card.credited_candidate_count = len(card._credited_candidates()) \
                if card.kind == "income" and card.state == "draft" else 0

    def _distri_user_can_credit(self, user):
        """`user` may credit this draft «verify» card (by its flow)."""
        self.ensure_one()
        card = self.sudo()
        if card.kind != "verify" or card.state != "draft" or not card.receipt_id:
            return False
        flow = card._distri_credit_flow()
        approver_only = flow == "customer" or (
            flow == "driver" and driver_rule(self.env) != "inmediato") \
            or card._distri_unknown_sender()
        return can_approve(user) if approver_only else can_credit(user)

    def _distri_unknown_sender(self):
        """19.0.1.126.1: the receipt was uploaded with «No está en el
        sistema» (who sent it, typed): an assignment, so only the approvers
        credit it."""
        self.ensure_one()
        receipt = self.sudo().receipt_id
        return bool(receipt and receipt.distri_sender_note)

    def _distri_credit_flow(self):
        """«staff», «customer» or «driver»: decided by how the receipt
        arrived, never by the user's groups (a seller who also drives follows
        the driver rule only for what he registers in the driver's flow)."""
        self.ensure_one()
        receipt = self.sudo().receipt_id
        if receipt.distri_from_app or receipt.distri_app_stop_id:
            return "driver"
        if receipt.distri_forwarded_by_id:
            return "staff"
        return "customer"

    # ------------------------------------------------------------ review

    def _distri_credit_day(self):
        """The receipt's day: the date read on it, else when it arrived.
        19.0.1.129.119 (owner, 14/12/2026): the date read is not trusted when
        it is more than READ_DATE_MAX_BEFORE before the arrival or after it,
        or when the reading was doubtful (the amount not read or read with
        doubt): the arrival then (Pollomanía read 05/03 for 05/12, Castillo
        01/12 for 11/12, both uploaded within the minute)."""
        self.ensure_one()
        receipt = self.sudo().receipt_id
        arrived = local_day(receipt.timestamp or self.date)
        read = local_day(receipt.distri_receipt_date)
        if read and arrived and (
                read < arrived - READ_DATE_MAX_BEFORE or read > arrived + timedelta(days=1)
                or receipt.distri_amount_confidence in (CONFIDENCE_LOW, "none")):
            read = False
        return read or arrived or today_ar()

    def _distri_credited_pool(self):
        """Credited cards still waiting for their transfer."""
        return self.sudo().search([
            ("kind", "=", "verify"), ("state", "=", "confirmed"), ("income_id", "=", False),
            ("credited_at", "!=", False), ("payment_id", "!=", False)])

    def _distri_report_incomes(self, amount=None, partner=None):
        """(sure, maybe): the incomes already loaded that are this receipt's
        transfer (same or close operation, or same amount within 2 minutes of
        the receipt's time), and the ones that may be (same amount, customer
        and day)."""
        self.ensure_one()
        card = self.sudo()
        Collection = self.sudo().browse()
        receipt = card.receipt_id
        operation = digits(card.operation or receipt.distri_operation)
        amount = amount or card.amount
        if not amount:
            return Collection, Collection
        near = self.sudo().search([("kind", "=", "income"),
                                   ("amount", ">=", amount - AMOUNT_TOLERANCE),
                                   ("amount", "<=", amount + AMOUNT_TOLERANCE)])
        sure = Collection
        if operation:
            sure |= self.sudo().search([("kind", "=", "income"), "|",
                                        ("source_id", "=", operation),
                                        ("bank_transfer_id", "=", operation)])
            sure |= near.filtered(lambda c: operation_close(operation, c.source_id)
                                  or operation_close(operation, c.bank_transfer_id))
        read = receipt.distri_receipt_date
        if read:
            sure |= near.filtered(lambda c: c.date and abs(c.date - read) <= RECEIPT_TIME_CLOSE
                                  and not (operation and not (
                                      operation_close(operation, c.source_id)
                                      or operation_close(operation, c.bank_transfer_id))))
        partner = (partner or card.partner_id).commercial_partner_id
        day = card._distri_credit_day()
        maybe = near.filtered(
            lambda c: c not in sure and c.state in ("draft", "confirmed")
            and c.date_day == day and partner
            and c.partner_id.commercial_partner_id == partner)
        return sure, maybe

    def _distri_credit_review(self, partner, amount, driver_auto=False):
        """(errors, warnings) of crediting this card to `partner` for
        `amount` (see the module docstring). `driver_auto`: the «coincide»
        rule crediting a driver's receipt by itself, in his name; it
        replaces the approver's check, the rest applies."""
        self.ensure_one()
        user = self.env.user
        card = self.sudo()
        errors, warnings = [], []
        if card.kind != "verify" or card.state != "draft":
            return ["%s no es un comprobante pendiente de acreditar." % card.name], []
        receipt = card.receipt_id
        if not receipt:
            return ["%s no tiene el comprobante." % card.name], []
        flow = card._distri_credit_flow()
        rule = driver_rule(self.env)
        if driver_auto:
            if flow != "driver" or rule not in ("inmediato", "coincide"):
                return ["Solo un comprobante del repartidor se acredita solo, con la regla "
                        "«inmediato» o «coincide»."], []
        elif card._distri_unknown_sender():
            if not can_approve(user):
                return [APPROVE_DENIED["unknown"]], []
        elif flow == "customer" or (flow == "driver" and rule != "inmediato"):
            if not can_approve(user):
                return [APPROVE_DENIED[flow]], []
        elif not can_credit(user):
            return [CREDIT_DENIED], []
        if receipt.distri_receipt_state != "pending":
            state = dict(receipt._fields["distri_receipt_state"].selection).get(
                receipt.distri_receipt_state, receipt.distri_receipt_state or "")
            return ["El comprobante está «%s»: no se acredita." % state], []
        if card.conflict_note:
            # 19.0.1.129.119 (owner, 14/12): credited to the chosen customer, marked
            warnings.append(Warn(
                "%s: revisá de qué cliente es antes de acreditarlo." % card.conflict_note,
                "Cliente en duda: %s" % card.conflict_note))
        partner = partner.commercial_partner_id if partner else partner
        if not partner:
            errors.append("Elegí el cliente.")
        elif partner.distri_generic_partner:
            errors.append("Elegí un cliente con cuenta corriente: el genérico no lleva saldo.")
        if not amount or amount <= 0:
            errors.append("Escribí el importe del comprobante.")
        if receipt._distri_other_account(own_account(self.env)):
            errors.append("El comprobante es una transferencia a otra cuenta (%s), no a la de la "
                          "empresa: no se acredita." % (receipt._distri_destination_label() or ""))
        operation = operation_key(card.operation or receipt.distri_operation)
        if operation:
            twin = self.sudo().search([
                ("kind", "=", "verify"), ("state", "in", ("confirmed", "authorized")),
                ("id", "!=", card.id), ("operation", "!=", False)]).filtered(
                lambda c: c.operation == operation or (
                    operation_close(operation, c.operation) and amount
                    and abs(c.amount - amount) <= AMOUNT_TOLERANCE))[:1]
            if twin:
                errors.append("La operación %s ya se %s con otro comprobante (%s): es un "
                              "comprobante repetido." % (
                                  operation, "acreditó" if twin.state == "confirmed"
                                  else "autorizó a mano", twin.name))
        same_image = receipt._distri_same_image()
        if same_image:
            errors.append("La misma imagen ya está cargada en otro comprobante (%s, %s): no se "
                          "acredita dos veces." % (
                              local_when(same_image.timestamp), same_image._distri_upload_label()))
        repeated = receipt._distri_twins().filtered(
            lambda m: m.distri_receipt_state in ("matched", "registered"))
        if repeated:
            errors.append("Es el mismo comprobante que otro ya %s (%s): no se acredita dos "
                          "veces." % ("registrado" if repeated[:1].distri_receipt_state ==
                                      "registered" else "vinculado", local_when(
                                          repeated[:1].timestamp)))
        if amount and amount > 0:
            sure, maybe = card._distri_report_incomes(amount, partner)
            for income in sure[:1]:
                errors.append(
                    "La transferencia ya está en el reporte de Mercado Pago (%s, %s): %s." % (
                        income.name, dict(income._fields["state"].selection).get(income.state),
                        "ya está registrada" if income.state == "confirmed"
                        else "trabajala desde esa tarjeta"))
            for income in maybe[:1]:
                warnings.append(Warn(
                    "El reporte de Mercado Pago ya trae una transferencia de %s de este cliente "
                    "ese día (%s, %s): puede ser la misma." % (
                        _money(income.amount), income.name,
                        dict(income._fields["state"].selection).get(income.state)),
                    "Puede ser la transferencia %s del reporte (mismo cliente, importe y día)"
                    % income.name))
        day = card._distri_credit_day()
        today = today_ar()
        if day < today - timedelta(days=1):
            # 19.0.1.129.119 (owner, 14/12): never an error any more, for
            # anyone who credits: credited and marked
            arrived = local_day(receipt.timestamp or card.date) or today
            warnings.append(Warn(
                "El comprobante es del %s, más viejo que ayer." % day.strftime("%d/%m/%Y"),
                "Comprobante del %s, subido el %s" % (day.strftime("%d/%m"),
                                                     arrived.strftime("%d/%m"))))
        elif day > today:
            warnings.append(Warn(
                "La fecha leída en el comprobante (%s) es posterior a hoy." % (
                    day.strftime("%d/%m/%Y")),
                "Fecha leída posterior a hoy (%s)" % day.strftime("%d/%m")))
        if amount and amount > 0:
            warnings += card._distri_amount_warnings(amount)
        if partner and not partner.distri_generic_partner and amount and amount > 0:
            bank_twins = card._distri_bank_twin_warnings(partner, amount)
            if bank_twins and (driver_auto or not can_approve(user)):
                # 19.0.1.129.119 (owner, 16/12): a payment registered by hand
                # in «Banco» that may be this transfer still blocks who is not
                # an approver (double credit); an approver credits it marked
                errors += ["%s Lo acreditan administración, gerencia o el admin." % w
                           for w in bank_twins]
            else:
                warnings += bank_twins
            balance = partner.sudo()._distri_statement()["balance"]
            after = balance - amount
            if after < -credit_warning_threshold(self.env) - AMOUNT_TOLERANCE:
                warnings.append(Warn(
                    "El cliente va a quedar con %s a favor. ¿Acreditar igual?" % _money(-after),
                    FAVOR_MARK % _money(-after)))
        return errors, warnings

    def _distri_credit_marks(self, partner, amount, warnings):
        """19.0.1.129.119: the review marks of crediting `amount` to
        `partner`: one per warning (its short reason), plus what is marked
        without being asked: any balance left in favor (the question is only
        above PARAM_CREDIT_WARNING) and a payer's CUIT known for another
        customer (the uploader's choice wins, marked)."""
        self.ensure_one()
        marks = []
        for warning in warnings:
            mark = mark_of(warning)
            if mark not in marks:
                marks.append(mark)
        card = self.sudo()
        partner = partner.commercial_partner_id.sudo()
        balance = partner._distri_statement()["balance"]
        after = balance - amount
        favor = FAVOR_MARK % _money(-after)
        if after < -AMOUNT_TOLERANCE and favor not in marks:
            marks.append(favor)
        cuit = card.payer_cuit or card.receipt_id.distri_payer_cuit
        if cuit:
            by_cuit = self.env["res.partner"].sudo()._distri_partners_by_cuit(cuit)
            if by_cuit and partner not in by_cuit:
                marks.append(CUIT_MARK % ", ".join(by_cuit[:3].mapped("name")))
        return marks

    def _distri_amount_issue(self, amount):
        """(kind, read, typed) of «cargado contra leído» for `amount`: kind
        «unread», «differs», «doubtful», «typed» or "" (nothing to confirm)."""
        self.ensure_one()
        receipt = self.sudo().receipt_id
        read = receipt.distri_read_amount
        typed = receipt.distri_amount_typed
        if not read:
            if receipt.distri_amount_confidence != "manual" or \
                    abs((receipt.distri_amount or 0.0) - amount) > AMOUNT_TOLERANCE:
                return "unread", read, typed
        elif abs(read - amount) > AMOUNT_TOLERANCE:
            return "differs", read, typed
        elif receipt.distri_amount_confidence == CONFIDENCE_LOW:
            return "doubtful", read, typed
        if typed and abs(typed - amount) > AMOUNT_TOLERANCE:
            return "typed", read, typed
        return "", read, typed

    def _distri_amount_warnings(self, amount):
        """«Cargado contra leído»: an amount nobody read, read with doubt or
        different from the one read or typed is confirmed by the person."""
        kind, read, typed = self._distri_amount_issue(amount)
        if kind == "unread":
            return [Warn("No se pudo leer el importe del comprobante: confirmá que %s es el "
                         "importe que figura." % _money(amount),
                         "Importe a verificar: no se leyó del comprobante (se acreditó %s)" % (
                             _money(amount)))]
        if kind == "differs":
            return [Warn("El importe a acreditar (%s) no es el leído en el comprobante (%s): "
                         "confirmalo mirando la foto." % (_money(amount), _money(read)),
                         "Importe a verificar: se acreditó %s y se leyó %s" % (
                             _money(amount), _money(read)))]
        if kind == "doubtful":
            return [Warn("El importe leído (%s) es dudoso: confirmalo mirando la foto." % (
                _money(read)), "Importe a verificar: lectura dudosa (%s)" % _money(read))]
        if kind == "typed":
            return [Warn("Quien subió el comprobante cargó %s y se acredita %s: confirmalo "
                         "mirando la foto." % (_money(typed), _money(amount)),
                         "Importe a verificar: cargado %s, se acreditó %s" % (
                             _money(typed), _money(amount)))]
        return []

    def _distri_amount_question(self, amount, partner):
        """19.0.1.129.100: the one question of the upload screen when only
        the amount stops the credit («¿Confirmás $ X para <cliente>?»)."""
        kind, read, typed = self._distri_amount_issue(amount)
        if not kind:
            return ""
        lead = {
            "unread": "No pude leer el importe del comprobante.",
            "differs": "El importe que cargaste (%s) no es el que leí en el comprobante (%s)." % (
                _money(amount), _money(read)),
            "doubtful": "No estoy seguro del importe que leí en el comprobante (%s)." % (
                _money(read)),
            "typed": "Cargaste %s y se acredita %s." % (_money(typed), _money(amount)),
        }[kind]
        name = partner.commercial_partner_id.name if partner else ""
        return "%s ¿Confirmás %s para %s?" % (lead, _money(amount), name)

    def _distri_bank_twin_warnings(self, partner, amount):
        """A payment registered by hand in a bank journal (v124) that may be
        this same transfer."""
        self.ensure_one()
        record = self.sudo()
        day = record._distri_credit_day()
        mp_journal = self.env["account.journal"]._distri_mp_journal(record.company_id)
        payments = self.env["account.payment"].sudo().search([
            ("company_id", "=", record.company_id.id), ("payment_type", "=", "inbound"),
            ("partner_type", "=", "customer"), ("state", "in", ("in_process", "paid")),
            ("journal_id.type", "=", "bank"),
            ("journal_id", "not in", (mp_journal | self.env["account.journal"]
                                      ._distri_supplier_journal(record.company_id)).ids),
            ("partner_id", "child_of", partner.id),
            ("amount", ">=", amount - AMOUNT_TOLERANCE), ("amount", "<=", amount + AMOUNT_TOLERANCE),
            ("date", ">=", day - timedelta(days=BANK_TWIN_DAYS)),
            ("date", "<=", day + timedelta(days=BANK_TWIN_DAYS))])
        if payments:
            payments -= self.with_context(active_test=False).sudo().search(
                [("payment_id", "in", payments.ids)]).payment_id
        return [Warn("Ya hay un pago cargado a mano en %s por %s (%s del %s): puede ser esta "
                     "misma transferencia." % (p.journal_id.name, _money(p.amount), p.name,
                                               p.date.strftime("%d/%m/%Y")),
                     "Puede estar cargado a mano: %s en %s" % (p.name, p.journal_id.name))
                for p in payments[:2]]

    # ------------------------------------------------------------ credit

    def action_credit(self):
        """«Acreditar» on the board: the wizard with the amount, the customer
        and the warnings."""
        self.ensure_one()
        if not self.can_credit:
            flow = self._distri_credit_flow()
            raise AccessError(APPROVE_DENIED.get(flow, CREDIT_DENIED))
        return self.env["distri.mp.credit"]._open(self)

    def _distri_credit(self, partner, amount, confirmed=False, driver_auto=False,
                       confirmed_amount=False):
        """Credits this «verify» card (see the module docstring). Raises
        UserError on an error. 19.0.1.129.119 (owner, 14/12/2026): the
        warnings never stop it any more, they are the card's `credit_mark`
        («acreditar siempre»); `confirmed` / `confirmed_amount` only say a
        person already saw them (the screens that still ask: the board
        wizard, «Cobrar»). Returns the payment."""
        self.ensure_one()
        # one crediting at a time per card, and per operation number
        self.env.cr.execute("SELECT id FROM distri_mp_collection WHERE id = %s FOR UPDATE",
                            [self.id])
        self.invalidate_recordset()
        card = self.sudo()
        operation = operation_key(card.operation or card.receipt_id.distri_operation)
        if operation:
            self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                                ["distri_credit_op:%s" % operation])
        errors, warnings = self._distri_credit_review(partner, amount, driver_auto=driver_auto)
        if errors:
            raise UserError("\n".join(errors))
        # 19.0.1.129.119: what does not add up is credited and marked
        marks = card._distri_credit_marks(partner, amount, warnings)
        user = self.env.user
        receipt = card.receipt_id
        partner = partner.commercial_partner_id.sudo()
        # the receipt and the card say what the person checked
        receipt_vals = {}
        if receipt.distri_partner_id.commercial_partner_id != partner:
            receipt_vals.update(distri_partner_id=partner.id,
                                distri_partner_source="Elegido por %s al acreditarlo" % user.name)
        if abs((receipt.distri_amount or 0.0) - amount) > 0.004:
            receipt_vals.update(distri_amount=amount, distri_amount_confidence="manual")
        if receipt_vals:
            receipt.with_context(distri_receipt_matching=True).write(receipt_vals)
        card_vals = {"amount": amount}
        if card.partner_id.commercial_partner_id != partner:
            card_vals.update(partner_id=partner.id, proposal="manual",
                             proposal_note="Elegido por %s al acreditarlo" % user.name)
        card.write(card_vals)
        day = min(card._distri_credit_day(), today_ar())
        history = card.pay_invoice_id
        journal = self.env["account.journal"]._distri_mp_journal(card.company_id)
        payment = self.env["account.payment"].sudo().create({
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": partner.id,
            "amount": amount,
            "journal_id": journal.id,
            "date": day,
            "memo": card.with_context(distri_crediting=True)._payment_memo(),
            "company_id": card.company_id.id,
            "distri_history_invoice_id": history.id or False,
        })
        payment.action_post()
        if not history:
            # 19.0.1.125.0: an Online invoice stays unreconciled (the id link
            # clears its red); a lab invoice first, then oldest first
            card._reconcile_chosen_invoice(payment)
            self.env["distri.route"].sudo()._apply_oldest_first(payment, partner)
        promises = self.env["distri.promised.transfer"].sudo()._distri_fulfil_for(
            partner, card.date, amount, card)
        now = fields.Datetime.now()
        card.write({
            "state": "confirmed",
            "payment_id": payment.id,
            "confirmed_by_id": user.id,
            "confirmed_at": now,
            "credited_by_id": user.id,
            "credited_at": now,
            "audit_state": "pendiente",
            "credit_mark": "\n".join(marks) or False,
            "fulfilled_promise_ids": [(6, 0, promises.ids)],
            "report_review": False,
        })
        # 19.0.1.129.0: the unique index of credited operations
        # (models/auditoria.py) decides here between two concurrent credits
        card.flush_recordset()
        # the receipt waits no more: no transfer takes it by amount, the
        # report ties to this card (`_match_hand_verified`)
        receipt.with_context(distri_receipt_matching=True).write({
            "distri_receipt_state": "matched", "distri_collection_id": card.id})
        self.env["distri.promised.transfer"].sudo()._distri_resolve_from_receipt(receipt)
        text = "Acreditado por %s: pago %s de %s a %s (%s).%s" % (
            user.name, payment.name, _money(amount), partner.name,
            card.pay_invoice_label or "a cuenta",
            (" Marcado para revisar: %s." % "; ".join(marks)) if marks else "")
        card.message_post(body=text)
        partner.message_post(body=Markup("Comprobante acreditado: <b>%s</b> por %s (%s).") % (
            _money(amount), user.name, card.name))
        _logger.info("Receipt card %s credited by %s: payment %s of %s to partner %s",
                     card.id, user.login, payment.id, amount, partner.id)
        return payment

    # ------------------------------------------------------------ undo

    def action_undo(self):
        """A credited card undone goes back to «Para acreditar»: its
        payment is cancelled by the D10 path; the credit marks go."""
        credited = self.sudo().filtered(
            lambda c: c.kind == "verify" and c.state == "confirmed" and c.credited_at)
        result = super().action_undo()
        for card in credited.filtered(lambda c: c.state == "draft"):
            card.write({"credited_by_id": False, "credited_at": False, "audit_state": False,
                        "credit_mark": False})
        return result

    # ------------------------------------------------------------ report matching

    def _tie_hand_verified(self, card):
        """The exact operation (D10): a credited card of the same amount is
        «verificado». 19.0.1.129.119 (owner, 14/12/2026): a credited card of
        another amount takes the report's first (`_distri_fix_credited_amount`:
        the OCR misreads amounts, 54.900 for 55.000)."""
        sudo_card = card.sudo()
        if sudo_card.credited_at and self.kind == "income" and self.state == "draft" \
                and self.currency_id.compare_amounts(self.amount, sudo_card.amount) != 0:
            sudo_card._distri_fix_credited_amount(self)
        result = super()._tie_hand_verified(card)
        if card.sudo().credited_at and self.state == "confirmed":
            card.sudo().audit_state = "verificado"
        return result

    def _distri_fix_credited_amount(self, income):
        """This credited card's payment, its amount and its receipt's take
        the amount of `income`, the same operation in the report. Done on the
        same payment (draft, new amount, posted again with its number, then
        applied again); a note on the card, the income and the customer.
        Returns True when corrected; on any problem nothing changes and the
        income waits in «Revisar» as before."""
        self.ensure_one()
        card = self.sudo()
        payment = card.payment_id
        new = income.amount
        old = card.amount
        if not (payment and new > 0 and card.audit_state == "pendiente"
                and payment.state in ("in_process", "paid")):
            return False
        partner = card.partner_id.commercial_partner_id
        name = payment.name
        try:
            with self.env.cr.savepoint():
                payment.action_draft()
                payment.amount = new
                payment.with_context(distri_caja_no_instant=True).action_post()
                if payment.state not in ("in_process", "paid") or payment.name != name:
                    raise UserError("payment %s did not post again with its number" % name)
                if not card.pay_invoice_id:
                    card._reconcile_chosen_invoice(payment)
                    self.env["distri.route"].sudo()._apply_oldest_first(payment, partner)
                card.write({"amount": new})
                card.receipt_id.with_context(distri_receipt_matching=True).write(
                    {"distri_amount": new, "distri_amount_confidence": "manual"})
        except Exception:
            _logger.exception("Credited card %s: amount not corrected with income %s",
                              card.id, income.id)
            return False
        note = "Importe corregido con el reporte de Mercado Pago (%s, misma operación): se " \
               "había acreditado %s y Mercado Pago informa %s. El pago %s quedó en %s." % (
                   income.name, _money(old), _money(new), name, _money(new))
        card.message_post(body=note)
        income.sudo().message_post(body=note)
        partner.message_post(body=note)
        payment.message_post(body=note)
        _logger.info("Credited card %s: payment %s corrected from %s to %s by income %s",
                     card.id, payment.id, old, new, income.id)
        return True

    def _match_hand_verified(self):
        """After the exact operation (D10), the cascade of the module
        docstring against the credited cards."""
        tied = super()._match_hand_verified()
        rest = self.filtered(lambda c: c.kind == "income" and c.state == "draft"
                             and c.proposal not in ("verified", "authorized", "credited")) - tied
        return tied | rest._match_credited()

    def _credited_match_level(self, card, level):
        """This income is `card`'s transfer by the rule of `level`."""
        self.ensure_one()
        card = card.sudo()
        numbers = [n for n in (self.source_id, self.bank_transfer_id) if n]
        operation = digits(card.operation)
        same = abs(card.amount - self.amount) <= AMOUNT_TOLERANCE
        close = bool(operation) and any(operation_close(operation, n) for n in numbers)
        if level == "operation":
            return bool(operation) and operation in numbers
        if level == "operation_close":
            return close and same
        if level == "bank":
            return same and self._distri_bank_fits(card, close)
        if not same or (operation and not close):
            # its operation number says it is another transfer
            return False
        if level == "time":
            read = card.receipt_id.distri_receipt_date
            if not (read and self.date and abs(read - self.date) <= RECEIPT_TIME_CLOSE):
                return False
            cuit = digits(card.payer_cuit or card.receipt_id.distri_payer_cuit)
            return not (cuit and self.payer_cuit and cuit != digits(self.payer_cuit))
        if level == "customer":
            customer = card.partner_id.commercial_partner_id
            if not customer or self.date_day != card._distri_credit_day():
                return False
            # 19.0.1.129.0: the income's customer (chosen or proposed) counts
            # too, not only the one of the payer's known CUIT
            if self.partner_id and self.partner_id.commercial_partner_id == customer:
                return True
            if not self.payer_cuit:
                return False
            partners = self.env["res.partner"].sudo()._distri_partners_by_cuit(self.payer_cuit)
            return len(partners) == 1 and partners == customer
        if level == "near":
            # 19.0.1.129.0 (audit 2026-11-22): same customer, amount within
            # $1 and ±2 days. Never tied by itself: a person decides
            customer = card.partner_id.commercial_partner_id
            day = card._distri_credit_day()
            return bool(customer and self.partner_id and self.date_day and day
                        and self.partner_id.commercial_partner_id == customer
                        and abs((self.date_day - day).days) <= NEAR_DAYS)
        return False

    def _distri_bank_fits(self, card, close=False):
        """«bank» (19.0.1.129.100, see BANK_BEFORE): this income, of the
        same amount, may be `card`'s transfer: no payer and no customer on
        it, or the card's customer, dated within the window before the
        credit. `close`: an operation number of the income is the card's
        (or one digit off)."""
        self.ensure_one()
        card, income = card.sudo(), self.sudo()
        if income.kind != "income" or not income.date or not card.credited_at:
            return False
        customer = card.partner_id.commercial_partner_id
        if not customer or customer.distri_generic_partner:
            return False
        named = income.partner_id.commercial_partner_id
        if named and named != customer:
            return False
        # a payer the system could not tie to the customer is someone else's
        # (the cascade and «near» look at it): only no payer at all, or the
        # report naming this same customer
        if not named and (income.payer_cuit or (income.payer_name or "").strip()):
            return False
        read = digits(card.payer_cuit or card.receipt_id.distri_payer_cuit)
        if read and income.payer_cuit and read != digits(income.payer_cuit):
            return False
        operation = digits(card.operation)
        # a bank transfer has the bank's id, never the receipt's number
        if operation and not close and income.method_type != "bank_transfer":
            return False
        before = BANK_BEFORE_CUSTOMER if named == customer else BANK_BEFORE
        return card.credited_at - before <= income.date <= card.credited_at + BANK_AFTER

    def _distri_bank_incomes(self):
        """The incomes of the reports (pending, or confirmed and not tied
        to a card) that may be this credited card's transfer by «bank»."""
        self.ensure_one()
        card = self.sudo()
        if not card.credited_at:
            return self.sudo().browse()
        incomes = self.sudo().search([
            ("kind", "=", "income"), ("state", "in", ("draft", "confirmed")),
            ("company_id", "=", card.company_id.id),
            ("amount", ">=", card.amount - AMOUNT_TOLERANCE),
            ("amount", "<=", card.amount + AMOUNT_TOLERANCE),
            ("date", ">=", card.credited_at - BANK_BEFORE_CUSTOMER),
            ("date", "<=", card.credited_at + BANK_AFTER)])
        if incomes:
            incomes -= self.sudo().search([("kind", "=", "verify"),
                                           ("income_id", "in", incomes.ids)]).income_id
        return incomes.filtered(lambda i: i._credited_match_level(card, "bank"))

    def _distri_bank_unique(self, card, pool=None):
        """This pending income and `card` are each other's only «bank»
        candidate: among every credited card waiting for its transfer and
        every income of the reports in the window."""
        self.ensure_one()
        income = self.sudo()
        if income.state != "draft":
            return False
        pool = self._distri_credited_pool() if pool is None else pool
        cards = pool.filtered(lambda c: income._credited_match_level(c, "bank"))
        return cards.ids == [card.id] and card.sudo()._distri_bank_incomes().ids == [income.id]

    def _credited_candidates(self, pool=None):
        """The credited cards waiting for their transfer that this income
        may be, by the first level of the cascade that finds any."""
        self.ensure_one()
        if self.kind != "income":
            return self.browse()
        pool = self._distri_credited_pool() if pool is None else pool
        for level in CREDITED_LEVELS:
            found = pool.filtered(lambda c: self._credited_match_level(c, level))
            if found:
                return found
        return self.browse()

    def _match_credited(self):
        """Ties the incomes of a report to the credited cards, level by
        level; a tie between several goes to «Revisar». Returns the incomes
        tied or sent to review."""
        handled = self.browse()
        pool = self._distri_credited_pool()
        todo = self
        for level in CREDITED_LEVELS[1:]:
            if not (todo and pool):
                break
            found = {rec.id: pool.filtered(lambda c, rec=rec: rec._credited_match_level(c, level))
                     for rec in todo}
            for rec in todo:
                cards = found[rec.id]
                if not cards:
                    continue
                incomes = todo.filtered(lambda r: set(found[r.id].ids) & set(cards.ids))
                unique = len(cards) == 1 and len(incomes) == 1 and level != "near"
                if unique and level == "bank":
                    # 19.0.1.129.100: unique among every report income too
                    unique = rec._distri_bank_unique(cards, pool)
                if unique:
                    rec._tie_credited(cards, level)
                    pool -= cards
                else:
                    rec._send_credited_review(cards, keep_partner=level == "bank")
                handled |= rec
            todo -= handled
        return handled

    def _tie_credited(self, card, level, by_hand=False):
        """The income is the credited card's transfer: confirmed with its
        payment, no new one (the way `_tie_hand_verified` ties)."""
        self.ensure_one()
        card = card.sudo()
        when = "%s por %s" % (local_when(card.credited_at), card.credited_by_id.name or "")
        how = ("vinculado a mano por %s" % self.env.user.name) if by_hand \
            else LEVEL_LABELS.get(level, level)
        card.write({"income_id": self.id, "report_review": False, "audit_state": "verificado",
                    "proposal_note": "Llegó en el reporte: %s" % self.name})
        self.sudo().write({
            "state": "confirmed",
            "partner_id": card.partner_id.id,
            "proposal": "credited",
            "receipt_id": card.receipt_id.id,
            "payment_id": card.payment_id.id,
            "confirmed_by_id": card.credited_by_id.id,
            "confirmed_at": card.credited_at,
            "receipt_candidate": False,
            "conflict_note": False,
            "proposal_note": "Acreditado el %s (%s)" % (when, how),
        })
        self.message_post(body="Ya estaba acreditado el %s (pago %s), %s: no se registra otro "
                               "pago." % (when, card.payment_id.name or "", how))
        card.message_post(body="La transferencia llegó en el reporte: %s de %s (%s)." % (
            self.name, _money(self.amount), how))

    def _send_credited_review(self, cards, keep_partner=False):
        """«Revisar». `keep_partner` (19.0.1.129.100, an ambiguous «bank»
        pair): the income keeps its customer, so a later «customer» level
        does not tie the one income of several that got the card's."""
        self.ensure_one()
        names = ", ".join("%s de %s" % (c.name, c.partner_id.name or "") for c in cards[:3])
        partners = cards.partner_id.commercial_partner_id
        values = {"proposal": "credited", "proposal_note": TIE_NOTE % (names, _money(self.amount))}
        if not keep_partner:
            values["partner_id"] = partners.id if len(partners) == 1 else False
        self.sudo().write(values)
        self.message_post(body=TIE_NOTE % (names, _money(self.amount)))

    def _propose(self):
        """19.0.1.129.119 (owner, 14/12/2026): the customer chosen by who
        uploaded the receipt (the staff upload, the driver's delivery) wins
        over the one of the payer's CUIT; the difference is a conflict a
        person reviews (Barros Angela chosen, the CUIT proposed Barros
        Hugo)."""
        result = super()._propose()
        for rec in self.filtered(lambda c: c.kind == "income" and c.state == "draft"
                                 and c.proposal not in ("manual", "verified", "authorized",
                                                        "credited")):
            receipt = rec.sudo().receipt_id
            chosen = receipt.distri_partner_id.commercial_partner_id
            current = rec.partner_id.commercial_partner_id
            if not (chosen and current and chosen != current and receipt.distri_forwarded_by_id
                    and (receipt.distri_upload or receipt.distri_from_app)):
                continue
            who = receipt.distri_forwarded_by_id.name or ""
            note = "%s lo subió para %s; el reporte (CUIT o link de pago) propone a %s: revisá " \
                   "de quién es." % (who, chosen.name, current.name)
            rec.write({"partner_id": chosen.id, "proposal": "photo",
                       "proposal_note": "Elegido por %s al subirlo" % who,
                       "conflict_note": note})
        return result

    def _distri_forwarded_sure(self):
        """A pending income in «Revisar» only because its receipt was
        forwarded or uploaded by the staff (`_compute_column`), that is
        sure: the receipt tied to it has the same operation number and the
        same amount, its customer is the income's, and the payer's CUIT
        already paid this same customer (confirmed incomes). Anything else
        stays for a person."""
        self.ensure_one()
        rec = self.sudo()
        receipt = rec.receipt_id
        partner = rec.partner_id.commercial_partner_id
        if not (rec.kind == "income" and rec.state == "draft" and receipt and partner
                and rec.column == "review" and receipt.distri_forwarded_by_id):
            return False
        if rec.proposal in ("manual", "verified", "authorized", "credited") \
                or rec.conflict_note or rec.reversal or rec.bank_twin_payment_id \
                or rec.authorized_conflict or partner.distri_generic_partner:
            return False
        if receipt.distri_partner_id.commercial_partner_id != partner:
            return False
        operation = digits(receipt.distri_operation)
        numbers = {digits(n) for n in (rec.source_id, rec.bank_transfer_id) if n}
        if not (operation and operation in numbers):
            return False
        if abs((receipt.distri_amount or 0.0) - rec.amount) > AMOUNT_TOLERANCE:
            return False
        cuit = digits(rec.payer_cuit)
        if not cuit:
            return False
        if self.env["distri.mp.wholesale.rule"].sudo().search_count(
                [("cuit", "=", rec.payer_cuit), ("active", "=", True)], limit=1):
            return False
        history = self.sudo().search([
            ("kind", "=", "income"), ("state", "=", "confirmed"), ("id", "!=", rec.id),
            ("payer_cuit", "=", rec.payer_cuit), ("partner_id", "child_of", partner.id)],
            limit=1)
        return bool(history)

    def _distri_auto_confirm_forwarded(self):
        """Confirms the sure ones of `_distri_forwarded_sure` with every
        check of a person's confirmation (`_confirm_todo`: never a second
        payment for a credited receipt nor a hand-registered bank twin). One
        that a check refuses stays in «Revisar»."""
        confirmed = self.browse()
        for rec in self.filtered(lambda c: c.kind == "income" and c.state == "draft"):
            if not rec._distri_forwarded_sure():
                continue
            try:
                with self.env.cr.savepoint():
                    todo = rec.sudo()._confirm_todo()
                    for income in todo:
                        income._confirm_one()
            except UserError as exc:
                _logger.info("Income %s not confirmed by itself: %s", rec.id, exc)
                continue
            rec.message_post(body="Confirmado solo: el comprobante subido por %s tiene el mismo "
                                  "número de operación y el mismo importe, y el CUIT de quien "
                                  "pagó ya le pagó antes a %s." % (
                                      rec.sudo().receipt_id.distri_forwarded_by_id.name or "",
                                      rec.partner_id.commercial_partner_id.name))
            confirmed |= rec
        return confirmed

    def _confirm_todo(self):
        """Never a second payment for a credited receipt: an income that may
        be one waits until a person ties it or says it is another payment."""
        todo = super()._confirm_todo()
        if not self.env.context.get("distri_not_credited"):
            for rec in todo:
                cards = rec._credited_candidates()
                if cards:
                    raise UserError(
                        "%s puede ser el comprobante ya acreditado %s: vinculalo con «Es un "
                        "comprobante acreditado» o, si es otro pago, tocá «Confirmar: es otro "
                        "pago»." % (rec.name, ", ".join(cards[:3].mapped("name"))))
        return todo

    def _bulk_problem(self):
        problem = super()._bulk_problem()
        if not problem and self.kind == "income" and \
                self._credited_candidates():
            return "puede ser un comprobante ya acreditado"
        return problem

    def action_confirm_other_payment(self):
        """«Confirmar: es otro pago»: the person checked that the income is
        not the credited receipt it looked like."""
        _check_cobros(self.env)
        for rec in self:
            rec.message_post(body="%s confirmó que no es un comprobante acreditado." % (
                self.env.user.name))
        return self.with_context(distri_not_credited=True).action_confirm_board()

    def action_open_tie_credited(self):
        """«Es un comprobante acreditado»: choose which."""
        self.ensure_one()
        _check_cobros(self.env)
        if self.kind != "income" or self.state != "draft":
            raise UserError("Solo se vincula un ingreso pendiente del reporte.")
        return self.env["distri.mp.tie.credited"]._open(self)


class WhatsappMessageCredit(models.Model):
    _inherit = "distri.whatsapp.message"

    def _distri_same_image(self):
        """Another receipt with the same file (bytes as stored or as they
        arrived) already credited or tied to a transfer. A copy still
        pending is not: the first one credited wins, the other is refused."""
        self.ensure_one()
        msg = self.sudo()
        checksums = {c for c in (msg.attachment_id.checksum, msg.distri_original_checksum) if c}
        if not checksums:
            return self.browse()
        attachments = self.env["ir.attachment"].sudo().search([
            ("checksum", "in", list(checksums)), ("res_model", "=", self._name),
            ("res_id", "!=", msg.id)])
        others = self.sudo().browse(attachments.mapped("res_id")).exists() | self.sudo().search(
            [("distri_original_checksum", "in", list(checksums)), ("id", "!=", msg.id)])
        return others.filtered(lambda m: m.distri_is_receipt and (
            m.distri_receipt_state in ("matched", "registered")
            or m.distri_collection_id.state in ("confirmed", "authorized")))[:1]

    def _distri_verify_card(self):
        self.ensure_one()
        return self.env["distri.mp.collection"].sudo().search(
            [("kind", "=", "verify"), ("receipt_id", "=", self.id)], order="id desc", limit=1)

    def _distri_credit_card(self, user):
        """The draft «verify» card of this receipt that `user` may credit,
        or an empty recordset."""
        self.ensure_one()
        if self.sudo().distri_receipt_state != "pending":
            return self.env["distri.mp.collection"]
        card = self._distri_verify_card()
        if not card or card.state != "draft":
            return self.env["distri.mp.collection"]
        return card if card._distri_user_can_credit(user) else self.env["distri.mp.collection"]

    def _distri_read_now(self):
        """Reads the file now when the background reading has not run yet
        (the person is about to credit it). 19.0.1.128.0: the OCR gives up
        after `ocr_seconds` (models/ocr_comprobante.py); what was not read is
        typed by the person."""
        with ocr_deadline(ocr_seconds(self.env)):
            self._distri_read_now_capped()

    def _distri_read_now_capped(self):
        for msg in self.sudo().filtered(lambda m: not m.media_state and m.attachment_id):
            try:
                with self.env.cr.savepoint():
                    msg.write({"media_state": "done"})
            except Exception:
                _logger.exception("Receipt %s: reading before crediting failed", msg.id)
                msg.invalidate_recordset()
                msg.write({"media_state": "error",
                           "media_error": "No se pudo leer el archivo (ver el log del servidor)"})
                msg._distri_use_typed_amount()

    def _distri_credit_form(self, user):
        """What the «Acreditar» form of «Ver comprobante» shows, or None."""
        self.ensure_one()
        card = self._distri_credit_card(user)
        if not card:
            return None
        msg = self.sudo()
        read = msg.distri_read_amount
        amount = read if read and msg.distri_amount_confidence != "manual" else (
            msg.distri_amount or msg.distri_amount_typed)
        partner = card.partner_id.commercial_partner_id
        return {
            "card_id": card.id,
            "amount": amount or 0.0,
            "amount_text": ("%.2f" % amount).replace(".", ",") if amount else "",
            "read_amount": read or 0.0,
            "typed_amount": msg.distri_amount_typed or 0.0,
            "partner_id": partner.id or "",
            "partner_name": partner.name or "",
            "reminder": CREDIT_REMINDER,
        }

    def _distri_read_receipt(self, read_file=False):
        result = super()._distri_read_receipt(read_file=read_file)
        if read_file and \
                driver_rule(self.env) in ("inmediato", "coincide"):
            for msg in self.sudo().filtered(lambda m: m.distri_from_app):
                msg._distri_auto_credit_driver()
        return result

    def _distri_auto_credit_driver(self):
        """The driver's receipt credits by itself once read, in his name,
        when no error stops it: «inmediato» with the amount of the receipt
        (19.0.1.129.119: what would have needed a person is the card's review
        mark), «coincide» only when the amount he typed is the one read with
        high confidence."""
        self.ensure_one()
        msg = self.sudo()
        card = msg._distri_verify_card()
        driver = msg.distri_forwarded_by_id
        stop = msg.distri_app_stop_id
        typed = stop.transfer_amount if stop and stop.transfer == "yes" and \
            stop.transfer_amount > 0 else msg.distri_amount
        read = msg.distri_read_amount
        amount = msg.distri_amount
        # 19.0.1.129.119 (owner, 14/12): an amount not read is credited too
        # (the one the driver gave), marked; without any amount it waits
        if not (card and card.state == "draft" and driver and card.partner_id and amount):
            return False
        if driver_rule(self.env) == "coincide":
            if not (typed and read and msg.distri_amount_confidence == CONFIDENCE_HIGH
                    and abs(read - typed) <= AMOUNT_TOLERANCE):
                return False
            amount = read
        # the driver's rule replaces the groups' check; credited in his name
        try:
            with self.env.cr.savepoint():
                card.with_user(driver).sudo()._distri_credit(
                    card.partner_id, amount, confirmed=False, driver_auto=True)
        except UserError as exc:
            _logger.info("Driver receipt %s not credited by itself: %s", msg.id, exc)
            return False
        return True


class DistriMpReportAutoConfirm(models.Model):
    _inherit = "distri.mp.report"

    def _load_rows(self, rows):
        """19.0.1.129.119 (owner, 14/12/2026): after a report, the pending
        «Revisar» incomes of a staff photo that are sure confirm themselves
        (`_distri_forwarded_sure`); the rest waits for a person."""
        result = super()._load_rows(rows)
        Collection = self.env["distri.mp.collection"].sudo()
        incomes = Collection.search([
            ("kind", "=", "income"), ("state", "=", "draft"), ("receipt_id", "!=", False),
            ("receipt_id.distri_forwarded_by_id", "!=", False),
            ("company_id", "=", self.company_id.id)])
        confirmed = incomes._distri_auto_confirm_forwarded()
        if confirmed:
            self.summary = "%s\nConfirmados solos (comprobante del personal con el mismo número de " \
                           "operación, importe y un CUIT que ya le pagó al cliente): %s." % (
                               self.summary or "", len(confirmed))
        return result


class DistriMpCredit(models.TransientModel):
    """«Acreditar» on the board: amount (the one read, editable), customer
    and the warnings to confirm."""
    _name = "distri.mp.credit"
    _description = "Acreditar comprobante"

    collection_id = fields.Many2one("distri.mp.collection", required=True, readonly=True,
                                    ondelete="cascade")
    currency_id = fields.Many2one(related="collection_id.currency_id")
    partner_id = fields.Many2one("res.partner", string="Cliente",
                                 domain="[('distri_generic_partner', '=', False), "
                                        "('parent_id', '=', False)]")
    amount = fields.Monetary(string="Importe a acreditar")
    read_amount = fields.Float(related="collection_id.receipt_id.distri_read_amount",
                               string="Importe leído")
    typed_amount = fields.Float(related="collection_id.receipt_id.distri_amount_typed",
                                string="Importe cargado por quien lo subió")
    operation = fields.Char(related="collection_id.operation")
    receipt_date_label = fields.Char(related="collection_id.receipt_date_label")
    pays_label = fields.Char(related="collection_id.pay_invoice_label", string="Paga")
    receipt_image = fields.Binary(related="collection_id.receipt_image")
    reminder = fields.Char(default=CREDIT_REMINDER, readonly=True)
    errors_text = fields.Text(compute="_compute_review")
    warnings_text = fields.Text(compute="_compute_review")
    confirm = fields.Boolean(string="Revisé las advertencias: acreditar igual")

    @api.model
    def _open(self, card):
        receipt = card.sudo().receipt_id
        amount = receipt.distri_read_amount if receipt.distri_read_amount and \
            receipt.distri_amount_confidence != "manual" else card.amount
        wizard = self.create({"collection_id": card.id,
                              "partner_id": card.partner_id.commercial_partner_id.id,
                              "amount": amount or card.amount})
        return {
            "type": "ir.actions.act_window",
            "name": "Acreditar %s" % card.name,
            "res_model": self._name,
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

    @api.depends("partner_id", "amount", "collection_id")
    def _compute_review(self):
        for wizard in self:
            errors, warnings = wizard.collection_id._distri_credit_review(
                wizard.partner_id, wizard.amount) if wizard.collection_id else ([], [])
            wizard.errors_text = "\n".join(errors) or False
            wizard.warnings_text = "\n".join(warnings) or False

    def action_apply(self):
        """A person is here: the warnings are asked before crediting
        (19.0.1.129.119: `_distri_credit` itself no longer asks; they stay
        as the card's review mark)."""
        self.ensure_one()
        _errors, warnings = self.collection_id._distri_credit_review(
            self.partner_id, self.amount)
        if warnings and not self.confirm:
            raise UserError("Revisá las advertencias y marcá «%s»:\n%s" % (
                self._fields["confirm"].string, "\n".join(warnings)))
        self.collection_id._distri_credit(self.partner_id, self.amount, confirmed=self.confirm)
        return {"type": "ir.actions.act_window_close"}


class DistriMpTieCredited(models.TransientModel):
    """«Es un comprobante acreditado»: the income of the report is the
    transfer of a credited card; ties it without a new payment."""
    _name = "distri.mp.tie.credited"
    _description = "Vincular con un comprobante acreditado"

    income_id = fields.Many2one("distri.mp.collection", required=True, readonly=True,
                                ondelete="cascade")
    candidate_ids = fields.Many2many("distri.mp.collection", string="Acreditados posibles",
                                     readonly=True)
    card_id = fields.Many2one("distri.mp.collection", string="Comprobante acreditado",
                              domain="[('id', 'in', candidate_ids)]")

    @api.model
    def _open(self, income):
        pool = income._distri_credited_pool().filtered(
            lambda c: abs(c.amount - income.amount) <= AMOUNT_TOLERANCE)
        if not pool:
            raise UserError("No hay comprobantes acreditados de %s esperando el reporte." % (
                _money(income.amount)))
        first = income._credited_candidates(pool)
        wizard = self.create({"income_id": income.id, "candidate_ids": [(6, 0, pool.ids)],
                              "card_id": first.id if len(first) == 1 else False})
        return {"type": "ir.actions.act_window", "name": "Vincular %s" % income.name,
                "res_model": self._name, "res_id": wizard.id, "view_mode": "form",
                "target": "new"}

    def action_apply(self):
        self.ensure_one()
        _check_cobros(self.env)
        income, card = self.income_id.sudo(), self.card_id.sudo()
        if not card:
            raise UserError("Elegí el comprobante acreditado.")
        if income.state != "draft" or card not in income._distri_credited_pool():
            raise UserError("Ya no se puede vincular: el ingreso o el comprobante cambió.")
        if abs(card.amount - income.amount) > AMOUNT_TOLERANCE:
            raise UserError("El importe no coincide: no se vincula.")
        income._tie_credited(card, "manual", by_hand=True)
        return {"type": "ir.actions.act_window_close"}


class AccountPaymentCredit(models.Model):
    _inherit = "account.payment"

    distri_audit_state = fields.Selection(
        AUDIT_STATES, string="Control con MP", compute="_compute_distri_audit_state",
        search="_search_distri_audit_state",
        help="Pago de un comprobante acreditado al validarlo: su control contra el reporte de "
             "Mercado Pago.")

    def _compute_distri_audit_state(self):
        states = {}
        if self.ids:
            cards = self.env["distri.mp.collection"].sudo().search(
                [("kind", "=", "verify"), ("payment_id", "in", self.ids),
                 ("credited_at", "!=", False)])
            states = {c.payment_id.id: c.audit_state for c in cards}
        for payment in self:
            payment.distri_audit_state = states.get(payment.id, False)

    def _search_distri_audit_state(self, operator, value):
        cards = self.env["distri.mp.collection"].sudo().search(
            [("kind", "=", "verify"), ("payment_id", "!=", False), ("credited_at", "!=", False),
             ("audit_state", operator, value)])
        return [("id", "in", cards.payment_id.ids)]


class ResUsersCreditNotice(models.Model):
    _inherit = "res.users"

    distri_aviso_acreditar_visto = fields.Datetime(
        string="Vio el aviso de acreditar comprobantes", copy=False,
        help="Cuándo tocó «Entendido» en el aviso de la acreditación inmediata (19.0.1.126.0).")

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ["distri_aviso_acreditar_visto"]

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ["distri_aviso_acreditar_visto"]

    def _distri_credit_notice_pending(self):
        """The one-time notice of the instant crediting is shown to this user."""
        self.ensure_one()
        user = self.sudo()
        if user._is_public() or not can_credit(user) \
                or user._is_superuser():
            return False
        return not user.distri_aviso_acreditar_visto

    def _distri_credit_notice_seen(self):
        """«Entendido»: kept with the moment (the field is the log)."""
        self.ensure_one()
        if not self._distri_credit_notice_pending():
            return False
        self.sudo().distri_aviso_acreditar_visto = fields.Datetime.now()
        _logger.info("User %s acknowledged the instant crediting notice", self.login)
        return True
