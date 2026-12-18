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
added to a route already «En reparto», after the planner answers how the
goods reach the driver: «Vuelve a buscarlo al depósito» or «Se lo
alcanzamos» (ON_ROAD_HANDOFFS). Every rule of a move applies (zones and
free orders, same customer together, held orders, pickups, «Pausa» /
«Dejar fijo»). The stop is a plain pending stop at the end of the route:
its amounts are the snapshot of any stop (`_add_orders`), it enters the
route's cash and its settlement like the rest, and the driver's phone
gets it on its next poll after the departure (static/src/reparto/app4.js
compares the stops and app3.js downloads the route again), with a notice
(`added_note`). Never on a route that came back (closed or settled): those
keep «Reabrir para el repartidor». Taking such a stop off the route on the
road is not offered: the driver handles his visits.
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
                                       string="Cómo le llega al repartidor", readonly=True,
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
        """«Sumado en reparto 14:05 · Denis · Se lo alcanzamos», else ""."""
        self.ensure_one()
        if not self.added_on_road:
            return ""
        return "Sumado en reparto %s · %s · %s" % (
            ar_time(self.added_on_road_at), first_name(self.added_on_road_by_id),
            ON_ROAD_HANDOFFS.get(self.on_road_handoff, ""))

    def _app_payload(self):
        """The phone tells the driver how the goods of an order added on the
        road reach him (app3.js, when the new stop arrives)."""
        data = super()._app_payload()
        if self.added_on_road:
            how = ("Pasá a buscarlo por el depósito." if self.on_road_handoff == "pickup"
                   else "Te lo alcanzan.")
            data["added_note"] = "Se sumó a tu ruta: %s. %s" % (
                self.partner_id._distri_app_name(), how)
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
