"""19.0.1.129.79: «Nota de crédito del repartidor».

The owner and the drivers: at the visit the driver could not discount
anything (one broken can of a pack of 24, a return of an earlier sale, a
price charged wrong). Now, from the visit screen of the phone
(static/src/reparto/app5.js), he gives a credit for any concept and amount
with a mandatory reason:

- «Rotura» / «Devolución»: a product of the visit's order, or of an earlier
  sale of the same customer (the payload offers them in `credit_lines`), and
  the quantity. The amount defaults to quantity × the line's unit price and
  may only go down. Confirmed, a «Devolución» goes back to stock too (a DEV
  return against that sale's remito, devolucion.py `_distri_return_stock`);
  a «Rotura» never does (owner, 30/11/2026: broken goods are not stock).
- «Error de precio» / «Otro»: a free amount and a note saying what happened.

Owner (30/11/2026): on the phone it lives inside the one «¿Devolvió algo?»
block. A «Devolución» of a product of the visit's OWN order is not a credit
note: it stays the visit's return (`returns`, distri.route.return, the
depot's DEV and the settlement, as always); a «Devolución» of an earlier sale,
a «Rotura» and the rest are credit notes. A visit with credit notes only goes
with `returns_answer` «none» (no goods back with the truck).

It travels inside the visit payload (`credits`, one uuid each), like the
returns: a visit saved offline and sent twice, or saved again, writes the
same records (reparto_sync.py). A payload without the key (an older app)
leaves the credit notes as they are.

While «A confirmar» (state draft) nothing is posted and no stock moves: the
draft is this record. It already lowers what the visit has to collect (the
stop's `expected_balance`, `_distri_v2_due`, `_distri_due_today`), so the
driver who collected that much less is not short. A superior (administración,
gerencia, Sistemas; never the route's driver) decides at the settlement,
/rendiciones/ruta/<id> (controllers/rendiciones_v2.py):

- «Confirmar»: the stock return (devolución only), then an out_refund
  posted and applied to the visit sale's own voucher first, then oldest
  first (imputacion.imputar, the one rule).
- «Rechazar»: nothing is created; the reason goes to the chatter of the
  credit note, the route and the order, and the driver's short charge is
  computed again (he did not collect that money).

The route is not settled while one is «A confirmar» (distri.route.action_settle).

Sanctioned path through the venta-flexible guard (venta_flexible_guard.py):
the guard refuses changes to a posted circuit voucher and its order lines; it
never refuses creating and posting a new out_refund nor reconciling it. The
credit note is not linked to the sale lines (no sale_line_ids: the voucher's
quantities stay the writer's) nor to the voucher (no reversed_entry_id, so a
credit note for the whole voucher never marks it «reversed»); it is posted
with DIRECTA_INTERNA (factura_directa.py), as the module's own account tools
are, because it is not a sale.
"""
import math

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

from .factura_directa import DIRECTA_INTERNA
from .imputacion import imputar
from .reparto import _money
from .reparto_cliente import today_ar

KINDS = [
    ("rotura", "Rotura"),
    ("devolucion", "Devolución"),
    ("precio", "Error de precio"),
    ("otro", "Otro"),
]
PRODUCT_KINDS = ("rotura", "devolucion")
STOCK_KINDS = ("devolucion",)
STATES = [
    ("draft", "A confirmar"),
    ("confirmed", "Confirmada"),
    ("rejected", "Rechazada"),
]
DECIDERS = ("distri_pedido.grupo_administracion", "distri_pedido.grupo_gerencia",
            "base.group_system")
# the earlier sales offered for a return: lines of the last days, one per product
EARLIER_DAYS = 120
EARLIER_MAX = 40
TOLERANCE = 0.01
MAX_ITEMS = 20

SETTLE_DRAFTS = ("Confirmá o rechazá cada nota de crédito del repartidor en Rendiciones antes "
                 "de rendir la ruta.")
NOT_DRAFT = "Esa nota de crédito ya se %s."
DECIDED_ON_PHONE = ("Una nota de crédito de esta visita ya se %s en la rendición: no se cambia "
                    "desde el celular.")


