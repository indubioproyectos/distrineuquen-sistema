"""«Caja del día» (19.0.1.97.0, audit 2026-11-17 proposal 3c, F3, F10).

The cashier's daily cash session: one per cashier and day, with an opening
float, every movement of the day (signed), the bill count at the closing and
its difference. All the cash of the company converges here:

- «Cobro en el local»: the cash the cashier took himself, from /cobro, the
  depot delivery or the counter sale. Those keep entering his own per-user
  «Caja depósito» box (distri.route kind «depot», models/reparto.py); the
  session reads them from there (`_sync_own_collections`) and closes that
  box at the closing.
- «Rendición»: a driver's route closed on the phone, received here
  (`receive_route`, the /caja/rendicion screen) instead of the long backend
  form: the expenses without paper are asked BEFORE (audit F10), the route is
  settled, and its cash enters the session.
- «Cobros de otro usuario»: another user's own «Caja depósito», received the
  same way: the cash stays «in the hands» of that person until the cashier
  takes it.
- Outflows (gasto, proveedor, retiro, depósito al banco) and «ajuste» (cash
  that came back later, e.g. a driver's shortage he brought the next day).
- «Cobro cargado en Online» (19.0.1.117.0): a customer's cash payment the
  cashier registered in Odoo Online instead of the lab. The read-only sync
  mirrors it (distri.online.payment) and already puts it in the customer's
  account history, so the lab never registers it again: the cashier only
  brings that money into his session («Traer a mi caja», `take_online`),
  once for every caja (a unique index on `online_payment_id`), and may take
  it out while the session is open («Sacar de mi caja», `release_online`).
  No account.payment and no history row are created.
- «Cobro registrado en la factura» (19.0.1.118.0): a cash payment the cashier
  registered himself with Odoo's «Registrar pago» on the invoice, in the
  caja's own cash journal (CSH1). It enters his open caja by itself, once
  (`_sync_invoice_collections`), unless it reaches a caja another way (a
  route or depot box payment: the settlement or the box brings it), it is
  not plain cash (Mercado Pago, linked to an Online history row), or it is
  dated before PARAM_INVOICE_CASH_SINCE. Reset, cancelled or later linked to
  a route, it leaves the open caja again.

Rules: one open session per cashier; today's cannot open while a previous
one is open; the opening float is proposed from the previous closing's «queda
para mañana»; a difference needs a reason, is posted to the «diferencias de
caja» account and opens a case for the cashier (distri.route.case with
caja_id). 19.0.1.129.27 (distri_pedido.caja_v2, off by default; the mapping
table is in models/caja_v2.py): a person's shortfall goes to «Deudores
varios» under that employee's own partner instead, and «Adelanto para la
ruta» gives a driver cash for a route that comes back in its settlement.

Reopening (19.0.1.105.0, owner's decision): the cashier reopens HIS latest
closed session himself from /caja («Reabrir mi caja», a short reason, no
gerente); gerencia and the system administrator reopen any cashier's from
the backend. Same guard for both: only the latest session of that cashier
and only while he has no later or open one. Reopening undoes the closing
(`_undo_closing`: the statement goes, the payments are «en proceso» again,
the difference case is closed naming who and why) and the next closing
rebuilds everything from scratch, so the second closing REPLACES the first.
Each replaced closing is kept in distri.caja.cierre (what it counted, its
difference and case, who reopened it and why): the audit trail that
gerencia sees in the backend and in «Historial de cajas», and the cashier
on his closed session (/caja/cerradas).

Accounting (owner's decision, option B; models/caja_contabilidad.py): the
cash payments keep going to «Recibos pendientes»; the closing writes one cash
statement on the session journal (CSH1 «Efectivo» by default) whose lines
reconcile those payments (they become «paid» and the money reaches the cash
account), post the outflows to their accounts and the differences to the
«diferencias de caja» account.
"""
import re
from datetime import timedelta

from markupsafe import Markup
from psycopg2.errors import UniqueViolation

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .puesta_al_dia import ONLINE_POSTED, online_cash_journals
from .reparto import _money
from .reparto_cliente import today_ar

GRUPO_CAJERO = "distri_pedido.grupo_cajero"
GRUPO_GERENCIA = "distri_pedido.grupo_gerencia"

MOVEMENT_KINDS = [
    ("cobro", "Cobro en el local"),
    ("rendicion", "Rendición"),
    ("recepcion", "Cobros de otro usuario"),
    ("gasto", "Gasto"),
    ("proveedor", "Proveedor"),
    ("retiro", "Retiro"),
    ("banco", "Depósito al banco"),
    ("ajuste", "Ajuste"),
    # 19.0.1.117.0: a cash payment registered in Odoo Online (see above)
    ("online", "Cobro cargado en Online"),
    # 19.0.1.118.0: a cash payment registered on the invoice (see above)
    ("factura", "Cobro registrado en la factura"),
    # 19.0.1.129.27 (#103, distri_pedido.caja_v2): cash for a driver's route,
    # it comes back in the settlement (models/caja_v2.py)
    ("adelanto", "Adelanto para la ruta"),
    # 19.0.1.129.102 (owner): cash given back to a customer whose paid sale
    # was edited down (models/devolucion_diferencia.py)
    ("devolucion", "Devolución a cliente"),
]
INFLOW_KINDS = ("cobro", "rendicion", "recepcion", "online", "factura")
# the movements that hold one lab payment of their own (`payment_id`)
PAYMENT_KINDS = ("cobro", "factura")
OUTFLOW_KINDS = ("gasto", "proveedor", "retiro", "banco", "devolucion")

EXPENSE_CONCEPTS = [
    ("flete", "Flete"),
    ("nafta", "Nafta"),
    ("libreria", "Librería"),
    ("sueldo", "Sueldo / adelanto"),
    ("otro", "Otro gasto"),
]

# The chips of «Salida de caja»: key -> (label, movement kind, concept)
OUTFLOW_CHIPS = [
    ("proveedor", "Proveedor", "proveedor", False),
    ("flete", "Flete", "gasto", "flete"),
    ("nafta", "Nafta", "gasto", "nafta"),
    ("libreria", "Librería", "gasto", "libreria"),
    ("sueldo", "Sueldo / adelanto", "gasto", "sueldo"),
    ("otro", "Otro gasto", "gasto", "otro"),
    ("retiro", "Retiro del dueño", "retiro", False),
    ("banco", "Banco", "banco", False),
]
CHIPS = {key: (label, kind, concept) for key, label, kind, concept in OUTFLOW_CHIPS}

DIFFERENCE_MODES = [
    ("cargo", "Queda a cargo del repartidor"),
    ("manana", "Lo trae mañana"),
]

MAX_QUANTITY = 9999  # the closing label fits four digits per row
NOTE_MAX = 250
REOPEN_REASON_MAX = 500
# 19.0.1.115.0: an identical outflow within this window is the same one
OUTFLOW_TWIN_SECONDS = 120
# 19.0.1.117.0: «Cobros en efectivo cargados en Online» lists the mirrored
# cash payments dated today or up to this many days before (an older one is
# not this week's cash any more: administración looks at it)
ONLINE_CASH_DAYS = 7
# ... and never before this day (ISO date): the go-live of the caja, set by
# migrations/19.0.1.117.0 to the first session's day, so the Online cash of
# the days before any caja existed is not brought in. Empty: no such bound.
PARAM_ONLINE_CASH_SINCE = "distri_pedido.caja_online_desde"
# 19.0.1.118.0: the cash payments registered on the invoice enter the caja
# from this day on (ISO date, set by migrations/19.0.1.118.0), so the
# history before the rule is not pulled in. Empty: no such bound.
PARAM_INVOICE_CASH_SINCE = "distri_pedido.caja_factura_desde"
ONLINE_VOID_STATES = {"draft": "en borrador", "canceled": "cancelado", "cancel": "cancelado",
                      "rejected": "rechazado"}


class CajaQuestion(UserError):
    """Something the cashier has to answer first (never decided silently):
    the page shows the question and sends the answer back in `field`."""

    def __init__(self, message, field):
        super().__init__(message)
        self.field = field


