"""Delivery at the depot and counter sales.

«Entrega en depósito»: the customer picks up a packed order at the depot.
The wizard asks how he pays (cash, transfer, comment) and records it through
the same code as the driver's app
(distri.sync.event._record_visit) on a stop of the user's depot "route" of
the day (distri.route with kind "depot"). So delivery states, returns and
pending receipts work exactly like on a route. The cash enters at once as
a customer payment in «Caja depósito», applied oldest invoice first; the
«Cierre de caja depósito» compares it with what the user counts.

«Venta en mostrador»: a quotation with a real customer is confirmed, packed
as ordered («armado rápido»: remito, invoice and receipt code as usual) and
delivered at the depot with the same wizard.

19.0.1.129.101 (owner, 02/12): the counter must be quick. The depot delivery
no longer asks for the receipt code nor «¿Devolvió algo?»: the visit is
always recorded as delivered without code (`delivered_no_code`, with
`no_code_reason` saying it is a depot delivery or a counter sale) and with
`returns_answer` «none». What the customer does not take is fixed by editing
the sale. The driver's app keeps both questions. `return_ids` /
`returns_received` stay on the wizard for callers in code (no screen fills
them any more).

«Cobrar» on an order already confirmed and not packed
(`action_distri_counter_sale` from `sale` + `pendiente`): the same counter
sale without the confirmation step.
"""
import uuid

from odoo import api, fields, models
from odoo.exceptions import UserError

from .reparto import DEPOT_RECEIPT_ANSWERS, TRANSFER, _money

ADMIN_GROUP = "distri_pedido.grupo_administracion"

# 19.0.1.129.101: the depot never asks for the receipt code; why the visit
# has none (distri.route.stop.no_code_reason)
DEPOT_REASON = "Entrega en depósito (no se pide el código)"
COUNTER_REASON = "Venta en mostrador (cliente presente)"
EN_ARMADO = "Lo está armando %s: esperá a que termine o que lo deje para más tarde."

# 19.0.1.129.95: the quick answers above «Efectivo» (S00582: the cashier typed
# the customer's whole balance instead of the cash received)
CASH_MODES = [
    ("order", "Pagó el pedido de hoy"),
    ("all", "Pagó todo el saldo"),
    ("other", "Otro importe"),
]
DEBT_LABEL = "Deuda anterior (no es de este pedido)"


def _cents(amount):
    return round(amount or 0.0, 2)


def depot_cash_warning(order_due, balance, paid, mode, no_payment=False, transfer=False):
    """19.0.1.129.95: the amber warning of the depot delivery, the same text
    as static/src/deposito/deposito.js (cashWarning). Any difference between
    what is paid (cash, plus the transfer when there is one) and today's
    order (minus the returns) is explained; «Pagó todo el saldo» paying
    exactly the balance is the only difference without a warning. It never
    blocks: the delivery is saved with any amount. Empty = nothing to say."""
    order_due = max(_cents(order_due), 0.0)
    balance, paid = _cents(balance), _cents(paid)
    if mode == "all" and paid == balance:
        return ""
    if paid == order_due:
        return ""
    if not paid:
        if not no_payment:
            return ""  # nothing typed yet: the form itself asks
        return "No cobrás nada y el pedido es %s: quedan %s sin pagar." % (
            _money(order_due), _money(order_due))
    what = "Cobrás %s%s y el pedido es %s" % (
        _money(paid), " entre efectivo y transferencia" if transfer else "", _money(order_due))
    if paid < order_due:
        return "%s: quedan %s sin pagar." % (what, _money(order_due - paid))
    excess = _cents(paid - order_due)
    to_debt = min(excess, max(_cents(balance - order_due), 0.0))
    extra = _cents(excess - to_debt)
    parts = []
    if to_debt:
        parts.append("%s van a la deuda anterior" % _money(to_debt))
    if extra:
        parts.append("%s quedan a favor del cliente" % _money(extra))
    return "%s: %s." % (what, " y ".join(parts))


def depot_cash_status(balance, paid, mode):
    """19.0.1.129.95: the box under the payment, (label, amount, green).
    «Queda al día» (green) only when «Pagó todo el saldo» pays it all."""
    owes = _cents(_cents(balance) - _cents(paid))
    if owes > 0:
        return "Queda debiendo", owes, False
    if mode == "all" and owes == 0:
        return "Queda al día", 0.0, True
    if owes < 0:
        return "Queda a favor", -owes, False
    return "Queda debiendo", 0.0, False


