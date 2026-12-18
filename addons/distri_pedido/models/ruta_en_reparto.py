"""19.0.1.129.125: two changes of a route after the planning, from /rutas
(owner, 18/12/2026: «están creando rutas de más porque no pueden volver a
abrir rutas»).

«Reabrir carga» (`distri.route.planning_reopen_load`): a route still at the
depot («Asignada») whose load was «Controlado» on /despacho and did not
leave. Administración or gerencia (the planners) clear the control with a
reason; the orders move again on the board (add, remove) and the depot
controls the load again before «Salir a repartir» (models/despacho.py:
every order ticked by both). Who, when and why stay on the route (the last
reopening in its fields, every one in the chatter, as «Reabrir» of a cash
session keeps its reason). The ticks already made stay: only the new or
unticked orders need ticking. The driver's phone sees `controlled` change
on its «Control de carga» poll and downloads the route again.

«Sumar a la ruta en reparto» (planificacion.py `planning_move_many` with a
`handoff`): a free order (or one still movable on a route at the depot) is
added to a route already «En reparto», after the planner confirms it
(«Sí, sumarlo», ON_ROAD_HANDOFFS); how the goods reach the driver is not
asked. Every rule of a move applies (zones and
free orders, same customer together, held orders, pickups, «Pausa» /
«Dejar fijo»). The stop is a plain pending stop at the end of the route:
its amounts are the snapshot of any stop (`_add_orders`), it enters the
route's cash and its settlement like the rest, and the driver's phone
gets it on its next poll after the departure (static/src/reparto/app4.js
compares the stops and app3.js downloads the route again), with a notice
(`added_note`). Never on a route that came back (closed or settled): those
keep «Reabrir para el repartidor».

«Sacar de la ruta en reparto» (owner, 18/12/2026: «lo mismo con un pedido
que ya salió»): the same confirmation (`handoff`, «Sí, sacarlo») takes an
order off a route «En reparto», back to the depot or to another route (at
the depot, or on the road too: one confirmation covers both). Only a stop
still pending with nothing recorded (_planning_road_movable: no visit, no
cash, transfer, returns, parcel or driver payment); the rest stay fixed.
Never off a route that came back. The stop is removed like a stop of a
route at the depot (`unlink`), so the route's cash, its settlement and its
stop count no longer have it; the customer's other pending stops on that
route follow it, as on every move. The route's chatter says who took it
off, when and where it went, and `distri.route.removed.stop` keeps it for
the driver's phone: on its poll (app4.js) the stop is gone, app3.js
downloads the route again and says «Se sacó de tu ruta: <cliente>.». A
visit the phone recorded offline for that stop before it learned of the
removal is rejected when it syncs, with the order, the customer and who
took it off (DistriSyncEventOffRoad): it stays in «Cambios rechazados de
la app» with its cash, on the phone and for administración, and the
route is not settled until it is resolved. A «Llegué» for it is only
noted. No «Deshacer» for either move on the road.
"""
from datetime import timezone

from odoo import fields, models
from odoo.exceptions import UserError

from .despacho import ar_time, first_name
from .planificacion import ON_ROAD_HANDOFFS, check_planner
from .reparto_cliente import AR_TZ

REOPEN_LOAD_REASON_MAX = 200