def _text(value, limit):
    return " ".join(str(value or "").split())[:limit]


class DistriRouteCredit(models.Model):
    _name = "distri.route.credit"
    _description = "Nota de crédito del repartidor"
    _inherit = ["mail.thread"]
    _order = "id"

    uuid = fields.Char(required=True, readonly=True, copy=False, index=True)
    stop_id = fields.Many2one("distri.route.stop", string="Visita", required=True,
                              ondelete="cascade", index=True, readonly=True)
    route_id = fields.Many2one(related="stop_id.route_id", store=True, index=True)
    order_id = fields.Many2one(related="stop_id.order_id", store=True, string="Pedido")
    partner_id = fields.Many2one(related="stop_id.partner_id", store=True, string="Cliente")
    driver_id = fields.Many2one(related="stop_id.route_id.driver_id", string="Repartidor")
    currency_id = fields.Many2one(related="stop_id.currency_id")
    kind = fields.Selection(KINDS, string="Motivo", required=True, readonly=True)
    order_line_id = fields.Many2one(
        "sale.order.line", string="Renglón", readonly=True, ondelete="restrict",
        help="Rotura o devolución: el renglón vendido (de este pedido o de una venta anterior "
             "del mismo cliente).")
    product_id = fields.Many2one(related="order_line_id.product_id", store=True,
                                 string="Producto")
    quantity = fields.Float(string="Cantidad", readonly=True, digits="Product Unit")
    unit_price = fields.Monetary(string="Precio unitario", readonly=True)
    amount = fields.Monetary(string="Importe", readonly=True)
    note = fields.Char(string="Nota", readonly=True)
    state = fields.Selection(STATES, string="Estado", default="draft", required=True,
                             readonly=True, tracking=True)
    reject_reason = fields.Text(string="Motivo del rechazo", readonly=True)
    decided_by_id = fields.Many2one("res.users", string="Decidió", readonly=True)
    decided_at = fields.Datetime(string="Decidida el", readonly=True)
    credit_note_id = fields.Many2one("account.move", string="Nota de crédito", readonly=True,
                                     copy=False)
    return_picking_id = fields.Many2one("stock.picking", string="Devolución al stock",
                                        readonly=True, copy=False)

    _uuid_unique = models.Constraint("unique(uuid)",
                                     "Esa nota de crédito ya está registrada.")

    def _compute_display_name(self):
        labels = dict(KINDS)
        for credit in self:
            credit.display_name = "%s · %s" % (labels.get(credit.kind, ""), _money(credit.amount))

    def _label(self):
        self.ensure_one()
        what = dict(KINDS).get(self.kind, "")
        if self.kind in PRODUCT_KINDS and self.order_line_id:
            what += ": %g %s" % (self.quantity, self.product_id.display_name)
        if self.note:
            what += " (%s)" % self.note
        return what

    # ------------------------------------------------------------ decide

    def _distri_check_decider(self):
        user = self.env.user
        if user.share or not any(user.has_group(g) for g in DECIDERS):
            raise UserError("Solo administración o gerencia confirman o rechazan una nota de "
                            "crédito del repartidor.")
        for credit in self:
            if credit.sudo().driver_id == user:
                raise UserError("La nota de crédito la confirma o rechaza otra persona, no el "
                                "repartidor que la hizo.")
            if credit.state != "draft":
                raise UserError(NOT_DRAFT % dict(STATES)[credit.state].lower())
            if credit.sudo().route_id.state == "settled":
                raise UserError("La rendición ya se cerró.")

    def _distri_confirm(self):
        """«Confirmar»: stock return, posted credit note, applied."""
        self._distri_check_decider()
        user = self.env.user
        for credit in self.sudo():
            route = credit.route_id
            line = credit.order_line_id
            # owner (30/11/2026): a «Rotura» never goes back to stock
            if credit.kind in STOCK_KINDS and line:
                line.order_id._distri_return_stock(credit, "%s · nota de crédito" % route.name)
            refund = credit._distri_post_refund()
            credit.write({"state": "confirmed", "credit_note_id": refund.id,
                          "decided_by_id": user.id, "decided_at": fields.Datetime.now()})
            text = "Nota de crédito del repartidor confirmada por %s: %s · %s → %s." % (
                user.name, credit._label(), _money(credit.amount), refund.name)
            credit.message_post(body=text)
            route.message_post(body="%s (%s)" % (text, credit.partner_id._distri_app_name()))
            credit.order_id.message_post(body=text)
        return True

    def _distri_reject(self, reason):
        """«Rechazar»: nothing is created; the reason goes to the chatter."""
        reason = (reason or "").strip()
        if not reason:
            raise UserError("Poné por qué se rechaza la nota de crédito.")
        self._distri_check_decider()
        user = self.env.user
        Promise = self.env["distri.promised.transfer"].sudo()
        for credit in self.sudo():
            credit.write({"state": "rejected", "reject_reason": reason[:2000],
                          "decided_by_id": user.id, "decided_at": fields.Datetime.now()})
            text = Markup("<b>Nota de crédito del repartidor rechazada</b> por %s: %s · %s. "
                          "Motivo: %s") % (user.name, credit._label(), _money(credit.amount),
                                           reason)
            credit.message_post(body=text)
            credit.route_id.message_post(body=text)
            credit.order_id.message_post(body=text)
            # he collected that much less: what is missing is his again
            Promise._distri_charge_short(credit.stop_id)
        return True

    def _distri_voucher(self):
        """The posted voucher of the sale the credit is about."""
        order = self.order_line_id.order_id if self.kind in PRODUCT_KINDS and self.order_line_id \
            else self.order_id
        return order._distri_facturas_emitidas()[:1]

    def _distri_post_refund(self):
        self.ensure_one()
        order = self.order_id.sudo()
        voucher = self._distri_voucher()
        own = order._distri_facturas_emitidas()
        partner = voucher.partner_id or order.partner_invoice_id or order.partner_id
        journal = voucher.journal_id or self.env["account.journal"].sudo().search([
            ("type", "=", "sale"), ("company_id", "=", order.company_id.id)], limit=1)
        line = self.order_line_id
        if self.kind in PRODUCT_KINDS and line:
            ratio = 1.0
            if line.tax_ids:
                ratio = line.tax_ids.compute_all(
                    1.0, currency=order.currency_id, quantity=1.0, product=line.product_id,
                    partner=partner)["total_included"] or 1.0
            vals = {
                "product_id": line.product_id.id,
                "name": "%s: %s" % (dict(KINDS)[self.kind], line.product_id.display_name),
                "quantity": self.quantity,
                "product_uom_id": line.product_uom_id.id,
                "price_unit": self.amount / self.quantity / ratio,
                "tax_ids": [(6, 0, line.tax_ids.ids)],
            }
        else:
            vals = {
                "name": "%s: %s" % (dict(KINDS)[self.kind], self.note or ""),
                "quantity": 1,
                "price_unit": self.amount,
                "tax_ids": [(5, 0, 0)],
            }
        refund = self.env["account.move"].sudo().with_company(order.company_id).create({
            "move_type": "out_refund",
            "partner_id": partner.id,
            "journal_id": journal.id,
            "invoice_date": today_ar(),
            "invoice_origin": order.name,
            "ref": "Nota de crédito del repartidor · %s · %s" % (
                self.route_id.name, dict(KINDS)[self.kind]),
            "narration": self.note or False,
            "invoice_line_ids": [(0, 0, vals)],
        })
        refund.with_context(**{DIRECTA_INTERNA: True}).action_post()
        loose = refund.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable" and not l.reconciled)
        # the visit's own sale first (what the driver did not collect), then
        # the voucher of the returned goods, then oldest first
        imputar(self.env, loose, partner.commercial_partner_id, own or voucher,
                order.company_id, first_always=True)
        return refund


