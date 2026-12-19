"""«Planificación de rutas» on the PC (19.0.1.110.0, owner-approved mockup
«pc-reparto-planificacion»): /rutas, on the kit (views/rutas_app.xml,
static/src/rutas/).

    /rutas                     GET  the board of a day (?fecha=AAAA-MM-DD,
                                    today by default)
    /rutas/tablero             GET  the board alone (JSON with its HTML):
                                    the page refreshes it every few seconds
    /rutas/accion/<action>     POST one change, answered with the board
                                    again: mover (an order to a route or
                                    back to the depot), orden (the visit
                                    order of a route), nueva (an empty route
                                    of the day), repartidor, zonas, asignar
                                    («Asignar pedidos armados de las
                                    zonas»), borrar (an empty route);
                                    19.0.1.129.115: pausa («Pausa» /
                                    «Reanudar» of the pre-assignment),
                                    fijar («Dejar fijo» a pre-assigned
                                    order or all of a route's);
                                    19.0.1.129.120: reparto («Pasar a
                                    reparto» of a parcel), encomienda
                                    («Volver a encomienda»);
                                    19.0.1.129.125: mover_varios (the
                                    board's selection, one request, with
                                    `handoff` for a route on the road),
                                    deshacer («Deshacer» of the toast) and
                                    reabrir_carga («Reabrir carga»)

Administración and gerencia only. Every rule is the model's
(models/planificacion.py, on top of distri.route): this file only
translates HTTP. The forms post through DN.api (FormData with the CSRF
token, X-Distri-Fetch: 1).

Until the module is updated the templates do not exist yet (the Python
code is loaded first): /rutas then sends to the backend list of routes.
"""
from datetime import timedelta

from werkzeug.exceptions import Forbidden

from odoo import fields, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from ..models.planificacion import PLANNING_GROUP
from ..models.reparto_cliente import today_ar
from .kit import kit_context, page_nav
from .tablero import wants_tablero

PAGE = "distri_pedido.rutas_app"
BOARD = "distri_pedido.rutas_tablero"
ACTIONS = ("mover", "orden", "nueva", "repartidor", "zonas", "asignar", "borrar",
           "pausa", "fijar", "reparto", "encomienda", "mover_varios", "deshacer",
           "reabrir_carga", "mostrador", "retiro")
# 19.0.1.129.125: a selection is a day's worth of orders at most
MAX_BATCH = 200


def is_planner(user):
    return bool(user) and not user.share and user.has_group(PLANNING_GROUP)


def installed(env):
    return bool(env.ref(PAGE, raise_if_not_found=False))


def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _ids(text):
    return [i for i in (_int(x) for x in (text or "").split(",")) if i > 0][:MAX_BATCH]


def _pairs(text):
    """«12:3,14:0» -> [(12, 3), (14, 0)] (order, route or 0)."""
    out = []
    for item in (text or "").split(",")[:MAX_BATCH]:
        order, _sep, route = item.partition(":")
        if _int(order) > 0 and _int(route) >= 0:
            out.append((_int(order), _int(route)))
    return out


def _orders_text(orders):
    return orders.name if len(orders) == 1 else "%s pedidos" % len(orders)


def _day(text):
    try:
        return fields.Date.to_date(text) if text else today_ar()
    except ValueError:
        return today_ar()


