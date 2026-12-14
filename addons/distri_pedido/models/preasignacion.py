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
  go to the other zone.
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

The recompute runs after the packer's transaction commits (postcommit, its
own cursor, one at a time per database), so finishing a package never waits
for it nor fails because of it. On a town's delivery day the board also
schedules one when it sees town orders still in the depot (page load or its
15 s refresh), so the ones packed earlier in the week fall without a new
packed order. No cron: práctica keeps every cron off, and the board is
where the dispatcher looks anyway.
"""
import logging
import unicodedata

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.modules.registry import Registry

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


def _run_after_commit(dbname, company_ids):
    """The postcommit job: one recompute at a time per database. The lock
    is taken on one cursor and the work done on another opened after it, so
    the work sees what the previous recompute committed."""
    try:
        registry = Registry(dbname)
        with registry.cursor() as lock_cr:
            lock_cr.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK_KEY,))
            with registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                for company_id in sorted(company_ids):
                    env["distri.route"].with_company(company_id)._preassign_run(locked=True)
    except Exception:  # never breaks anything: the next order recomputes again
        _logger.exception("preasignación: the recompute failed")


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
    def _preassign_schedule(self, company_ids):
        """Recompute after this transaction commits (once per transaction)."""
        cr = self.env.cr
        pending = cr.postcommit.data.setdefault("distri_preassign_companies", set())
        if not pending:
            dbname = cr.dbname
            cr.postcommit.add(lambda: _run_after_commit(dbname, set(pending)))
        pending.update(company_ids or self.env.company.ids)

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
        with the driver of the zone's previous trip of the day."""
        trips = [t for t, _label in TRIPS]
        trip, driver = "1", False
        if previous:
            later = [t for t in trips if t > (previous.trip or "1")]
            trip = later[0] if later else trips[-1]
            driver = previous.driver_id.id if later else False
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
            env.cr.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK_KEY,))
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
        assign = self._preassign_keep_customers_together(items, assign, info)

        for item in pending:
            lane = assign[item["id"]]
            order, stop = info[item["id"]]["order"], info[item["id"]]["stop"]
            if stop and stop.route_id.distri_preassign_zone == lane:
                continue
            target = open_routes.get(lane)
            if not target:
                target = open_routes[lane] = Route._preassign_new_route(lane, day, lanes[lane][-1:])
                lanes[lane] |= target
            try:
                with env.cr.savepoint():
                    if stop:
                        stop.unlink()
                    elif not target._planning_can_take(order):
                        continue
                    new = target._add_orders(order)
                    new.distri_preassigned = True
                    order.message_post(body="Preasignación automática: va en la %s (%s)." % (
                        target._planning_title(), ZONE_LABELS[lane]))
                changed += 1
            except (UserError, ValidationError) as exc:
                _logger.info("preasignación: %s stays where it is: %s", order.name, exc)
        text = "%s" % line
        stale = (lanes["a"] | lanes["b"]).filtered(lambda r: r.distri_preassign_line != text)
        if stale:
            stale.write({"distri_preassign_line": text})
        return changed

    @api.model
    def _preassign_free(self, company):
        """The depot orders the rule may place: free, not held, never
        moved by the dispatcher, never on a route before (an order that came
        back stays with him), not left at the depot from a route."""
        free, _held = self.sudo()._planning_depot_orders()
        left = self.env["distri.route.left.order"].sudo().search(
            [("order_id", "in", free.ids)]).order_id
        return free.filtered(lambda o: not (
            o.distri_preassign_manual or o.distri_stop_ids or o in left
            or o.company_id != company))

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
                if not target:
                    target = Route._preassign_new_route(group, day, routes[-1:])
                    routes |= target
                elif (target.driver_id and (target.driver_id.login or "").lower() in logins
                      and target.stop_ids
                      and open_load(target) + order.distri_bultos > cap):
                    # the Fiorino is full: the group's next trip
                    target = Route._preassign_new_route(group, day, target)
                    routes |= target
                try:
                    with self.env.cr.savepoint():
                        if not target._planning_can_take(order):
                            continue
                        target._add_orders(order).distri_preassigned = True
                        order.message_post(body="Preasignación automática: va en la %s (%s)." % (
                            target._planning_title(), ZONE_LABELS[group]))
                    changed += 1
                except (UserError, ValidationError) as exc:
                    _logger.info("preasignación: %s stays in the depot: %s", order.name, exc)
        return changed

    @api.model
    def _preassign_keep_customers_together(self, items, assign, info):
        """A customer's orders travel together (19.0.1.119.0): the pending
        ones follow the customer's order already on a zone trip still at
        the depot, else the customer's oldest pending one."""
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
        return out

    # ------------------------------------------------------------ planning

    @api.model
    def _planning_move_one(self, order, target=None, before=None):
        """A move by the dispatcher is his decision: the rule never moves the
        order again (19.0.1.129.115)."""
        new = super()._planning_move_one(order, target, before)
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
        return column
