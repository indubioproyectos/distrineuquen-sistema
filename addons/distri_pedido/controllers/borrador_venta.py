"""19.0.1.129.102: the drafts of «Nueva venta» (models/borrador_venta.py has
the rules). Behind distri_pedido.nueva_venta, as the screen itself.

    /nueva-venta
      /nueva-venta/borrador                 POST  JSON: one autosave of the
                                                  screen (phone or PC): creates
                                                  the draft with the customer
                                                  and the first product, then
                                                  saves every change on it
      /nueva-venta/borrador/<id>            GET   JSON: the draft, to take it
                                                  up again on any device
      /nueva-venta/borrador/<id>/descartar  POST  «Descartar borrador»
      /nueva-venta/borradores               GET   the list: my drafts
                                                  (administración: everyone's),
                                                  oldest first, with «Seguir»

The autosave posts `datos`, the screen as JSON:

    {"cliente": {"id"}, "renglones": [{"id": template, "cantidad", "precio"?}],
     "salida", "campos": {...the answers, "entrega_id"}, "extras", "lista",
     "encomienda", "pago_destino", "sin_wa"}

plus `borrador_id` and `version` once it has them. The customer is checked on
every save as when the sale is loaded (`NuevaVenta._cliente`); a typed price
only counts for who may change prices. Nothing is confirmed from here: the
four exits stay in /nueva-venta/crear, which receives `borrador_id`.
"""
import json
from urllib.parse import parse_qsl

from werkzeug.exceptions import NotFound

from odoo import fields, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from ..models import nueva_venta as nv
from ..models.borrador_venta import (BorradorCerrado, BorradorViejo, borradores_domain,
                                     puede_ver_borrador)
from ..models.reparto import _money
from .main import MAX_CANTIDAD
from .nueva_venta import NuevaVenta, _error_text

MAX_DATOS = 200000
MAX_RENGLONES = 400
LIMITE = 200
SIN_PERMISO = "Ese borrador es de otro vendedor."


def hora_ar(moment):
    if not moment:
        return ""
    from ..models.nueva_venta import AR_TZ
    import pytz
    return pytz.utc.localize(moment).astimezone(AR_TZ).strftime("%H:%M")


