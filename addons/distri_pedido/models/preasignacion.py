"""19.0.1.129.115: automatic pre-assignment of the routes of Neuquén city
(owner, 13–14/12/2026; design: propuesta-rutas-2026-12-13/LEEME.md, rule in
models/preasignacion_regla.py, replayed on 16 days of history: 77 %
agreement with the dispatcher, 5.2 route changes a day, no Fiorino trip
over 84 bultos).

Behind `distri_pedido.preasignacion` (OFF unless "1"): with it off nothing
below runs and the planning board is the one of 19.0.1.129.114.

- Every order of Neuquén city that finishes packing «falls» into one of two
  ZONE ROUTES of the day: «Zona A» (west and north, the depot side) or
  «Zona B» (centre and east). It is a PRE-ASSIGNMENT: the card shows «auto»
  on the board until the dispatcher fixes it («Dejar fijo») or moves it.
- Each finished order recomputes the plan with every pending order of the
  day (packed today, not fixed). Zones are routes: no customer and no zone
  is tied to a driver; the dispatcher picks the drivers as before.
- Never moved: what the dispatcher moved by hand (any planning move, even
  back to the depot: sale.order.distri_preassign_manual), what he fixed, an
  order ticked on the truck, and a route that already left or whose load
  was «Controlado». An order the dispatcher left at the depot from a route
  (models/despacho.py) and an order that came back from a route stay with
  him too.
- Each zone route is one trip. When a zone's route left (or its load was
  checked), the zone's next orders go to a NEW route of that zone (next trip,
  the same driver, who can be changed). The Fiorino (drivers whose login is
  in `distri_pedido.preasignacion_fiorino`) never takes more than
  `…_fiorino_bultos` (84) on a trip: the pending orders closest to the line
  go to the other zone. A customer's orders always travel together
  (owner, 14/12, 19.0.1.129.116): when that would pass the Fiorino's limit
  the customer's whole pending group goes to the other zone, unless one of
  the customer's orders is already fixed on the Fiorino (by hand, or
  loaded): never moved, its new orders join it even over the limit, and
  the board warns on that route («Fiorino: N bultos, pasa el tope de 84»)
  so the dispatcher decides.
- The delivery towns fall too, into routes of their own, with no line and
  no balance (owner, 14/12): Centenario into a «Centenario» route, Plottier
  and Senillosa together into one «Plottier – Senillosa» route. By the
  order's zone (`_distri_route_zone`), no point needed. Only on the town's
  delivery day (distri.zona `reparte_el`, Argentina's weekday; Plottier –
  Senillosa when either delivers: Thursdays, Centenario Fridays); on other
  days they wait in the depot. Not only orders packed today: one packed
  earlier in the week falls on the delivery day. Same mechanics as the zone
  routes: one route per group and trip, a new route (next trip, the
  previous trip's driver) once it left or its load was checked, the «auto»
  mark, «Dejar fijo», «Pausa», never a manual or returned order. On the
  Fiorino an order over its limit starts the group's next trip, never a
  Neuquén zone. Neuquén orders are never added to a town route (the
  dispatcher drags the ones on the way, which pins them) and town routes
  never count for the Neuquén zones' balance.
- Other towns (the parcel ones: Zapala, Cutral Có, Catriel…), Neuquén
  orders without a usable point (confirmed or to confirm) and orders whose
  customer is not assigned yet wait in «Sin ruta · depósito» as before.
  Parcels (encomiendas) go to the ETON terminal: their point is the
  terminal, they ride a Neuquén zone route and all the parcels of a route
  are one stop.
- «Pausa» / «Reanudar» (`distri_pedido.preasignacion_pausa`), one global
  button on the board: paused, nothing is recomputed or moved and newly
  packed orders wait in the depot, as before the feature; «Reanudar»
  recomputes (they enter then).

19.0.1.129.116: the recompute runs in the cron worker, never in the
packer's HTTP request (review 14/12, C1/C2/M6). Finishing a package only
triggers the cron «Planificación: preasignación automática»
(`ir.cron._trigger()`, a row written with the packer's transaction); the
cron worker runs it right after, one at a time, on its own cursor. The
advisory lock that serializes it with «Reanudar» waits at most
LOCK_TIMEOUT, and a concurrency failure (serialization, deadlock, lock
timeout) is retried RETRIES times on a fresh transaction. The same cron
also runs every few minutes as a safety net: what an event did not trigger
(an order released from «retenido», a customer assigned to a web order, a
confirmed location, a driver change, a route that left) or a recompute that
failed is placed at the next run. With the feature off or paused it does
nothing. On a town's delivery day the board also triggers it when it sees
town orders still in the depot (page load or its 15 s refresh). Práctica
keeps every cron off: there it only runs on «Reanudar» unless this cron is
turned on.
"""
import logging
import random
import time
import unicodedata

