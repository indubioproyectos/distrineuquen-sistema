"""«Mis ventas» on the phone (19.0.1.129.18, pendiente 78): /mis-ventas.

    /tablero (staff home, tile «Mis ventas»; also in «Ajustes»)
      /mis-ventas?q=&periodo=&estado=&vendedor=&pagina=   GET, read only

Who and what is decided in models/mis_ventas.py (own orders, Gerencia all
of them): this file only translates HTTP. A portal or public user gets 403
(public: the login first). The search box filters the loaded cards as you
type (static/src/mis_ventas/mis_ventas.js) and the server honours ?q= too
(a shared link, no JavaScript).
"""
from urllib.parse import urlencode

from werkzeug.exceptions import Forbidden

from odoo import http
from odoo.http import request

from ..models import mis_ventas
from .fichas import ficha_url, may_use
from .kit import kit_context, page_nav, ui_v2_on
from .tablero import wants_tablero


class MisVentas(http.Controller):

    @http.route("/mis-ventas", type="http", auth="user", methods=["GET"], sitemap=False)
    def page(self, q="", periodo=mis_ventas.DEFAULT_PERIODO, estado=mis_ventas.DEFAULT_ESTADO,
             vendedor="", pagina="1", **kw):
        env = request.env
        user = env.user
        if not mis_ventas.puede_ver_mis_ventas(user):
            raise Forbidden()
        data = mis_ventas.buscar(env, q=q, periodo=periodo, estado=estado, vendedor=vendedor,
                                 pagina=pagina)
        current = {"q": data["q"], "periodo": data["periodo"], "estado": data["estado"],
                   "vendedor": data["vendedor_id"] or ""}

        def url(**changes):
            """/mis-ventas with the current filters and `changes`; the page is
            not kept (a new filter starts on page 1), only `pagina=` sets it."""
            params = {k: v for k, v in dict(current, **changes).items() if v}
            return "/mis-ventas" + ("?" + urlencode(params) if params else "")

        # 19.0.1.129.34 (#99, ui_v2 only): each order the user may open in
        # the backend links to its kit screen (controllers/fichas.py)
        ver = set()
        if ui_v2_on(env) and may_use(user) and data["rows"]:
            ver = set(env["sale.order"].browse([r["id"] for r in data["rows"]])
                      ._filtered_access("read").ids)
        html = env["ir.qweb"]._render("distri_pedido.mis_ventas_page", dict(
            data,
            dn=kit_context("mis_ventas.css", "mis_ventas.js"),
            user=user,
            periodos=mis_ventas.PERIODOS,
            estados=mis_ventas.ESTADOS,
            vendedores=mis_ventas.vendedores(env) if data["gerencia"] else [],
            url=url,
            inicio="/tablero" if wants_tablero(user) else (user._distri_landing() or "/tablero"),
            # 19.0.1.129.29: the role's bottom bar (ui_v2 only)
            nav=page_nav(env, "misventas"),
            ver=ver,
            ver_url=lambda order_id: ficha_url("pedido", order_id, "/mis-ventas"),
        ))
        return request.make_response(html, headers=[
            ("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")])
