"""19.0.1.129.81: «Tiene cuenta» from the debt alert (models/tiene_cuenta.py).

    POST /clientes/<id>/tiene-cuenta   marcar=1 marks, marcar=0 unmarks.
        From the kit's fetch (X-Distri-Fetch: 1, DN.api): JSON {ok, message,
        deuda} with the alert drawn again. From a plain form: back to
        `volver` (a local path of a screen that shows the alert).

Record only: nothing else changes. Refused (403, nothing written) for a
user who does not see the debt or cannot reach the customer.
"""
from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import request
from werkzeug.exceptions import Forbidden, NotFound

from ..models.tiene_cuenta import NO_PUEDE

VOLVER = ("/revisar", "/pedidos/", "/nueva-venta", "/clientes/")


def _volver(value):
    """A local path of a screen that shows the alert, or ""."""
    value = (value or "").strip()
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return ""
    return value if any(value == p or value.startswith(p) for p in VOLVER) else ""


class TieneCuenta(http.Controller):

    def _by_fetch(self):
        return request.httprequest.headers.get("X-Distri-Fetch") == "1"

    def _json(self, data, status=200):
        return request.make_json_response(data, status=status,
                                          headers=[("Cache-Control", "no-store")])

    @http.route("/clientes/<int:partner_id>/tiene-cuenta", type="http", auth="user",
                methods=["POST"], sitemap=False)
    def tiene_cuenta(self, partner_id, marcar="1", volver="", **kw):
        from ..models.deuda_alerta import deuda_alerta
        env = request.env
        partner = env["res.partner"].sudo().browse(partner_id).exists()
        if not partner:
            raise NotFound()
        marca = str(marcar).strip() not in ("0", "", "false", "False")
        try:
            with env.cr.savepoint():
                cliente = partner.with_env(env(su=False))._distri_marcar_tiene_cuenta(marca)
        except (AccessError, UserError) as exc:
            texto = exc.args[0] if exc.args else NO_PUEDE
            if self._by_fetch():
                return self._json({"ok": False, "error": texto}, status=403)
            raise Forbidden(texto)
        mensaje = ("Marcado: tiene cuenta. Es solo una constancia." if marca
                   else "Quitada la marca «Tiene cuenta».")
        if self._by_fetch():
            return self._json({"ok": True, "message": mensaje,
                               "deuda": deuda_alerta(env, cliente)})
        return request.redirect(_volver(volver) or "/tablero", 303)
