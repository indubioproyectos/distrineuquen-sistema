"""19.0.1.129.129 (owner): change how an order is delivered, from Planificación.

129.120 gave parcels «Pasar a reparto» (models/encomienda_reparto.py). Two
more kinds of order wait at the depot and sometimes must go on the truck
after all:

- «Venta de mostrador» (`distri_venta_mostrador`, 129.126): the automatic
  pre-assignment and the zone button skip it. «Pasar a reparto» clears the
  mark, so both take it like any packed order.
- «Retira en el depósito» (`distri_entrega` «retira», «Lo voy a retirar»): no
  route takes it and the board only counts it. «Pasar a reparto» makes it
  «Envío a domicilio». A customer of a zone that picks up at the depot
  («Retiran en el depósito», models/retiro_deposito.py) is refused: the
  zone would put it back. If its zone ships by parcel, it becomes a parcel
  by that rule (and parcels have their own «Pasar a reparto»).

Both enter the normal planning: the pre-assignment runs as when an order
finishes packing; a stop the dispatcher chose stays. Refused with the
reason (cash and caja stay consistent): an order already delivered (on a
route, at the depot, by parcel or outside the system), cancelled, on a
route that left or was loaded, or with a payment registered on its invoice
(the counter already charged it: the route would collect it twice). A
chatter note says who did it. Only administración and gerencia.
"""
from odoo import api, models
from odoo.exceptions import UserError

from .planificacion import check_planner

PICKUP_LIST_MAX = 60


class SaleOrderCambioEntrega(models.Model):
    _inherit = "sale.order"

    def _distri_check_not_charged(self):
        """No payment on the order's invoices: a counter sale already
        charged at the depot must not be collected again on the route."""
        self.ensure_one()
        invoices = self.sudo().invoice_ids.filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted")
        if any(inv.payment_state != "not_paid" for inv in invoices):
            raise UserError("El pedido %s ya tiene un cobro registrado en su factura: no se puede "
                            "pasar a reparto. Si el cliente no se lo llevó, entregalo en el "
                            "depósito o resolvelo desde administración." % self.name)

    def _distri_check_delivery_switch(self):
        self.ensure_one()
        self._distri_check_reparto_switch()
        if self.sudo().distri_delivery_state in ("delivered", "dispatched"):
            raise UserError("El pedido %s ya se entregó: no se puede cambiar." % self.name)
        self._distri_check_not_charged()

    def action_distri_mostrador_a_reparto(self):
        """«Pasar a reparto» of a «Venta de mostrador»."""
        check_planner(self.env)
        for order in self:
            if not order.sudo().distri_venta_mostrador:
                raise UserError("El pedido %s no es una venta de mostrador." % order.name)
            order._distri_check_delivery_switch()
            order.sudo().write({"distri_venta_mostrador": False})
            order.sudo().message_post(
                body="Pasado de venta de mostrador a reparto por %s." % self.env.user.name)
        self._distri_after_reparto_switch()
        return True

    def _distri_retiro_switch_error(self):
        """Why «Retira en el depósito» cannot become a delivery, "" if it can
        (only the zone; the rest is checked on the action)."""
        self.ensure_one()
        zone = self.sudo()._distri_pickup_zone()
        if zone:
            return ("Los clientes de %s retiran en el depósito: para mandarle el pedido, sacale "
                    "esa zona al cliente o a la zona «Retiran en el depósito»." % zone.name)
        return ""

    def action_distri_retiro_a_reparto(self):
        """«Pasar a reparto» of an order «Retira en el depósito»."""
        check_planner(self.env)
        for order in self:
            if order.sudo().distri_entrega != "retira":
                raise UserError("El pedido %s no es para retirar en el depósito." % order.name)
            error = order._distri_retiro_switch_error()
            if error:
                raise UserError(error)
            order._distri_check_delivery_switch()
            order.sudo().write({"distri_entrega": "domicilio"})
            note = "Pasado de «Retira en el depósito» a reparto por %s." % self.env.user.name
            if order.sudo().distri_encomienda:
                note += " Su zona sale por encomienda: queda como encomienda."
            order.sudo().message_post(body=note)
        self._distri_after_reparto_switch()
        return True


class DistriRouteCambioEntrega(models.Model):
    _inherit = "distri.route"

    @api.model
    def _planning_card(self, order, held=False):
        card = super()._planning_card(order, held=held)
        if order.sudo().distri_venta_mostrador:
            card["from_counter"] = True
            card["chips"] = card["chips"] + [("Venta de mostrador", "neutral")]
        return card

    @api.model
    def _planning_pickup_orders(self):
        """«Para retirar»: the packed orders «Retira en el depósito» that no
        route may take, oldest first, for the board's list with «Pasar a
        reparto» (only when their zone does not pick up at the depot)."""
        domain = [d for d in self._planning_free_domain() if d != ("distri_entrega", "!=", "retira")]
        orders = self.env["sale.order"].sudo().search(
            domain + [("distri_entrega", "=", "retira")], order="distri_armado_fin, id",
            limit=PICKUP_LIST_MAX)
        return [{"id": o.id, "name": o.name, "client": o.partner_id._distri_app_name(),
                 "switch": not o._distri_retiro_switch_error()} for o in orders]

    @api.model
    def _planning_board(self, day=None):
        board = super()._planning_board(day)
        board["pickup_orders"] = self._planning_pickup_orders()
        return board
