"""19.0.1.129.120 (owner, 17/12/2026): «Pasar a reparto» for parcels.

Order entry stays exactly as it was: an order becomes an «encomienda» by its
zone or because the customer ticked «Soy del interior» on /pedido. Some of
those go to a city we deliver to ourselves (Neuquén, Centenario, Plottier,
Senillosa). On the planning board (/rutas) such a parcel card shows the amber
chip «Ciudad de reparto», and every parcel card offers administración and
gerencia «Pasar a reparto»: one tap and the order is a normal delivery.

- It uses the manual override of models/encomienda.py: distri_encomienda off
  (distri_encomienda_manual set by its write when the rule says otherwise),
  «Soy del interior» cleared (remembered in distri_encomienda_pedida_antes);
  carrier and «Paga el envío» follow by their computes. The name, DNI and
  destination typed for the terminal stay, so «Volver a encomienda» undoes it.
- It enters the normal planning: a stop the automatic pre-assignment put on
  a route (still «auto», at the depot, not loaded) is taken off so the rule
  places the order again as a delivery (by its zone and point), and the
  pre-assignment is triggered as when an order finishes packing. A stop the
  dispatcher chose stays where it is.
- Refused, with the reason: a parcel already dispatched, a delivered order,
  an order on a route that left or whose load was controlled or ticked.
- A chatter note on the order says who did it (both ways).

Only administración and gerencia (PLANNING_GROUP, checked here and on the
route /rutas/accion/<action>).
"""
from odoo import api, fields, models
from odoo.exceptions import UserError

from .armado import normalizar_ciudad
from .planificacion import check_planner
from .preasignacion import preassign_on

# the cities we deliver to ourselves (owner, 17/12/2026); accents and case
# are ignored, «Nqn» is how many customers write Neuquén
DELIVERY_CITIES = ("neuquen", "centenario", "plottier", "senillosa")
CITY_ALIASES = {"nqn": "neuquen", "neuquen capital": "neuquen"}
DELIVERED_STOP_STATES = ("paid", "not_paid", "already_paid", "dispatched")


def delivery_city(text):
    """The delivery city named by `text` («Neuquén», «PLOTTIER», «Nqn»), or
    "" when it is another town."""
    key = normalizar_ciudad(text).strip(" .,;-")
    key = CITY_ALIASES.get(key, key)
    return key if key in DELIVERY_CITIES else ""