class DuplicateOutflow(UserError):
    """19.0.1.115.0: the same outflow was just saved (`movement`)."""

    def __init__(self, movement):
        super().__init__(
            "Esa salida ya se guardó recién (%s, %s). Si es otra igual, poné algo distinto en "
            "la nota." % (movement.label, _money(-movement.amount)))
        self.movement = movement


def _as_bytes(value):
    if not value:
        return b""
    return value.encode() if isinstance(value, str) else bytes(value)


def is_cashier(user):
    return bool(user) and not user.share and user.has_group(GRUPO_CAJERO)


def can_reopen(user):
    """Gerencia and the system administrator: they reopen (and see on /caja)
    the sessions of every cashier."""
    return user.has_group(GRUPO_GERENCIA) or user.has_group("base.group_system")


def can_reopen_caja(user, caja):
    """19.0.1.105.0: the session's own cashier reopens it too, no gerente."""
    return bool(user) and not user.share and (
        can_reopen(user) or (is_cashier(user) and caja.user_id == user))


def parse_amount(env, value, allow_zero=False):
    """The Argentine way of /cobro («1.500», «1500,50»); zero only when
    allowed (left for tomorrow, «monedas / otros»)."""
    text = str(value if value is not None else "").strip()
    if allow_zero and text.replace("$", "").strip() in ("", "0", "0,00", "0,0"):
        return 0.0
    return env["distri.cash.collection"]._cash_amount(text)


def parse_quantity(value):
    text = re.sub(r"\s", "", str(value if value is not None else ""))
    if not text:
        return 0
    if not text.isdigit():
        raise UserError("La cantidad de billetes es un número entero: «%s»." % value)
    quantity = int(text)
    if quantity > MAX_QUANTITY:
        raise UserError("Revisá la cantidad de billetes: %s es demasiado." % quantity)
    return quantity


class DistriCajaDenominacion(models.Model):
    _name = "distri.caja.denominacion"
    _description = "Billete para contar la caja"
    _order = "value desc"
    _rec_name = "display_label"

    value = fields.Integer(string="Valor", required=True)
    active = fields.Boolean(default=True)
    display_label = fields.Char(string="Billete", compute="_compute_display_label")

    _value_unique = models.Constraint("unique(value)", "Ese billete ya está en la lista.")

    @api.depends("value")
    def _compute_display_label(self):
        for denomination in self:
            denomination.display_label = _money(denomination.value)

    @api.constrains("value")
    def _check_value(self):
        if any(d.value <= 0 for d in self):
            raise ValidationError("El valor del billete tiene que ser mayor que cero.")