class Rutas(http.Controller):

    def _rendiciones_url(self):
        """19.0.1.129.42: «Rendiciones» of the top bar opens the kit page
        /rendiciones with ui_v2 on (for whoever opens it), the backend
        action as before otherwise."""
        from .kit import ui_v2_on
        from .rendiciones import can_open
        env = request.env
        if ui_v2_on(env) and can_open(env):
            return "/rendiciones"
        return "/odoo/action-distri_pedido.action_route_settle"

    def _check(self):
        if not is_planner(request.env.user):
            raise Forbidden()

    def _json(self, data, status=200):
        return request.make_json_response(data, status=status,
                                          headers=[("Cache-Control", "no-store")])

    def _values(self, day):
        board = request.env["distri.route"]._planning_board(day)
        return {
            "b": board,
            "prev_day": fields.Date.to_string(day - timedelta(days=1)),
            "next_day": fields.Date.to_string(day + timedelta(days=1)),
            "day_iso": fields.Date.to_string(day),
            "today_iso": fields.Date.to_string(today_ar()),
        }

    def _board_html(self, day):
        return str(request.env["ir.qweb"]._render(BOARD, self._values(day)))

    @http.route("/rutas", type="http", auth="user", methods=["GET"], sitemap=False)
    def page(self, fecha="", **kw):
        self._check()
        if not installed(request.env):
            return request.redirect("/odoo/action-distri_pedido.action_route", 303)
        user = request.env.user
        day = _day(fecha)
        values = self._values(day)
        values.update({
            "dn": kit_context("rutas.css", "rutas.js"),
            "user": user,
            "inicio": "/tablero" if wants_tablero(user) else "/odoo",
            # 19.0.1.129.29: the role's bottom bar (ui_v2 only)
            "nav": page_nav(request.env, "rutas"),
            "backend_url": "/odoo/action-distri_pedido.action_route",
            "rendiciones_url": self._rendiciones_url(),
        })
        html = request.env["ir.qweb"]._render(PAGE, values)
        return request.make_response(html, headers=[
            ("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")])

    @http.route("/rutas/tablero", type="http", auth="user", methods=["GET"], sitemap=False)
    def board(self, fecha="", **kw):
        if not is_planner(request.env.user):
            return self._json({"ok": False, "error": "Solo administración y gerencia."}, 403)
        if not installed(request.env):
            return self._json({"ok": False, "error": "Falta actualizar el módulo."}, 409)
        return self._json({"ok": True, "html": self._board_html(_day(fecha))})

    @http.route("/rutas/accion/<string:action>", type="http", auth="user", methods=["POST"],
                sitemap=False)
    def action(self, action, **form):
        if not is_planner(request.env.user):
            return self._json({"ok": False, "error": "Solo administración y gerencia."}, 403)
        if action not in ACTIONS or not installed(request.env):
            return self._json({"ok": False, "error": "Acción desconocida."}, 404)
        day = _day(form.get("fecha"))
        extra = {}
        try:
            with request.env.cr.savepoint():
                message = self._do(action, form, day, extra)
        except (UserError, ValidationError, AccessError) as exc:
            request.env.invalidate_all()
            return self._json({"ok": False, "error": str(exc.args[0] if exc.args else exc),
                               "html": self._board_html(day)}, 400)
        return self._json(dict(extra, ok=True, message=message or "",
                               html=self._board_html(day)))

    def _route(self, value, required=True):
        Route = request.env["distri.route"]
        route = Route.browse(_int(value)).exists()
        if route and route.kind == "route" and route.company_id in request.env.companies:
            return route
        if required:
            raise UserError("No se encontró la ruta: actualizá la pantalla.")
        return Route

    def _move_many(self, form, extra):
        """19.0.1.129.125: the selection to a route (or to the depot); the
        answer carries what «Deshacer» sends back (`undo`)."""
        env = request.env
        Route = env["distri.route"]
        orders = env["sale.order"].browse(_ids(form.get("order_ids"))).exists()
        if not orders:
            raise UserError("No se encontraron los pedidos: actualizá la pantalla.")
        target = self._route(form.get("route_id")) if _int(form.get("route_id")) else Route
        result = Route.planning_move_many(orders, target, form.get("handoff") or None)
        moved, failed = result["moved"], result["failed"]
        if not moved and failed:
            raise UserError(" ".join("%s: %s" % (o.name, why) for o, why in failed))
        extra["undo"] = ",".join("%s:%s" % pair for pair in result["undo"])
        extra["moved"] = len(moved)
        main = moved - result["followers"]
        if not moved:
            return "Ya estaban ahí." if target else "Ya estaban en el depósito."
        if target and target.state == "on_route":
            text = "%s %s a la %s en reparto: le %s al celular de %s." % (
                "Se sumó" if len(moved) == 1 else "Se sumaron", _orders_text(moved),
                target._planning_title(), "llega" if len(moved) == 1 else "llegan",
                target.driver_id.name or "el repartidor")
        elif target:
            text = "%s → %s." % (_orders_text(main), target._planning_title())
        else:
            text = "%s %s al depósito." % (_orders_text(main),
                                          "vuelve" if len(main) == 1 else "vuelven")
        gave = result.get("off_road")
        if gave:
            # 19.0.1.129.125: taken off a route on the road
            text += " %s de la %s en reparto: ya no %s en el celular de %s." % (
                "Salió" if len(moved) == 1 else "Salieron",
                " y la ".join(r._planning_title() for r in gave),
                "está" if len(moved) == 1 else "están",
                " ni en el de ".join(r.driver_id.name or "el repartidor" for r in gave))
        followers = result["followers"]
        if followers and not (target and target.state == "on_route"):
            text += (" También se movieron %s (mismo cliente)." if len(followers) > 1
                     else " También se movió %s (mismo cliente).") % ", ".join(
                followers.mapped("name"))
        if failed:
            text += " No se movieron: %s" % " ".join("%s: %s" % (o.name, why) for o, why in failed)
        warning = target._planning_sibling_warning() if target and target.state == "draft" else ""
        return " ".join(filter(None, [text, warning]))

    def _undo(self, form):
        env = request.env
        back, failed = env["distri.route"].planning_undo(_pairs(form.get("moves")))
        if not back and failed:
            raise UserError("No se pudo deshacer: %s" % " ".join(
                "%s: %s" % (o.name, why) for o, why in failed))
        text = "Listo: %s %s donde %s." % (
            _orders_text(back), "volvió a" if len(back) == 1 else "volvieron a",
            "estaba" if len(back) == 1 else "estaban") if back else "Ya estaban donde estaban."
        if failed:
            text += " No se pudo deshacer: %s" % " ".join(
                "%s: %s" % (o.name, why) for o, why in failed)
        return text

    def _do(self, action, form, day, extra=None):
        env = request.env
        Route = env["distri.route"]
        extra = {} if extra is None else extra
        if action == "mover_varios":
            return self._move_many(form, extra)
        if action == "deshacer":
            return self._undo(form)
        if action == "nueva":
            driver = env["res.users"].browse(_int(form.get("driver_id"))).exists()
            route = Route.planning_create(day, form.get("trip") or "1", driver)
            # 19.0.1.113.0: a second route of the same day and trip is warned
            return " ".join(filter(None, ["Listo: %s." % route._planning_title(),
                                          route._planning_twin_warning()]))
        if action == "pausa":
            paused = form.get("paused") == "1"
            changed = Route.planning_preassign_pause(paused)
            if paused:
                return ("Preasignación en pausa: los pedidos que se terminen de armar esperan en "
                        "el depósito.")
            return "Preasignación reanudada%s." % (
                ": se ubicaron %s pedidos" % changed if changed else "")
        if action in ("reparto", "encomienda"):
            # 19.0.1.129.120: a parcel to a normal delivery and back
            order = env["sale.order"].browse(_int(form.get("order_id"))).exists()
            if not order:
                raise UserError("No se encontró el pedido: actualizá la pantalla.")
            if action == "reparto":
                order.action_distri_encomienda_a_reparto()
                return "%s pasó de encomienda a reparto." % order.name
            order.action_distri_reparto_a_encomienda()
            return "%s volvió a encomienda." % order.name
        if action in ("mostrador", "retiro"):
            # 19.0.1.129.129: a counter sale or a depot pickup to a delivery
            order = env["sale.order"].browse(_int(form.get("order_id"))).exists()
            if not order:
                raise UserError("No se encontró el pedido: actualizá la pantalla.")
            if action == "mostrador":
                order.action_distri_mostrador_a_reparto()
                return "%s pasó de venta de mostrador a reparto." % order.name
            order.action_distri_retiro_a_reparto()
            if order.sudo().distri_encomienda:
                return "%s ya no se retira: sale por encomienda (su zona)." % order.name
            return "%s ya no se retira en el depósito: pasó a reparto." % order.name
        if action == "mover":
            order = env["sale.order"].browse(_int(form.get("order_id"))).exists()
            if not order:
                raise UserError("No se encontró el pedido: actualizá la pantalla.")
            target = self._route(form.get("route_id"), required=False) \
                if _int(form.get("route_id")) else Route
            before = env["distri.route.stop"].browse(_int(form.get("before_id"))).exists()
            source = Route._planning_active_stops(order)[:1].route_id
            _new, moved = Route._planning_move_group(order, target, before or None)
            text = ("%s → %s." % (order.name, target._planning_title())) if target else \
                "%s vuelve al depósito." % order.name
            # 19.0.1.119.0: the customer's other orders travel with it, and a
            # customer with another open order off the route is warned
            if moved:
                names = ", ".join(moved.mapped("name"))
                text += (" También se movieron %s." if len(moved) > 1
                         else " También se movió %s.") % names
            route = target or (source if source.kind == "route" else Route)
            warning = route._planning_sibling_warning() if route else ""
            return " ".join(filter(None, [text, warning]))
        route = self._route(form.get("route_id"))
        if action == "orden":
            ids = [_int(x) for x in (form.get("stop_ids") or "").split(",") if _int(x)]
            route.planning_reorder(ids)
            return ""
        if action == "repartidor":
            driver = env["res.users"].browse(_int(form.get("driver_id"))).exists()
            route.planning_set_driver(driver)
            return " ".join(filter(None, [
                "Repartidor de la %s: %s." % (route._planning_title(),
                                              driver.name or "sin repartidor"),
                route._planning_twin_warning()]))
        if action == "zonas":
            ids = [_int(x) for x in (form.get("zone_ids") or "").split(",") if _int(x)]
            route.planning_set_zones(env["distri.zona"].sudo().browse(ids).exists())
            return "Zonas guardadas."
        if action == "asignar":
            before = len(route.stop_ids)
            route.planning_assign_zones()
            return "Se sumaron %s pedidos a la %s." % (len(route.stop_ids) - before,
                                                       route._planning_title())
        if action == "fijar":
            order = env["sale.order"].browse(_int(form.get("order_id"))).exists()
            count = route.planning_preassign_fix(order or None)
            return "Quedan fijos en la %s: %s %s." % (
                route._planning_title(), count, "pedido" if count == 1 else "pedidos")
        if action == "reabrir_carga":
            route.planning_reopen_load(form.get("motivo"))
            return ("Carga de la %s reabierta: ya podés sumar o sacar pedidos. El depósito la "
                    "controla de nuevo antes de salir." % route._planning_title())
        if action == "borrar":
            title = route._planning_title()
            route.planning_delete()
            return "Se borró la %s." % title
        raise UserError("Acción desconocida.")
