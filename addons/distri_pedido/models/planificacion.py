"""«Planificación de rutas» (19.0.1.110.0, owner-approved mockup
«pc-reparto-planificacion»): the dispatcher's desktop board at /rutas
(controllers/rutas.py, views/rutas_app.xml, static/src/rutas/).

Administración or gerencia (Denis, Gonzalo) plan the day: on the left every
packed order that is on no route («Sin ruta · depósito»), on the right one
column per route of the day. Orders move one by one between the depot
column and the routes, and between routes, until the route leaves.

Every move goes through the route's own methods: `_add_orders` (the stop and
its amounts snapshot), `distri.route.stop.unlink` (only a pending stop) and
the C3 rule «one order on one active route» (_check_one_active_route), so
the backend form, «Asignar pedidos armados de las zonas» and /despacho keep
their rules.

When an order may move (decided with the driver's app in mind, see
controllers/reparto.py and static/src/reparto/app.js):

- Only on a route still at the depot («Asignada») whose load was not
  «Controlado» (models/despacho.py): after «Controlado» the load is what two
  people checked, and after «Salir a repartir» the stops belong to the
  driver's phone.
- Not an order already ticked on the truck by the driver or by the depot:
  it is physically loaded. Untick it first (Control de carga / Despacho).
- The driver's phone needs nothing else: on «Control de carga» it polls
  /reparto/api/load every 5 seconds and downloads the route again as soon as
  the set of stops changes, and «Salir a repartir» is checked by the server
  against the stops it has (every one ticked by both), so an order added at
  the last minute blocks the departure until it is loaded and checked, and
  a removed one simply disappears from the phone. The visit order is
  downloaded again right after the departure.
- The driver of a route can be picked while nobody ticked any of its orders
  (an empty route waits for its driver).
- 19.0.1.113.0: the same driver on two routes of the same date and trip is
  allowed (a second route of the day) but warned: in the toast of the change,
  in the column («Ojo: …») and in the backend form (onchange). Before, «Nueva
  ruta» refused it.
- 19.0.1.119.0: orders of the same customer travel together, each with its
  own invoice (orders are invoiced when packing ends, so they are never
  merged). The depot column shows them side by side; moving one moves the
  customer's other orders that may move on their own (_planning_move_group);
  a route whose customer has another open order that is not on it yet (not
  packed, held, or packed on no route) is warned, never blocked
  (_planning_sibling_notes), on the board and before «Controlado».
- 19.0.1.129.125: the board moves a selection in one request
  (planning_move_many, each order through _planning_move_group) and
  «Deshacer» moves it back with the same rules (planning_undo). A route
  «En reparto» takes an order too, after the planner confirms it
  (ON_ROAD_HANDOFFS), and gives a pending one back (to the depot or to
  another route) with the same confirmation; a controlled load can be
  reopened with a reason. All in models/ruta_en_reparto.py.
"""
from psycopg2 import errors as pg_errors

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .despacho import alpha_key, ar_time, can_self_dispatch, first_name
from .reparto import TRIPS, _money
from .reparto_cliente import today_ar

PLANNING_GROUP = "distri_pedido.grupo_administracion"
WEEKDAYS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

STATE_CHIPS = {
    "draft": ("Asignada", "warn"),
    "on_route": ("En reparto", "ok"),
    "closed": ("Para rendir", ""),
    "settled": ("Rendida", "neutral"),
}
STOP_CHIPS = {
    "pending": ("Pendiente", ""),
    "paid": ("Pagó", "ok"),
    "not_paid": ("No pagó", "err"),
    "already_paid": ("Ya estaba pagado", "ok"),
    "not_delivered": ("No se entregó", "warn"),
    "dispatched": ("Encomienda", "ok"),
}
LOAD_CHIPS = {
    "both": ("Doble control", "ok"),
    "driver": ("Lo tildó el repartidor", "warn"),
    "dispatch": ("Lo tildó el depósito", "warn"),
    "none": ("", ""),
}
# 19.0.1.129.125: «Sumar a la ruta en reparto»: how the goods of an order
# added to a route already on the road reach its driver
# 19.0.1.129.125: the planner only confirms the move to a route that already
# left; how the goods reach the driver is up to the depot
ON_ROAD_HANDOFFS = {
    "confirmed": "Confirmado por el despachante",
}
ON_ROAD_CLOSED = ("La %s ya volvió del reparto: no se le suman pedidos. Si hay que corregir una "
                  "visita, usá «Reabrir para el repartidor» en Rendiciones.")
ON_ROAD_NO_HANDOFF = ("La %s ya salió a repartir: confirmá que querés sumarle el pedido.")
# 19.0.1.129.125: a pending order taken off a route on the road (back to the
# depot or to another route) needs the same confirmation
OFF_ROAD_NO_HANDOFF = ("La %s ya salió a repartir: confirmá que querés sacarle el pedido.")
OFF_ROAD_BACK = ("La %s ya volvió del reparto: sus pedidos quedan fijos. Si hay que corregir una "
                 "visita, usá «Reabrir para el repartidor» en Rendiciones.")
OFF_ROAD_VISITED = ("El pedido %s ya tiene la visita (o algo cobrado) en la %s: no se saca de la "
                    "ruta. Los cambios de esa visita los hace el repartidor.")
LOADED_TEXT = ("%s ya está tildado en la carga de %s: está arriba de la camioneta. Para "
               "moverlo, que lo destilden primero en Control de carga y en Despacho.")


def day_text(day):
    """«Jueves 19/11/2026»."""
    return "%s %s" % (WEEKDAYS[day.weekday()], day.strftime("%d/%m/%Y")) if day else ""


def parcels_text(n):
    return "%s %s" % (n, "bulto" if n == 1 else "bultos")


def check_planner(env):
    if not (env.su or env.user.has_group(PLANNING_GROUP)):
        raise UserError("Solo administración y gerencia planifican las rutas.")