class DistriCaja(models.Model):
    _name = "distri.caja"
    _description = "Caja del día"
    _inherit = ["mail.thread"]
    _order = "date desc, id desc"

    name = fields.Char(string="Caja", compute="_compute_name", store=True)
    user_id = fields.Many2one("res.users", string="Cajero", required=True, readonly=True,
                              index=True, default=lambda self: self.env.user)
    date = fields.Date(string="Fecha", required=True, readonly=True,
                       default=lambda self: today_ar())
    company_id = fields.Many2one("res.company", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    journal_id = fields.Many2one("account.journal", string="Diario", required=True,
                                 readonly=True, domain=[("type", "=", "cash")])
    state = fields.Selection([("open", "Abierta"), ("closed", "Cerrada")], string="Estado",
                             default="open", required=True, readonly=True, tracking=True)
    opened_at = fields.Datetime(string="Abierta el", readonly=True,
                                default=fields.Datetime.now)
    closed_at = fields.Datetime(string="Cerrada el", readonly=True, copy=False)
    closed_by_id = fields.Many2one("res.users", string="La cerró", readonly=True, copy=False)

    previous_id = fields.Many2one("distri.caja", string="Caja anterior", readonly=True)
    proposed_float = fields.Monetary(string="Fondo propuesto", readonly=True,
                                     help="Lo que quedó para hoy en el cierre anterior.")
    opening_float = fields.Monetary(string="Fondo inicial", readonly=True, tracking=True)
    opening_note = fields.Char(string="Motivo del fondo distinto", readonly=True)

    movement_ids = fields.One2many("distri.caja.movimiento", "caja_id", string="Movimientos",
                                   readonly=True)
    count_ids = fields.One2many("distri.caja.conteo", "caja_id", string="Conteo de billetes",
                                readonly=True)
    other_amount = fields.Monetary(string="Monedas / otros", readonly=True)

    total_cobros = fields.Monetary(string="Cobros en el local", compute="_compute_totals",
                                   store=True)
    total_rendiciones = fields.Monetary(string="Rendiciones y recepciones",
                                        compute="_compute_totals", store=True)
    total_salidas = fields.Monetary(string="Salidas de caja", compute="_compute_totals",
                                    store=True)
    total_retiros = fields.Monetary(string="Retiros y depósitos", compute="_compute_totals",
                                    store=True)
    total_ajustes = fields.Monetary(string="Ajustes", compute="_compute_totals", store=True)
    expected = fields.Monetary(string="Tiene que haber", compute="_compute_totals", store=True)

    counted = fields.Monetary(string="Contado", compute="_compute_counted", store=True)
    difference = fields.Monetary(string="Diferencia", compute="_compute_counted", store=True,
                                 help="Contado menos lo que tiene que haber. Negativo: falta.")
    reason = fields.Text(string="Motivo de la diferencia", readonly=True, tracking=True)
    left_for_tomorrow = fields.Monetary(string="Queda para mañana", readonly=True,
                                        tracking=True)
    withdrawn = fields.Monetary(string="Se retira", readonly=True, tracking=True)

    statement_id = fields.Many2one("account.bank.statement", string="Extracto de caja",
                                   readonly=True, copy=False)
    case_id = fields.Many2one("distri.route.case", string="Caso de la diferencia",
                              readonly=True, copy=False)
    reopen_count = fields.Integer(string="Veces reabierta", readonly=True, copy=False)
    # 19.0.1.105.0: the closings replaced by a later one (audit trail)
    closing_ids = fields.One2many("distri.caja.cierre", "caja_id", string="Cierres reemplazados",
                                  readonly=True)
    reopen_label = fields.Char(string="Reabierta", compute="_compute_reopen_label")

    _user_date_unique = models.Constraint(
        "unique(user_id, date, company_id)", "Ese cajero ya tiene la caja de ese día.")
    _one_open = models.UniqueIndex(
        "(user_id, company_id) WHERE state = 'open'",
        "Ese cajero ya tiene una caja abierta: cerrala antes de abrir otra.")

    @api.depends("user_id.name", "date")
    def _compute_name(self):
        for caja in self:
            caja.name = "Caja · %s · %s" % (
                caja.date.strftime("%d/%m/%Y") if caja.date else "", caja.user_id.name or "")

    @api.depends("reopen_count")
    def _compute_reopen_label(self):
        for caja in self:
            count = caja.reopen_count
            caja.reopen_label = ("Reabierta %s %s" % (count, "vez" if count == 1 else "veces")
                                 if count else "")

    @api.depends("opening_float", "movement_ids.amount", "movement_ids.kind")
    def _compute_totals(self):
        for caja in self:
            by_kind = {}
            for move in caja.movement_ids:
                by_kind[move.kind] = by_kind.get(move.kind, 0.0) + move.amount
            # 19.0.1.117.0: a cash payment of Online is a «Cobro en el local»
            # too, and (19.0.1.118.0) one registered on the invoice
            caja.total_cobros = sum(by_kind.get(k, 0.0) for k in ("cobro", "online", "factura"))
            caja.total_rendiciones = by_kind.get("rendicion", 0.0) + by_kind.get("recepcion", 0.0)
            # 19.0.1.129.102: plus the cash given back to customers
            caja.total_salidas = (by_kind.get("gasto", 0.0) + by_kind.get("proveedor", 0.0)
                                  + by_kind.get("devolucion", 0.0))
            caja.total_retiros = by_kind.get("retiro", 0.0) + by_kind.get("banco", 0.0)
            caja.total_ajustes = by_kind.get("ajuste", 0.0)
            caja.expected = caja.opening_float + sum(by_kind.values())

    @api.depends("count_ids.subtotal", "other_amount", "expected", "state")
    def _compute_counted(self):
        for caja in self:
            caja.counted = sum(caja.count_ids.mapped("subtotal")) + caja.other_amount
            caja.difference = (caja.counted - caja.expected) if caja.state == "closed" else 0.0

    # ------------------------------------------------------------ access

    @api.model
    def _check_cashier(self):
        if not is_cashier(self.env.user):
            raise AccessError("Solo el cajero maneja la caja del día.")
        return self.env.user

    def _check_mine_open(self):
        """The session is the user's own and open (gerencia may act on
        anyone's)."""
        self.ensure_one()
        user = self._check_cashier()
        caja = self.sudo()
        if caja.user_id != user and not can_reopen(user):
            raise AccessError("Esa caja es de otro cajero.")
        if caja.state != "open":
            raise UserError("La caja de %s ya se cerró." % caja.date.strftime("%d/%m"))
        caja._sync_own_collections()
        return caja

    # ------------------------------------------------------------ opening

    @api.model
    def _session_journal(self, company=None):
        from .caja_contabilidad import session_journal
        return session_journal(self.env, company or self.env.company)

    @api.model
    def current_for(self, user=None):
        """The open session of the user (of any day), or an empty recordset."""
        user = user or self.env.user
        return self.sudo().search([("user_id", "=", user.id), ("state", "=", "open"),
                                   ("company_id", "=", self.env.company.id)], limit=1)

    @api.model
    def last_closed(self, user=None):
        user = user or self.env.user
        return self.sudo().search([("user_id", "=", user.id), ("state", "=", "closed"),
                                   ("company_id", "=", self.env.company.id)],
                                  order="date desc, id desc", limit=1)

    @api.model
    def open_session(self, opening_float, note=""):
        """«Abrir la caja» of today for the current cashier."""
        user = self._check_cashier()
        current = self.current_for(user)
        if current:
            raise UserError("Tenés abierta la caja del %s: cerrala antes de abrir la de hoy."
                            % current.date.strftime("%d/%m"))
        today = today_ar()
        if self.sudo().search_count([("user_id", "=", user.id), ("date", "=", today),
                                     ("company_id", "=", self.env.company.id)]):
            raise UserError("La caja de hoy ya se cerró. Si hace falta, reabrila desde "
                            "«Cajas cerradas».")
        previous = self.last_closed(user)
        proposed = previous.left_for_tomorrow if previous else 0.0
        amount = parse_amount(self.env, opening_float, allow_zero=True)
        note = " ".join((note or "").split())[:NOTE_MAX]
        currency = self.env.company.currency_id
        if previous and currency.compare_amounts(amount, proposed) and not note:
            raise CajaQuestion(
                "En el cierre anterior quedaron %s para hoy y pusiste %s. Escribí el motivo "
                "de la diferencia." % (_money(proposed), _money(amount)), "motivo")
        caja = self.sudo().create({
            "user_id": user.id,
            "date": today,
            "company_id": self.env.company.id,
            "journal_id": self._session_journal().id,
            "previous_id": previous.id or False,
            "proposed_float": proposed,
            "opening_float": amount,
            "opening_note": note or False,
        })
        caja.message_post(body="Caja abierta por %s con un fondo de %s%s." % (
            user.name, _money(amount), " (motivo: %s)" % note if note else ""))
        caja._sync_own_collections()
        return caja

    # ------------------------------------------------------------ inflows

    def _own_boxes(self):
        """The cashier's own «Caja depósito» boxes still open (any day)."""
        self.ensure_one()
        return self.env["distri.route"].sudo().search([
            ("kind", "=", "depot"), ("driver_id", "=", self.user_id.id),
            ("state", "!=", "settled"), ("company_id", "=", self.company_id.id)])

    def _sync_own_collections(self):
        """Every cash payment of the cashier's own boxes becomes a «Cobro en
        el local» of the open session, once (from /cobro, the depot delivery
        or the counter sale).

        19.0.1.115.0: a collection whose payment was reset to draft or
        cancelled afterwards leaves the open session (its movement is
        removed, the chatter says so), so the closing does not book a false
        shortage for money that was never kept."""
        Movement = self.env["distri.caja.movimiento"].sudo()
        for caja in self.sudo().filtered(lambda c: c.state == "open"):
            caja._drop_void_collections()
            caja._drop_void_online()
            caja._drop_routed_invoice_collections()
            boxes = caja._own_boxes()
            payments = boxes.payment_ids.filtered(lambda p: p.state in ("in_process", "paid"))
            taken = Movement.search([("payment_id", "in", payments.ids)]).payment_id
            for box in boxes:
                for payment in box.payment_ids.filtered(
                        lambda p: p in payments and p not in taken).sorted("id"):
                    Movement.create({
                        "caja_id": caja.id,
                        "kind": "cobro",
                        "amount": payment.amount,
                        "partner_id": payment.partner_id.id,
                        "payment_id": payment.id,
                        "box_id": box.id,
                        "moment": payment.create_date,
                        "note": payment.memo or False,
                    })
            # 19.0.1.118.0: after the boxes, so a payment of his own box is
            # always a «Cobro en el local»
            caja._sync_invoice_collections()
        return True

    def _drop_void_collections(self):
        """The «Cobro en el local» (and, 19.0.1.118.0, «Cobro registrado en
        la factura») movements of this open session whose payment is no
        longer «en proceso» or «pagado» (reset or cancelled)."""
        self.ensure_one()
        void = self.movement_ids.filtered(
            lambda m: m.kind in PAYMENT_KINDS and m.payment_id
            and m.payment_id.state not in ("in_process", "paid") and not m.statement_line_ids)
        for move in void:
            self.message_post(body=Markup(
                "Se quitó de la caja el cobro %s de %s (%s): el pago quedó %s.") % (
                move.payment_id.name or "", move.partner_id.name or "", _money(move.amount),
                dict(move.payment_id._fields["state"].selection).get(
                    move.payment_id.state, move.payment_id.state)))
        void.unlink()

    # ------------------------------------------------------------ invoice cash
    # 19.0.1.118.0: «Cobro registrado en la factura»

    def _invoice_cash_domain(self):
        """The cash payments this session's cashier registered himself in
        its cash journal (Odoo's «Registrar pago» on the invoice), not
        before PARAM_INVOICE_CASH_SINCE."""
        self.ensure_one()
        domain = [("journal_id", "=", self.journal_id.id), ("journal_id.type", "=", "cash"),
                  ("company_id", "=", self.company_id.id), ("payment_type", "=", "inbound"),
                  ("amount", ">", 0), ("state", "in", ("in_process", "paid")),
                  ("create_uid", "=", self.user_id.id)]
        start = self.env["ir.config_parameter"].sudo().get_param(PARAM_INVOICE_CASH_SINCE)
        try:
            start = fields.Date.to_date(start) if start else None
        except ValueError:
            start = None
        if start:
            domain.append(("date", ">=", start))
        return domain

    @api.model
    def _routed_payments(self, payments):
        """Of `payments`, the ones of a driver's route or a depot box: the
        settlement or the box brings them to a caja."""
        if not payments:
            return payments
        return self.env["distri.route"].sudo().search(
            [("payment_ids", "in", payments.ids)]).payment_ids & payments

    @api.model
    def _not_plain_cash(self, payments):
        """Of `payments`, the ones that are not plain cash of the lab: a
        Mercado Pago income's payment, or the same money as a row of the
        Online account history (that money is Online's)."""
        if not payments:
            return payments
        cards = self.env["distri.mp.collection"].sudo().with_context(active_test=False).search(
            [("payment_id", "in", payments.ids)])
        history = self.env["distri.cuenta.movimiento"].sudo().with_context(
            active_test=False).search([("lab_payment_id", "in", payments.ids)])
        return (cards.payment_id | history.lab_payment_id) & payments

    def _pending_invoice_cash(self, only=None):
        """The invoice cash payments this open session takes: neither
        routed, nor in any caja, nor anything but plain cash. `only`
        (19.0.1.124.0, the sync on post) limits the search to those payments."""
        self.ensure_one()
        domain = self._invoice_cash_domain()
        if only is not None:
            domain.append(("id", "in", only.ids))
        payments = self.env["account.payment"].sudo().search(domain, order="id")
        if not payments:
            return payments
        payments -= self.env["distri.caja.movimiento"].sudo().search(
            [("payment_id", "in", payments.ids)]).payment_id
        return payments - self._routed_payments(payments) - self._not_plain_cash(payments)

    def _sync_invoice_collections(self, only=None):
        """Every pending invoice cash payment becomes a «Cobro registrado en
        la factura» of the open session, once (the unique index on
        `payment_id` settles two syncs at the same time). `only`: see
        `_pending_invoice_cash`."""
        Movement = self.env["distri.caja.movimiento"].sudo()
        for caja in self.sudo().filtered(lambda c: c.state == "open"):
            for payment in caja._pending_invoice_cash(only):
                try:
                    with self.env.cr.savepoint():
                        Movement.create({
                            "caja_id": caja.id,
                            "kind": "factura",
                            "amount": payment.amount,
                            "partner_id": payment.partner_id.commercial_partner_id.id or False,
                            "payment_id": payment.id,
                            "moment": payment.create_date,
                            "note": " · ".join(
                                x for x in (payment.name, payment.memo) if x)[:NOTE_MAX] or False,
                            "user_id": caja.user_id.id,
                        })
                except UniqueViolation:
                    continue
        return True

    def _drop_routed_invoice_collections(self):
        """The «Cobro registrado en la factura» movements of this open
        session whose payment was linked to a route or a box afterwards: the
        settlement or the box brings that money now."""
        self.ensure_one()
        moves = self.movement_ids.filtered(
            lambda m: m.kind == "factura" and m.payment_id and not m.statement_line_ids)
        routed = self._routed_payments(moves.payment_id)
        void = moves.filtered(lambda m: m.payment_id in routed)
        Route = self.env["distri.route"].sudo()
        for move in void:
            route = Route.search([("payment_ids", "in", move.payment_id.ids)], limit=1)
            self.message_post(body=Markup(
                "Se quitó de la caja el cobro %s de %s (%s): ahora es de %s.") % (
                move.payment_id.name or "", move.partner_id.name or "", _money(move.amount),
                route.name or "una ruta"))
        void.unlink()

    # ------------------------------------------------------------ Online cash
    # 19.0.1.117.0: «Cobros en efectivo cargados en Online»

    @api.model
    def _online_cash_domain(self):
        """The mirrored Online payments a cashier may bring into his caja:
        an Online cash journal, posted there, of the last ONLINE_CASH_DAYS
        days (and later: a payment dated ahead is still this week's cash),
        not before PARAM_ONLINE_CASH_SINCE."""
        since = today_ar() - timedelta(days=ONLINE_CASH_DAYS)
        start = self.env["ir.config_parameter"].sudo().get_param(PARAM_ONLINE_CASH_SINCE)
        try:
            start = fields.Date.to_date(start) if start else None
        except ValueError:
            start = None
        since = max(since, start) if start else since
        return [("journal_online_id", "in", list(online_cash_journals(self.env))),
                ("state", "in", ONLINE_POSTED), ("amount", ">", 0), ("date", ">=", since)]

    @api.model
    def pending_online_cash(self):
        """The Online cash payments no caja (of any cashier) took yet, newest
        first. Online does not say which user registered them, so every
        cashier sees them all; each one enters a single caja."""
        self._check_cashier()
        payments = self.env["distri.online.payment"].sudo().search(
            self._online_cash_domain(), order="date desc, id desc")
        taken = self.env["distri.caja.movimiento"].sudo().search(
            [("online_payment_id", "in", payments.ids)]).online_payment_id
        return payments - taken

    def take_online(self, online_payment):
        """«Traer a mi caja»: the Online cash payment enters the open session
        as a «Cobro cargado en Online». Only the money moves: the customer's
        account already has it (the sync), so neither an account.payment nor
        a distri.cuenta.movimiento is created."""
        caja = self._check_mine_open()
        pay = online_payment.sudo().exists()
        if not pay:
            raise UserError("Ese cobro de Online ya no está.")
        # two clicks (or two cashiers) at once: the mirror row is written
        # first, so the requests serialize and the later one, retried, finds
        # the movement; the unique index is the last guard
        self.env.cr.execute(
            "UPDATE distri_online_payment SET write_date = write_date WHERE id = %s", [pay.id])
        Movement = self.env["distri.caja.movimiento"].sudo()
        taken = Movement.search([("online_payment_id", "=", pay.id)], limit=1)
        if taken:
            raise UserError("Ese cobro de Online ya está en %s." % (
                "tu caja" if taken.caja_id == caja else "la caja de %s (%s)" % (
                    taken.caja_id.user_id.name, taken.caja_id.date.strftime("%d/%m"))))
        if not pay.filtered_domain(self._online_cash_domain()):
            raise UserError("%s no es un cobro en efectivo de Online de estos días: no se puede "
                            "traer a la caja." % (pay.name or pay.move_name or "Ese pago"))
        customer = pay.partner_id.commercial_partner_id
        who = customer.name or "Cliente %s de Online" % pay.online_partner_id
        try:
            with self.env.cr.savepoint():
                movement = Movement.create({
                    "caja_id": caja.id,
                    "kind": "online",
                    "amount": pay.amount,
                    "partner_id": customer.id or False,
                    "who": who,
                    "online_payment_id": pay.id,
                    "note": " · ".join(
                        x for x in (pay.name or pay.move_name, pay.memo) if x)[:NOTE_MAX] or False,
                })
        except UniqueViolation:
            raise UserError("Ese cobro de Online ya está en una caja.") from None
        caja.message_post(body=Markup(
            "%s trajo a la caja el cobro en efectivo cargado en Online %s del %s: %s, %s.") % (
            self.env.user.name, pay.name or pay.move_name or "",
            pay.date.strftime("%d/%m/%Y") if pay.date else "", who, _money(pay.amount)))
        return movement

    def release_online(self, movement):
        """«Sacar de mi caja»: undo `take_online` while the session is open;
        the payment is listed again for any cashier."""
        caja = self._check_mine_open()
        movement = movement.sudo().exists()
        if not movement or movement.caja_id != caja or movement.kind != "online":
            raise UserError("Ese cobro de Online no está en esta caja.")
        if movement.statement_line_ids:
            raise UserError("Ese cobro ya está en el cierre de la caja.")
        caja.message_post(body=Markup(
            "%s sacó de la caja el cobro en efectivo cargado en Online %s (%s, %s).") % (
            self.env.user.name, movement.online_payment_id.name or movement.note or "",
            movement.who or "", _money(movement.amount)))
        movement.unlink()
        return True

    def _drop_void_online(self):
        """The «Cobro cargado en Online» movements of these open sessions
        whose Online payment was cancelled or reset to draft in Online (a
        later sync), or whose mirror row is gone: they leave the session with
        a note, as `_drop_void_collections` does for the lab's payments. A
        closed session is left as is (its closing booked the money)."""
        for caja in self.sudo().filtered(lambda c: c.state == "open"):
            void = caja.movement_ids.filtered(
                lambda m: m.kind == "online" and not m.statement_line_ids and (
                    not m.online_payment_id or m.online_payment_id.state not in ONLINE_POSTED))
            for move in void:
                pay = move.online_payment_id
                caja.message_post(body=Markup(
                    "Se quitó de la caja el cobro cargado en Online %s de %s (%s): %s.") % (
                    pay.name or move.note or "", move.who or "", _money(move.amount),
                    "en Online quedó %s" % ONLINE_VOID_STATES.get(pay.state, "«%s»" % pay.state)
                    if pay else "ya no está en la copia de Online"))
            void.unlink()
        return True

    def _collections_in_a_caja(self, route):
        """The cash payments of a box already counted in some session (its
        owner is a cashier and they are «Cobros en el local» of his caja)."""
        return self.env["distri.caja.movimiento"].sudo().search(
            [("payment_id", "in", route.payment_ids.ids)])

    @api.model
    def pending_receptions(self):
        """What the cashier can receive: driver routes closed on the phone
        and the open boxes of the other users, oldest first."""
        user = self.env.user
        Route = self.env["distri.route"].sudo()
        routes = Route.search([("kind", "=", "route"), ("state", "=", "closed"),
                               ("company_id", "=", self.env.company.id)], order="date, id")
        boxes = Route.search([("kind", "=", "depot"), ("state", "!=", "settled"),
                              ("driver_id", "!=", user.id),
                              ("company_id", "=", self.env.company.id)], order="date, id")
        # 19.0.1.115.0: another cashier's box whose cash is in his own caja
        # closes with that caja, it is not received again
        taken = self._collections_in_a_caja(boxes).payment_id
        boxes = boxes.filtered(lambda b: not (b.payment_ids & taken))
        # 19.0.1.129.140: «Venta en el local» never takes another cashier's
        from .venta_local import no_recibe_caja
        boxes = boxes.filtered(lambda b: not no_recibe_caja(user, b))
        return routes, boxes

    def receive_route(self, route, counted, papers=(), no_paper_ok=False, difference_mode="",
                      unloaded=(), returns=None, note=""):
        """«Recibir y pasar a la caja»: a driver's route (settled here) or
        another user's box (closed here). Raises CajaQuestion when something
        must be answered first: expenses without paper, or a difference."""
        caja = self._check_mine_open()
        route = route.sudo().exists()
        if not route:
            raise UserError("Esa rendición ya no existe.")
        if route.kind == "route" and route.state != "closed":
            raise UserError("La ruta %s todavía no la cerró el repartidor en el celular."
                            % route.name)
        if route.kind == "depot" and (route.state == "settled" or route.driver_id == caja.user_id):
            raise UserError("Esa caja no se puede recibir.")
        from .venta_local import no_recibe_caja
        if no_recibe_caja(self.env.user, route):
            raise UserError("Esa caja es de otro cajero.")
        if route.kind == "depot":
            counted_in = self._collections_in_a_caja(route)
            if counted_in:
                raise UserError(
                    "Esos cobros ya están en la caja de %s (%s): se cierran con esa caja, no se "
                    "reciben de nuevo." % (", ".join(counted_in.caja_id.user_id.mapped("name")),
                                           ", ".join(counted_in.caja_id.mapped("name"))))
        amount = parse_amount(self.env, counted, allow_zero=True)
        note = " ".join((note or "").split())[:NOTE_MAX]
        papers = {int(x) for x in papers or ()}
        unloaded = {int(x) for x in unloaded or ()}
        returns = {int(k): v for k, v in (returns or {}).items()}
        # the questions first, before anything is written
        open_expenses = route.expense_ids.filtered(lambda e: e.state == "reported") \
            if route.kind == "route" else route.expense_ids.browse()
        without = open_expenses.filtered(lambda e: e.id not in papers)
        if without and not no_paper_ok:
            raise CajaQuestion(
                "%s sin el papel (%s): si seguís, %s y queda a cargo de %s. ¿Seguro?" % (
                    "1 gasto" if len(without) == 1 else "%s gastos" % len(without),
                    _money(sum(without.mapped("amount"))),
                    "se rechaza" if len(without) == 1 else "se rechazan",
                    route.driver_id.name), "sin_papel_ok")
        difference = amount - route.cash_expected
        if route.currency_id.is_zero(difference):
            difference, difference_mode = 0.0, ""
        elif difference_mode not in dict(DIFFERENCE_MODES):
            raise CajaQuestion(
                "%s %s. ¿Queda a cargo de %s o lo trae mañana?" % (
                    "Faltan" if difference < 0 else "Sobran", _money(abs(difference)),
                    route.driver_id.name), "diferencia")
        if route.kind == "route":
            for stop in route.undelivered_stop_ids.filtered(lambda s: not s.unloaded):
                if stop.id in unloaded:
                    stop.unloaded = True
            if route.undelivered_stop_ids.filtered(lambda s: not s.unloaded):
                raise UserError("Tildá «Volvió al depósito» en cada pedido sin entregar.")
        # the returns of a driver's route and (19.0.1.109.0) of another
        # user's depot box: the receiving page asks both
        for ret in route.return_ids.filtered(lambda r: r.settlement_state == "pending"):
            answer = returns.get(ret.id)
            if answer == "received":
                ret.action_received()
            elif answer == "missing":
                ret.action_missing()
        if route.return_ids.filtered(lambda r: r.settlement_state == "pending"):
            raise UserError("Marcá cada devolución: volvió al depósito o no volvió.")
        if route.kind == "route":
            for expense in open_expenses:
                expense.paper_received = expense.id in papers
            if route.journal_id != caja.journal_id:
                route.journal_id = caja.journal_id
        route.cash_counted = amount
        if route.kind == "route":
            route.with_context(distri_caja_defer_post=True).action_settle()
        else:
            route._close_depot_box()
        case = route._cash_case()
        # 19.0.1.129.27 (distri_pedido.caja_v2, models/caja_v2.py): a
        # shortfall and the rejected expenses become the driver's debt in
        # «Deudores varios»; the decision is stored here, the closing reads it
        debt_partner = route._distri_caja_v2_debts(case, difference)
        if case and difference_mode:
            text = dict(DIFFERENCE_MODES)[difference_mode]
            case.write({"driver_explanation": "\n".join(
                x for x in (case.driver_explanation, "%s (recibió %s en %s)%s" % (
                    text, caja.user_id.name, caja.name, ": %s" % note if note else "")) if x)})
            case.message_post(body="Al recibir la rendición: %s." % text)
        movement = self.env["distri.caja.movimiento"].sudo().create({
            "caja_id": caja.id,
            "kind": "rendicion" if route.kind == "route" else "recepcion",
            "amount": amount,
            "route_id": route.id,
            "route_difference": difference,
            "difference_mode": difference_mode or False,
            "who": route.driver_id.name,
            "note": note or False,
            "case_id": case.id or False,
            "debt_partner_id": debt_partner.id or False,
        })
        route.message_post(body=Markup("Recibida en la caja de %s: %s%s.") % (
            caja.user_id.name, _money(amount),
            " (%s %s, %s)" % ("faltan" if difference < 0 else "sobran", _money(abs(difference)),
                              dict(DIFFERENCE_MODES)[difference_mode]) if difference_mode else ""))
        return movement

    @api.model
    def pending_shortages(self):
        """Shortages of a received settlement that the driver said he brings
        («Lo trae mañana») and nobody brought yet."""
        movements = self.env["distri.caja.movimiento"].sudo().search([
            ("difference_mode", "=", "manana"), ("route_difference", "<", 0),
            ("caja_id.company_id", "=", self.env.company.id)])
        # 19.0.1.129.45: a case whose shortage already came in («ajuste») is
        # not pending again, even if «Repuesto» was unchecked afterwards
        brought = set(self.env["distri.caja.movimiento"].sudo().search([
            ("kind", "=", "ajuste"), ("case_id", "in", movements.case_id.ids)]).case_id.ids)
        return movements.filtered(lambda m: m.case_id and m.case_id.state == "open"
                                  and not m.case_id.replenished
                                  and m.case_id.id not in brought)

    def bring_shortage(self, movement):
        """«Lo trajo»: the driver's shortage enters as an «ajuste»."""
        caja = self._check_mine_open()
        movement = movement.sudo().exists()
        if movement not in self.pending_shortages():
            raise UserError("Ese faltante ya no está pendiente.")
        # 19.0.1.129.45: idempotent. A case whose shortage already came in
        # never gets a second «ajuste», even if «Repuesto» was unchecked later
        if self.env["distri.caja.movimiento"].sudo().search_count([
                ("kind", "=", "ajuste"), ("case_id", "=", movement.case_id.id)], limit=1):
            raise UserError("Ese faltante ya lo trajo: está en la caja.")
        amount = -movement.route_difference
        result = self.env["distri.caja.movimiento"].sudo().create({
            "caja_id": caja.id,
            "kind": "ajuste",
            "amount": amount,
            "who": movement.who,
            "note": "Trajo el faltante de %s" % (movement.route_id.name or ""),
            "case_id": movement.case_id.id,
            # 19.0.1.129.27: a shortfall booked as his debt (at the
            # settlement or by the opening entry) is cancelled against the
            # same «Deudores varios» partner; else «Diferencias de caja»
            "debt_partner_id": (movement.debt_partner_id
                                or movement.case_id.debt_partner_id).id or False,
        })
        movement.case_id.write({"replenished": True})
        movement.case_id.message_post(body="Lo trajo: %s, en %s." % (_money(amount), caja.name))
        return result

    # ------------------------------------------------------------ outflows

    def add_outflow(self, chip, amount, who="", partner_id=False, note="", photo=False,
                    document=False, document_name=False):
        """«Salida de caja»: a supplier, an expense, a withdrawal or a bank
        deposit. The amount is positive on the screen and negative here.
        The receipt is a photo (`photo`) or, 19.0.1.103.0, a PDF
        (`document`, gasto.decode_outflow_receipt)."""
        caja = self._check_mine_open()
        if chip not in CHIPS:
            raise UserError("Elegí el tipo de salida.")
        _label, kind, concept = CHIPS[chip]
        value = parse_amount(self.env, amount)
        who = " ".join((who or "").split())[:120]
        note = " ".join((note or "").split())[:NOTE_MAX]
        partner = self.env["res.partner"]
        if partner_id:
            try:
                partner = self.env["res.partner"].sudo().browse(int(partner_id)).exists()
            except (TypeError, ValueError):
                partner = self.env["res.partner"]
        if kind == "proveedor" and not (partner or who):
            raise UserError("Escribí a qué proveedor le pagaste.")
        if kind == "gasto" and not (who or note):
            raise UserError("Escribí a quién le pagaste o qué se compró.")
        # 19.0.1.115.0: the same «Guardar» twice (a double tap, a resent
        # form) is one outflow. The session row is written first, so two
        # requests at once serialize (the later one is retried and finds it).
        self.env.cr.execute("UPDATE distri_caja SET write_date = write_date WHERE id = %s",
                            [caja.id])
        Movement = self.env["distri.caja.movimiento"].sudo()
        twins = Movement.search([
            ("caja_id", "=", caja.id), ("kind", "=", kind), ("concept", "=", concept or False),
            ("amount", "=", -value), ("who", "=", who or partner.name or False),
            ("note", "=", note or False), ("user_id", "=", self.env.user.id),
            ("moment", ">=", fields.Datetime.now() - timedelta(seconds=OUTFLOW_TWIN_SECONDS)),
        ])
        if twins:
            # the same receipt too (another ticket is another outflow)
            stored_photo = _as_bytes(photo and Movement._fields["photo"]._image_process(
                photo, self.env))
            for twin in twins:
                if (_as_bytes(twin.photo) == stored_photo
                        and _as_bytes(twin.document) == _as_bytes(document)):
                    raise DuplicateOutflow(twin)
        if self.currency_id.compare_amounts(value, caja.expected) > 0:
            raise UserError("No alcanza: en la caja tiene que haber %s y querés sacar %s."
                            % (_money(caja.expected), _money(value)))
        return self.env["distri.caja.movimiento"].sudo().create({
            "caja_id": caja.id,
            "kind": kind,
            "concept": concept or False,
            "amount": -value,
            "partner_id": partner.id or False,
            "who": who or partner.name or False,
            "note": note or False,
            "photo": photo or False,
            "document": document or False,
            "document_name": (document_name or "comprobante.pdf") if document else False,
        })

    # ------------------------------------------------------------ closing

    def close_session(self, quantities, other="0", left="0", reason="", expected_seen=None,
                      pendientes_vistos=False):
        """«Cerrar e imprimir»: the bill count, what stays for tomorrow, the
        reason of a difference; then the accounting and the case.

        19.0.1.129.101: the counter sales nobody finished
        (sale.order._distri_pendientes_mostrador) are written in the closing
        note, with whether the cashier ticked «Ya lo vi»
        (`pendientes_vistos`). They never block the closing and never count
        in what the caja expects, counts or its difference."""
        caja = self._check_mine_open()
        caja._sync_own_collections()
        currency = caja.currency_id
        if expected_seen not in (None, ""):
            try:
                seen = float(expected_seen)
            except (TypeError, ValueError):
                seen = None
            if seen is not None and currency.compare_amounts(seen, caja.expected):
                raise UserError("Entró un movimiento mientras contabas: ahora tiene que haber %s. "
                                "Revisá el conteo." % _money(caja.expected))
        Denomination = self.env["distri.caja.denominacion"].sudo().with_context(active_test=False)
        rows = []
        for key, value in (quantities or {}).items():
            quantity = parse_quantity(value)
            if not quantity:
                continue
            denomination = Denomination.browse(int(key)).exists()
            if not denomination:
                raise UserError("Ese billete no existe.")
            rows.append((denomination, quantity))
        other_amount = parse_amount(self.env, other, allow_zero=True)
        counted = sum(d.value * q for d, q in rows) + other_amount
        left_amount = parse_amount(self.env, left, allow_zero=True)
        if currency.compare_amounts(left_amount, counted) > 0:
            raise UserError("No puede quedar para mañana más de lo contado (%s)." % _money(counted))
        difference = counted - caja.expected
        reason = (reason or "").strip()[:1000]
        if not currency.is_zero(difference) and not reason:
            raise CajaQuestion("%s %s. Escribí el motivo de la diferencia." % (
                "Faltan" if difference < 0 else "Sobran", _money(abs(difference))), "motivo")
        # the cashier's own boxes close with the session: their cash is here
        for box in caja._own_boxes():
            box.cash_counted = box.cash_expected
            box._close_depot_box()
            box.message_post(body="Cerrada con %s." % caja.name)
        caja.count_ids.unlink()
        caja.write({
            "count_ids": [(0, 0, {"denomination_id": d.id, "value": d.value, "quantity": q})
                          for d, q in rows],
            "other_amount": other_amount,
            "left_for_tomorrow": left_amount,
            "withdrawn": counted - left_amount,
            "reason": reason or False,
            "state": "closed",
            "closed_at": fields.Datetime.now(),
            "closed_by_id": self.env.user.id,
        })
        caja._post_closing()
        if not currency.is_zero(caja.difference):
            caja._open_difference_case()
        caja.message_post(body="Caja cerrada por %s: tenía que haber %s, se contó %s%s. Queda "
                               "para mañana %s, se retira %s.%s" % (
            self.env.user.name, _money(caja.expected), _money(caja.counted),
            " (diferencia %s)" % _money(caja.difference) if caja.difference else "",
            _money(caja.left_for_tomorrow), _money(caja.withdrawn),
            " Cierre n.º %s: reemplaza al anterior." % (len(caja.closing_ids) + 1)
            if caja.closing_ids else ""))
        caja._note_pendientes_mostrador(pendientes_vistos)
        return caja

    def _note_pendientes_mostrador(self, vistos=False):
        """19.0.1.129.101: what was pending at the counter when the caja
        closed, in its chatter. Read only for the sales and for the caja's
        amounts."""
        self.ensure_one()
        rows = self.env["sale.order"]._distri_pendientes_mostrador(company=self.company_id)
        if not rows:
            return
        from markupsafe import Markup, escape
        self.message_post(body=Markup(
            "<p>Al cerrar había %s sin terminar (%s):</p><ul>%s</ul>") % (
            "1 venta de mostrador" if len(rows) == 1 else "%s ventas de mostrador" % len(rows),
            "%s marcó «Ya lo vi»" % self.env.user.name if vistos
            else "sin la marca «Ya lo vi»",
            Markup("").join(Markup("<li>%s</li>") % escape(r["linea"]) for r in rows)))

    def _open_difference_case(self):
        self.ensure_one()
        # 19.0.1.129.27 (distri_pedido.caja_v2): the cashier's shortfall is
        # his debt in «Deudores varios» (the closing booked it so)
        debt = self._distri_cashier_debt_partner()
        if self.case_id and self.case_id.state == "open":
            vals = {"amount": self.difference}
            if debt or self.case_id.debt_partner_id:
                vals["debt_partner_id"] = debt.id or False
            self.case_id.write(vals)
            return self.case_id
        vals = {
            "caja_id": self.id,
            "kind": "cash",
            "amount": self.difference,
            "candidates": "%s al cerrar la caja: tenía que haber %s y se contó %s." % (
                "Faltante" if self.difference < 0 else "Sobrante",
                _money(self.expected), _money(self.counted)),
            "driver_explanation": self.reason or False,
        }
        if debt:
            vals["debt_partner_id"] = debt.id
        case = self.env["distri.route.case"].sudo().create(vals)
        self.case_id = case
        return case

    def _distri_cashier_debt_partner(self):
        """19.0.1.129.27: the cashier's partner when his count is short and
        distri_pedido.caja_v2 is on, else an empty recordset."""
        from .caja_v2 import caja_v2_on, employee_partner
        self.ensure_one()
        if self.difference < 0 and not self.currency_id.is_zero(self.difference) \
                and caja_v2_on(self.env):
            return employee_partner(self.user_id)
        return self.env["res.partner"]

    def _later_caja(self):
        """A later session of the same cashier (a later day, or any open
        one): it blocks reopening this one."""
        self.ensure_one()
        caja = self.sudo()
        return caja.search([("user_id", "=", caja.user_id.id), ("id", "!=", caja.id),
                            ("company_id", "=", caja.company_id.id),
                            "|", ("date", ">", caja.date), ("state", "=", "open")],
                           order="date desc, id desc", limit=1)

    def reopen_block(self, user=None):
        """Why the session cannot be reopened now, or "" when it can (the
        guard of `action_reopen`, also used by the pages to show the
        button)."""
        self.ensure_one()
        user = user or self.env.user
        caja = self.sudo()
        if caja.state != "closed":
            return "La caja está abierta."
        later = caja._later_caja()
        if later:
            day = later.date.strftime("%d/%m")
            if later.user_id == user:
                return "Ya abriste la caja del %s: solo se reabre la última." % day
            return "%s ya abrió la caja del %s: solo se reabre la última." % (
                caja.user_id.name, day)
        return ""

    def can_reopen_now(self, user=None):
        self.ensure_one()
        user = user or self.env.user
        return can_reopen_caja(user, self.sudo()) and not self.reopen_block(user)

    def action_reopen(self, reason):
        """Reopen a closed session (19.0.1.105.0: its own cashier, or
        gerencia for any cashier; the latest one of that cashier only): the
        closing is kept in the history, its statement is undone and its
        case closed. The next closing rebuilds everything."""
        self.ensure_one()
        user = self.env.user
        caja = self.sudo()
        if not can_reopen_caja(user, caja):
            raise AccessError("Solo el cajero de esa caja o gerencia la reabren.")
        reason = " ".join((reason or "").split())[:REOPEN_REASON_MAX]
        if not reason:
            raise CajaQuestion("Escribí el motivo para reabrir la caja.", "motivo")
        block = caja.reopen_block(user)
        if block:
            raise UserError(block)
        replaced = caja._keep_closing(user, reason)
        caja._undo_closing()
        if caja.case_id.state == "open":
            caja.case_id.write({"state": "closed", "resolution": "Caja reabierta por %s: %s" % (
                user.name, reason)})
            caja.case_id.message_post(body="Caja reabierta por %s: %s. El caso queda cerrado; "
                                           "si al volver a cerrar hay diferencia, se abre otro."
                                      % (user.name, reason))
        caja.write({"state": "open", "closed_at": False, "closed_by_id": False,
                    "case_id": False, "reopen_count": caja.reopen_count + 1})
        caja.message_post(body="Caja reabierta por %s. Motivo: %s. El próximo cierre reemplaza al "
                               "cierre n.º %s (se contó %s)." % (
            user.name, reason, replaced.number, _money(replaced.counted)))
        return True

    def _keep_closing(self, user, reason):
        """The closing about to be replaced, as a distri.caja.cierre."""
        self.ensure_one()
        bills = self.count_ids.filtered("quantity").sorted("value", reverse=True)
        return self.env["distri.caja.cierre"].sudo().create({
            "caja_id": self.id,
            "number": len(self.closing_ids) + 1,
            "closed_at": self.closed_at,
            "closed_by_id": self.closed_by_id.id or False,
            "expected": self.expected,
            "counted": self.counted,
            "difference": self.difference,
            "reason": self.reason or False,
            "left_for_tomorrow": self.left_for_tomorrow,
            "withdrawn": self.withdrawn,
            "other_amount": self.other_amount,
            "bills": " · ".join("%s × %s" % (_money(c.value), c.quantity) for c in bills) or False,
            "movement_count": len(self.movement_ids),
            "statement_name": self.statement_id.name or False,
            "case_id": self.case_id.id or False,
            "reopened_at": fields.Datetime.now(),
            "reopened_by_id": user.id,
            "reopen_reason": reason,
        })

    # ------------------------------------------------------------ label

    def _label_values(self):
        """The closing label: date, cashier, the bill count and the total."""
        self.ensure_one()
        rows = [{"value": _money(c.value).replace("$ ", ""), "quantity": c.quantity,
                 "subtotal": _money(c.subtotal).replace("$ ", "")}
                for c in self.count_ids.filtered("quantity").sorted("value", reverse=True)]
        return {
            "date": self.date.strftime("%d/%m/%Y"),
            "cashier": self.user_id.name or "",
            "rows": rows,
            "other": _money(self.other_amount).replace("$ ", "") if self.other_amount else "",
            "total": _money(self.counted),
        }

    def action_open_reopen(self):
        self.ensure_one()
        if not can_reopen(self.env.user):
            raise AccessError("Solo gerencia reabre una caja cerrada desde acá.")
        block = self.reopen_block()
        if block:
            raise UserError(block)
        return {
            "type": "ir.actions.act_window",
            "name": "Reabrir la caja",
            "res_model": "distri.caja.reabrir",
            "view_mode": "form",
            "target": "new",
            "context": {"default_caja_id": self.id},
        }

    def action_print_label(self):
        return self.env.ref("distri_pedido.report_caja_cierre").report_action(self, config=False)


class DistriCajaMovimiento(models.Model):
    _name = "distri.caja.movimiento"
    _description = "Movimiento de la caja del día"
    _order = "moment desc, id desc"
    _rec_name = "label"

    caja_id = fields.Many2one("distri.caja", string="Caja", required=True, ondelete="cascade",
                              index=True, readonly=True)
    company_id = fields.Many2one(related="caja_id.company_id", store=True)
    currency_id = fields.Many2one(related="caja_id.currency_id")
    moment = fields.Datetime(string="Hora", required=True, readonly=True,
                             default=fields.Datetime.now)
    kind = fields.Selection(MOVEMENT_KINDS, string="Tipo", required=True, readonly=True)
    concept = fields.Selection(EXPENSE_CONCEPTS, string="Concepto", readonly=True)
    amount = fields.Monetary(string="Importe", required=True, readonly=True,
                             help="Positivo: entra a la caja. Negativo: sale.")
    partner_id = fields.Many2one("res.partner", string="Cliente o proveedor", readonly=True)
    who = fields.Char(string="A quién / de quién", readonly=True)
    note = fields.Char(string="Nota", readonly=True)
    photo = fields.Image(string="Comprobante", max_width=2000, max_height=2000,
                         attachment=True, readonly=True)
    # 19.0.1.103.0: a PDF receipt (a transfer to a supplier, a bank deposit)
    document = fields.Binary(string="Comprobante (PDF)", attachment=True, readonly=True)
    document_name = fields.Char(string="Archivo del comprobante", readonly=True)
    has_receipt = fields.Boolean(string="Con comprobante", compute="_compute_has_receipt")
    payment_id = fields.Many2one("account.payment", string="Pago", readonly=True,
                                 ondelete="restrict")
    box_id = fields.Many2one("distri.route", string="Caja depósito", readonly=True)
    route_id = fields.Many2one("distri.route", string="Rendición recibida", readonly=True,
                               ondelete="restrict")
    route_difference = fields.Monetary(string="Diferencia de la rendición", readonly=True)
    difference_mode = fields.Selection(DIFFERENCE_MODES, string="La diferencia", readonly=True)
    case_id = fields.Many2one("distri.route.case", string="Caso", readonly=True)
    user_id = fields.Many2one("res.users", string="Cargó", readonly=True,
                              default=lambda self: self.env.user)
    statement_line_ids = fields.Many2many("account.bank.statement.line",
                                          string="Líneas del extracto", readonly=True)
    label = fields.Char(string="Detalle", compute="_compute_label")

    # 19.0.1.117.0: the Online cash payment brought in («Cobro cargado en
    # Online»); a mirror row that disappears leaves the open caja
    # (`_drop_void_online`), its number stays in `note`
    online_payment_id = fields.Many2one("distri.online.payment", string="Cobro en Online",
                                        readonly=True, index=True, ondelete="set null")
    online_payment_label = fields.Char(string="Número en Online",
                                       compute="_compute_online_payment_label")

    # 19.0.1.129.27 (distri_pedido.caja_v2, models/caja_v2.py): the route
    # of an «Adelanto para la ruta», and the employee whose «Deudores varios»
    # this movement debits or credits (an advance, a settlement's shortfall,
    # the «ajuste» that cancels it)
    advance_route_id = fields.Many2one("distri.route", string="Ruta del adelanto", readonly=True,
                                       index=True, ondelete="restrict")
    debt_partner_id = fields.Many2one("res.partner", string="Deuda en Deudores varios de",
                                      readonly=True, ondelete="restrict")

    _online_payment_unique = models.UniqueIndex(
        "(online_payment_id) WHERE online_payment_id IS NOT NULL",
        "Ese cobro de Online ya está en una caja.")
    _payment_unique = models.UniqueIndex("(payment_id) WHERE payment_id IS NOT NULL",
                                         "Ese cobro ya está en una caja.")
    _route_unique = models.UniqueIndex("(route_id) WHERE route_id IS NOT NULL",
                                       "Esa rendición ya se recibió.")

    def _compute_online_payment_label(self):
        # the cashier has no access to the mirror: its number through sudo
        for move in self:
            pay = move.sudo().online_payment_id
            move.online_payment_label = ("%s del %s" % (
                pay.name or pay.move_name or "", pay.date.strftime("%d/%m/%Y") if pay.date else "")
                ).strip() if pay else False

    @api.depends("photo", "document")
    def _compute_has_receipt(self):
        for move in self:
            move.has_receipt = bool(move.photo or move.document)

    @api.depends("kind", "concept", "who", "partner_id.name", "route_id.name", "note",
                 "advance_route_id.name")
    def _compute_label(self):
        kinds = dict(MOVEMENT_KINDS)
        concepts = dict(EXPENSE_CONCEPTS)
        for move in self:
            title = concepts.get(move.concept) if move.kind == "gasto" and move.concept \
                else kinds.get(move.kind, "")
            if move.kind == "retiro":
                title = "Retiro del dueño"
            if move.kind == "rendicion":
                detail = move.route_id.name or move.who
            elif move.kind == "recepcion":
                detail = "de %s" % (move.who or move.route_id.driver_id.name or "")
            elif move.kind == "adelanto":
                detail = move.advance_route_id.name or move.who
            else:
                detail = move.partner_id.name or move.who or move.note or ""
            move.label = " · ".join(x for x in (title, detail) if x)


class DistriCajaConteo(models.Model):
    _name = "distri.caja.conteo"
    _description = "Conteo de billetes de la caja"
    _order = "value desc"

    caja_id = fields.Many2one("distri.caja", string="Caja", required=True, ondelete="cascade",
                              index=True)
    currency_id = fields.Many2one(related="caja_id.currency_id")
    denomination_id = fields.Many2one("distri.caja.denominacion", string="Billete",
                                      required=True, ondelete="restrict")
    value = fields.Integer(string="Valor", required=True,
                           help="El valor del billete al contar (no cambia si después se "
                                "edita la lista).")
    quantity = fields.Integer(string="Cantidad", required=True, default=0)
    subtotal = fields.Monetary(string="Total", compute="_compute_subtotal", store=True)

    @api.depends("value", "quantity")
    def _compute_subtotal(self):
        for row in self:
            row.subtotal = row.value * row.quantity

    @api.constrains("quantity")
    def _check_quantity(self):
        if any(r.quantity < 0 for r in self):
            raise ValidationError("La cantidad no puede ser negativa.")


class DistriCajaCierre(models.Model):
    """19.0.1.105.0: a closing replaced by a later one (the session was
    reopened). Written by `DistriCaja._keep_closing`, never edited."""
    _name = "distri.caja.cierre"
    _description = "Cierre de caja reemplazado"
    _order = "caja_id, number"

    caja_id = fields.Many2one("distri.caja", string="Caja", required=True, ondelete="cascade",
                              index=True, readonly=True)
    user_id = fields.Many2one(related="caja_id.user_id", store=True, string="Cajero")
    company_id = fields.Many2one(related="caja_id.company_id", store=True)
    currency_id = fields.Many2one(related="caja_id.currency_id")
    number = fields.Integer(string="Cierre n.º", readonly=True)
    closed_at = fields.Datetime(string="Cerrada el", readonly=True)
    closed_by_id = fields.Many2one("res.users", string="La cerró", readonly=True)
    expected = fields.Monetary(string="Tenía que haber", readonly=True)
    counted = fields.Monetary(string="Se contó", readonly=True)
    difference = fields.Monetary(string="Diferencia", readonly=True)
    reason = fields.Text(string="Motivo de la diferencia", readonly=True)
    left_for_tomorrow = fields.Monetary(string="Quedaba para mañana", readonly=True)
    withdrawn = fields.Monetary(string="Se retiraba", readonly=True)
    other_amount = fields.Monetary(string="Monedas / otros", readonly=True)
    bills = fields.Char(string="Billetes", readonly=True)
    movement_count = fields.Integer(string="Movimientos", readonly=True)
    statement_name = fields.Char(string="Extracto (deshecho)", readonly=True)
    case_id = fields.Many2one("distri.route.case", string="Caso de la diferencia", readonly=True,
                              ondelete="set null")
    reopened_at = fields.Datetime(string="Reabierta el", readonly=True)
    reopened_by_id = fields.Many2one("res.users", string="La reabrió", readonly=True)
    reopen_reason = fields.Text(string="Motivo de reabrir", readonly=True)


class DistriCajaReabrir(models.TransientModel):
    _name = "distri.caja.reabrir"
    _description = "Reabrir una caja cerrada"

    caja_id = fields.Many2one("distri.caja", required=True)
    reason = fields.Text(string="Motivo", required=True)

    def action_confirm(self):
        self.ensure_one()
        self.caja_id.action_reopen(self.reason)
        return {"type": "ir.actions.act_window_close"}


class ReportCajaCierre(models.AbstractModel):
    _name = "report.distri_pedido.caja_cierre_documento"
    _description = "Etiqueta del cierre de caja"

    @api.model
    def _get_report_values(self, docids, data=None):
        cajas = self.env["distri.caja"].sudo().browse(docids)
        return {"doc_ids": docids, "doc_model": "distri.caja", "docs": cajas,
                "labels": [c._label_values() for c in cajas]}