def _check_admin(env):
    if not (env.su or env.user.has_group(ADMIN_GROUP)):
        raise UserError("Solo administración y gerencia entregan en el depósito.")


class SaleOrderDeposito(models.Model):
    _inherit = "sale.order"

    # 19.0.1.129.126 (S01473, Chapelco 19/12): set by «Venta en mostrador»
    # in the same transaction as its packing, so the automatic
    # pre-assignment (models/preasignacion.py _preassign_free) never puts a
    # counter sale on a route while the depot form is still open. Manual
    # planning still may. Not `distri_entrega` «retira»: that would hide
    # the sale from «pendientes de mostrador» the same day.
    distri_venta_mostrador = fields.Boolean(
        string="Venta de mostrador", default=False, copy=False, readonly=True,
        help="Se vendió en mostrador: la preasignación automática no lo pone en una ruta.")

    def _distri_check_depot_delivery(self):
        """A packed, confirmed order of a real customer, not on a route."""
        self.ensure_one()
        if self.state != "sale":
            raise UserError("El pedido tiene que estar confirmado.")
        if self.distri_armado != "armado":
            raise UserError("El pedido todavía no está armado.")
        if self._distri_sin_cliente():
            raise UserError("Asigná el cliente al pedido antes de entregarlo.")
        if self.distri_delivery_state == "delivered":
            raise UserError("El pedido ya se entregó.")
        if self.distri_delivery_state == "dispatched":
            raise UserError("El pedido ya salió por encomienda.")
        busy = self.distri_stop_ids.filtered(
            lambda s: not (s.state == "not_delivered" and s.unloaded))
        if busy:
            raise UserError("El pedido está en la ruta %s. Sacalo de la ruta, o marcalo como "
                            "descargado en la rendición, antes de entregarlo en el depósito."
                            % busy[:1].route_id.name)

    def action_distri_depot_delivery(self):
        """«Entrega en depósito»: opens the wizard."""
        self.ensure_one()
        # 19.0.1.129.140: or his own counter sale (models/venta_local.py)
        local = self._distri_exigir_entrega()
        (self.sudo() if local else self)._distri_check_depot_delivery()
        return {
            "type": "ir.actions.act_window",
            "name": "Venta en mostrador" if self.env.context.get("distri_counter_sale")
            else "Entrega en depósito",
            "res_model": "distri.depot.delivery",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_order_id": self.id,
                "default_counter_sale": bool(self.env.context.get("distri_counter_sale")),
            },
        }

    def _distri_counter_sale_bloqueo(self):
        """19.0.1.129.101: why «Venta en mostrador» / «Cobrar» cannot pack
        and invoice this order now ("" when it can): a quotation, or an
        order already confirmed that nobody packed yet."""
        self.ensure_one()
        if self.state not in ("draft", "sent", "sale"):
            return "La venta está anulada."
        if self.sudo().distri_borrador:
            # 19.0.1.129.102 (models/borrador_venta.py)
            return "Es un borrador de «Nueva venta»: seguilo ahí y cobralo."
        if self._distri_sin_cliente():
            return "Asigná el cliente real antes de la venta en mostrador."
        if self.distri_armado == "en_armado":
            return EN_ARMADO % (self.sudo().distri_armador_id.name or "otra persona")
        if self.distri_armado != "pendiente":
            # 19.0.1.129.102: say what happened (it read «El pedido ya se
            # tomó para armar» for a sale already delivered or charged)
            if self.distri_delivery_state in ("delivered", "dispatched") \
                    or self.distri_entregado_fuera:
                return "El pedido ya se entregó: no queda nada para armar ni entregar."
            return ("El pedido ya está armado y facturado: registrá la entrega y el cobro en "
                    "«Entrega en depósito».")
        if not self.order_line.filtered(lambda l: not l.display_type and l.product_uom_qty):
            return "El presupuesto no tiene productos."
        if self.state == "sale":
            if not self._distri_sin_entregar():
                return ("El pedido ya tiene remito o comprobante sin haberse armado: "
                        "terminá el armado y cobralo desde la entrega en depósito.")
            if self.distri_retenido:
                return "El pedido está pausado: liberalo antes de cobrarlo."
            if self.distri_delivery_state in ("delivered", "dispatched") \
                    or self.distri_entregado_fuera:
                return "El pedido ya se entregó."
            busy = self.distri_stop_ids.filtered(
                lambda s: not (s.state == "not_delivered" and s.unloaded))
            if busy:
                return "Está en la ruta %s: sacalo de la ruta antes de cobrarlo acá." % (
                    busy[:1].route_id.name)
        return ""

    def action_distri_counter_sale(self):
        """«Venta en mostrador»: confirm, pack as ordered, deliver at the depot.

        The packing reuses the packer's own steps (distri_tomar and
        distri_terminar), so the remito is validated, the invoice comes out
        and the receipt code is generated exactly as after a normal packing.

        19.0.1.129.101 (owner): also from an order already confirmed that
        nobody packed («Cobrar»): the customer takes the goods now, so it is
        marked packed complete without the packer. Refused while somebody is
        packing it.
        """
        self.ensure_one()
        if self._distri_exigir_mostrador():
            # 19.0.1.129.140 «Venta en el local» (models/venta_local.py): his
            # own quotation, at list prices. From here with sudo, which keeps
            # the user (he packs and signs), as he is neither packer nor
            # dispatcher; the delivery is checked again as himself
            self._distri_precios_de_lista()
            self.sudo()._distri_counter_sale()
        else:
            self._distri_counter_sale()
        return self.with_context(distri_counter_sale=True).action_distri_depot_delivery()

    def _distri_counter_sale(self):
        """The steps of «Venta en mostrador», already allowed."""
        self._distri_bloquear()
        error = self._distri_counter_sale_bloqueo()
        if error:
            raise UserError(error)
        confirmed = self.state == "sale"
        if not confirmed:
            self.action_confirm()
        # before the packing: writing «armado» triggers the pre-assignment
        self.write({"distri_venta_mostrador": True})
        self.sudo().distri_mostrador_user_id = self.env.user
        error = self.distri_tomar() or self.distri_terminar(1)
        if error:
            raise UserError(error)
        if self.distri_factura_error:
            raise UserError("No salió la factura: %s" % self.distri_factura_error)
        self.message_post(body="Venta en mostrador%s: %s lo armó completo, tal como se pidió." % (
            " desde una orden ya confirmada" if confirmed else "", self.env.user.name))