from psycopg2 import errors as pg_errors

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import preasignacion_regla as regla
from .planificacion import check_planner
from .reparto import TRIPS
from .reparto_cliente import today_ar
from .ruta_sugerida import DEFAULT_DEPOT, DEFAULT_ETON, PARAM_DEPOT, PARAM_ETON, _point_param
from .ubicacion import has_point

_logger = logging.getLogger(__name__)

PARAM_ON = "distri_pedido.preasignacion"
PARAM_PAUSE = "distri_pedido.preasignacion_pausa"
PARAM_FIORINO = "distri_pedido.preasignacion_fiorino"
DEFAULT_FIORINO = "simon"
ON_VALUES = ("1", "true", "yes", "si", "sí", "on")
# rule parameter -> (ir.config_parameter, low, high); defaults: regla.DEFAULT_PARAMS
NUMBER_PARAMS = {
    "angle": ("distri_pedido.preasignacion_angulo", 0, 360),
    "base_t": ("distri_pedido.preasignacion_linea_km", -20, 20),
    "band": ("distri_pedido.preasignacion_franja_km", 0, 10),
    "w_stops": ("distri_pedido.preasignacion_peso_paradas", 0, 1),
    "w_parcels": ("distri_pedido.preasignacion_peso_bultos", 0, 1),
    "stops_ref": ("distri_pedido.preasignacion_paradas_ref", 1, 200),
    "fiorino_ref": ("distri_pedido.preasignacion_fiorino_bultos", 1, 1000),
    "jumper_ref": ("distri_pedido.preasignacion_jumper_bultos", 1, 1000),
    "delta": ("distri_pedido.preasignacion_histeresis", 0, 1),
    "deadband": ("distri_pedido.preasignacion_banda_pedido_km", 0, 10),
}
USABLE = ("confirmada", "a_confirmar")
ZONES = [("a", "Zona A"), ("b", "Zona B"), ("centenario", "Centenario"),
         ("plottier_senillosa", "Plottier – Senillosa")]
ZONE_LABELS = {"a": "Zona A · oeste y norte", "b": "Zona B · centro y este",
               "centenario": "Centenario", "plottier_senillosa": "Plottier – Senillosa"}
# the towns with a route of their own (no line, no balance): group -> zone names
TOWNS = {"centenario": ("centenario",), "plottier_senillosa": ("plottier", "senillosa")}
LOCK_KEY = "distri_pedido.preasignacion"
# the advisory lock and any row lock of a recompute wait at most this long
LOCK_TIMEOUT = "5s"
# attempts of one cron run when PostgreSQL refuses it for concurrency
RETRIES = 3
RETRY_ERRORS = (pg_errors.SerializationFailure, pg_errors.DeadlockDetected,
                pg_errors.LockNotAvailable)
CRON_XMLID = "distri_pedido.cron_preasignacion"


class _Refused(Exception):
    """The route's own rules refuse the order: its savepoint rolls back."""


def _on(env, key):
    value = env["ir.config_parameter"].sudo().get_param(key) or "0"
    return str(value).strip().lower() in ON_VALUES


def preassign_on(env):
    return _on(env, PARAM_ON)


def preassign_paused(env):
    return _on(env, PARAM_PAUSE)


def plain(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).strip().lower()


def preassign_params(env):
    get = env["ir.config_parameter"].sudo().get_param
    params = dict(regla.DEFAULT_PARAMS)
    for name, (key, low, high) in NUMBER_PARAMS.items():
        raw = get(key)
        if raw in (None, False, ""):
            continue
        try:
            params[name] = min(max(float(str(raw).replace(",", ".")), low), high)
        except ValueError:
            _logger.warning("preasignación: %s=%r is not a number, using %s", key, raw, params[name])
    return params


