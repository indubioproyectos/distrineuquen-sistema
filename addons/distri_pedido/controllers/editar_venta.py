"""19.0.1.129.68 (venta-flexible, slice SU2): «Volver a borrador» on the kit
screens, where the staff work. Behind distri_pedido.venta_flexible and
distri_pedido.ui_v2 (404 with either off) and for the members of «Ventas:
edición total» (403 for the rest).

    /pedidos/<id>/editar            GET   the sale as it is, to change:
                                          products, quantities, prices, day,
                                          what was collected; or why it
                                          cannot be edited now
                                    POST  «Confirmar»
    /pedidos/<id>/editar/productos  GET   JSON: «Agregar producto», the
                                          products on sale with the price of
                                          the sale's list

19.0.1.129.85: «Punto de venta / Entrega», a select of the customer's own
addresses (`sale.order._distri_entrega_opciones`).

19.0.1.129.87: «Cliente», the customer of the sale (models/
venta_flexible_cliente.py). Picking another one (GET
/pedidos/<id>/editar/clientes?q=, JSON) posts the form to review it
(`visto` is the customer the screen showed): the delivery points of the new
customer, and before «Confirmar» why not, the route warning, the money that
moves and its price list, with «Usar precios de la lista de X»
(accion=precios) filling the prices on the screen only. «Ver / editar
contacto ›» opens the customer in Contactos and comes back here
(`?cliente=`), where a new punto de venta is made. Link and receipt code
stay (owner).

Nothing of the sale is decided here. The page is the kit face of the
backend dialog (`distri.venta.editar.wizard`, models/
venta_flexible_pantalla.py): GET opens that wizard and draws it, POST loads
what was typed on a new one and presses its «Confirmar», which is one call
to the writer `sale.order.distri_editar_venta`. «Descartar» is a link: until
«Confirmar» nothing of the sale is written.

The control bar (owner, 29/11: «como un formulario del sistema»): the
buttons that control the sale at the top left, its state at the top right.
`barra()` is that bar for the screens that show a sale (the order, the
voucher, the done page of «Nueva venta»). Since 19.0.1.129.101 it is built
by controllers/barra_venta.py: «Nueva», «Confirmar», «Cobrar», «Imprimir»,
«Editar» (this screen; it was «Volver a borrador») and «Cancelar» (the
existing «Anular venta», with its own permission). With the flag OFF there
is no bar: the pages are those of 19.0.1.129.60.

19.0.1.129.102: the same screen edits a sale BEFORE its voucher (a
quotation, or a confirmed order nobody packed): `sale.order.
distri_editar_previa` (models/editar_previa.py). Products, quantities,
prices (administración) and the point of sale; no day and no «Cobrado»
(there is no voucher and no payment yet). Administración edits any such
order; a seller his own, never a price (403 for anybody else's). The
header's «Editar» opens it in those states.
"""
from urllib.parse import quote

from werkzeug.exceptions import Forbidden, NotFound

from odoo import fields, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from ..models.origen_precio import agrupar_por_origen
from ..models.venta_flexible import puede_editar_ventas, venta_flexible_on
from .kit import kit_context, ui_v2_on

# where «Descartar» and «Confirmar» may go back to (?desde=): the screens
# that carry the button
DESDE = ("/pedidos/", "/facturas/", "/nueva-venta/hecho/", "/nueva-venta/planilla", "/cuentas",
         "/mis-ventas")
NO_NUMEROS = "Revisá las cantidades, los precios y lo cobrado: tienen que ser números."
EDITADA = "Listo: la venta quedó editada."
MAX_PRODUCTOS = 20
MAX_CLIENTES = 12


def _error_text(exc):
    return exc.args[0] if exc.args else str(exc)


def _desde(value):
    """A local path of one of the screens of DESDE, or ""."""
    value = (value or "").strip()
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return ""
    return value if any(value == p or value.startswith(p) for p in DESDE) else ""


def editar_url(order, desde=""):
    """«Volver a borrador» of this sale for this user, or "" (models/
    venta_flexible_pantalla.py `_distri_editar_url`)."""
    return order._distri_editar_url(desde)