class DistriDepotDelivery(models.TransientModel):
    _name = "distri.depot.delivery"
    _description = "Entrega en depósito"

    order_id = fields.Many2one("sale.order", string="Pedido", required=True, readonly=True,
                               ondelete="cascade")
    counter_sale = fields.Boolean(string="Venta en mostrador", readonly=True)
    partner_id = fields.Many2one(related="order_id.partner_id", string="Cliente")
    currency_id = fields.Many2one(related="order_id.currency_id")
    parcels = fields.Integer(string="Bultos")
    order_line_ids = fields.One2many(related="order_id.order_line", string="Productos")

    # the same snapshot the phone gets (distri.route.stop._refresh_amounts)
    order_amount = fields.Monetary(string="Pedido de hoy", readonly=True)
    previous_debt = fields.Monetary(string=DEBT_LABEL, readonly=True)
    returns_amount = fields.Monetary(string="Devolución", compute="_compute_balance")
    expected_balance = fields.Monetary(string="Saldo total", compute="_compute_balance")
    # 19.0.1.129.95: today's order minus what was returned («Pagó el pedido de hoy»)
    order_due = fields.Monetary(string="Pedido de hoy a cobrar", compute="_compute_balance")

    # 19.0.1.129.101: no screen asks it any more (always «No»)
    returns_answer = fields.Selection([("none", "No"), ("yes", "Sí")],
                                      string="¿Devolvió algo?", default="none")
    return_ids = fields.One2many("distri.depot.delivery.return", "wizard_id",
                                 string="Devoluciones")
    returns_received = fields.Boolean(
        string="Recibido en el depósito",
        help="Lo devuelto ya está en el depósito. Con esta marca sale la nota de crédito; "
             "sin ella, la devolución se controla en el «Cierre de caja depósito».")

    # 19.0.1.129.95: «Pagó el pedido de hoy» / «Pagó todo el saldo» fill
    # «Efectivo» (still editable); «Otro importe» clears it
    cash_mode = fields.Selection(CASH_MODES, string="¿Cuánto pagó?")
    cash = fields.Monetary(string="Efectivo")
    cash_warning = fields.Char(string="Aviso del cobro", compute="_compute_cash_warning")
    cash_status = fields.Char(string="Cómo queda", compute="_compute_cash_warning")
    cash_settled = fields.Boolean(compute="_compute_cash_warning")
    transfer = fields.Selection(TRANSFER, string="¿Paga con transferencia?", required=True,
                                default="no")
    transfer_amount = fields.Monetary(string="Importe transferido")
    receipt_answer = fields.Selection(DEPOT_RECEIPT_ANSWERS, string="Comprobante",
                                      help="El comprobante tiene que llegar al WhatsApp de la "
                                           "empresa. Queda pendiente hasta que llega.")
    no_payment = fields.Boolean(string="No pagó nada")
    comment = fields.Char(string="Comentario")

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        order = self.env["sale.order"].browse(values.get("order_id")).exists()
        if order:
            values.update({
                "parcels": order.distri_bultos,
                "order_amount": order._distri_amount_to_collect(),
                "previous_debt": order._distri_previous_debt(),
            })
        return values

    @api.depends("order_amount", "previous_debt", "return_ids.amount")
    def _compute_balance(self):
        for wizard in self:
            wizard.returns_amount = sum(wizard.return_ids.mapped("amount"))
            wizard.expected_balance = (wizard.order_amount + wizard.previous_debt
                                       - wizard.returns_amount)
            wizard.order_due = max(wizard.order_amount - wizard.returns_amount, 0.0)

    def _paid_now(self):
        """Cash plus the transfer, when there is one."""
        self.ensure_one()
        return (self.cash or 0.0) + (
            (self.transfer_amount or 0.0) if self.transfer == "yes" else 0.0)

    @api.depends("cash", "cash_mode", "transfer", "transfer_amount", "no_payment",
                 "order_amount", "previous_debt", "return_ids.amount")
    def _compute_cash_warning(self):
        for wizard in self:
            paid = wizard._paid_now()
            wizard.cash_warning = depot_cash_warning(
                wizard.order_due, wizard.expected_balance, paid, wizard.cash_mode,
                no_payment=wizard.no_payment, transfer=wizard.transfer == "yes")
            label, amount, green = depot_cash_status(wizard.expected_balance, paid,
                                                     wizard.cash_mode)
            wizard.cash_status = "%s %s" % (label, _money(amount))
            wizard.cash_settled = green

    @api.onchange("cash_mode")
    def _onchange_cash_mode(self):
        if self.cash_mode == "order":
            self.cash = self.order_due
        elif self.cash_mode == "all":
            self.cash = max(self.expected_balance, 0.0)
        elif self.cash_mode == "other":
            self.cash = 0.0

    @api.onchange("cash", "transfer")
    def _onchange_payment(self):
        if self.cash or self.transfer != "no":
            self.no_payment = False
        if self.transfer == "yes" and not self.transfer_amount:
            self.transfer_amount = max(self.order_amount - self.returns_amount - (self.cash or 0.0),
                                       0.0)

    # ------------------------------------------------------------ confirm

    def _visit_payload(self, stop):
        """The same payload the phone sends for a delivered visit."""
        self.ensure_one()
        payload = {
            "visit_uuid": str(uuid.uuid4()),
            "stop_id": stop.id,
            "outcome": "delivered",
            "returns_answer": self.returns_answer,
            "returns": [{
                "uuid": str(uuid.uuid4()),
                "line_id": ret.order_line_id.id,
                "qty": ret.quantity,
                "reason": ret.reason,
            } for ret in self.return_ids] if self.returns_answer == "yes" else [],
            # 19.0.1.129.101: the depot does not ask for the receipt code
            "code": "",
            "without_code": True,
            "cash": self.cash or 0.0,
            "transfer": self.transfer or "no",
            "transfer_amount": self.transfer_amount if self.transfer == "yes" else 0.0,
            "receipt_answer": self.receipt_answer if self.transfer == "yes" else None,
            "no_payment": self.no_payment,
            "comment": self.comment or "",
        }
        return payload

    def _no_code_reason(self):
        return COUNTER_REASON if self.counter_sale else DEPOT_REASON

    def _check_answers(self):
        """What the app asks before «Guardar visita», with the same wording."""
        self.ensure_one()
        if not self.returns_answer:
            raise UserError("Falta responder si devolvió algo.")
        if self.returns_answer == "yes" and not self.return_ids:
            raise UserError("Cargá lo que devolvió.")
        if self.cash < 0:
            raise UserError("Importe inválido.")
        if self.no_payment and (self.cash or self.transfer != "no"):
            raise UserError("«No pagó nada» no lleva efectivo ni transferencia.")
        if not self.no_payment and not self.cash and self.transfer == "no":
            raise UserError("Si no pagó nada, marcá «No pagó nada».")
        if self.transfer == "yes" and not (self.transfer_amount and self.transfer_amount > 0):
            raise UserError("Poné el importe transferido.")
        if self.transfer == "yes" and not self.receipt_answer:
            raise UserError("Respondé si el comprobante ya llegó a la empresa.")

    def action_confirm(self):
        self.ensure_one()
        _check_admin(self.env)
        order = self.order_id
        order._distri_bloquear()
        order._distri_check_depot_delivery()
        self._check_answers()
        if self.parcels != order.distri_bultos:
            error = order.distri_corregir_bultos(self.parcels)
            if error:
                raise UserError(error)

        # 19.0.1.129.140: a counter sale of «Venta en el local» gets here with
        # sudo, after its own check (controllers/deposito.py _wizard)
        su = self.env.su
        route = self.env["distri.route"]._depot_route_for(company=order.company_id).sudo(su)
        stop = route._add_orders(order)
        if not stop:
            raise UserError("El pedido ya está en las entregas en depósito de hoy.")
        payload = self._visit_payload(stop)
        self.env["distri.sync.event"].sudo()._record_visit(
            stop.sudo(), payload["visit_uuid"], payload, fields.Datetime.now())
        stop = stop.sudo(su)
        stop.invalidate_recordset()
        stop.no_code_reason = self._no_code_reason()

        if stop.return_ids and self.returns_received:
            # the goods are here: the same user confirms them on the spot
            stop.return_ids.action_received()
            route._credit_received_returns()
        if stop.cash_amount > 0:
            route._register_stop_cash(stop)
        order.message_post(body=self._summary(stop))
        return {"type": "ir.actions.act_window_close"}

    def _summary(self, stop):
        parts = ["%s en el depósito (%s)." % (
            "Venta en mostrador entregada" if self.counter_sale else "Entregado",
            self.env.user.name)]
        for ret in stop.return_ids:
            parts.append("Devolvió %g %s (%s): %s." % (
                ret.quantity, ret.product_id.display_name, ret.reason,
                dict(ret._fields["settlement_state"].selection)[ret.settlement_state]))
        if stop.cash_amount:
            parts.append("Efectivo %s en %s." % (
                _money(stop.cash_amount), stop.route_id.journal_id.name))
        if stop.transfer == "yes":
            parts.append("Transferencia de %s: comprobante pendiente hasta que llegue." % (
                _money(stop.transfer_amount)))
        if stop.state == "not_paid":
            parts.append("No pagó.")
        # 19.0.1.129.95: how the cashier answered, and the difference explained
        if self._paid_now() or self.cash_mode:
            parts.append("Cobro: «%s»." % dict(CASH_MODES)[self.cash_mode or "other"])
        if self.cash_warning:
            parts.append("Aviso: %s" % self.cash_warning)
        if stop.comment:
            parts.append("Comentario: %s" % stop.comment)
        return " ".join(parts)


