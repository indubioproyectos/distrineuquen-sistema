"""«Cobro en efectivo» (19.0.1.92.0, controllers/cobro.py, page /cobro).

Any internal user who receives cash from a customer, anywhere (a driver off
his route, a seller, the depot), registers it on the spot: against one open
invoice or «a cuenta». It is posted at once like the depot cash
(models/deposito.py): a customer payment in «Caja depósito» (CDEP) on the
user's cash box of the day (distri.route kind «depot», _depot_route_for), so
«Cierre de caja depósito» counts it and closes it with the rest of that
user's cash. Each registration is a `distri.cash.collection` row on that box;
the box's expected cash adds them (models/reparto.py _compute_totals).

Checks, all before any sudo: an internal user; a real commercial customer
(not a generic contact; a seller without Administración never reaches a
distributor's account, models/lista_oculta.py); an amount above zero; the
invoice, when one is chosen, posted, open and of that customer, and the
amount not above what it still owes. The same user, customer, amount and
invoice again within DUPLICATE_MINUTES is refused unless confirmed (a double
tap or a page sent twice). An amount above the customer's debt (the
statement balance, models/estado_cuenta.py) is asked first (19.0.1.99.0,
audit F4): the difference stays in his favor.

19.0.1.125.0 (pendientes L2): the invoices to choose come from the account
statement (rows still owed, `_distri_statement_rows`), so /cobro and the
statement never disagree: this Odoo's invoices and the old Odoo Online ones
(distri.cuenta.movimiento, marked «Online»). An Online invoice is paid with a
payment that is NOT reconciled (there is no invoice in this Odoo) and never
goes oldest first: its memo ends with the invoice number and
account.payment.distri_history_invoice_id links it by id to that history
row, which the statement's red then clears (mark_owed, pass 1b). The amount
may be partial, never above what the row still owes. It is not linked
through distri.cuenta.movimiento.lab_payment_id: that would make it Online
money the caja leaves out (distri.caja._not_plain_cash). The box and the
journal are the same as for any other /cobro cash.

19.0.1.129.20: an external seller (res.users._distri_is_external_seller)
only finds and reaches his own customers (res.users._distri_customer_ids_limit):
the search (`_cash_partner_domain`, `_cash_visible`, also used by
/comprobantes) leaves the others out and `_cash_partner` refuses them with
an AccessError. «Cliente nuevo» still creates a customer, which is then his.
"""
import re
from datetime import date, timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .lista_oculta import MAYORISTA_FUERA, ve_mayoristas
from .reparto import _money
from .reparto_cliente import today_ar
from .venta_flexible import venta_flexible_on

THOUSANDS_RE = re.compile(r"\d{1,3}(\.\d{3})+")
# «1500.5»: a decimal dot after four digits or more is not a thousands dot
DOT_DECIMAL_RE = re.compile(r"\d{4,}\.\d{1,2}")
AMBIGUOUS = ("No se entiende el importe «%s»: escribí 1500 (o 1.500) para mil quinientos, y "
             "usá la coma para los centavos (1500,50).")
# open route states where a stop may still be collected by the driver
OPEN_ROUTE_STATES = ("draft", "on_route")
DUPLICATE_MINUTES = 5
# 19.0.1.116.0: was 100.000.000, too low for a whole day's cash or a big transfer
MAX_AMOUNT = 10000000000.0
TOO_BIG = ("El importe «%s» es demasiado grande: el máximo es $ 10.000.000.000. "
           "Revisá que no sobren ceros.")
NOTE_MAX_LENGTH = 200
SEARCH_LIMIT = 20
OPEN_INVOICES_LIMIT = 30
RECENT_ROWS = 10
NOT_A_CUSTOMER = "Ese cliente no existe o no se puede cobrar desde acá."
NOT_HIS_CUSTOMER = "Ese cliente no es tuyo: solo podés ver y cobrar a tus clientes."


class DuplicateCashError(UserError):
    """The same cash was registered a moment ago: the page asks first."""


class OverDebtWarning(UserError):
    """19.0.1.99.0 (audit F4): the amount is more than the customer owes; the
    page asks first («deuda_ok»)."""
    field = "deuda_ok"


class RouteCashWarning(UserError):
    """The order is on a route (19.0.1.93.0): the page asks first. `field` is
    the form flag that confirms it («ruta_ok», or «forzar» for
    administración over a driver's collection)."""

    def __init__(self, message, field="ruta_ok"):
        super().__init__(message)
        self.field = field