class DistriRouteStopCredit(models.Model):
    _inherit = "distri.route.stop"

    credit_ids = fields.One2many("distri.route.credit", "stop_id",
                                 string="Notas de crédito del repartidor")
    driver_credit_amount = fields.Monetary(
        string="Notas de crédito del repartidor", compute="_compute_balance", store=True,
        help="19.0.1.129.79: lo que el repartidor descontó en la visita (a confirmar o "
             "confirmado). Ya se resta del saldo de la visita.")

    @api.depends("credit_ids.amount", "credit_ids.state")
    def _compute_balance(self):
        super()._compute_balance()
        for stop in self:
            credited = sum(stop.credit_ids.filtered(
                lambda c: c.state != "rejected").mapped("amount"))
            stop.driver_credit_amount = credited
            stop.expected_balance -= credited

    def _distri_due_today(self, returned=None):
        if returned is None:
            returned = (self.returns_amount or 0.0) + (self.driver_credit_amount or 0.0)
        return super()._distri_due_today(returned)

    def _distri_v2_due(self):
        due = super()._distri_v2_due()
        if not self.sudo().v2_due_known:
            return due  # _distri_due_today already counts them
        return max(due - (self.sudo().driver_credit_amount or 0.0), 0.0)

    def _distri_credit_lines(self):
        """Earlier sales of the customer, for a return of one of them: the
        last line of each product, newest first."""
        self.ensure_one()
        order = self.order_id.sudo()
        partner = order.partner_id.commercial_partner_id
        if not partner:
            return []
        since = fields.Datetime.subtract(fields.Datetime.now(), days=EARLIER_DAYS)
        lines = self.env["sale.order.line"].sudo().search([
            ("order_id.partner_id.commercial_partner_id", "=", partner.id),
            ("order_id", "!=", order.id), ("state", "=", "sale"),
            ("display_type", "=", False), ("product_uom_qty", ">", 0),
            ("order_id.date_order", ">=", since),
        ], order="id desc", limit=400)
        out, seen = [], set()
        for line in lines:
            if line.product_id.id in seen:
                continue
            seen.add(line.product_id.id)
            out.append({
                "id": line.id,
                "product": line.product_id.with_context(display_default_code=False).display_name,
                "qty": line.product_uom_qty,
                "unit_price": line.price_total / line.product_uom_qty,
                "order": line.order_id.name,
            })
            if len(out) >= EARLIER_MAX:
                break
        return out

    def _app_payload(self):
        data = super()._app_payload()
        if self.route_id.kind == "route":
            data["credit_lines"] = self._distri_credit_lines()
        return data

    def _app_visit(self):
        data = super()._app_visit()
        if "returns" in data:
            data["credits"] = [{
                "uuid": c.uuid, "kind": c.kind, "line_id": c.order_line_id.id or None,
                "qty": c.quantity, "amount": c.amount, "note": c.note or "", "state": c.state,
            } for c in self.sudo().credit_ids]
        return data