class DistriRouteStopOnRoad(models.Model):
    _inherit = "distri.route.stop"

    added_on_road = fields.Boolean(string="Sumado en reparto", readonly=True, copy=False)
    on_road_handoff = fields.Selection(list(ON_ROAD_HANDOFFS.items()),
                                       string="Sumado en reparto: confirmación", readonly=True,
                                       copy=False)
    added_on_road_by_id = fields.Many2one("res.users", string="Lo sumó", readonly=True,
                                          copy=False)
    added_on_road_at = fields.Datetime(string="Sumado el", readonly=True, copy=False)

    def _planning_mark_on_road(self, handoff):
        """The stop was added to a route on the road (planificacion.py)."""
        self.sudo().write({
            "added_on_road": True,
            "on_road_handoff": handoff,
            "added_on_road_by_id": self.env.user.id,
            "added_on_road_at": fields.Datetime.now(),
        })

    def _planning_on_road_note(self):
        """«Sumado en reparto 14:05 · Denis», else ""."""
        self.ensure_one()
        if not self.added_on_road:
            return ""
        return "Sumado en reparto %s · %s" % (
            ar_time(self.added_on_road_at), first_name(self.added_on_road_by_id))

    def _planning_road_movable(self):
        """A stop of a route «En reparto» that may still leave it: pending,
        with nothing recorded by the phone or collected."""
        self.ensure_one()
        stop = self.sudo()
        if not (stop.route_id.kind == "route" and stop.route_id.state == "on_route"):
            return False
        if stop.state != "pending" or stop.delivery_state != "pending":
            return False
        if stop.visit_uuid or stop.visit_received_at or stop.cash_amount \
                or stop.transfer_amount or stop.return_ids or stop.parcel_id:
            return False
        return not self.env["account.payment"].sudo().search_count(
            [("distri_driver_stop_id", "=", stop.id)], limit=1)

    def _app_payload(self):
        """The phone tells the driver an order was added on the road
        (app3.js, when the new stop arrives)."""
        data = super()._app_payload()
        if self.added_on_road:
            data["added_note"] = "Se sumó a tu ruta: %s." % self.partner_id._distri_app_name()
        return data


class DistriRouteReopenLoad(models.Model):
    _inherit = "distri.route"

    # the last «Reabrir carga» (every one is in the chatter)
    load_reopened_at = fields.Datetime(string="Carga reabierta el", readonly=True, copy=False)
    load_reopened_by_id = fields.Many2one("res.users", string="Reabrió la carga", readonly=True,
                                          copy=False)
    load_reopen_reason = fields.Char(string="Motivo de reabrir la carga", readonly=True,
                                     copy=False)
    load_reopen_count = fields.Integer(string="Veces que se reabrió la carga", readonly=True,
                                       copy=False)

    def planning_reopen_load(self, reason):
        """«Reabrir carga»: the route at the depot whose load was controlled
        goes back to planning; the depot controls it again."""
        check_planner(self.env)
        self.ensure_one()
        user = self.env.user
        reason = " ".join((reason or "").split())[:REOPEN_LOAD_REASON_MAX]
        title = self._planning_title() if self.kind == "route" else self.name
        if self.kind != "route":
            raise UserError("Solo para las rutas de reparto.")
        if self.state != "draft":
            raise UserError("La %s ya salió: la carga no se reabre. Para sumarle un pedido, "
                            "soltalo en la ruta y elegí cómo le llega al repartidor." % title)
        if not self.departure_controlled_at:
            raise UserError("La carga de la %s no está controlada: sus pedidos ya se pueden "
                            "mover." % title)
        if not reason:
            raise UserError("Escribí el motivo para reabrir la carga.")
        before_by = self.departure_controlled_by_id
        before_at = self.departure_controlled_at
        now = fields.Datetime.now()
        self.sudo().write({
            "departure_controlled_at": False,
            "departure_controlled_by_id": False,
            "load_reopened_at": now,
            "load_reopened_by_id": user.id,
            "load_reopen_reason": reason,
            "load_reopen_count": self.load_reopen_count + 1,
        })
        local = now.replace(tzinfo=timezone.utc).astimezone(AR_TZ)
        self.sudo().message_post(body=(
            "Carga reabierta por %s el %s desde Planificación. Motivo: %s. La había controlado "
            "%s a las %s: el depósito la controla de nuevo antes de salir.") % (
            user.name, local.strftime("%d/%m %H:%M"), reason,
            before_by.name or "alguien", ar_time(before_at)))
        return True

    def _planning_note_off_road(self, stop, target, handoff):
        """«Sacar de la ruta en reparto» (planificacion.py
        `_planning_move_one`): the pending stop leaves this route on the
        road, with the planner's confirmation; kept for the phone
        (distri.route.removed.stop) and told in the chatter."""
        self.ensure_one()
        order = stop.order_id
        user = self.env.user
        self.env["distri.route.removed.stop"].sudo().create({
            "route_id": self.id,
            "stop_ref": stop.id,
            "order_id": order.id,
            "partner_id": stop.partner_id.id,
            "order_amount": stop.order_amount,
            "to_route_id": target.id or False,
            "user_id": user.id,
            "handoff": handoff,
            "removed_at": fields.Datetime.now(),
        })
        stop.unlink()
        self.message_post(body=(
            "%s sale de la %s en reparto%s (lo sacó %s en Planificación; %s). Desaparece del "
            "celular de %s.") % (
            order.name, self._planning_title(),
            " y pasa a la %s" % target._planning_title() if target
            else " y vuelve al depósito, sin ruta", user.name,
            ON_ROAD_HANDOFFS[handoff].lower(), self.driver_id.name or "el repartidor"))