class DistriDepotDeliveryReturn(models.TransientModel):
    _name = "distri.depot.delivery.return"
    _description = "Devolución en la entrega en depósito"

    wizard_id = fields.Many2one("distri.depot.delivery", required=True, ondelete="cascade")
    order_id = fields.Many2one(related="wizard_id.order_id")
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    # the view restricts it to the lines of the wizard's order (parent.order_id)
    order_line_id = fields.Many2one("sale.order.line", string="Producto", required=True)
    quantity = fields.Float(string="Cantidad", digits="Product Unit", default=1.0)
    reason = fields.Char(string="Motivo", required=True)
    amount = fields.Monetary(string="Importe", compute="_compute_amount")

    @api.depends("order_line_id", "quantity")
    def _compute_amount(self):
        for ret in self:
            line = ret.order_line_id
            unit = (line.price_total / line.product_uom_qty) if line.product_uom_qty else 0.0
            ret.amount = unit * ret.quantity


class AccountJournalDeposito(models.Model):
    _inherit = "account.journal"

    @api.model
    def _distri_ensure_depot_journal(self):
        """Called on module update: «Caja depósito» in each company that
        already has its accounting set up."""
        for company in self.env["res.company"].sudo().search([]):
            if self.sudo().search_count([("company_id", "=", company.id),
                                         ("type", "=", "cash")]):
                self.env["distri.route"]._depot_journal(company)