class SaleOrderPreassign(models.Model):
    _inherit = "sale.order"

    distri_preassign_manual = fields.Boolean(
        string="Ruta elegida a mano", copy=False, readonly=True,
        help="19.0.1.129.115: el despachante lo movió en Planificación; la preasignación "
             "automática ya no lo mueve.")

    def write(self, vals):
        finished = self.browse()
        if vals.get("distri_armado") == "armado":
            finished = self.filtered(lambda o: o.distri_armado != "armado")
        result = super().write(vals)
        if finished and preassign_on(self.env):
            self.env["distri.route"]._preassign_schedule(finished.company_id.ids)
        return result


class DistriRouteStopPreassign(models.Model):
    _inherit = "distri.route.stop"

    distri_preassigned = fields.Boolean(
        string="Preasignado", copy=False, readonly=True,
        help="19.0.1.129.115: lo puso la preasignación automática y el despachante todavía "
             "no lo fijó ni lo movió.")


class DistriRoutePreassign(models.Model):
    _inherit = "distri.route"

    distri_preassign_zone = fields.Selection(
        ZONES, string="Zona de la preasignación", copy=False, readonly=True,
        help="19.0.1.129.115: ruta de zona creada por la preasignación automática.")
    # the day's line (km), kept between recomputes for the hysteresis; "" = none
    distri_preassign_line = fields.Char(copy=False, readonly=True)

    # ------------------------------------------------------------ trigger

    @api.model
    def _preassign_schedule(self, company_ids=None):
        """Ask the cron worker for a recompute (once per transaction): a
        trigger row written with this transaction, so the caller (the
        packer's request) never waits for the recompute nor fails because
        of it. The cron recomputes every company; `company_ids` is kept for
        the callers."""
        data = self.env.cr.precommit.data
        if data.get("distri_preassign_triggered"):
            return
        cron = self.env.ref(CRON_XMLID, raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()
            data["distri_preassign_triggered"] = True

    @api.model
    def _preassign_lock(self):
        """One recompute at a time per database; waits at most LOCK_TIMEOUT
        (also for the rows it then writes: the transaction keeps it)."""
        self.env.cr.execute("SET LOCAL lock_timeout = %s", (LOCK_TIMEOUT,))
        self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK_KEY,))

    @api.model
    def _cron_preassign(self):
        """The cron «Planificación: preasignación automática»: triggered by
        every packed order and run every few minutes as a safety net. Each
        attempt works on its own cursor (a fresh snapshot, committed at the
        end); a concurrency failure is retried, anything else is logged and
        left to the next run, so the cron is never deactivated by failures."""
        if not preassign_on(self.env) or preassign_paused(self.env):
            return
        company_ids = self.env["res.company"].sudo().search([]).ids
        for attempt in range(1, RETRIES + 1):
            try:
                with self.env.registry.cursor() as cr:
                    Route = api.Environment(cr, SUPERUSER_ID, {})["distri.route"]
                    Route._preassign_lock()
                    for company_id in company_ids:
                        Route.with_company(company_id)._preassign_run(locked=True)
                return
            except RETRY_ERRORS as exc:
                if attempt == RETRIES:
                    _logger.warning("preasignación: gave up after %s attempts (%s); the next "
                                    "run places the orders", attempt, exc)
                    return
                _logger.info("preasignación: attempt %s refused (%s), retrying", attempt, exc)
                time.sleep(random.uniform(0.5, 1.5) * attempt)
            except Exception:  # noqa: BLE001 - the next run recomputes again
                _logger.exception("preasignación: the recompute failed; the next run retries")
                return

    # ------------------------------------------------------------ helpers

    @api.model
    def _preassign_fiorino_logins(self):
        raw = self.env["ir.config_parameter"].sudo().get_param(PARAM_FIORINO)
        if raw is None or raw is False:
            raw = DEFAULT_FIORINO
        return {x.strip().lower() for x in str(raw).split(",") if x.strip()}

    @api.model
    def _preassign_depot_eton(self):
        """(depot, terminal) points, as «Ruta sugerida»: the company's own
        point if it has one, else distri_pedido.ruta_deposito."""
        get = self.env["ir.config_parameter"].sudo().get_param
        depot = _point_param(get(PARAM_DEPOT), DEFAULT_DEPOT)
        company_point = self.env.company.partner_id.sudo()
        if has_point(company_point.partner_latitude, company_point.partner_longitude):
            depot = (company_point.partner_latitude, company_point.partner_longitude)
        return depot, _point_param(get(PARAM_ETON), DEFAULT_ETON)

    @api.model
    def _preassign_city(self, order):
        """Neuquén city (or a parcel: it goes to the terminal in the city)."""
        if order.distri_encomienda:
            return True
        city = self.env.ref("distri_pedido.zona_neuquen", raise_if_not_found=False)
        return bool(city) and order._distri_route_zone() == city

    @api.model
    def _preassign_point(self, order, eton):
        """(lat, lng) of an order the rule may place, or None."""
        if order.distri_encomienda:
            return eton
        loc = (order.partner_shipping_id or order.partner_id).sudo()._distri_location()
        if loc["has_point"] and loc["estado"] in USABLE:
            return (loc["lat"], loc["lng"])
        return None

    @api.model
    def _preassign_forecast(self, orders):
        """19.0.1.129.138 («Armado» by zone): the Neuquén zone each order
        falls into, READ-ONLY and for the whole list at once.

        Returns {order.id: "a" | "b" | None} for the orders of Neuquén city
        and the parcels (`_preassign_city`); the other orders are left out.
        - An order on a stop of one of today's zone routes (A/B; not one that
          came back): that route's zone, also when the dispatcher moved it
          there by hand.
        - Else the rule's side of TODAY'S line (the `distri_preassign_line`
          of today's newest zone route that has one, as `_preassign_run`
          reads it; the base line when there is none yet) with the same
          geometry (`_preassign_point`, `_preassign_depot_eton`, km_xy,
          projection): "a" when the projection is >= the line, else "b", as
          `regla.try_line` places a new order. No balance, Fiorino limit or
          hysteresis: a forecast, it may change during the day.
        - None: no usable point (confirmed or to confirm).
        Nothing is written (never `_preassign_run`); the locations are read
        with one search (`res.partner._distri_location_points`)."""
        Route = self.sudo()
        orders = orders.sudo()
        city = orders.filtered(lambda o: Route._preassign_city(o))
        if not city:
            return {}
        day = today_ar()
        params = preassign_params(self.env)
        routes = Route.search([
            ("kind", "=", "route"), ("date", "=", day), ("company_id", "in", city.company_id.ids),
            ("distri_preassign_zone", "in", regla.LANES)], order="id desc")
        on_route = {}
        stops = self.env["distri.route.stop"].sudo().search(
            [("route_id", "in", routes.ids), ("order_id", "in", city.ids)])
        for stop in stops.sorted(lambda s: -s.route_id.id):
            if stop.state == "not_delivered" and stop.unloaded:
                continue
            on_route.setdefault(stop.order_id.id, stop.route_id.distri_preassign_zone)
        lines = {}
        for route in routes:
            company_id = route.company_id.id
            if company_id in lines or not route.distri_preassign_line:
                continue
            try:
                lines[company_id] = float(route.distri_preassign_line)
            except ValueError:
                lines[company_id] = None
        need = city.filtered(lambda o: o.id not in on_route and not o.distri_encomienda)
        partners = self.env["res.partner"].sudo()
        for order in need:
            partners |= order.partner_shipping_id or order.partner_id
        points = partners._distri_location_points()
        out = {}
        for company in city.company_id:
            depot, eton = Route.with_company(company)._preassign_depot_eton()
            line = lines.get(company.id)
            if line is None:
                line = params["base_t"]
            for order in city.filtered(lambda o, company=company: o.company_id == company):
                if order.id in on_route:
                    out[order.id] = on_route[order.id]
                    continue
                if order.distri_encomienda:
                    point = eton
                else:
                    lat, lng, estado = points.get(
                        (order.partner_shipping_id or order.partner_id).id, (None, None, ""))
                    point = (lat, lng) if lat is not None and estado in USABLE else None
                if point is None:
                    out[order.id] = None
                    continue
                proj = regla.projection(*regla.km_xy(point[0], point[1], depot), params["angle"])
                out[order.id] = "a" if proj >= line else "b"
        return out

    @api.model
    def _preassign_packed_today(self, order, day):
        if not order.distri_armado_fin:
            return False
        local = fields.Datetime.context_timestamp(
            self.with_context(tz="America/Argentina/Buenos_Aires"), order.distri_armado_fin)
        return local.date() == day

    @api.model
    def _preassign_lane_routes(self, day, company):
        routes = self.sudo().search([
            ("kind", "=", "route"), ("date", "=", day), ("company_id", "=", company.id),
            ("distri_preassign_zone", "in", ("a", "b"))], order="id")
        return {lane: routes.filtered(lambda r, lane=lane: r.distri_preassign_zone == lane)
                for lane in regla.LANES}

    @api.model
    def _preassign_fiorino_lane(self, lanes, open_routes):
        logins = self._preassign_fiorino_logins()
        for lane in regla.LANES:
            route = open_routes.get(lane) or lanes[lane][-1:]
            if route and route.driver_id and (route.driver_id.login or "").lower() in logins:
                return lane
        return None

    @api.model
    def _preassign_new_route(self, lane, day, previous):
        """The zone's next trip: a new route (each reload is a new route),
        with the driver of the zone's previous trip of the day.

        19.0.1.129.116: TRIPS only has «1» and «2» (the board's «Nueva ruta»
        and «Nuevo viaje» offer those). A third trip of a zone stays «2»
        internally (since 19.0.1.129.113 the screens say «Ruta N», not the
        trip) but keeps the driver, as every next trip does."""
        trips = [t for t, _label in TRIPS]
        trip, driver = "1", False
        if previous:
            later = [t for t in trips if t > (previous.trip or "1")]
            trip = later[0] if later else trips[-1]
            driver = previous.driver_id.id
        route = self.sudo().create({"kind": "route", "date": day, "trip": trip,
                                    "driver_id": driver, "distri_preassign_zone": lane})
        route.message_post(body="Ruta creada por la preasignación automática (%s)."
                                % ZONE_LABELS[lane])
        return route

    # ------------------------------------------------------------ recompute

    @api.model
    def _preassign_run(self, locked=False):
        """One recompute of today's pre-assignment for the current company.
        Returns the number of orders placed or moved (None when off or
        paused)."""
        env = self.env
        if not preassign_on(env) or preassign_paused(env):
            return None
        if not locked:
            self._preassign_lock()
        Route = self.sudo()
        company = env.company
        day = today_ar()
        params = preassign_params(env)
        depot, eton = Route._preassign_depot_eton()
        free = Route._preassign_free(company)
        changed = Route._preassign_towns(day, company, free)
        free = free.filtered(lambda o: Route._preassign_packed_today(o, day))

        lanes = Route._preassign_lane_routes(day, company)
        open_routes = {}
        for lane in regla.LANES:
            editable = lanes[lane].filtered(lambda r: r._planning_editable())
            open_routes[lane] = editable[-1:] or None

        def proj_of(order):
            point = Route._preassign_point(order, eton)
            if point is None:
                return None
            return regla.projection(*regla.km_xy(point[0], point[1], depot), params["angle"])

        items, info = [], {}
        for lane in regla.LANES:
            for route in lanes[lane]:
                editable = route._planning_editable()
                for stop in route.stop_ids:
                    if stop.state == "not_delivered" and stop.unloaded:
                        continue
                    order = stop.order_id
                    item = {"id": order.id, "bultos": order.distri_bultos,
                            "parcel": bool(order.distri_encomienda), "lane": lane,
                            "kind": "fixed" if editable else "gone", "proj": None}
                    if (editable and stop.distri_preassigned and stop.state == "pending"
                            and not (stop.loaded or stop.dispatch_checked)
                            and not order.distri_preassign_manual):
                        proj = proj_of(order)
                        if proj is not None:
                            item.update(kind="pending", proj=proj)
                            info[order.id] = {"order": order, "stop": stop}
                    items.append(item)
        for order in free:
            if order.distri_stop_ids or not Route._preassign_city(order):
                continue
            proj = proj_of(order)
            if proj is None:
                continue
            items.append({"id": order.id, "bultos": order.distri_bultos,
                          "parcel": bool(order.distri_encomienda), "lane": None,
                          "kind": "pending", "proj": proj})
            info[order.id] = {"order": order, "stop": None}
        if not info:
            return changed
        # oldest packed first: ties of the Fiorino's overflow follow it
        fixed = [i for i in items if i["kind"] != "pending"]
        pending = sorted((i for i in items if i["kind"] == "pending"),
                         key=lambda i: (info[i["id"]]["order"].distri_armado_fin
                                        or fields.Datetime.now(), i["id"]))
        items = fixed + pending

        line = None
        for route in (lanes["a"] | lanes["b"]).sorted("id", reverse=True):
            if route.distri_preassign_line:
                try:
                    line = float(route.distri_preassign_line)
                except ValueError:
                    line = None
                break
        fiorino = Route._preassign_fiorino_lane(lanes, open_routes)
        line, assign = regla.recompute(params, items, line, fiorino)
        assign = self._preassign_keep_customers_together(
            items, assign, info, fiorino=fiorino, cap=params["fiorino_ref"], line=line)

        for item in pending:
            lane = assign[item["id"]]
            order, stop = info[item["id"]]["order"], info[item["id"]]["stop"]
            if stop and stop.route_id.distri_preassign_zone == lane:
                continue
            target = Route._preassign_place(
                order, lane, open_routes.get(lane),
                lambda lane=lane: Route._preassign_new_route(lane, day, lanes[lane][-1:]), stop)
            if target:
                open_routes[lane] = target
                lanes[lane] |= target
                changed += 1
        text = "%s" % line
        stale = (lanes["a"] | lanes["b"]).filtered(lambda r: r.distri_preassign_line != text)
        if stale:
            stale.write({"distri_preassign_line": text})
        return changed

    @api.model
    def _preassign_free(self, company):
        """The depot orders the rule may place: free, not held, never
        moved by the dispatcher, never on a route before (an order that came
        back stays with him), not left at the depot from a route, not a
        counter sale (19.0.1.129.126: the customer takes it at the depot;
        the dispatcher may still drag it onto a route)."""
        free, _held = self.sudo()._planning_depot_orders()
        left = self.env["distri.route.left.order"].sudo().search(
            [("order_id", "in", free.ids)]).order_id
        return free.filtered(lambda o: not (
            o.distri_preassign_manual or o.distri_stop_ids or o in left
            or o.distri_venta_mostrador or o.company_id != company))

    @api.model
    def _preassign_town_delivers(self, group, day):
        """The group's towns deliver that weekday (distri.zona days; for
        Plottier – Senillosa, either of them)."""
        names = TOWNS[group]
        zones = self.env["distri.zona"].sudo().search([]).filtered(
            lambda z: plain(z.name) in names)
        return any(z.reparte_el(day.weekday()) for z in zones)

    @api.model
    def _preassign_town_orders(self, free, day):
        """{group: orders} of the free town orders whose town delivers
        today, oldest packed first. Not only the ones packed today: an order
        packed earlier in the week waits for its delivery day."""
        groups, delivers = {}, {}
        for order in free.sorted(lambda o: (o.distri_armado_fin or fields.Datetime.now(), o.id)):
            group = self._preassign_town_group(order)
            if not group:
                continue
            if group not in delivers:
                delivers[group] = self._preassign_town_delivers(group, day)
            if delivers[group]:
                groups.setdefault(group, []).append(order)
        return groups

    @api.model
    def _preassign_town_group(self, order):
        """«centenario» / «plottier_senillosa» for an order of those towns
        (by its zone, no point needed), else None. Parcels go to the ETON
        terminal: never a town route."""
        if order.distri_encomienda:
            return None
        name = plain(order._distri_route_zone().name)
        return next((g for g, names in TOWNS.items() if name and name in names), None)

    @api.model
    def _preassign_towns(self, day, company, free):
        """The towns' own routes: on the town's delivery day each packed
        order of Centenario, or of Plottier and Senillosa, goes to its
        group's open route (no line, no balance; Neuquén orders are never
        added: the dispatcher drags the ones on the way). A route that left (or was controlled) is closed for the
        rule: the next orders go to a new route (the next trip). On the
        Fiorino an order that would pass its limit starts a new trip of the
        same group, never a Neuquén zone. Returns the orders placed."""
        Route = self.sudo()
        logins = Route._preassign_fiorino_logins()
        cap = preassign_params(self.env)["fiorino_ref"]
        groups = Route._preassign_town_orders(free, day)
        changed = 0
        for group, orders in groups.items():
            routes = Route.search([("kind", "=", "route"), ("date", "=", day),
                                   ("company_id", "=", company.id),
                                   ("distri_preassign_zone", "=", group)], order="id")
            target = routes.filtered(lambda r: r._planning_editable())[-1:]

            def open_load(route):
                return sum(s.order_id.distri_bultos for s in route.stop_ids
                           if not (s.state == "not_delivered" and s.unloaded))
            for order in orders:
                previous = routes[-1:]
                if (target and target.driver_id
                        and (target.driver_id.login or "").lower() in logins
                        and target.stop_ids
                        and open_load(target) + order.distri_bultos > cap):
                    # the Fiorino is full: the group's next trip
                    previous, target = target, Route.browse()
                placed = Route._preassign_place(
                    order, group, target or None,
                    lambda group=group, previous=previous: Route._preassign_new_route(
                        group, day, previous))
                if placed:
                    target = placed
                    routes |= placed
                    changed += 1
        return changed

    @api.model
    def _preassign_place(self, order, lane, route, make_route, stop=None):
        """Put `order` on `route`, or on the route `make_route()` creates for
        it, in one savepoint (19.0.1.129.116, review M5): a refused order
        leaves no empty zone route behind and its old stop where it was.
        The route's own rules (`_planning_can_take`) apply also to an order
        moved from another zone route, and the stop's zone joins the
        route's zones, as a move on the board does. Returns the route, or
        None when the order stays where it is."""
        try:
            with self.env.cr.savepoint():
                target = route or make_route()
                if stop:
                    stop.unlink()
                if not target._planning_can_take(order):
                    raise _Refused("the route's rules do not take it")
                new = target._add_orders(order)
                new.distri_preassigned = True
                zone = new.zone_id
                if zone and zone not in target.zone_ids:
                    target.zone_ids = [(4, zone.id)]
                order.message_post(body="Preasignación automática: va en la %s (%s)." % (
                    target._planning_title(), ZONE_LABELS[lane]))
            return target
        except (_Refused, UserError, ValidationError) as exc:
            _logger.info("preasignación: %s stays where it is: %s", order.name, exc)
            return None

    @api.model
    def _preassign_keep_customers_together(self, items, assign, info, fiorino=None, cap=None,
                                           line=0.0):
        """A customer's orders travel together (19.0.1.119.0): the pending
        ones follow the customer's order already on a zone trip still at
        the depot, else the customer's oldest pending one.

        19.0.1.129.116 (owner, 14/12): together always wins. When keeping a
        customer together would take the Fiorino over `cap` bultos, the
        customer's WHOLE pending group goes to the other zone
        (`_preassign_fiorino_cap`), unless the customer has an order fixed
        on the Fiorino: then the group stays with it, over the cap, and the
        board warns (`_planning_column`)."""
        anchor = {}
        for item in items:
            if item["kind"] == "fixed" and item["lane"] in regla.LANES:
                order = self.env["sale.order"].browse(item["id"])
                anchor.setdefault(order.partner_id.id, item["lane"])
        groups = {}
        for item in items:
            if item["kind"] == "pending":
                groups.setdefault(info[item["id"]]["order"].partner_id.id, []).append(item["id"])
        out = dict(assign)
        for partner_id, ids in groups.items():
            partner = self.env["res.partner"].browse(partner_id)
            if partner.distri_generic_partner:
                continue
            lane = anchor.get(partner_id) or out[ids[0]]
            for order_id in ids:
                out[order_id] = lane
        if fiorino in regla.LANES and cap:
            out = self._preassign_fiorino_cap(items, out, info, fiorino, cap, line, anchor)
        return out

    @api.model
    def _preassign_fiorino_cap(self, items, assign, info, fiorino, cap, line, anchor):
        """The Fiorino's open trip over `cap` bultos: whole customer groups
        of pending orders (a generic customer's order alone) go to the other
        zone until it fits, closest to the line first. A customer with an
        order fixed on the Fiorino is never split from it: its group stays,
        even if the trip then passes the cap (the board warns)."""
        by_id = {item["id"]: item for item in items}
        load = sum(item["bultos"] for item in items
                   if item["kind"] != "gone" and assign.get(item["id"]) == fiorino)
        if load <= cap:
            return assign
        units = {}
        for item in items:
            if item["kind"] == "pending" and assign[item["id"]] == fiorino:
                partner = info[item["id"]]["order"].partner_id
                key = (("order", item["id"]) if partner.distri_generic_partner
                       else ("partner", partner.id))
                units.setdefault(key, []).append(item["id"])

        units = {key: ids for key, ids in units.items()
                 if not (key[0] == "partner" and anchor.get(key[1]) == fiorino)}

        def rank(entry):
            _key, ids = entry
            return (min(abs(by_id[i]["proj"] - line) for i in ids), min(ids))
        out = dict(assign)
        for _key, ids in sorted(units.items(), key=rank):
            if load <= cap:
                break
            for order_id in ids:
                out[order_id] = regla.other(fiorino)
            load -= sum(by_id[i]["bultos"] for i in ids)
        return out

    # ------------------------------------------------------------ planning

    def _planning_twins(self):
        """The successive trips of one zone route share driver, day and (from
        the third on) trip by design: they are not «Ojo» twins of each other."""
        twins = super()._planning_twins()
        if self.distri_preassign_zone:
            twins = twins.filtered(lambda r: r.distri_preassign_zone != self.distri_preassign_zone)
        return twins

    @api.model
    def _planning_move_one(self, order, target=None, before=None, **kw):
        """A move by the dispatcher is his decision: the rule never moves the
        order again (19.0.1.129.115)."""
        new = super()._planning_move_one(order, target, before, **kw)
        if not self.env.context.get("distri_preassign") and not order.distri_preassign_manual:
            order.sudo().distri_preassign_manual = True
        return new

    @api.model
    def planning_preassign_pause(self, paused):
        """«Pausa» / «Reanudar»: global. On «Reanudar» the plan is recomputed
        right away (the orders packed during the pause enter then)."""
        check_planner(self.env)
        if not preassign_on(self.env):
            raise UserError("La preasignación automática no está activa.")
        self.env["ir.config_parameter"].sudo().set_param(PARAM_PAUSE, "1" if paused else "0")
        if paused:
            return None
        return self.with_company(self.env.company)._preassign_run()

    def planning_preassign_fix(self, order=None):
        """«Dejar fijo»: the pre-assigned orders of the route (or one) stay
        here; the rule never moves them again."""
        check_planner(self.env)
        self.ensure_one()
        self._planning_check_editable()
        stops = self.sudo().stop_ids.filtered("distri_preassigned")
        if order:
            stops = stops.filtered(lambda s: s.order_id == order)
        if stops:
            stops.write({"distri_preassigned": False})
            stops.order_id.write({"distri_preassign_manual": True})
            self.message_post(body="%s dejó fijos en la %s: %s." % (
                self.env.user.name, self._planning_title(), ", ".join(stops.order_id.mapped("name"))))
        return len(stops)

    @api.model
    def _planning_board(self, day=None):
        board = super()._planning_board(day)
        on = preassign_on(self.env)
        paused = on and preassign_paused(self.env)
        board["preassign"] = {"on": on, "paused": paused, "today": board["day"] == today_ar()}
        if on and not paused and board["day"] == today_ar() and self._preassign_town_orders(
                self._preassign_free(self.env.company), board["day"]):
            # a town's delivery day: its orders packed earlier in the week
            # fall without waiting for a new packed order (the board
            # refreshes every 15 s, so they show at the next refresh)
            self._preassign_schedule(self.env.company.ids)
        return board

    def _planning_column(self, zones_all):
        column = super()._planning_column(zones_all)
        if not preassign_on(self.env):
            return column
        lane = self.distri_preassign_zone
        column["zone_label"] = ZONE_LABELS.get(lane, "") if lane else ""
        auto = set()
        if self.state == "draft":
            auto = set(self.stop_ids.filtered(
                lambda s: s.distri_preassigned and not (s.loaded or s.dispatch_checked)).ids)
        for stop in column["stops"]:
            stop["auto"] = stop["id"] in auto and column["editable"]
        column["auto_count"] = sum(1 for s in column["stops"] if s.get("auto"))
        column["fiorino_over"] = self._preassign_fiorino_over()
        return column

    def _planning_capacity(self):
        """19.0.1.129.125: the Fiorino's limit (`…_fiorino_bultos`) for a
        route it drives, with the pre-assignment on or off: the lane's
        capacity bar. Other vehicles: unknown (0)."""
        cap = super()._planning_capacity()
        if cap or not (self.kind == "route" and self.driver_id):
            return cap
        if (self.driver_id.login or "").lower() not in self._preassign_fiorino_logins():
            return 0
        return int(preassign_params(self.env)["fiorino_ref"])

    def _preassign_fiorino_over(self):
        """«Fiorino: N bultos, pasa el tope de 84» for a route at the depot
        driven by the Fiorino with more than its limit (19.0.1.129.116: a
        customer kept together with an order fixed on it), else ""."""
        self.ensure_one()
        logins = self._preassign_fiorino_logins()
        if not (self.kind == "route" and self.state == "draft" and self.driver_id
                and (self.driver_id.login or "").lower() in logins):
            return ""
        cap = preassign_params(self.env)["fiorino_ref"]
        load = sum(s.order_id.distri_bultos for s in self.sudo().stop_ids
                   if not (s.state == "not_delivered" and s.unloaded))
        if load <= cap:
            return ""
        return "Fiorino: %s bultos, pasa el tope de %s" % (load, ("%g" % cap))