class DistriRouteCreditSettle(models.Model):
    _inherit = "distri.route"

    credit_ids = fields.One2many("distri.route.credit", "route_id",
                                 string="Notas de crédito del repartidor")

    def action_settle(self):
        for route in self:
            if route.sudo().credit_ids.filtered(lambda c: c.state == "draft"):
                raise UserError(SETTLE_DRAFTS)
        return super().action_settle()


class DistriSyncEventCredit(models.Model):
    _inherit = "distri.sync.event"

    def _record_visit(self, stop, visit_uuid, payload, captured):
        """The visit's credit notes first, so what is due and the driver's
        charge (_sync_promise, inside super) already count them."""
        delivered = payload.get("outcome") == "delivered"
        if stop.route_id.kind == "route" and ("credits" in payload or not delivered):
            items = payload.get("credits") if delivered else []
            self._sync_credits(stop, self._clean_credits(stop, items or []))
        return super()._record_visit(stop, visit_uuid, payload, captured)

    def _clean_credits(self, stop, items):
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise UserError("Notas de crédito inválidas.")
        from .reparto_sync import UUID_RE
        order = stop.order_id.sudo()
        partner = order.partner_id.commercial_partner_id
        out = []
        for item in items:
            if not isinstance(item, dict):
                raise UserError("Notas de crédito inválidas.")
            key = str(item.get("uuid") or "")
            if not UUID_RE.match(key):
                raise UserError("Nota de crédito sin identificador.")
            kind = item.get("kind")
            if kind not in dict(KINDS):
                raise UserError("Elegí el motivo de la nota de crédito: rotura, devolución, "
                                "error de precio u otro.")
            note = _text(item.get("note"), 250)
            try:
                amount = float(item["amount"]) if item.get("amount") not in (None, "") else None
                qty = float(item.get("qty") or 0)
                line_id = int(item.get("line_id") or 0)
            except (TypeError, ValueError):
                raise UserError("Nota de crédito inválida.")
            if amount is not None and not math.isfinite(amount):
                raise UserError("Nota de crédito inválida.")
            vals = {"uuid": key, "kind": kind, "note": note or False}
            if kind in PRODUCT_KINDS:
                line = self.env["sale.order.line"].sudo().browse(line_id).exists() \
                    if line_id > 0 else None
                if not line or line.display_type or line.state != "sale" \
                        or line.order_id.partner_id.commercial_partner_id != partner:
                    raise UserError("Elegí el producto de la nota de crédito (de este pedido o de "
                                    "una compra anterior del cliente).")
                if not math.isfinite(qty) or qty <= 0:
                    raise UserError("La cantidad de la nota de crédito tiene que ser mayor que "
                                    "cero.")
                if qty > line.product_uom_qty + 1e-6:
                    raise UserError("No puede ser más que lo vendido de %s (%g)." % (
                        line.product_id.name, line.product_uom_qty))
                unit = line.price_total / line.product_uom_qty if line.product_uom_qty else 0.0
                top = round(qty * unit, 2)
                amount = top if amount is None else amount
                if amount > top + TOLERANCE:
                    raise UserError("La nota de crédito no puede ser más que %g × %s (%s)." % (
                        qty, _money(unit), _money(top)))
                vals.update(order_line_id=line.id, quantity=qty, unit_price=unit)
            else:
                if not note:
                    raise UserError("Poné qué pasó en la nota de crédito (nota obligatoria).")
                vals.update(order_line_id=False, quantity=0.0, unit_price=0.0)
            if amount is None or amount <= 0:
                raise UserError("El importe de la nota de crédito tiene que ser mayor que cero.")
            vals["amount"] = round(amount, 2)
            out.append(vals)
        free = sum(v["amount"] for v in out if v["kind"] not in PRODUCT_KINDS)
        top = (stop.order_amount or 0.0) + max(stop.previous_debt or 0.0, 0.0)
        if free > top + TOLERANCE:
            raise UserError("Las notas de crédito sin producto no pueden ser más que el pedido y "
                            "la deuda (%s)." % _money(top))
        return out

    def _sync_credits(self, stop, items):
        Credit = self.env["distri.route.credit"].sudo()
        keep = Credit
        for vals in items:
            existing = Credit.search([("uuid", "=", vals["uuid"])], limit=1)
            if existing and existing.stop_id != stop:
                raise UserError("Esa nota de crédito es de otro pedido.")
            if existing and existing.state != "draft":
                same = (existing.kind == vals["kind"]
                        and existing.order_line_id.id == (vals["order_line_id"] or False)
                        and abs(existing.quantity - vals["quantity"]) < 1e-6
                        and abs(existing.amount - vals["amount"]) < TOLERANCE)
                if not same:
                    raise UserError(DECIDED_ON_PHONE % dict(STATES)[existing.state].lower())
                keep |= existing
                continue
            if existing:
                existing.write({k: v for k, v in vals.items() if k != "uuid"})
                keep |= existing
            else:
                keep |= Credit.create(dict(vals, stop_id=stop.id))
        gone = stop.sudo().credit_ids - keep
        decided = gone.filtered(lambda c: c.state != "draft")
        if decided:
            raise UserError(DECIDED_ON_PHONE % dict(STATES)[decided[:1].state].lower())
        gone.unlink()
