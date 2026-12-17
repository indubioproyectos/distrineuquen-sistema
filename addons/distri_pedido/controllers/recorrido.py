"""«Ruta sugerida», phase 2: the route map and administración's screen per
route (models/ruta_plan.py, views/recorrido_app.xml,
static/src/rutas/recorrido.*). Opened from each route of the /rutas board.

    /rutas/recorrido/<id>           GET   the page (the data comes after)
    /rutas/recorrido/<id>/datos     POST  the map, the list, km and minutes;
                                          orden=<stop ids> tries an order
                                          without saving it, recalcular=1
                                          asks OSRM's order again
    /rutas/recorrido/<id>/guardar   POST  orden=<stop ids>: «Guardar orden»
    /rutas/recorrido/<id>/quitar    POST  back to the automatic order

Administración and gerencia only (controllers/rutas.py is_planner, and the
model checks it again). The forms post through DN.api (FormData with the
CSRF token).
"""
from werkzeug.exceptions import Forbidden, NotFound

from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from .kit import kit_context
from .rutas import _int, installed, is_planner
from .tablero import wants_tablero

PAGE = "distri_pedido.recorrido_app"


def _ids(text):
    return [_int(x) for x in (text or "").split(",") if _int(x)]


class Recorrido(http.Controller):

    def _json(self, data, status=200):
        return request.make_json_response(data, status=status,
                                          headers=[("Cache-Control", "no-store")])

    def _route(self, route_id):
        route = request.env["distri.route"].browse(route_id).exists()
        if not route or route.kind != "route" or route.company_id not in request.env.companies:
            return None
        return route

    @http.route("/rutas/recorrido/<int:route_id>", type="http", auth="user", methods=["GET"],
                sitemap=False)
    def page(self, route_id, **kw):
        user = request.env.user
        if not is_planner(user):
            raise Forbidden()
        route = self._route(route_id)
        if not route:
            raise NotFound()
        if not request.env.ref(PAGE, raise_if_not_found=False) or not installed(request.env):
            return request.redirect("/rutas", 303)
        head = route._distri_plan_header()
        values = {
            "dn": kit_context("rutas.css", "leaflet.css", "recorrido.css", "leaflet.js", "recorrido.js"),
            "user": user,
            "r": head,
            "inicio": "/tablero" if wants_tablero(user) else "/odoo",
            "board_url": "/rutas?fecha=%s" % head["date_iso"] if head["date_iso"] else "/rutas",
            "tiles": route._distri_plan_tiles(),
        }
        html = request.env["ir.qweb"]._render(PAGE, values)
        return request.make_response(html, headers=[
            ("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")])

    def _call(self, route_id, fn):
        if not is_planner(request.env.user):
            return self._json({"ok": False, "error": "Solo administración y gerencia."}, 403)
        route = self._route(route_id)
        if not route:
            return self._json({"ok": False, "error": "No se encontró la ruta: volvé a Planificación."}, 404)
        try:
            with request.env.cr.savepoint():
                return self._json(fn(route))
        except AccessError as exc:
            return self._json({"ok": False, "error": str(exc.args[0] if exc.args else exc)}, 403)
        except UserError as exc:
            request.env.invalidate_all()
            return self._json({"ok": False, "error": str(exc.args[0] if exc.args else exc)}, 409)

    @http.route("/rutas/recorrido/<int:route_id>/datos", type="http", auth="user",
                methods=["POST"], sitemap=False)
    def data(self, route_id, orden="", recalcular="", **kw):
        return self._call(route_id, lambda route: route._distri_plan_view(
            order=_ids(orden) or None, recalc=recalcular == "1"))

    @http.route("/rutas/recorrido/<int:route_id>/guardar", type="http", auth="user",
                methods=["POST"], sitemap=False)
    def save(self, route_id, orden="", **kw):
        def run(route):
            route._distri_plan_save(_ids(orden))
            data = route._distri_plan_view()
            data["message"] = "Orden guardado. El repartidor lo ve en «Ruta sugerida»."
            return data
        return self._call(route_id, run)

    @http.route("/rutas/recorrido/<int:route_id>/quitar", type="http", auth="user",
                methods=["POST"], sitemap=False)
    def clear(self, route_id, **kw):
        def run(route):
            route._distri_plan_clear()
            data = route._distri_plan_view()
            data["message"] = "Listo: vuelve el orden automático."
            return data
        return self._call(route_id, run)