class DistriRoutePlanning(models.Model):
    _inherit = "distri.route"

    # 19.0.1.110.0: a route of the day can be created empty and wait for its
    # driver on the planning board («Nueva ruta»). Only the column changes
    # (NOT NULL is dropped on the update); nothing leaves without a driver:
    # the departure comes from the driver's phone.
    driver_id = fields.Many2one(required=False)
    # 19.0.1.129.113: «Ruta N» of the day, N in creation order across every
    # route of the date (trip apart). Set once when the route is created;
    # routes made before stay without it (their name is not rewritten).
    day_number = fields.Integer(string="Número del día", readonly=True, copy=False)
    # 19.0.1.129.116 (review M4): two creators at once (the dispatcher's
    # «Nueva ruta» and the pre-assignment cron) both read the same maximum.
    # NULLs (routes made before 129.113, depot boxes) never collide.
    _day_number_unique = models.Constraint(
        "unique(company_id, date, day_number)", "Ese número de ruta ya existe ese día.")

    @api.model_create_multi
    def create(self, vals_list):
        routes = super().create(vals_list)
        for route in routes:
            if route.kind == "route" and route.date and not route.day_number:
                route._planning_set_number()
        return routes

    def write(self, vals):
        # «Ruta N» belongs to its day: a numbered route moved to another date
        # (the backend) takes the next number there
        moved = self.browse()
        if "date" in vals and "day_number" not in vals:
            day = fields.Date.to_date(vals["date"])
            moved = self.filtered(lambda r: r.kind == "route" and r.day_number and r.date != day)
        if moved:
            # 19.0.1.129.129: NULL, not the ORM's False. An Integer False is
            # stored as 0, so two routes moved together both held
            # (company, date, 0) and the unique constraint refused the write.
            # NULLs never collide.
            self.env.cr.execute("UPDATE distri_route SET day_number = NULL WHERE id IN %s",
                                (tuple(moved.ids),))
            moved.invalidate_recordset(["day_number"])
            moved.modified(["day_number"])
        result = super().write(vals)
        # routes moved together are numbered one after the other, each
        # counting the ones already numbered, not the ones still waiting
        pending = moved.filtered("date")
        for route in pending:
            route.with_context(distri_day_number_pending=pending.ids)._planning_set_number()
        return result

    def _planning_set_number(self, attempts=20):
        """Store the next «Ruta N» of the route's date. Another transaction
        may have just taken the same number (its route is invisible to this
        snapshot): the unique constraint refuses it and the next number is
        tried, in a savepoint."""
        self.ensure_one()
        number = self._planning_next_number()
        for _attempt in range(attempts):
            try:
                with self.env.cr.savepoint():
                    # plain SQL: an expected collision is not an ERROR in the log
                    self.env.cr.execute("UPDATE distri_route SET day_number = %s WHERE id = %s",
                                        (number, self.id), log_exceptions=False)
            except pg_errors.UniqueViolation:
                number += 1
                continue
            self.invalidate_recordset(["day_number"])
            self.modified(["day_number"])  # the stored name follows
            return number
        raise UserError("No se pudo numerar la ruta: probá de nuevo.")

    @api.depends("day_number")
    def _compute_name(self):
        """«Ruta N · dd/mm» for the routes numbered by day (19.0.1.129.113);
        the older ones keep «<driver> · dd/mm · Viaje N»."""
        super()._compute_name()
        for route in self:
            if route.kind == "route" and route.day_number:
                day = route.date.strftime("%d/%m") if route.date else ""
                route.name = " · ".join(p for p in ("Ruta %s" % route.day_number, day) if p)

    def _planning_next_number(self):
        """The next «Ruta N» of the route's date: after every route already
        there (numbered or counted by position)."""
        self.ensure_one()
        others = self.sudo().search([("kind", "=", "route"), ("date", "=", self.date),
                                     ("company_id", "=", self.company_id.id),
                                     ("id", "!=", self.id)])
        pending = set(self.env.context.get("distri_day_number_pending") or ())
        others = others.filtered(lambda r: r.day_number or r.id not in pending)
        return max([len(others)] + others.mapped("day_number")) + 1

    def action_mark_controlled(self):
        """A route waiting for its driver is not «Controlado» (nobody would
        take it out)."""
        if any(r.kind == "route" and not r.driver_id for r in self):
            raise UserError("Elegí el repartidor de la ruta antes de dar la carga por controlada.")
        return super().action_mark_controlled()

    # ------------------------------------------------------------ helpers

    def _planning_number(self):
        """«Ruta N» of the day. 19.0.1.129.113: the stored day_number; a
        route made before it has none and takes its position among the
        routes of the same date, oldest first, trip apart (computed)."""
        self.ensure_one()
        if self.kind != "route" or not self.date:
            return 0
        if self.day_number:
            return self.day_number
        same = self.sudo().search([("kind", "=", "route"), ("date", "=", self.date),
                                   ("company_id", "=", self.company_id.id)], order="id")
        return same.ids.index(self.id) + 1 if self.id in same.ids else 0

    def _planning_title(self):
        """19.0.1.129.113: plainly «Ruta N» (before: «Ruta N · Viaje T»); the
        driver is shown apart and the trip stays an internal field."""
        self.ensure_one()
        return "Ruta %s" % self._planning_number()

    def _planning_editable(self):
        """Stops still move: at the depot and the load not «Controlado»."""
        self.ensure_one()
        return (self.kind == "route" and self.state == "draft"
                and not self.departure_controlled_at)

    def _planning_check_editable(self):
        for route in self:
            if route.kind != "route":
                raise UserError("Solo para las rutas de reparto.")
            if route.state != "draft":
                raise UserError("La %s ya salió: sus pedidos quedan fijos. Los cambios de "
                                "paradas los hace el repartidor." % route._planning_title())
            if route.departure_controlled_at:
                raise UserError("La carga de la %s ya se controló: sus pedidos quedan fijos."
                                % route._planning_title())

    def _planning_check_on_road(self):
        """19.0.1.129.125: a route that takes an order on the road: «En
        reparto», never one that came back (closed or settled)."""
        for route in self:
            if route.kind != "route":
                raise UserError("Solo para las rutas de reparto.")
            if route.state in ("closed", "settled"):
                raise UserError(ON_ROAD_CLOSED % route._planning_title())
            if route.state != "on_route":
                raise UserError("La %s todavía no salió: pasale el pedido como a cualquier ruta."
                                % route._planning_title())

    def _planning_twins(self):
        """The driver's other routes of the same date and trip."""
        self.ensure_one()
        if self.kind != "route" or not self.driver_id or not self.date:
            return self.browse()
        return self.sudo().search([
            ("kind", "=", "route"), ("driver_id", "=", self.driver_id.id),
            ("date", "=", self.date), ("trip", "=", self.trip),
            ("id", "!=", self._origin.id or 0)], order="id")

    def _planning_twin_warning(self):
        """«Ojo: …» when the driver has another route of the same date and
        trip, else "". Never blocks (19.0.1.113.0)."""
        self.ensure_one()
        twins = self._planning_twins()
        if not twins:
            return ""
        names = ", ".join(t._planning_title() for t in twins)
        return ("Ojo: %s ya tiene %s del mismo día y viaje (%s). Revisá que no sea un error." % (
            first_name(self.driver_id) or self.driver_id.name,
            "otra ruta" if len(twins) == 1 else "otras %s rutas" % len(twins), names))

    @api.onchange("driver_id", "date", "trip")
    def _onchange_planning_twin(self):
        if self.kind == "route" and self.driver_id and self.date:
            text = self._planning_twin_warning()
            if text:
                return {"warning": {"title": "Repartidor con dos rutas", "message": text}}
        return None

    def _planning_pending_siblings(self):
        """[(order, kind)]: the other open orders of this route's customers
        that are not on it and not delivered (19.0.1.119.0). kind:
        «unpacked» (not packed yet), «held» (packed but held) or «free»
        (packed, on no active route). Never the cancelled, delivered or
        dispatched ones, pickups («retira» or a pickup zone), the ones
        waiting for the customer's WhatsApp, the generic web customer, an
        order packed and travelling on another route, or an order the
        dispatcher left at the depot from this route (a decision with its
        reason, models/despacho.py). Only while the route is at the depot."""
        self.ensure_one()
        if self.kind != "route" or self.state != "draft":
            return []
        route = self.sudo()
        stops = route.stop_ids
        partners = stops.partner_id.filtered(lambda p: not p.distri_generic_partner)
        if not partners:
            return []
        skip = stops.order_id | route.left_order_ids.order_id
        orders = self.env["sale.order"].sudo().search([
            ("partner_id", "in", partners.ids), ("state", "=", "sale"),
            ("id", "not in", skip.ids), ("company_id", "=", route.company_id.id),
            ("distri_entrega", "!=", "retira"), ("distri_wa_state", "!=", "waiting"),
        ], order="date_order, id")
        out = []
        for order in orders:
            if order.distri_delivery_state in ("delivered", "dispatched") \
                    or order._distri_pickup_zone():
                continue
            if order.distri_armado != "armado":
                out.append((order, "unpacked"))
                continue
            active = order.distri_stop_ids.filtered(
                lambda s: s.route_id.state != "settled"
                and not (s.state == "not_delivered" and s.unloaded))
            if not active:
                out.append((order, "held" if order.distri_retenido else "free"))
        return out

    def _planning_sibling_notes(self):
        """One «Ojo: …» sentence per customer and situation (see
        _planning_pending_siblings), else []. Never blocks."""
        self.ensure_one()
        groups, index = [], {}
        for order, kind in self._planning_pending_siblings():
            key = (order.partner_id.id, kind)
            if key not in index:
                index[key] = (order.partner_id, kind, [])
                groups.append(index[key])
            index[key][2].append(order.name)
        notes = []
        for partner, kind, names in groups:
            many = len(names) > 1
            what = "otros pedidos (%s)" % ", ".join(names) if many else \
                "otro pedido (%s)" % names[0]
            if kind == "unpacked":
                tail = ("sin armar. ¿Los terminás de armar para cargarlos?" if many
                        else "sin armar. ¿Lo terminás de armar para cargarlo?")
            elif kind == "held":
                tail = ("armados pero retenidos. ¿Los liberás para cargarlos?" if many
                        else "armado pero retenido. ¿Lo liberás para cargarlo?")
            else:
                tail = ("armados que no están en ninguna ruta. ¿Los sumás a esta ruta?" if many
                        else "armado que no está en ninguna ruta. ¿Lo sumás a esta ruta?")
            notes.append("Ojo: %s tiene %s %s" % (partner._distri_app_name(), what, tail))
        return notes

    def _planning_sibling_warning(self):
        return " ".join(self._planning_sibling_notes())

    def _planning_zones(self):
        """The zones of its stops, else the zones chosen for the route."""
        self.ensure_one()
        zones = self.stop_ids.zone_id
        return zones.sorted(lambda z: (z.viaje, z.sequence, z.name)) or self.zone_ids

    def _planning_dispatcher(self):
        """Who controlled the departure, else who ticked every order at the
        depot when it was one person: the «Despachó» of the route sheet."""
        self.ensure_one()
        if self.departure_controlled_by_id:
            return self.departure_controlled_by_id
        checkers = self.stop_ids.dispatch_checked_by_id
        return checkers if len(checkers) == 1 and all(self.stop_ids.mapped("dispatch_checked")) \
            else self.env["res.users"]

    @api.model
    def _planning_free_domain(self, company=None):
        """The orders a route may take (distri.route._free_orders_domain, so
        the same rules as «Asignar pedidos armados de las zonas»), searched
        only among those with no active stop."""
        company = company or self.env.company
        domain = self.new({"company_id": company.id})._free_orders_domain()
        return domain + [("distri_stop_ids", "not any", [
            "|", ("state", "!=", "not_delivered"), ("unloaded", "=", False)])]

    @api.model
    def _planning_drivers(self):
        """Who can drive: the reparto group (administración and gerencia
        imply it, so Denis and Gonzalo appear after the drivers)."""
        group = self.env.ref("distri_pedido.grupo_reparto", raise_if_not_found=False)
        admin = self.env.ref(PLANNING_GROUP, raise_if_not_found=False)
        if not group:
            return self.env["res.users"]
        users = self.env["res.users"].sudo().search([
            ("all_group_ids", "in", group.ids), ("share", "=", False),
            ("company_ids", "in", self.env.company.ids)], order="name")
        return users.sorted(lambda u: (bool(admin) and admin in u.all_group_ids, u.name or ""))

    # ------------------------------------------------------------ actions

    @api.model
    def planning_create(self, day=None, trip="1", driver=None):
        """«Nueva ruta»: an empty route of the day (today or later), with or
        without its driver."""
        check_planner(self.env)
        day = fields.Date.to_date(day) if day else today_ar()
        if day < today_ar():
            raise UserError("Las rutas nuevas son de hoy en adelante.")
        if trip not in dict(TRIPS):
            raise UserError("Elegí el viaje.")
        driver = driver or self.env["res.users"]
        if driver:
            self._planning_check_driver(driver)
        # 19.0.1.113.0: a second route of the same day and trip is allowed,
        # with a warning (_planning_twin_warning) instead of an error
        route = self.create({"kind": "route", "date": day, "trip": trip,
                             "driver_id": driver.id or False})
        route.message_post(body="Ruta creada en Planificación por %s." % self.env.user.name)
        return route

    @api.model
    def _planning_check_driver(self, driver):
        if driver not in self._planning_drivers():
            raise UserError("%s no tiene permiso de reparto." % (driver.name or "Ese usuario"))

    def planning_set_driver(self, driver):
        """The driver of the column header. Only while nobody ticked any of
        its orders: an old driver's phone may hold the route until then."""
        check_planner(self.env)
        self.ensure_one()
        self._planning_check_editable()
        driver = driver or self.env["res.users"]
        if driver == self.driver_id:
            return True
        if driver:
            self._planning_check_driver(driver)
        if self.driver_id and self.stop_ids.filtered("loaded"):
            raise UserError("%s ya empezó a cargar la %s: el repartidor no se cambia. Pasá los "
                            "pedidos a otra ruta." % (first_name(self.driver_id),
                                                      self._planning_title()))
        if driver and not can_self_dispatch(driver) \
                and self.stop_ids.filtered(lambda s: s.dispatch_checked_by_id == driver):
            raise UserError("%s controló pedidos de esta ruta en el depósito: la carga la "
                            "controla otra persona, no el repartidor." % driver.name)
        old = self.driver_id
        self.driver_id = driver.id or False
        self.message_post(body="Repartidor: %s → %s (lo cambió %s en Planificación)." % (
            old.name or "sin repartidor", driver.name or "sin repartidor", self.env.user.name))
        return True

    def planning_set_zones(self, zones):
        check_planner(self.env)
        self.ensure_one()
        self._planning_check_editable()
        self.zone_ids = [(6, 0, zones.ids)]
        return True

    def planning_assign_zones(self):
        """«Asignar pedidos armados de las zonas» (kept for the sub-zones of
        Neuquén): the route's own method."""
        check_planner(self.env)
        self._planning_check_editable()
        return self.action_assign_orders()

    def planning_delete(self):
        """An empty route created by mistake."""
        check_planner(self.env)
        for route in self:
            route._planning_check_editable()
            if route.stop_ids or route.left_order_ids:
                raise UserError("La %s tiene pedidos: pasalos a otra ruta o al depósito antes "
                                "de borrarla." % route._planning_title())
            if self.env["distri.sync.event"].sudo().search_count([("route_id", "=", route.id)]):
                raise UserError("El celular del repartidor ya usó esta ruta: no se borra.")
        self.sudo().unlink()
        return True

    def planning_reorder(self, stop_ids):
        """The visit order of the column (drag inside a route)."""
        check_planner(self.env)
        self.ensure_one()
        if self.kind != "route" or self.state != "draft":
            raise UserError("La %s ya salió: el orden de las visitas lo maneja el repartidor."
                            % self._planning_title())
        current = self.env["distri.route.stop"].search([("route_id", "=", self.id)])
        wanted = [int(x) for x in stop_ids if int(x) in current.ids]
        rest = [s.id for s in current if s.id not in wanted]
        stops = self.env["distri.route.stop"].browse(wanted + rest)
        for index, stop in enumerate(stops, start=1):
            if stop.sequence != index * 10:
                stop.sequence = index * 10
        # the one2many keeps its fetch order in the cache: the board drawn
        # right after (same request) must see the new one
        self.invalidate_recordset(["stop_ids"])
        return True

    @api.model
    def planning_move(self, order, target=None, before=None):
        """One order to a route (`target`), or back to the depot column
        (`target` empty). `before`: the stop of the target it goes in front
        of (else at the end). Returns the new stop (or an empty recordset).
        19.0.1.119.0: the customer's other orders go with it
        (_planning_move_group)."""
        return self._planning_move_group(order, target, before)[0]

    # ------------------------------------------- 19.0.1.129.125: batches

    @api.model
    def _planning_source(self, order):
        """The route the order is on (a delivery route), else empty."""
        route = self._planning_active_stops(order)[:1].route_id
        return route if route.kind == "route" else self.browse()

    @api.model
    def planning_move_many(self, orders, target=None, handoff=None):
        """Several orders to one route (or back to the depot) in one request:
        the selection of the board («Mover a», keys 1–9, a dragged group).
        Each order goes through _planning_move_group, so every rule of a
        move of its own applies (and the customer's other orders follow);
        one that does not pass stays where it is and is reported, the rest
        move. A route «En reparto» takes orders only with `handoff`
        (ON_ROAD_HANDOFFS); a route that came back never. The same
        `handoff` takes a pending order off a route «En reparto» (to the
        depot or to another route, models/ruta_en_reparto.py): one
        confirmation covers both ends.

        Returns {"moved", "followers" (orders that followed a customer and
        were not in `orders`), "failed" [(order, reason)], "undo"
        [(order id, route id or 0)], "off_road" (the routes on the road
        that gave orders)}: «Deshacer» moves them back with the same rules
        (planning_undo). Nothing to undo on the road: a stop added there is
        the driver's from then on, and one taken off it already left his
        phone."""
        check_planner(self.env)
        target = target or self.browse()
        Order = self.env["sale.order"]
        on_road = None
        confirmed = handoff if handoff in ON_ROAD_HANDOFFS else None
        if target:
            if target.kind != "route":
                raise UserError("Solo para las rutas de reparto.")
            if target.state in ("closed", "settled"):
                raise UserError(ON_ROAD_CLOSED % target._planning_title())
            if target.state == "on_route":
                if not confirmed:
                    raise UserError(ON_ROAD_NO_HANDOFF % target._planning_title())
                on_road = confirmed
        # 19.0.1.129.125: a route on the road gives an order only with the
        # confirmation, asked once for the whole selection
        sources = {order: self._planning_source(order) for order in orders}
        road = [s for s in sources.values() if s and s != target and s.state == "on_route"]
        if road and not confirmed:
            raise UserError(OFF_ROAD_NO_HANDOFF % road[0]._planning_title())
        off_road = confirmed if road else None
        moved, followers, failed, undo = Order, Order, [], []
        gave = self.browse()
        for order in orders:
            if order in moved:
                continue
            source = self._planning_source(order)
            if source == target:
                continue
            before = set(source.sudo().stop_ids.order_id.ids) if source else set()
            try:
                with self.env.cr.savepoint():
                    _new, others = self._planning_move_group(order, target, on_road=on_road,
                                                             off_road=off_road)
            except (UserError, ValidationError) as exc:
                failed.append((order, str(exc.args[0] if exc.args else exc)))
                continue
            moved |= order | others
            followers |= others.filtered(lambda o: o not in orders)
            if source and source.state == "on_route":
                gave |= source
            undo.append((order.id, source.id))
            undo.extend((o.id, source.id if o.id in before else 0) for o in others)
        return {"moved": moved, "followers": followers, "failed": failed, "off_road": gave,
                "undo": [] if (on_road or road) else undo}

    @api.model
    def planning_undo(self, moves):
        """«Deshacer» of the board: each (order, route id or 0) back where it
        was, one by one through _planning_move_one (the same rules: a route
        controlled or gone in the meantime refuses). Returns (orders moved
        back, [(order, reason)])."""
        check_planner(self.env)
        Order = self.env["sale.order"]
        back, failed = Order, []
        for order_id, route_id in moves:
            order = Order.browse(order_id).exists()
            if not order:
                continue
            route = self.browse(route_id).exists() if route_id else self.browse()
            if route and (route.kind != "route"
                          or route.company_id not in self.env.companies):
                failed.append((order, "No se encontró la ruta."))
                continue
            if self._planning_source(order) == route:
                continue
            try:
                with self.env.cr.savepoint():
                    self._planning_move_one(order, route)
            except (UserError, ValidationError) as exc:
                failed.append((order, str(exc.args[0] if exc.args else exc)))
                continue
            back |= order
        return back, failed

    @api.model
    def _planning_active_stops(self, order):
        """The stops that hold the order (the C3 rule of
        _check_one_active_route)."""
        return order.sudo().distri_stop_ids.filtered(
            lambda s: s.route_id.state != "settled"
            and not (s.state == "not_delivered" and s.unloaded))

    @api.model
    def _planning_move_group(self, order, target=None, before=None, on_road=None, off_road=None):
        """planning_move, and then the same customer's other orders follow
        it, each through the same checks as a move of its own: into a
        route, the customer's free orders (the depot column's rules, not
        held, not left at the depot from that route) and the ones still
        movable on the route it came from, right after it; back to the
        depot, the ones still movable on that route. An order that does not
        pass stays where it is. Returns (new stop, the other orders moved).
        19.0.1.129.125: `on_road` («confirmed», ON_ROAD_HANDOFFS)
        adds to a route already «En reparto» and `off_road` (the same
        confirmation) takes a pending order off one (_planning_move_one)."""
        check_planner(self.env)
        order.ensure_one()
        target = target or self.browse()
        source = self._planning_active_stops(order)[:1].route_id
        new = self._planning_move_one(order, target, before, on_road=on_road, off_road=off_road)
        Order = self.env["sale.order"]
        if source == target or not (source or target):
            return new, Order
        moved = Order
        for other in self._planning_group_candidates(order, source, target):
            try:
                with self.env.cr.savepoint():
                    self._planning_move_one(other, target, on_road=on_road, off_road=off_road)
            except (UserError, ValidationError):
                continue
            moved |= other
        # on the road the stops keep the order they were added in (at the
        # end): the visit order is the driver's
        if target and new and moved and target.state == "draft":
            target.invalidate_recordset(["stop_ids"])
            followers = target.stop_ids.filtered(lambda s: s.order_id in moved)
            ids = [s.id for s in target.stop_ids if s not in followers]
            at = ids.index(new.id) + 1 if new.id in ids else len(ids)
            ids[at:at] = followers.ids
            target.planning_reorder(ids)
        return new, moved

    @api.model
    def _planning_group_candidates(self, order, source, target):
        """The customer's other orders that may follow `order` (each one is
        still checked by _planning_move_one)."""
        partner = order.sudo().partner_id
        Order = self.env["sale.order"]
        if not partner or partner.distri_generic_partner:
            return Order
        found = Order.sudo()
        if source and source.state == "on_route":
            # 19.0.1.129.125: off a route on the road, the customer's other
            # stops still pending there go with it (they are all loaded)
            found |= source.sudo().stop_ids.filtered(
                lambda s: s.partner_id == partner and s.order_id != order
                and s._planning_road_movable()).order_id
        elif source:
            found |= source.sudo().stop_ids.filtered(
                lambda s: s.partner_id == partner and s.order_id != order
                and s.state == "pending" and not (s.loaded or s.dispatch_checked)).order_id
        if target:
            left = target.sudo().left_order_ids.order_id
            free = Order.sudo().search(
                self._planning_free_domain(target.company_id)
                + [("partner_id", "=", partner.id), ("id", "!=", order.id)],
                order="distri_armado_fin, id")
            found |= free.filtered(lambda o: o not in left and target._order_is_free(o))
        return found.with_env(self.env)

    @api.model
    def _planning_move_one(self, order, target=None, before=None, on_road=None, off_road=None):
        """The move of one order (planning_move before 19.0.1.119.0).
        19.0.1.129.125: with `on_road` the target is a route «En reparto»
        (_planning_check_on_road instead of _planning_check_editable): the
        stop is added at the end and marked as added on the road, with how
        the goods reach the driver. With `off_road` (the same confirmation)
        the order may leave a route «En reparto» while its stop is still
        pending with nothing recorded (_planning_road_movable): the stop is
        removed and the removal kept (_planning_note_off_road)."""
        check_planner(self.env)
        order.ensure_one()
        target = target or self.browse()
        Stop = self.env["distri.route.stop"]
        active = self._planning_active_stops(order)
        current = active[:1]
        if len(active) > 1:
            raise UserError("El pedido %s figura en más de una ruta: revisalo en el backend."
                            % order.name)
        leaving_road = False
        if current:
            route = current.route_id
            if route.kind != "route":
                raise UserError("El pedido %s ya se entregó en el depósito." % order.name)
            if route.state in ("closed", "settled"):
                raise UserError(OFF_ROAD_BACK % route._planning_title())
            if route.state == "on_route" and route != target:
                if off_road not in ON_ROAD_HANDOFFS:
                    raise UserError(OFF_ROAD_NO_HANDOFF % route._planning_title())
                if not current.sudo()._planning_road_movable():
                    raise UserError(OFF_ROAD_VISITED % (order.name, route._planning_title()))
                leaving_road = True
            elif route.state != "on_route":
                route._planning_check_editable()
            if current.state != "pending":
                raise UserError("El pedido %s ya tiene la visita." % order.name)
        if target:
            if on_road:
                target._planning_check_on_road()
            else:
                target._planning_check_editable()
        if current and target and current.route_id == target:
            if before:
                ids = [s.id for s in target.stop_ids if s != current]
                ids.insert(ids.index(before.id) if before.id in ids else len(ids), current.id)
                target.planning_reorder(ids)
            return current
        if not current and not target:
            return Stop
        if current and not leaving_road and (current.loaded or current.dispatch_checked):
            raise UserError(LOADED_TEXT % (order.name, current.route_id._planning_title()))
        user = self.env.user.name
        new = Stop
        with self.env.cr.savepoint():
            if current and leaving_road:
                current.route_id._planning_note_off_road(current, target, off_road)
            elif current:
                source = current.route_id
                current.unlink()
                source.message_post(body="%s sale de la %s%s (lo movió %s en Planificación)." % (
                    order.name, source._planning_title(),
                    " y pasa a la %s" % target._planning_title() if target
                    else " y vuelve al depósito, sin ruta", user))
            if target:
                if not target._planning_can_take(order):
                    if order.sudo().partner_id.distri_generic_partner:
                        # 19.0.1.116.0: the usual cause, said plainly
                        raise UserError(
                            "El pedido %s no tiene cliente: sigue en el contacto genérico de "
                            "los pedidos web. Asignale el cliente en Pedidos para revisar "
                            "antes de subirlo a una ruta." % order.name)
                    raise UserError("El pedido %s no puede subir a una ruta: tiene que estar "
                                    "confirmado y armado, sin retener, y no ser para retirar en "
                                    "el depósito." % order.name)
                new = target._add_orders(order)
                zone = new.zone_id
                if zone and zone not in target.zone_ids:
                    target.zone_ids = [(4, zone.id)]
                # it was left at the depot by the dispatcher of this route
                # (models/despacho.py): it is back on it
                target.left_order_ids.filtered(lambda l: l.order_id == order).unlink()
                target.invalidate_recordset(["stop_ids"])
                if on_road:
                    new._planning_mark_on_road(on_road)
                elif before and before in target.stop_ids:
                    ids = [s.id for s in target.stop_ids if s != new]
                    ids.insert(ids.index(before.id), new.id)
                    target.planning_reorder(ids)
                if on_road:
                    target.message_post(body="%s se suma a la %s en reparto (lo sumó %s en "
                                             "Planificación; %s)." % (
                        order.name, target._planning_title(), user,
                        ON_ROAD_HANDOFFS[on_road].lower()))
                else:
                    target.message_post(body="%s sube a la %s (lo movió %s en Planificación)." % (
                        order.name, target._planning_title(), user))
            order.message_post(body="Planificación: %s (lo movió %s)." % (
                "va en la %s · %s%s" % (target._planning_title(), target.driver_id.name
                                        or "sin repartidor",
                                        " · sumado en reparto" if on_road else "") if target
                else "vuelve al depósito, sin ruta", user))
        return new

    def _planning_can_take(self, order):
        """The route's own rules for a free order (same as «Asignar»)."""
        self.ensure_one()
        found = self.env["sale.order"].sudo().search_count(
            self._free_orders_domain() + [("id", "=", order.id)])
        return bool(found) and self._order_is_free(order)

    # -------------------------------------------------------------- board

    @api.model
    def _planning_routes(self, day):
        """The routes of the day; today also the ones of the days before
        that never left (they are still at the depot)."""
        base = [("kind", "=", "route"), ("company_id", "in", self.env.companies.ids)]
        # 19.0.1.129.113: in «Ruta N» order (creation), not by trip
        routes = self.sudo().search(base + [("date", "=", day)], order="id")
        if day == today_ar():
            routes = self.sudo().search(base + [("date", "<", day), ("state", "=", "draft")],
                                        order="date, id") | routes
        return routes

    @api.model
    def _planning_board(self, day=None):
        """Everything the board shows (views/rutas_app.xml)."""
        check_planner(self.env)
        day = day or today_ar()
        routes = self._planning_routes(day)
        drivers = self._planning_drivers()
        zones_all = self.env["distri.zona"].sudo().search([])
        columns = [route.with_context(planning_drivers=drivers)._planning_column(zones_all)
                   for route in routes]
        targets = [{"id": c["id"], "label": c["title"] + (" · " + c["driver_first"]
                                                          if c["driver_first"] else "")}
                   for c in columns if c["editable"]]
        # 19.0.1.129.125: the routes on the road take an order with a question
        # (planning_move_many `handoff`); keys 1–9 go to «Ruta N» when that
        # number is one drop target's only
        road_targets = [{"id": c["id"], "label": c["title"] + (" · " + c["driver_first"]
                                                               if c["driver_first"] else "")}
                        for c in columns if c["on_road"]]
        numbers = [c["number"] for c in columns if c["editable"] or c["on_road"]]
        for c in columns:
            c["key"] = c["number"] if (c["editable"] or c["on_road"]) and 1 <= c["number"] <= 9 \
                and numbers.count(c["number"]) == 1 else 0
        free, held = self._planning_depot_orders()
        groups, index = [], {}
        for order in free | held:
            zone = order._distri_route_zone()
            key = zone.id or 0
            if key not in index:
                index[key] = {"id": key, "name": zone.name or "Sin zona", "orders": [],
                              "parcels": 0, "sort": (zone.viaje or "9", zone.sequence,
                                                     zone.name or "~")}
                groups.append(index[key])
            card = self._planning_card(order, held=order in held)
            # 19.0.1.129.125: the card shows its zone before the address
            card["zone"] = zone.name or ""
            index[key]["orders"].append(card)
            index[key]["parcels"] += order.distri_bultos
        groups.sort(key=lambda g: g["sort"])
        for g in groups:
            g["orders"] = self._planning_group_customers(g["orders"])
            # 19.0.1.129.125: the compact card shows the customer and where;
            # the rest (order, bultos, amount, chips, notice) in its tooltip
            for card in g["orders"]:
                card["tip"] = self._planning_tip(card)
        for c in columns:
            for stop in c["stops"]:
                stop["tip"] = self._planning_tip(stop, column=c)
        # «Nuevo viaje con …» only when that driver has no route for it yet
        taken = {(c["driver_id"], c["trip"]) for c in columns if c["driver_id"]}
        for c in columns:
            if c["next_trip"] and (c["driver_id"], c["next_trip"]) in taken:
                c["next_trip"] = None
        pickup = [d for d in self._planning_free_domain() if d != ("distri_entrega", "!=", "retira")]
        return {
            "day": day,
            "day_text": day_text(day),
            "is_today": day == today_ar(),
            "can_create": day >= today_ar(),
            "columns": columns,
            "targets": targets,
            "road_targets": road_targets,
            # 19.0.1.129.125: the lanes: at the depot, then on the road; the
            # ones that came back are folded at the bottom
            # 19.0.1.129.125: the routes on the road fold like the ones that
            # came back (owner: they take room and invite a wrong drop)
            "lanes": [c for c in columns if c["draft"]],
            "road": [c for c in columns if c["on_road"]],
            "back": [c for c in columns if not (c["draft"] or c["on_road"])],
            "groups": groups,
            "free_count": len(free),
            "free_parcels": sum(free.mapped("distri_bultos")),
            "held_count": len(held),
            # «Lo voy a retirar»: they never go on a route (/deposito)
            "pickup_count": self.env["sale.order"].sudo().search_count(
                pickup + [("distri_entrega", "=", "retira")]),
            "drivers": [{"id": u.id, "name": u.name} for u in drivers],
            "trips": TRIPS,
        }

    @api.model
    def _planning_tip(self, card, column=None):
        """The tooltip of a compact card (19.0.1.129.125), one fact a line:
        customer, address, order · bultos · packed · amount, chips, notice,
        and why it is held or fixed."""
        lines = [card.get("client") or "", card.get("address") or ""]
        bits = list(card.get("meta_bits") or [card.get("meta") or ""])
        if column is None and card.get("parcels") is not None \
                and not any("bulto" in b for b in bits):
            bits.append(parcels_text(card["parcels"]))
        lines.append(" · ".join(b for b in bits + [card.get("amount") or ""] if b))
        chips = [c[0] for c in card.get("chips") or [] if c and c[0]]
        if card.get("chip") and card["chip"][0]:
            chips.append(card["chip"][0])
        chips += [c[0] for c in card.get("parcel_chips") or [] if c and c[0]]
        lines.append(" · ".join(chips))
        if card.get("auto"):
            lines.append("Preasignado automáticamente: movelo o dejalo fijo.")
        if card.get("notice"):
            lines.append("Aviso del cliente: %s" % card["notice"])
        if card.get("held"):
            lines.append("Retenido: no entra a una ruta hasta liberarlo%s" % (
                ": %s" % card["held_reason"] if card.get("held_reason") else "."))
        lines += [card.get("fixed") or "", card.get("on_road_note") or ""]
        return "\n".join(line for line in lines if line)

    @api.model
    def _planning_depot_orders(self):
        """(free, held): packed orders on no route; the held ones are shown
        locked (models/revisar.py keeps them off every route)."""
        Order = self.env["sale.order"].sudo()
        domain = self._planning_free_domain()
        free = Order.search(domain, order="distri_armado_fin, id")
        probe = self.new({"company_id": self.env.company.id})
        free = free.filtered(lambda o: probe._order_is_free(o))
        held_domain = [d for d in domain if d != ("distri_retenido", "=", False)]
        held = Order.search(held_domain + [("distri_retenido", "=", True)],
                            order="distri_armado_fin, id")
        return free, held

    @api.model
    def _planning_group_customers(self, cards):
        """The cards of a zone, alphabetical by customer (19.0.1.129.113;
        before: oldest packed first), with the orders of the same customer
        side by side and the chip «N pedidos de este cliente» (19.0.1.119.0)."""
        def own(c):
            return (alpha_key(c["client"]), c["id"])
        first, count = {}, {}
        for c in cards:
            key = c["partner_id"]
            count[key] = count.get(key, 0) + 1
            first[key] = min(first.get(key, own(c)), own(c))
        for c in cards:
            n = count[c["partner_id"]]
            c["siblings"] = n - 1
            if n > 1:
                c["chips"] = [("%s pedidos de este cliente" % n, "neutral")] + c["chips"]
        return sorted(cards, key=lambda c: (first[c["partner_id"]], c["partner_id"], own(c)))

    @api.model
    def _planning_address(self, partner):
        """«Calle 123, Piso 2, Ciudad»: where the order goes, whole
        (19.0.1.129.113: with street2; the board never cuts it)."""
        parts = (" ".join((x or "").split()) for x in (partner.street, partner.street2, partner.city))
        return ", ".join(p for p in parts if p)

    @api.model
    def _planning_packed_text(self, order):
        """«armado 10:05 por Juan» / «armado ayer» / «armado el 16/12 por Juan»,
        else "" (19.0.1.129.125: «Ver detalle» names the packer too)."""
        o = order.sudo()
        if not o.distri_armado_fin:
            return ""
        day = fields.Datetime.context_timestamp(self.with_context(
            tz="America/Argentina/Buenos_Aires"), o.distri_armado_fin).date()
        when = ("armado %s" % ar_time(o.distri_armado_fin)) if day == today_ar() else \
            ("armado ayer" if (today_ar() - day).days == 1 else
             "armado el %s" % day.strftime("%d/%m"))
        packer = first_name(o.distri_armador_id) if o.distri_armador_id else ""
        return "%s por %s" % (when, packer) if packer else when

    @api.model
    def _planning_card(self, order, held=False):
        o = order.sudo()
        bits = [o.name, parcels_text(o.distri_bultos), self._planning_packed_text(o)]
        chips = []
        if o.distri_encomienda:
            chips.append(("Encomienda", ""))
        if o.distri_stop_ids:
            chips.append(("Volvió de una ruta", "warn"))
        notice = o.distri_customer_notice_text or ""
        return {
            "id": o.id,
            "name": o.name,
            "client": o.partner_id._distri_app_name(),
            "partner_id": o.partner_id.id,
            "address": self._planning_address(o.partner_shipping_id or o.partner_id),
            "siblings": 0,
            "meta": " · ".join(b for b in bits if b),
            # 19.0.1.129.117: the same pieces apart, so the card lays them
            # out in its meta row and wraps only between them
            "meta_bits": [b for b in bits if b],
            "amount": _money(o._distri_amount_to_collect()),
            "parcels": o.distri_bultos,
            "notice": notice,
            "chips": chips,
            "held": held,
            "held_reason": (o.distri_retenido_motivo or "") if held else "",
            "packed_at": fields.Datetime.to_string(o.distri_armado_fin) if o.distri_armado_fin
            else "",
            "search": ("%s %s" % (o.name, o.partner_id.name or "")).lower(),
        }

    def _planning_capacity(self):
        """The bultos the route's vehicle takes, else 0 (unknown): the lane's
        capacity bar (19.0.1.129.125). models/preasignacion.py knows the
        Fiorino's limit."""
        self.ensure_one()
        return 0

    def _planning_column(self, zones_all):
        self.ensure_one()
        drivers = self.env.context.get("planning_drivers") or self._planning_drivers()
        label, chip = STATE_CHIPS.get(self.state, ("", ""))
        editable = self._planning_editable()
        on_road = self.kind == "route" and self.state == "on_route"
        stops = []
        for index, stop in enumerate(self.stop_ids, start=1):
            if self.state == "draft":
                text, kind = LOAD_CHIPS.get(stop.load_state or "none", ("", ""))
            else:
                text, kind = STOP_CHIPS.get(stop.state, ("", ""))
                if stop.state == "already_paid" and stop.paid_confirm_state in (
                        "to_confirm", "escalated"):
                    # 19.0.1.129.25
                    text, kind = "Ya estaba pagado · a confirmar", "warn"
                elif stop.state == "already_paid" and stop.order_id:
                    # 19.0.1.129.121: paid by credit he already had
                    text = stop.order_id._distri_con_saldo_a_favor(text, "Ya estaba pagado")
            # 19.0.1.129.125: why a stop of a route at the depot does not move
            # (the lane shows it as a small lock) and an order added on the road
            fixed = ""
            if self.state == "draft" and (stop.loaded or stop.dispatch_checked):
                fixed = "Ya está tildado en la carga: para moverlo, que lo destilden primero."
            stops.append({
                "id": stop.id,
                "n": index,
                "parcels": stop.parcels,
                "fixed": fixed,
                "on_road_note": stop.sudo()._planning_on_road_note(),
                "order_id": stop.order_id.id,
                "order": stop.order_id.name,
                "client": stop.partner_id._distri_app_name(),
                # 19.0.1.129.113: the whole address on the card
                "address": self._planning_address(stop.shipping_partner_id or stop.partner_id),
                "meta": " · ".join(b for b in (
                    stop.order_id.name, parcels_text(stop.parcels),
                    stop.customer_notice or "") if b),
                # 19.0.1.129.117: the card shows the order and its parcels in
                # the meta row and the customer's notice as a warning line
                "meta_bits": [b for b in (stop.order_id.name, parcels_text(stop.parcels),
                                          self._planning_packed_text(stop.order_id)
                                          if stop.order_id else "") if b],
                # 19.0.1.129.125: «Ver detalle» shows it on the card
                "chips": [("Encomienda", "")] if stop.order_id.distri_encomienda else [],
                "notice": stop.customer_notice or "",
                "amount": _money(stop.order_amount),
                "chip": (text, kind),
                # 19.0.1.129.125: on the road, a stop still pending with
                # nothing recorded leaves the route after a confirmation
                "movable": (editable and not (stop.loaded or stop.dispatch_checked))
                or (on_road and stop.sudo()._planning_road_movable()),
                "search": ("%s %s" % (stop.order_id.name, stop.partner_id.name or "")).lower(),
            })
        if self.state == "draft":
            # 19.0.1.129.113: alphabetical until it leaves; the visit order
            # is set at the departure (reverse of the loading, reparto_sync)
            stops.sort(key=lambda s: (alpha_key(s["client"]), s["id"]))
        locked = ""
        if self.state != "draft":
            locked = "Ya salió: los cambios de paradas los hace el repartidor."
            if on_road:
                # 19.0.1.129.125
                locked = ("Ya salió: las visitas hechas quedan fijas; un pedido pendiente se "
                          "puede sacar o pasar a otra ruta, con confirmación.")
        elif self.departure_controlled_at:
            locked = "La carga ya se controló (%s, %s): los pedidos quedan fijos." % (
                first_name(self.departure_controlled_by_id), ar_time(self.departure_controlled_at))
        driver_locked = (not editable) or bool(self.driver_id and self.stop_ids.filtered("loaded"))
        loaded = self.stop_ids.filtered("loaded")
        # 19.0.1.129.125: the lane header (capacity bar, «Reabrir carga»)
        cap = self._planning_capacity()
        parcels = self.parcel_count
        controlled = bool(self.state == "draft" and self.departure_controlled_at)
        return {
            "id": self.id,
            "number": self._planning_number(),
            "cap": cap,
            "cap_pct": min(100, int(round(parcels * 100.0 / cap))) if cap else 0,
            "over_cap": bool(cap and parcels > cap),
            "on_road": self.kind == "route" and self.state == "on_route",
            "controlled": controlled,
            "controlled_text": "Controlada %s · %s" % (
                ar_time(self.departure_controlled_at), first_name(self.departure_controlled_by_id))
            if controlled else "",
            "can_reopen_load": controlled,
            "title": self._planning_title(),
            "trip": self.trip,
            "day": self.date,
            "old": self.date < today_ar() if self.date else False,
            "day_short": self.date.strftime("%d/%m") if self.date else "",
            "driver_id": self.driver_id.id,
            "driver": self.driver_id.name or "",
            "driver_first": first_name(self.driver_id),
            "drivers": [{"id": u.id, "name": u.name} for u in drivers],
            "driver_locked": driver_locked,
            "state": self.state,
            "state_label": label,
            "state_chip": chip,
            "editable": editable,
            "draft": self.state == "draft",
            "locked": locked,
            "zones": ", ".join(self._planning_zones().mapped("name")),
            "zone_ids": self.zone_ids.ids,
            "zones_all": [{"id": z.id, "name": z.name} for z in zones_all],
            "stop_count": len(self.stop_ids),
            "parcel_count": self.parcel_count,
            "loaded_count": len(loaded),
            "checked_count": self.checked_stop_count,
            "departed": ar_time(self.departed_at) if self.departed_at else "",
            "stops": stops,
            "left": [{"order": l.order_id.name, "client": l.partner_id._distri_app_name(),
                      "reason": l.reason} for l in self.left_order_ids],
            "can_delete": editable and not self.stop_ids and not self.left_order_ids,
            # 19.0.1.113.0: the same driver, date and trip on another route
            "twin": self._planning_twin_warning(),
            # 19.0.1.119.0: a customer of the route with another open order
            "siblings": self._planning_sibling_notes(),
            "next_trip": next((t for t, _ in TRIPS if t > (self.trip or "1")), None)
            if self.state != "draft" and self.driver_id and self.date == today_ar() else None,
            "sheet_url": "/report/pdf/distri_pedido.hoja_ruta_documento/%s" % self.id,
            "remitos_url": "/report/pdf/distri_pedido.remitos_ruta_documento/%s" % self.id,
        }