class SaleOrderEncomiendaReparto(models.Model):
    _inherit = "sale.order"

    distri_encomienda_a_reparto = fields.Boolean(
        string="Pasado de encomienda a reparto", copy=False, readonly=True,
        help="19.0.1.129.120: administración o gerencia lo pasó a reparto desde Planificación; "
             "«Volver a encomienda» lo deshace.")
    distri_encomienda_pedida_antes = fields.Boolean(copy=False, readonly=True)

    def _distri_parcel_to_delivery_city(self):
        """A parcel whose destination is a city we deliver to."""
        self.ensure_one()
        return bool(self.distri_encomienda and delivery_city(self.sudo()._distri_parcel_town()))

    def _distri_check_reparto_switch(self):
        """The order may still change between parcel and delivery."""
        self.ensure_one()
        order = self.sudo()
        if order.state not in ("draft", "sent", "sale"):
            raise UserError("El pedido %s está cancelado." % order.name)
        if order.distri_parcel_dispatched:
            raise UserError("La encomienda del pedido %s ya se despachó: no se puede cambiar."
                            % order.name)
        if order.distri_entregado_fuera or order.distri_stop_ids.filtered(
                lambda s: s.state in DELIVERED_STOP_STATES):
            raise UserError("El pedido %s ya se entregó: no se puede cambiar." % order.name)
        Route = self.env["distri.route"]
        for stop in Route._planning_active_stops(order):
            route = stop.route_id
            if route.kind != "route":
                raise UserError("El pedido %s ya se entregó en el depósito." % order.name)
            if route.state != "draft":
                raise UserError("El pedido %s va en la %s, que ya salió: no se puede cambiar."
                                % (order.name, route._planning_title()))
            if route.departure_controlled_at or stop.loaded or stop.dispatch_checked:
                raise UserError("El pedido %s ya está cargado en la %s: para cambiarlo, que lo "
                                "destilden primero." % (order.name, route._planning_title()))

    def _distri_release_auto_stop(self):
        """Takes the order off a route where only the automatic
        pre-assignment put it, so the rule places it again. Returns the
        route it left (or an empty recordset)."""
        self.ensure_one()
        Route = self.env["distri.route"]
        stop = Route._planning_active_stops(self)[:1]
        if not (stop and stop.distri_preassigned and stop.state == "pending"
                and stop.route_id._planning_editable()):
            return Route
        route = stop.route_id
        stop.sudo().unlink()
        route.sudo().message_post(body="%s sale de la %s: %s lo cambió entre encomienda y "
                                       "reparto; la preasignación lo vuelve a ubicar." % (
                                           self.name, route._planning_title(),
                                           self.env.user.name))
        return route

    def _distri_after_reparto_switch(self):
        if preassign_on(self.env):
            self.env["distri.route"]._preassign_schedule(self.company_id.ids)

    def action_distri_encomienda_a_reparto(self):
        """«Pasar a reparto»: the parcel becomes a normal delivery."""
        check_planner(self.env)
        for order in self:
            if not order.distri_encomienda:
                raise UserError("El pedido %s no es una encomienda." % order.name)
            order._distri_check_reparto_switch()
            order._distri_release_auto_stop()
            pedida = order.distri_encomienda_pedida
            order.sudo().write({
                "distri_encomienda": False,
                "distri_encomienda_pedida": False,
                "distri_encomienda_pedida_antes": pedida,
                "distri_encomienda_a_reparto": True,
            })
            order.sudo().message_post(
                body="Pasado de encomienda a reparto por %s." % self.env.user.name)
        self._distri_after_reparto_switch()
        return True

    def action_distri_reparto_a_encomienda(self):
        """«Volver a encomienda»: undoes «Pasar a reparto»."""
        check_planner(self.env)
        for order in self:
            if order.distri_encomienda or not order.distri_encomienda_a_reparto:
                raise UserError("El pedido %s no se pasó de encomienda a reparto." % order.name)
            order._distri_check_reparto_switch()
            order._distri_release_auto_stop()
            order.sudo().write({
                "distri_encomienda": True,
                "distri_encomienda_pedida": order.distri_encomienda_pedida_antes,
                "distri_encomienda_pedida_antes": False,
                "distri_encomienda_a_reparto": False,
            })
            order.sudo().message_post(
                body="Vuelto a encomienda por %s." % self.env.user.name)
        self._distri_after_reparto_switch()
        return True


class DistriRouteEncomiendaReparto(models.Model):
    _inherit = "distri.route"

    @api.model
    def _planning_reparto_switch(self, order):
        """What the board offers for `order`: «Ciudad de reparto» chip,
        «Pasar a reparto» or «Volver a encomienda»."""
        o = order.sudo()
        return {
            "city_parcel": o._distri_parcel_to_delivery_city(),
            "to_delivery": bool(o.distri_encomienda),
            "to_parcel": bool(o.distri_encomienda_a_reparto and not o.distri_encomienda),
        }

    @api.model
    def _planning_card(self, order, held=False):
        card = super()._planning_card(order, held=held)
        switch = self._planning_reparto_switch(order)
        card.update(switch)
        if switch["city_parcel"]:
            card["chips"] = card["chips"] + [("Ciudad de reparto", "warn")]
        if switch["to_parcel"]:
            card["chips"] = card["chips"] + [("Pasado de encomienda", "neutral")]
        return card

    def _planning_column(self, zones_all):
        column = super()._planning_column(zones_all)
        if not column["draft"]:
            return column
        orders = {s.order_id.id: s.order_id for s in self.stop_ids}
        for stop in column["stops"]:
            order = orders.get(stop["order_id"])
            if not order or not stop["movable"]:
                continue
            switch = self._planning_reparto_switch(order)
            stop.update(switch)
            chips = []
            if switch["to_delivery"]:
                chips.append(("Encomienda", ""))
            if switch["city_parcel"]:
                chips.append(("Ciudad de reparto", "warn"))
            if switch["to_parcel"]:
                chips.append(("Pasado de encomienda", "neutral"))
            stop["parcel_chips"] = chips
        return column