def estado(order):
    """19.0.1.129.101: «Presupuesto», «Orden de venta» or «Anulada»."""
    from .barra_venta import estado as paso
    return paso(order)


def barra(order, desde=""):
    """The header of a screen that shows this sale, or None with the flag
    OFF. 19.0.1.129.101: built by controllers/barra_venta.py
    (`barra_de_venta`): «Nueva», «Confirmar», «Cobrar», «Imprimir»,
    «Editar», «Cancelar», the status bar and its chips."""
    from .barra_venta import barra_de_venta
    return barra_de_venta(order, desde)


def _numero(value, decimales=2):
    """A quantity or an amount as an <input type="number"> takes it."""
    return ("%.*f" % (decimales, value or 0.0)).rstrip("0").rstrip(".") or "0"


def _leer(text):
    text = (text or "").strip().replace(",", ".")
    return float(text) if text else 0.0


class _Previa:
    """What the edit template reads of the wizard, for a sale edited
    before its voucher (no wizard: nothing to collect, no day)."""
    cobrado_sigue = False
    cobrado_fijo = False
    saldo = ""
    fecha = False

    def __init__(self, order, motivo=""):
        o = order.sudo()
        self.huella = o._distri_previa_huella()
        self.cliente_id = o.partner_id.commercial_partner_id
        self.partner_id = self.cliente_id
        self.entrega_id = o.partner_shipping_id
        self.motivo = motivo