def hace(moment, now=None):
    """«hace 25 min», «hace 3 h», «hace 2 días»."""
    if not moment:
        return ""
    minutos = int(((now or fields.Datetime.now()) - moment).total_seconds() // 60)
    if minutos < 1:
        return "recién"
    if minutos < 60:
        return "hace %d min" % minutos
    if minutos < 60 * 24:
        return "hace %d h" % (minutos // 60)
    dias = minutos // (60 * 24)
    return "hace %d %s" % (dias, "día" if dias == 1 else "días")


class BorradorVenta(http.Controller):

    def _nv(self):
        return NuevaVenta()

    def _json(self, data, status=200):
        return self._nv()._json(data, status=status)

    def _borrador(self, order_id, user):
        """The order when it exists and this user may take its draft."""
        order = request.env["sale.order"].browse(int(order_id)).exists()
        if not order or not puede_ver_borrador(user, order):
            raise NotFound()
        return order

    # ---------------------------------------------------------------- autosave

    def _renglones(self, user, datos):
        """([(template, quantity)], {template id: price}, error, status) of
        the posted cart: products on sale, a whole quantity each; a typed
        price only from who may change prices."""
        crudos = datos.get("renglones")
        if not isinstance(crudos, list) or len(crudos) > MAX_RENGLONES:
            return [], {}, "La venta llegó incompleta: recargá la página.", 400
        crudos = nv.juntar_renglones(crudos)
        precios, error, status = self._nv()._precios_del_carrito(user, crudos)
        if error:
            return [], {}, error, status
        cantidades = {}
        for renglon in crudos:
            if not isinstance(renglon, dict):
                continue
            try:
                plantilla, cantidad = int(renglon.get("id")), float(renglon.get("cantidad") or 0)
            except (TypeError, ValueError):
                continue
            if 0 < cantidad <= MAX_CANTIDAD:
                cantidades[plantilla] = cantidad
        plantillas = request.env["product.template"].sudo().search([
            ("id", "in", list(cantidades)), ("sale_ok", "=", True), ("type", "!=", "service")])
        por_id = {p.id: p for p in plantillas if p.product_variant_id}
        renglones = [(por_id[i], q) for i, q in cantidades.items() if i in por_id]
        return renglones, {i: p for i, p in precios.items() if i in por_id}, "", 200

    @http.route("/nueva-venta/borrador", type="http", auth="user", methods=["POST"],
                website=True, sitemap=False)
    def guardar(self, datos="", borrador_id="", version="", **kw):
        base = self._nv()
        user = base._check()
        if len(datos or "") > MAX_DATOS:
            return self._json({"ok": False, "error": "La venta es demasiado grande."}, status=413)
        try:
            datos = json.loads(datos or "{}")
        except ValueError:
            datos = None
        if not isinstance(datos, dict):
            return self._json({"ok": False, "error": "La venta llegó incompleta: recargá la "
                                                     "página."}, status=400)
        cliente_id = (datos.get("cliente") or {}).get("id") \
            if isinstance(datos.get("cliente"), dict) else None
        cliente, error = base._cliente(str(cliente_id or ""))
        if error:
            return self._json({"ok": False, "error": error}, status=403 if cliente_id else 400)
        renglones, precios, error, status = self._renglones(user, datos)
        if error:
            return self._json({"ok": False, "error": error}, status=status)
        campos = datos.get("campos") if isinstance(datos.get("campos"), dict) else {}
        Order = request.env["sale.order"]
        entrega = Order._distri_punto_de_venta(cliente, campos.get("entrega_id"),
                                               request.env.company, estricto=False)
        lista = base._lista_elegida(user, dict(parse_qsl(str(datos.get("lista") or "").lstrip(
            "?&"))))
        try:
            order_id = int(borrador_id or 0)
            version = int(version or 0)
        except (TypeError, ValueError):
            order_id = version = 0
        order = Order.browse(order_id).exists() if order_id else Order
        if order and not puede_ver_borrador(user, order):
            return self._json({"ok": False, "error": SIN_PERMISO}, status=403)
        if not order and not renglones:
            # nothing to keep yet: the draft starts with the first product
            return self._json({"ok": True, "id": 0, "vacio": True})
        try:
            with request.env.cr.savepoint():
                if order:
                    order._distri_borrador_guardar(cliente, entrega, lista, renglones, precios,
                                                   datos, version)
                else:
                    order = Order._distri_borrador_crear(cliente, entrega, lista, renglones,
                                                         precios, datos)
        except BorradorViejo as exc:
            return self._json({"ok": False, "viejo": True, "error": _error_text(exc)}, status=409)
        except BorradorCerrado as exc:
            return self._json({"ok": False, "cerrado": True, "error": _error_text(exc),
                               "url": "/pedidos/%s" % order.id}, status=409)
        except (UserError, AccessError, ValidationError) as exc:
            return self._json({"ok": False, "error": _error_text(exc)}, status=400)
        o = order.sudo()
        return self._json({
            "ok": True, "id": o.id, "nombre": o.name, "version": o.distri_borrador_version,
            "guardado": hora_ar(o.distri_borrador_guardado),
            "total": o.amount_total, "total_texto": _money(o.amount_total),
            "borradores": base._borradores_n(user),
        })

    # ---------------------------------------------------------------- resume

    @http.route("/nueva-venta/borrador/<int:order_id>", type="http", auth="user",
                methods=["GET"], sitemap=False)
    def leer(self, order_id, **kw):
        user = self._nv()._check()
        order = self._borrador(order_id, user)
        o = order.sudo()
        if not o._distri_es_borrador():
            return self._json({"ok": False, "cerrado": True,
                               "error": "Esa venta ya no es un borrador.",
                               "url": "/pedidos/%s" % o.id}, status=409)
        cliente, error = self._nv()._cliente(str(o.partner_id.commercial_partner_id.id))
        if error:
            return self._json({"ok": False, "error": error}, status=403)
        return self._json({"ok": True, "datos": order._distri_borrador_leer()})

    @http.route("/nueva-venta/borrador/<int:order_id>/descartar", type="http", auth="user",
                methods=["POST"], sitemap=False)
    def descartar(self, order_id, **kw):
        base = self._nv()
        user = base._check()
        order = self._borrador(order_id, user)
        try:
            with request.env.cr.savepoint():
                order._distri_borrador_descartar()
        except (UserError, AccessError) as exc:
            if base._by_fetch():
                return self._json({"ok": False, "error": _error_text(exc)}, status=400)
            return request.redirect("/nueva-venta/borradores", 303)
        if base._by_fetch():
            return self._json({"ok": True, "borradores": base._borradores_n(user)})
        return request.redirect("/nueva-venta/borradores?hecho=descartado", 303)

    # ---------------------------------------------------------------- list

    @http.route("/nueva-venta/borradores", type="http", auth="user", methods=["GET"],
                sitemap=False)
    def lista(self, hecho="", **kw):
        from ..models.mis_ventas import ve_todas
        base = self._nv()
        user = base._check()
        orders = request.env["sale.order"].sudo().search(
            borradores_domain(user), order="distri_borrador_guardado, id", limit=LIMITE)
        todas = ve_todas(user)
        filas = [{
            "id": o.id, "nombre": o.name,
            "cliente": o.partner_id.commercial_partner_id.name or "",
            "punto": o.partner_shipping_id.name
            if o.partner_shipping_id != o.partner_id.commercial_partner_id else "",
            "total": _money(o.amount_total),
            "productos": len(o.order_line.filtered(lambda l: not l.display_type)),
            "hace": hace(o.distri_borrador_guardado or o.create_date),
            "quien": (o.create_uid.name or "") if todas else "",
            "seguir": "/nueva-venta?borrador=%s" % o.id,
            "descartar": "/nueva-venta/borrador/%s/descartar" % o.id,
        } for o in orders]
        return base._render("distri_pedido.nueva_venta_borradores", {
            "filas": filas, "todas": todas,
            "ok": "Borrador descartado." if hecho == "descartado" else "",
        })