class DistriRouteRemovedStop(models.Model):
    """19.0.1.129.125: an order taken off a route «En reparto» from /rutas.
    The phone may still send a visit of that stop (recorded offline before
    it learned of the removal): the sync says plainly why it is rejected."""
    _name = "distri.route.removed.stop"
    _description = "Pedido sacado de una ruta en reparto"
    _order = "route_id, id"
    _rec_name = "order_id"

    route_id = fields.Many2one("distri.route", string="Ruta", required=True, ondelete="cascade",
                               index=True, readonly=True)
    stop_ref = fields.Integer(string="Visita sacada", readonly=True, index=True,
                              help="Id de la visita que se sacó: el celular puede mandar todavía "
                                   "algo de ella.")
    order_id = fields.Many2one("sale.order", string="Pedido", readonly=True, ondelete="set null")
    partner_id = fields.Many2one("res.partner", string="Cliente", readonly=True,
                                 ondelete="set null")
    currency_id = fields.Many2one(related="route_id.currency_id")
    order_amount = fields.Monetary(string="Pedido de hoy", readonly=True)
    to_route_id = fields.Many2one("distri.route", string="Pasó a la ruta", readonly=True,
                                  ondelete="set null")
    user_id = fields.Many2one("res.users", string="Lo sacó", readonly=True)
    handoff = fields.Selection(list(ON_ROAD_HANDOFFS.items()), string="Confirmación",
                               readonly=True)
    removed_at = fields.Datetime(string="Sacado el", readonly=True)


class DistriSyncEventOffRoad(models.Model):
    """A change of the phone for a stop taken off its route on the road."""
    _inherit = "distri.sync.event"

    def _removed_stop(self, route, payload):
        try:
            stop_id = int(payload.get("stop_id") or 0)
        except (TypeError, ValueError):
            stop_id = 0
        if not stop_id or route.stop_ids.filtered(lambda s: s.id == stop_id):
            return self.env["distri.route.removed.stop"]
        return self.env["distri.route.removed.stop"].sudo().search(
            [("route_id", "=", route.id), ("stop_ref", "=", stop_id)], limit=1)

    def _stop_for(self, route, payload):
        """A visit (or its receipt, a cash or credit note) of a stop taken
        off the route: rejected for good (retry=False), so it stays in
        «Cambios rechazados de la app» with its cash, the phone shows why,
        and the route is not settled until administración resolves it.
        Never applied to the order, which may be on another route now."""
        removed = self._removed_stop(route, payload)
        if removed:
            raise UserError(
                "%s (%s) se sacó de tu ruta a las %s: lo sacó %s desde Planificación%s. Este "
                "cambio no se registró. Si lo entregaste o cobraste algo, avisale a "
                "administración: queda en «Cambios rechazados» hasta que lo resuelvan." % (
                    removed.partner_id._distri_app_name() if removed.partner_id else "El pedido",
                    removed.order_id.name or "", ar_time(removed.removed_at),
                    first_name(removed.user_id) or removed.user_id.name or "administración",
                    " y pasó a la %s" % removed.to_route_id._planning_title()
                    if removed.to_route_id else ""))
        return super()._stop_for(route, payload)

    def _apply_arrive(self, user, route, payload, captured):
        """«Llegué» at a stop taken off the route carries no money: noted,
        not rejected."""
        if route.state == "on_route" and self._removed_stop(route, payload):
            return "se sacó de la ruta en reparto"
        return super()._apply_arrive(user, route, payload, captured)