class AccountPaymentHistoryInvoice(models.Model):
    _inherit = "account.payment"

    distri_history_invoice_id = fields.Many2one(
        "distri.cuenta.movimiento", string="Factura del sistema anterior", index=True,
        readonly=True, copy=False, ondelete="set null",
        help="Factura de la historia del sistema anterior que paga este cobro de /cobro.")


class DistriCashCollection(models.Model):
    _name = "distri.cash.collection"
    _description = "Cobro en efectivo"
    _order = "create_date desc, id desc"
    _rec_name = "memo"

    route_id = fields.Many2one("distri.route", string="Caja", required=True, readonly=True,
                               index=True, ondelete="restrict")
    user_id = fields.Many2one("res.users", string="Cobró", required=True, readonly=True,
                              index=True)
    partner_id = fields.Many2one("res.partner", string="Cliente", required=True, readonly=True,
                                 index=True)
    invoice_id = fields.Many2one("account.move", string="Factura", readonly=True)
    company_id = fields.Many2one(related="route_id.company_id", store=True)
    currency_id = fields.Many2one(related="route_id.currency_id")
    amount = fields.Monetary(string="Importe", required=True, readonly=True)
    note = fields.Char(string="Nota", readonly=True)
    memo = fields.Char(string="Detalle", readonly=True)
    payment_id = fields.Many2one("account.payment", string="Pago", readonly=True)

    # ------------------------------------------------------------ checks

    @api.model
    def _cash_check_user(self):
        user = self.env.user
        if user._is_public() or user.share:
            raise AccessError("El cobro en efectivo es solo para el personal.")
        return user

    @api.model
    def _cash_excluded_partner_ids(self):
        """Never a customer (19.0.1.93.0, C2): the companies, the partners of
        internal users (archived ones too) and the public user."""
        Users = self.env["res.users"].sudo().with_context(active_test=False)
        partners = (self.env["res.company"].sudo().search([]).partner_id
                    | Users.search([("share", "=", False)]).partner_id)
        public = self.env.ref("base.public_user", raise_if_not_found=False)
        if public:
            partners |= public.sudo().partner_id
        return partners.ids

    @api.model
    def _cash_partner_domain(self):
        domain = [("parent_id", "=", False), ("distri_generic_partner", "=", False),
                  ("id", "not in", self._cash_excluded_partner_ids())]
        # 19.0.1.115.0: the wholesale customers only for administración,
        # gerencia and the system administrators (lista_oculta.ve_mayoristas)
        if not ve_mayoristas(self.env.user):
            domain += MAYORISTA_FUERA
        # 19.0.1.129.20: an external seller, only his customers
        allowed = self.env.user._distri_customer_ids_limit()
        if allowed is not None:
            domain += [("id", "in", list(allowed))]
        return domain

    @api.model
    def _cash_visible(self, partners):
        """The partners without a wholesale price list, for the users that do
        not see the wholesale customers (the rest is in the domain above)."""
        allowed = self.env.user._distri_customer_ids_limit()
        if allowed is not None:
            # 19.0.1.129.20: an external seller, only his customers
            partners = partners.filtered(lambda p: p.commercial_partner_id.id in allowed)
        if ve_mayoristas(self.env.user):
            return partners
        return partners.filtered(lambda p: not p._distri_es_distribuidora())

    @api.model
    def _cash_partner(self, partner_id):
        """The commercial customer the user may collect from, with sudo."""
        self._cash_check_user()
        try:
            wanted = int(partner_id or 0)
        except (TypeError, ValueError):
            wanted = 0
        Partner = self.env["res.partner"].sudo()
        target = Partner.browse(wanted).exists() if wanted > 0 else Partner
        if target and not self.env.user._distri_may_reach_customer(target):
            raise AccessError(NOT_HIS_CUSTOMER)
        partner = Partner.search([("id", "=", wanted)] + self._cash_partner_domain(),
                                 limit=1) if wanted > 0 else Partner
        partner = self._cash_visible(partner)
        if not partner:
            raise UserError(NOT_A_CUSTOMER)
        return partner

    @api.model
    def _cash_amount(self, amount):
        """«1.500», «1500,50», «1.500,50» or «1500.5» -> float (Argentine
        style first: a dot followed by three digits groups thousands). «1.5»
        is refused as ambiguous (19.0.1.93.0, C12)."""
        typed = str(amount if amount is not None else "").strip()
        raw = typed.replace("$", "").replace(" ", "")
        if "," in raw:
            whole = raw.split(",", 1)[0]
            if "." in whole and not THOUSANDS_RE.fullmatch(whole):
                raise UserError(AMBIGUOUS % typed)
            raw = raw.replace(".", "").replace(",", ".")
        elif THOUSANDS_RE.fullmatch(raw):
            raw = raw.replace(".", "")
        elif "." in raw and not DOT_DECIMAL_RE.fullmatch(raw):
            raise UserError(AMBIGUOUS % typed)
        try:
            value = round(float(raw), 2)
        except (TypeError, ValueError):
            value = 0.0
        if value > MAX_AMOUNT:
            raise UserError(TOO_BIG % typed)
        if not value > 0:
            raise UserError("Poné un importe mayor que cero.")
        return value

    @api.model
    def _cash_invoice(self, partner, invoice_id, amount):
        if not invoice_id:
            return self.env["account.move"]
        try:
            wanted = int(invoice_id)
        except (TypeError, ValueError):
            wanted = 0
        invoice = self.env["account.move"].sudo().browse(wanted).exists() if wanted > 0 \
            else self.env["account.move"]
        if not invoice or invoice.move_type != "out_invoice" or invoice.state != "posted" \
                or invoice.commercial_partner_id != partner:
            raise UserError("Esa factura no es de este cliente.")
        if invoice.amount_residual <= 0.004:
            raise UserError("Esa factura ya está pagada.")
        if amount > invoice.amount_residual + 0.004:
            raise UserError("El importe supera lo que falta pagar de la factura (%s). Cobrá ese "
                            "saldo o registralo «a cuenta»." % _money(invoice.amount_residual))
        return invoice

    @api.model
    def _cash_history(self, partner, history_id, amount):
        """The Odoo Online invoice (distri.cuenta.movimiento) of `partner`
        that is still owed on his statement, and what it owes; refused when
        it is not his, not in the statement or already paid, or when
        `amount` is above what it owes."""
        History = self.env["distri.cuenta.movimiento"].sudo()
        if not history_id:
            return History, 0.0
        try:
            wanted = int(history_id)
        except (TypeError, ValueError):
            wanted = 0
        history = History.browse(wanted).exists() if wanted > 0 else History
        if not history or history.partner_id != partner:
            raise UserError("Esa factura no es de este cliente.")
        row = next((r for r in partner._distri_statement_rows()
                    if r.get("history_id") == history.id), None)
        owed = row["owed"] if row else 0.0
        if owed <= 0.004:
            raise UserError("Esa factura ya está pagada.")
        if amount > owed + 0.004:
            raise UserError("El importe supera lo que falta pagar de la factura (%s). Cobrá ese "
                            "saldo o registralo «a cuenta»." % _money(owed))
        return history, owed

    @api.model
    def _cash_duplicate(self, user, partner, amount, invoice, history=None):
        since = fields.Datetime.now() - timedelta(minutes=DUPLICATE_MINUTES)
        return self.sudo().search([
            ("user_id", "=", user.id), ("partner_id", "=", partner.id),
            ("amount", "=", amount), ("invoice_id", "=", invoice.id or False),
            ("payment_id.distri_history_invoice_id", "=", history.id if history else False),
            ("create_date", ">=", since)], limit=1)

    # ------------------------------------------------------------ routes (C1)

    @api.model
    def _cash_route_stops(self, partner, invoice=None):
        """Stops of the customer's orders (only the invoice's orders when one
        is chosen) on delivery routes not settled yet."""
        Stop = self.env["distri.route.stop"].sudo()
        if invoice:
            orders = invoice.sudo().invoice_line_ids.sale_line_ids.order_id
            domain = [("order_id", "in", orders.ids)]
        else:
            domain = [("partner_id", "child_of", partner.id)]
        return Stop.search(domain + [("route_id.kind", "=", "route"),
                                     ("route_id.state", "!=", "settled")])

    @api.model
    def _cash_route_day(self, route):
        return "de hoy" if route.date == today_ar() else "del %s" % route.date.strftime("%d/%m")

    @api.model
    def _cash_stop_collected(self, stop):
        """What the driver already took for the stop (visit synced)."""
        return stop.cash_amount + (stop.transfer_amount if stop.transfer == "yes" else 0.0)

    @api.model
    def _cash_route_note(self, stop):
        """The line /cobro shows for an order on a route."""
        route = stop.route_id
        driver = route.driver_id.name or "el repartidor"
        if stop.state == "pending":
            return "Este pedido está en la ruta de %s %s: si ya le pagó al repartidor, no lo " \
                   "cobres de nuevo." % (driver, self._cash_route_day(route))
        collected = self._cash_stop_collected(stop)
        if collected > 0:
            return "%s ya cobró %s por el pedido %s en la ruta %s." % (
                driver, _money(collected), stop.order_id.name, self._cash_route_day(route))
        return ""

    @api.model
    def _cash_check_routes(self, partner, invoice, route_ok=False, force=False):
        """C1: ask before collecting an order the driver may still collect,
        refuse one he already collected (unless administración forces it)."""
        stops = self._cash_route_stops(partner, invoice)
        collected = stops.filtered(lambda s: s.state != "pending"
                                   and self._cash_stop_collected(s) > 0)
        if invoice and collected:
            notes = " ".join(self._cash_route_note(s) for s in collected)
            if not self.env.user.has_group("distri_pedido.grupo_administracion"):
                raise UserError("%s No se puede cobrar de nuevo esta factura: lo rinde el "
                                "repartidor. Si de verdad pagó dos veces, que lo registre "
                                "administración." % notes)
            if not force:
                raise RouteCashWarning("%s ¿Cobrar igual? El cliente va a quedar con saldo a "
                                       "favor si es el mismo pago." % notes, field="forzar")
        pending = stops.filtered(lambda s: s.state == "pending"
                                 and s.route_id.state in OPEN_ROUTE_STATES)
        asked = pending | (collected if not invoice else collected.browse())
        if asked and not route_ok:
            raise RouteCashWarning(" ".join(n for n in map(self._cash_route_note, asked) if n))
        return stops

    # ------------------------------------------------------------ register

    @api.model
    def _cash_memo(self, user, route, invoice, note, history=None):
        return self._cash_memo_day(user, route.date, invoice, note, history)

    @api.model
    def _cash_memo_day(self, user, day, invoice, note, history=None):
        """19.0.1.128.0: also the memo of a cashier's «Cobrar» cash (no box,
        models/cobrar.py)."""
        parts = ["Efectivo", "cobró %s" % user.name, "caja %s" % day.strftime("%d/%m")]
        if history:
            # 19.0.1.125.0: the Online invoice number last, as the cash sheets
            # write it («… · planilla 17/11 · 0001/2026/07986»)
            return " · ".join(parts + ([note] if note else []) + [history.comprobante or ""])
        parts.append(invoice.name if invoice else "a cuenta")
        if note:
            parts.append(note)
        return " · ".join(parts)

    @api.model
    def _cash_target_label(self, invoice, history):
        if history:
            return "factura %s (sistema anterior)" % (history.comprobante or "")
        return "factura %s" % invoice.name if invoice else "a cuenta"

    @api.model
    def cash_register(self, partner_id, amount, invoice_id=False, note="", confirmed=False,
                      route_ok=False, force=False, over_ok=False, history_id=False):
        """Register and post one cash payment (see the module docstring).
        `invoice_id` is an invoice of this Odoo, `history_id` an Odoo Online
        invoice of the statement (19.0.1.125.0); neither: «a cuenta».
        Raises DuplicateCashError when it looks like a repeat and
        `confirmed` is not set, RouteCashWarning when the order is on a
        route and `route_ok` (or `force`) is not set, OverDebtWarning when
        the amount is above the debt and `over_ok` is not set."""
        user = self._cash_check_user()
        partner = self._cash_partner(partner_id)
        amount = self._cash_amount(amount)
        if invoice_id and history_id:
            raise UserError("Elegí una sola factura.")
        invoice = self._cash_invoice(partner, invoice_id, amount)
        history, _owed = self._cash_history(partner, history_id, amount)
        note = " ".join((note or "").split())[:NOTE_MAX_LENGTH]
        if history:
            # an Online invoice is older than any route of this Odoo
            stops = self.env["distri.route.stop"].sudo()
        else:
            stops = self._cash_check_routes(partner, invoice, route_ok=route_ok, force=force)
        if not over_ok:
            self._cash_check_debt(partner, amount)
        # two pages sent at the same time for one customer: touching his row
        # makes the second wait, fail to serialize and be retried by Odoo,
        # and the retry sees the first one below
        self.env.cr.execute("UPDATE res_partner SET write_date = write_date WHERE id = %s",
                            [partner.id])
        previous = self._cash_duplicate(user, partner, amount, invoice, history)
        target = self._cash_target_label(invoice, history)
        if previous and not confirmed:
            raise DuplicateCashError(
                "Ya registraste %s de %s%s hace un momento (%s). Si es otro cobro, confirmalo." % (
                    _money(amount), partner.name,
                    " a cuenta" if target == "a cuenta" else " por la %s" % target,
                    previous.memo))
        # every check passed: the box, the payment and the row with sudo, as
        # the depot delivery does (customer payments are otherwise reserved
        # to grupo_cobros, models/permisos_cobros.py)
        company = invoice.company_id or self.env.company
        route = self.env["distri.route"].sudo()._depot_route_for(user=user, company=company).sudo()
        memo = self._cash_memo(user, route, invoice, note, history)
        payment = self.env["account.payment"].sudo().create({
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": partner.id,
            "amount": amount,
            "journal_id": route.journal_id.id,
            "date": today_ar(),
            "memo": memo,
            "company_id": route.company_id.id,
            "distri_history_invoice_id": history.id or False,
        })
        # 19.0.1.124.0: linked to the box below, so no caja takes it on post
        payment.with_context(distri_caja_no_instant=True).action_post()
        if invoice:
            self._cash_reconcile(payment, invoice)
        elif not history:
            # C13: like the route's cash, the oldest open invoices first. An
            # Online invoice (19.0.1.125.0) stays unreconciled: the id link
            # clears that row's red
            route._apply_oldest_first(payment, partner)
        route.payment_ids = [(4, payment.id)]
        collection = self.sudo().create({
            "route_id": route.id, "user_id": user.id, "partner_id": partner.id,
            "invoice_id": invoice.id or False, "amount": amount, "note": note or False,
            "memo": memo, "payment_id": payment.id,
        })
        partner.message_post(body=Markup(
            "Cobro en efectivo de <b>%s</b> (%s), registrado por %s en %s.") % (
            _money(amount), target, user.name, route.name) + (Markup("<br/>Nota: %s") % note if note else ""))
        self._cash_notify_stops(user, partner, amount, invoice, stops)
        return collection

    @api.model
    def _cash_notify_stops(self, user, partner, amount, invoice, stops):
        """C1: the stops still to visit show what is left to collect, and
        «Ya cobrado en el local» (the app gets it with the route)."""
        pending = stops.filtered(lambda s: s.state == "pending")
        if pending:
            pending._refresh_amounts()
            for stop in pending:
                stop.route_id.message_post(body=Markup(
                    "%s cobró %s en el local a %s (%s): el pedido %s de esta ruta ya no tiene "
                    "que cobrarse por ese importe.") % (
                    user.name, _money(amount), partner.name,
                    invoice.name if invoice else "a cuenta", stop.order_id.name))

    @api.model
    def _cash_check_debt(self, partner, amount):
        """Audit F4: ask before an amount above what the customer owes."""
        debt = max(partner._distri_account_balance(), 0.0)
        if amount > debt + 0.004:
            raise OverDebtWarning(
                "El importe supera la deuda de %s. ¿Registrar igual? La diferencia queda a "
                "favor del cliente (%s)." % (_money(debt), _money(amount - debt)))

    @api.model
    def _cash_reconcile(self, payment, invoice):
        if venta_flexible_on(self.env):  # 19.0.1.129.75: the one rule
            return payment._distri_aplicar(invoice.commercial_partner_id, propios=invoice)
        counterpart = payment.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable" and not l.reconciled)
        lines = invoice.line_ids.filtered(
            lambda l: l.account_id in counterpart.account_id and not l.reconciled
            and l.amount_residual > 0)
        if counterpart and lines:
            (counterpart + lines).reconcile()

    # ------------------------------------------------------------ page data

    @api.model
    def cash_search(self, query):
        """Customers by name, reference or phone (at least 2 characters)."""
        self._cash_check_user()
        text = " ".join((query or "").split())
        if len(text) < 2:
            return []
        terms = ["|", "|", "|", ("name", "ilike", text), ("ref", "ilike", text),
                 ("phone", "ilike", text), ("distri_whatsapp", "ilike", text)]
        digits = "".join(ch for ch in text if ch.isdigit())
        if len(digits) >= 6:
            # a phone typed without its dashes and spaces, or with others
            self.env["res.partner"].flush_model(["phone", "distri_whatsapp"])
            self.env.cr.execute("""
                SELECT id FROM res_partner
                 WHERE regexp_replace(coalesce(phone, ''), '[^0-9]', '', 'g') LIKE %s
                    OR regexp_replace(coalesce(distri_whatsapp, ''), '[^0-9]', '', 'g') LIKE %s""",
                                ["%" + digits + "%"] * 2)
            terms = ["|", ("id", "in", [row[0] for row in self.env.cr.fetchall()])] + terms
        partners = self.env["res.partner"].sudo().search(
            self._cash_partner_domain() + terms, order="name", limit=SEARCH_LIMIT)
        partners = self._cash_visible(partners)
        return [{"id": p.id, "name": p.name or "", "ref": p.ref or "",
                 "town": p.city or "", "phone": p.distri_whatsapp or p.phone or ""}
                for p in partners]

    @api.model
    def cash_account(self, partner_id):
        """Balance, the invoices still owed and the newest movements of the
        statement (models/estado_cuenta.py). 19.0.1.125.0: the invoices are
        the statement's rows with «owed» (what the red says), oldest first:
        this Odoo's invoices still open and the Odoo Online history ones
        («online»; the form sends «online-<id>»)."""
        partner = self._cash_partner(partner_id)
        data = partner._distri_statement()
        owed_moves, history_rows = {}, []
        for row in data["rows"]:
            if not row.get("owed"):
                continue
            if row["res_model"] == "account.move":
                owed_moves[row["res_id"]] = owed_moves.get(row["res_id"], 0.0) + row["owed"]
            elif row["res_model"] == "distri.cuenta.movimiento":
                history_rows.append(row)
        moves = self.env["account.move"].sudo().browse(list(owed_moves)).filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted"
            and m.amount_residual > 0.004)
        rows = list(reversed(data["rows"]))[:RECENT_ROWS]
        # C1: what the routes say about each open invoice
        notes = {}
        for stop in self._cash_route_stops(partner):
            note = self._cash_route_note(stop)
            for inv in stop.order_id._distri_facturas_emitidas() if note else ():
                notes.setdefault(inv.id, []).append(note)
        invoices = [{"id": inv.id, "value": str(inv.id), "online": False, "name": inv.name or "",
                     "day": inv.invoice_date or inv.date,
                     "remito": inv._distri_remito_texto() or "",
                     "total": inv.amount_total, "residual": inv.amount_residual,
                     "owed": round(owed_moves[inv.id], 2),
                     "route_note": " ".join(notes.get(inv.id, []))} for inv in moves]
        invoices += [{"id": row["res_id"], "value": "online-%d" % row["res_id"], "online": True,
                      "name": row["number"] or row["concept"] or "", "day": row["date"],
                      "remito": "", "total": row["debit"], "residual": row["owed"],
                      "owed": row["owed"], "route_note": ""} for row in history_rows]
        invoices.sort(key=lambda inv: (inv["day"] or date.min, inv["online"] is False, inv["id"]))
        for inv in invoices:
            day = inv.pop("day")
            inv["date"] = day.strftime("%d/%m/%Y") if day else ""
        return {
            "partner": partner,
            "balance": data["balance"],
            "invoices": invoices[:OPEN_INVOICES_LIMIT],
            "rows": [{"date": r["date"].strftime("%d/%m/%Y") if r["date"] else "",
                      "type": r["doc_type"] or "", "ref": r["number"] or r["remito"] or "",
                      "debit": r["debit"] or 0.0, "credit": r["credit"] or 0.0,
                      "balance": r["balance"]} for r in rows],
        }

    @api.model
    def cash_today(self):
        """The user's cash collections of his open box, newest first."""
        user = self._cash_check_user()
        return self.sudo().search([("user_id", "=", user.id),
                                   ("route_id.state", "!=", "settled")], limit=RECENT_ROWS)