class EditarVenta(http.Controller):

    def _check(self):
        env = request.env
        if not (ui_v2_on(env) and venta_flexible_on(env)):
            raise NotFound()
        if not puede_editar_ventas(env.user):
            raise Forbidden()
        return env.user

    def _order(self, order_id):
        """As the order screen: 404 for an order the user cannot read or reach."""
        from .fichas import Fichas
        return Fichas()._get("sale.order", order_id)

    def _page(self, order, wizard=None, desde="", error="", status=200):
        """The screen: the wizard as it is (just opened, or with what was
        typed), or why the sale cannot be edited."""
        from ..models.reparto import _money
        from ..models.venta_flexible_entrega import entrega_nombre
        from .fichas import Fichas
        o, motivos = order.sudo(), []
        if wizard is None:
            try:
                wizard = order._distri_editar_abrir()
            except UserError as exc:
                motivos = [_error_text(exc)]
        previa = wizard._distri_previa() if wizard else {}
        here = "/pedidos/%s" % o.id
        volver = desde or here
        acts = [{"key": "descartar", "label": "Descartar" if wizard else "Volver",
                 "url": volver, "kind": "ghost"}]
        if wizard and not previa.get("motivos"):
            acts.insert(0, {"key": "confirmar", "label": "Confirmar", "kind": "", "submit": True})
        from ..models.lista_oculta import ve_lista_oculta
        ve_listas = ve_lista_oculta(request.env.user)
        filas = [{
            "line_id": line.sale_line_id.id or "", "product_id": line.product_id.id,
            "nombre": line.product_id.sudo().display_name,
            "cantidad": _numero(line.cantidad, 3), "precio": _numero(line.precio),
            "monto": line.cantidad * line.precio,
            "origen": (line.sale_line_id._distri_origen() or "") if ve_listas and line.sale_line_id
            else "",
        } for line in wizard.line_ids] if wizard else []
        values = {
            "dn": kit_context("deposito.css", "fichas.css", "editar_venta.js"),
            "o": o,
            "cliente": o.partner_id.commercial_partner_id.name or o.partner_id.name or "",
            "barra": {"acts": acts, "estados": [("Borrador", bool(wizard)),
                                                ("Confirmada", not wizard)]},
            "motivos": motivos,
            "w": wizard,
            # 19.0.1.129.102: the same template edits a sale before its voucher
            "previa_modo": False,
            "precios": True,
            "secciones": self._secciones(filas),
            "cobrado": _numero(wizard.cobrado) if wizard else "",
            "entregas": [{"id": p.id, "nombre": entrega_nombre(p), "on": p == wizard.entrega_id}
                         for p in order._distri_entrega_opciones(wizard.cliente_id)]
            if wizard else [],
            "previa": dict({"motivos": [], "avisos": [], "dinero": []}, **previa),
            "lista": previa["lista"].name if previa.get("lista") else "",
            "clientes_url": here + "/editar/clientes",
            "contacto_url": self._contacto_url(o, wizard.cliente_id) if wizard else "",
            "total": _money(wizard.total) if wizard else "",
            "productos_url": here + "/editar/productos",
            "action": here + "/editar",
            "desde": desde,
            "error": error,
            "volver": volver,
            "parent": here,
        }
        return Fichas()._render("distri_pedido.ficha_editar", "pedido", o, "", values,
                                status=status)

    @staticmethod
    def _contacto_url(order, cliente):
        """129.87 (owner): «Ver / editar contacto ›», the customer in
        Contactos, coming back to this screen with this customer; "" when
        the user may not edit it there."""
        from ..models import contactos as ct
        if not cliente or not ct.modo_edicion(request.env,
                                              request.env["res.partner"].browse(cliente.id)):
            return ""
        return "/clientes/%s/editar?volver=%s" % (cliente.id, quote(
            "/pedidos/%s/editar?cliente=%s" % (order.id, cliente.id), safe="/"))

    @staticmethod
    def _secciones(filas):
        """19.0.1.129.71: the rows grouped by the price list of their price
        (a heading and a subtotal each) when the sale mixes lists and the
        user sees them (`origen` only for gerencia, administración and
        sistemas); otherwise one section without a heading."""
        from ..models.reparto import _money
        grupos = agrupar_por_origen(filas, monto=lambda f: f["monto"])
        if not grupos:
            return [{"titulo": "", "origen": "", "items": filas}]
        return [dict(g, subtotal=_money(g["subtotal"])) for g in grupos]

    def _filas(self, form):
        """The rows of the form: [{line_id | product_id, cantidad, precio}]."""
        columnas = [form.getlist(name) for name in ("line_id", "product_id", "cantidad", "precio")]
        if len({len(c) for c in columnas}) != 1:
            raise ValueError("rows")
        filas = []
        for line_id, product_id, cantidad, precio in zip(*columnas):
            fila = {"cantidad": _leer(cantidad), "precio": _leer(precio)}
            if line_id.strip():
                fila["line_id"] = int(line_id)
            else:
                fila["product_id"] = int(product_id)
            filas.append(fila)
        return filas

    @http.route("/pedidos/<int:order_id>/editar", type="http", auth="user",
                methods=["GET", "POST"], sitemap=False)
    def editar(self, order_id, desde="", cliente="", **kw):
        from .fichas import Fichas
        env = request.env
        if not (ui_v2_on(env) and venta_flexible_on(env)):
            raise NotFound()
        order = self._order(order_id)
        desde = _desde(desde)
        if order._distri_previa_aplica():
            # 19.0.1.129.102: before the voucher (models/editar_previa.py)
            return self._previa(order, desde)
        self._check()
        if request.httprequest.method != "POST":
            wizard = None
            if cliente.isdigit():
                # 129.87: back from Contactos with the customer picked
                try:
                    wizard = order._distri_editar_abrir()
                    wizard._distri_elegir_cliente(int(cliente))
                except UserError:
                    wizard = None
            return self._page(order, wizard, desde=desde)
        form = request.httprequest.form
        try:
            wizard = order._distri_editar_abrir()
        except UserError as exc:
            return self._page(order, desde=desde, error=_error_text(exc), status=400)
        try:
            filas = self._filas(form)
            fecha = fields.Date.to_date(form.get("fecha") or "") or wizard.fecha
            cobrado = _leer(form.get("cobrado"))
            entrega = int(form.get("entrega") or 0) or None
            cliente = int(form.get("cliente") or 0) or None
            visto = int(form.get("visto") or 0) or None
        except (ValueError, TypeError):
            return self._page(order, wizard, desde, error=NO_NUMEROS, status=400)
        try:
            # what was typed stays on the wizard, so a refusal shows it again
            wizard._distri_cargar(filas, fecha, cobrado, form.get("sigue") == "1",
                                  " ".join((form.get("motivo") or "").split())[:250],
                                  form.get("huella") or "", cliente=cliente,
                                  # another customer picked: its own delivery point
                                  entrega=None if cliente != visto else entrega)
            if cliente != visto or form.get("accion") == "precios":
                # 129.87: shown to review before «Confirmar»
                if form.get("accion") == "precios":
                    wizard._distri_usar_precios()
                return self._page(order, wizard, desde)
            with request.env.cr.savepoint():
                res = wizard.action_confirmar()
        except (UserError, AccessError, ValidationError) as exc:
            return self._page(order, wizard, desde, error=_error_text(exc), status=400)
        avisos = (res.get("params") or {}).get("message") or ""
        if order._distri_diferencia_pendiente() > 0.005:
            # 19.0.1.129.102 (owner): never silently: the order screen
            # offers «Devolver en efectivo» / «Dejar a favor del cliente»
            return request.redirect("/pedidos/%s?hecho=editada" % order.id, 303)
        if avisos:
            # what the writer has to tell (e.g. settled money left as it was)
            return Fichas()._pedido_page(order.id, ok="%s %s" % (EDITADA, avisos))
        return request.redirect(desde or "/pedidos/%s?hecho=editada" % order.id, 303)

    # ---------------------------------------------------------------- 19.0.1.129.102

    def _previa_page(self, order, desde="", error="", status=200, tecleado=None, motivo=""):
        """The edit screen of a sale before its voucher: the same template,
        without the day and «Cobrado»; or why it cannot be edited now."""
        from ..models import nueva_venta as nv
        from ..models.lista_oculta import ve_lista_oculta
        from ..models.reparto import _money
        from ..models.venta_flexible_entrega import entrega_nombre
        from .fichas import Fichas
        o = order.sudo()
        motivos = order._distri_previa_motivos()
        here = "/pedidos/%s" % o.id
        volver = desde or here
        w = None if motivos else _Previa(order, motivo)
        acts = [{"key": "descartar", "label": "Descartar" if w else "Volver",
                 "url": volver, "kind": "ghost"}]
        if w:
            acts.insert(0, {"key": "confirmar", "label": "Guardar", "kind": "", "submit": True})
        ve_listas = ve_lista_oculta(request.env.user)
        filas = tecleado
        if w and filas is None:
            filas = [{
                "line_id": line.id, "product_id": line.product_id.id,
                "nombre": line.product_id.display_name,
                "cantidad": _numero(line.product_uom_qty, 3), "precio": _numero(line.price_unit),
                "monto": line.product_uom_qty * line.price_unit,
                "origen": (line._distri_origen() or "") if ve_listas else "",
            } for line in o._distri_previa_lineas() if line.product_uom_qty]
        filas = filas or []
        values = {
            "dn": kit_context("deposito.css", "fichas.css", "editar_venta.js"),
            "o": o,
            "cliente": o.partner_id.commercial_partner_id.name or o.partner_id.name or "",
            "barra": {"acts": acts, "estados": [
                ("Presupuesto", o.state != "sale"), ("Orden de venta", o.state == "sale")]},
            "motivos": motivos,
            "w": w,
            # before the voucher: no day, no «Cobrado», no other customer
            "previa_modo": True,
            "precios": nv.puede_cambiar_precios(request.env.user),
            "secciones": self._secciones(filas),
            "cobrado": "",
            "entregas": [{"id": p.id, "nombre": entrega_nombre(p), "on": p == o.partner_shipping_id}
                         for p in order._distri_entrega_opciones()] if w else [],
            "previa": {"motivos": [], "avisos": [], "dinero": []},
            "lista": "",
            "clientes_url": "",
            "contacto_url": "",
            "total": _money(sum(f["monto"] for f in filas)),
            "productos_url": here + "/editar/productos",
            "action": here + "/editar",
            "desde": desde,
            "error": error,
            "volver": volver,
            "parent": here,
        }
        return Fichas()._render("distri_pedido.ficha_editar", "pedido", o, "", values,
                                status=status)

    def _previa(self, order, desde):
        """GET: the screen. POST: «Guardar», one call to the writer."""
        if order._distri_previa_sin_rol():
            # not this user's order to edit, whatever its state
            raise Forbidden()
        if request.httprequest.method != "POST":
            return self._previa_page(order, desde)
        form = request.httprequest.form
        motivo = " ".join((form.get("motivo") or "").split())[:250]
        try:
            filas = self._filas(form)
            entrega = int(form.get("entrega") or 0) or None
        except (ValueError, TypeError):
            return self._previa_page(order, desde, error=NO_NUMEROS, status=400)
        try:
            with request.env.cr.savepoint():
                order.distri_editar_previa({"lineas": filas, "entrega": entrega}, motivo=motivo,
                                           huella=form.get("huella") or "")
        except (UserError, AccessError, ValidationError) as exc:
            return self._previa_page(order, desde, error=_error_text(exc), status=400,
                                     tecleado=self._tecleado(order, filas), motivo=motivo)
        return request.redirect(desde or "/pedidos/%s?hecho=editada" % order.id, 303)

    @staticmethod
    def _tecleado(order, filas):
        """What was typed, to show it again after a refusal."""
        o = order.sudo()
        Product = request.env["product.product"].sudo()
        out = []
        for fila in filas:
            line = o.order_line.browse(fila.get("line_id") or []).exists()
            product = line.product_id or Product.browse(fila.get("product_id") or []).exists()
            if not product:
                continue
            out.append({"line_id": line.id or "", "product_id": product.id,
                        "nombre": product.display_name,
                        "cantidad": _numero(fila["cantidad"], 3),
                        "precio": _numero(fila["precio"]),
                        "monto": fila["cantidad"] * fila["precio"], "origen": ""})
        return out

    @http.route("/pedidos/<int:order_id>/editar/clientes", type="http", auth="user",
                methods=["GET"], sitemap=False)
    def clientes(self, order_id, q="", **kw):
        """129.87: the customers the sale may go to, as «Asignar cliente»
        finds them (name, CUIT, phone): no generic, archived or other
        company's customer, nor the sale's own."""
        self._check()
        order = self._order(order_id).sudo()
        q = " ".join((q or "").split())[:60]
        found = request.env["res.partner"].sudo()._distri_buscar_clientes(
            q, limit=MAX_CLIENTES * 2).commercial_partner_id.filtered(
            lambda p: p.active and not p.distri_generic_partner
            and (not p.company_id or p.company_id == order.company_id)
            and p != order.partner_id.commercial_partner_id)[:MAX_CLIENTES]
        return request.make_json_response({"ok": True, "clientes": [{
            "id": p.id, "nombre": p.name, "ciudad": p.city or "", "domicilio": p.street or "",
        } for p in found]}, headers=[("Cache-Control", "no-store")])

    @http.route("/pedidos/<int:order_id>/editar/productos", type="http", auth="user",
                methods=["GET"], sitemap=False)
    def productos(self, order_id, q="", **kw):
        env = request.env
        if not (ui_v2_on(env) and venta_flexible_on(env)):
            raise NotFound()
        order = self._order(order_id)
        previa = order._distri_previa_aplica()
        if previa and order._distri_previa_sin_rol():
            raise Forbidden()
        if not previa:
            self._check()
        q = " ".join((q or "").split())[:60]
        if previa:
            # 19.0.1.129.102: goods only, each in its unit of sale at the
            # price of the order's list (as «Nueva venta» adds them)
            found = request.env["product.product"].sudo().search(
                [("sale_ok", "=", True), ("type", "!=", "service"),
                 "|", ("name", "ilike", q), ("default_code", "ilike", q)],
                limit=MAX_PRODUCTOS) if len(q) >= 2 else []
            filas = []
            for p in found:
                unidad, precio = order._distri_previa_precio(p)
                filas.append({"id": p.id, "precio": precio,
                              "nombre": "%s (%s)" % (p.display_name, unidad.name)})
            return request.make_json_response({"ok": True, "productos": filas},
                                              headers=[("Cache-Control", "no-store")])
        found = request.env["product.product"].sudo().search(
            [("sale_ok", "=", True), "|", ("name", "ilike", q), ("default_code", "ilike", q)],
            limit=MAX_PRODUCTOS) if len(q) >= 2 else []
        return request.make_json_response({"ok": True, "productos": [{
            "id": p.id, "nombre": p.display_name, "precio": order._distri_editar_precio(p),
        } for p in found]}, headers=[("Cache-Control", "no-store")])
