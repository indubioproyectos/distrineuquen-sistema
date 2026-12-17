"""19.0.1.129.34 («Etapa 3b», part 2), behind distri_pedido.ui_v2 (OFF by
default: with it off the three routes answer 404 and every kit link still
opens the Odoo form, as in 129.33).

The order, the invoice and the customer as screens of the kit, so the daily
roles (administración, cajero, depósito, vendedor) look them up without the
Odoo form:

    /pedidos/<id>    a sale order: customer, state (the «Mis ventas» chips:
                     confirmation, packing, delivery, payment), lines, its
                     deliveries, its route stops and its invoices
    /facturas/<id>   a customer invoice or credit note: header, lines, the
                     payments already reconciled with it and its balance
    /clientes/<id>   a customer: contact data, price list, balance (the
                     /cuentas statement), recent orders and open invoices

Read-only. Nothing here writes: no route creates, edits or deletes an
account move, a payment or a reconciliation (not even the invoice PDF, whose
print saves an attachment on the move: it stays in «Ver en el sistema», the Odoo form). The
actions each screen offers are links to the kit screens that already do them
(«Asignar cliente», «Retener», «Entregar en depósito», «Cobrar», «Estado de
cuenta») or the same form post as /revisar («Liberar»); each of those checks
its own permissions again.

Who sees what: exactly what the backend gives the user. The record is read
with the user's own environment and `check_access("read")` (ACLs and record
rules: an external seller only his customers, an internal seller his
portfolio and his orders, administración and gerencia everything), plus
res.users._distri_may_reach_customer for the customer (the kit's one check of
the external seller) and, since 19.0.1.129.39, _distri_may_reach_record for
an order or invoice (the standard «Personal Orders/Invoices» rules let any
seller read the ones without salesperson, e.g. AgilPedido's: a seller only
reaches his own and his customers'). A record the user cannot read answers 404, the same as
one that does not exist. The screens are for the daily roles (vendedor,
administración, gerencia, Sistemas); a packer or driver without them gets 403.
Related records (the invoice's payments, the order's pickings and stops) are
read with sudo only after that check, as the backend form shows them. «Ver en
el sistema» (the Odoo form; #86 keeps «Odoo» out of visible text) is offered to administración (gerencia implies it) and Sistemas.
"""
from urllib.parse import quote, urlencode

from werkzeug.exceptions import Forbidden, NotFound

from odoo import fields, http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from ..models.agilpedido_wa import cantidad_texto
from ..models.reparto import _money
from ..models.venta_flexible_texto import rotular
from .kit import HOME, SCREEN_PARENTS, kit_context, page_nav, route_matches, ui_v2_on
from .rendiciones import can_open as sees_routes
from .tablero import wants_tablero

DAILY_GROUPS = ("distri_pedido.grupo_vendedor", "distri_pedido.grupo_administracion",
                "base.group_system")
ODOO_GROUPS = ("distri_pedido.grupo_administracion", "base.group_system")
# the screen of each kind of record (SCREEN_PARENTS keys)
SCREENS = {"pedido": "/pedidos/<id>", "factura": "/facturas/<id>", "cliente": "/clientes/<id>"}
ODOO_FORMS = {"pedido": "/odoo/sale.order/%s", "factura": "/odoo/account.move/%s",
              "cliente": "/odoo/res.partner/%s"}
INVOICE_TYPES = ("out_invoice", "out_refund")
MOVE_STATE = {"draft": ("Borrador", "neutral"), "posted": ("Emitida", "ok"),
              "cancel": ("Anulada", "neutral")}
PAYMENT_STATE = {
    "not_paid": ("Sin pagar", "err"),
    "partial": ("Pago parcial", "warn"),
    "in_payment": ("Pagada", "ok"),
    "paid": ("Pagada", "ok"),
    "reversed": ("Revertida", "neutral"),
    "blocked": ("Bloqueada", "neutral"),
    "invoicing_legacy": ("Sistema anterior", "neutral"),
}


def estado_pago(move, default_kind=""):
    """(label, kind) of a posted invoice's payment state; what applied
    credit paid says so (19.0.1.129.121, models/saldo_a_favor.py)."""
    label, kind = PAYMENT_STATE.get(move.payment_state, ("", default_kind))
    if move.move_type == "out_invoice" and move.payment_state in ("paid", "in_payment", "partial"):
        label = move._distri_con_saldo_a_favor(label)
    return label, kind


PICKING_STATE = {"draft": "Borrador", "waiting": "Esperando", "confirmed": "Esperando",
                 "assigned": "Listo para salir", "done": "Hecho", "cancel": "Cancelado"}
RECENT_ORDERS = 10
# 19.0.1.129.109: «Ver todas sus ventas» on the customer sheet (?todas=1);
# the older ones were reachable nowhere in the app (nor «Anular venta»)
ALL_ORDERS = 500
OPEN_INVOICES = 20
# 19.0.1.129.35: /pedidos/<id>?hecho=… after «Aprobar» or «Anular venta»
HECHO = {
    "aprobado": "Listo: quedó confirmado como orden de venta.",
    "anulada": "Listo: la venta quedó anulada.",
    # 19.0.1.129.68: after «Volver a borrador» → «Confirmar»
    "editada": "Listo: la venta quedó editada.",
    # 19.0.1.129.102: the difference of a paid sale edited down
    "devuelto": "Listo: la devolución quedó como salida de tu caja.",
    "a_favor": "Listo: la diferencia quedó a favor del cliente.",
    # 19.0.1.129.80: «Pausar» / «Liberar» on the order screen
    "pausado": "Listo: el pedido quedó pausado. No se arma hasta que lo liberes.",
    "liberado": "Listo: el pedido sigue el circuito normal.",
}


def may_use(user):
    """The daily roles: vendedor, administración (gerencia implies it) and
    Sistemas. Customers, packers and drivers do not use these screens."""
    return bool(user) and not user.share and not user._is_public() and any(
        user.has_group(g) for g in DAILY_GROUPS)


def sees_odoo(user):
    """«Ver en Odoo»: administración (gerencia implies it) and Sistemas."""
    return bool(user) and not user.share and any(user.has_group(g) for g in ODOO_GROUPS)


def agregar_url(order, mostrador=False):
    """129.49 hotfix «Agregar a este cliente»: /nueva-venta?cliente=<id>
    (and &salida=mostrador after a counter sale, or from the counter's
    depot delivery: `mostrador`) for a confirmed order of a
    real customer, when this user may use «Nueva venta» and sell to him;
    "" otherwise. The extra goods become a new order with its own invoice."""
    from ..models import nueva_venta as nv
    from .nueva_venta import NuevaVenta
    env = request.env
    user = env.user
    o = order.sudo()
    if not nv.nueva_venta_on(env) or not nv.puede_nueva_venta(user) or o.state != "sale":
        return ""
    partner = o.partner_id
    if not partner or partner.distri_generic_partner:
        return ""
    cliente, error = NuevaVenta()._cliente(str(partner.id))
    if error or not cliente:
        return ""
    url = "/nueva-venta?cliente=%s" % cliente.id
    if (mostrador or o.distri_wa_state == "counter") and nv.MOSTRADOR in nv.salidas_de(user):
        url += "&salida=%s" % nv.MOSTRADOR
    return url


def ficha_url(kind, record_id, desde=""):
    """The kit screen of a record; `desde` (a path of one of its declared
    parents) is where «Volver» goes."""
    url = SCREENS[kind].replace("<id>", str(int(record_id)))
    return url + ("?desde=%s" % quote(desde, safe="/") if desde else "")


def record_link(env, kind, record_id, desde="", fallback=None):
    """19.0.1.129.34: where a kit link to a record goes: its kit screen with
    ui_v2 on, else `fallback` (the Odoo form, as before)."""
    if ui_v2_on(env):
        return ficha_url(kind, record_id, desde)
    return fallback if fallback is not None else ODOO_FORMS[kind] % int(record_id)


def _home(user):
    return "/tablero" if wants_tablero(user) else (user._distri_landing() or "/tablero")


def _parent(kind, desde):
    """The declared parent `desde` names (SCREEN_PARENTS), else Inicio."""
    path = (desde or "").split("?", 1)[0].split("#", 1)[0]
    if path.startswith("/") and not path.startswith("//"):
        for pattern in SCREEN_PARENTS[SCREENS[kind]]:
            if pattern != HOME and route_matches(pattern, path):
                return path
    return ""


def _readable(records):
    """The records (in the user's environment) the user may read."""
    try:
        return records._filtered_access("read")
    except AccessError:
        return records.browse()


def _date(value):
    """«25/11/2026» for a date (or an ISO date string, as some JSON fields
    of Odoo carry it)."""
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = fields.Date.to_date(value[:10])
        except ValueError:
            return value
    return value.strftime("%d/%m/%Y")


def _when(value):
    from .revisar import cuando
    return cuando(value)


def _label(record, field):
    return dict(record._fields[field]._description_selection(record.env)).get(record[field], "")


class Fichas(http.Controller):

    # ------------------------------------------------------------ helpers

    def _check(self):
        env = request.env
        if not ui_v2_on(env):
            raise NotFound()
        if not may_use(env.user):
            raise Forbidden()
        return env.user

    def _get(self, model, record_id):
        """The record in the user's environment, when he may read it (the
        backend's rules); 404 otherwise, as if it did not exist."""
        record = request.env[model].browse(int(record_id)).exists()
        if not record:
            raise NotFound()
        try:
            record.check_access("read")
        except AccessError:
            raise NotFound() from None
        # 19.0.1.129.39: the backend's «Personal Orders/Invoices» rules let a
        # seller read every order or invoice without salesperson; a seller
        # still reaches only his own or his customers' (the page reads the
        # rest with sudo, so this check comes before any of it)
        if model in ("sale.order", "account.move") and not self._may_reach_record(record):
            raise NotFound()
        return record

    def _may_reach_record(self, record):
        return request.env.user._distri_may_reach_record(record)

    def _may_reach(self, partner):
        return request.env.user._distri_may_reach_customer(partner)

    def _customer_link(self, partner, desde=""):
        """The customer's screen, when the user may open it."""
        commercial = partner.sudo().commercial_partner_id
        if not commercial or commercial.distri_generic_partner:
            return ""
        mine = request.env["res.partner"].browse(commercial.id)
        if not _readable(mine) or not self._may_reach(commercial):
            return ""
        return ficha_url("cliente", commercial.id, desde)

    def _account_link(self, commercial):
        """/cuentas on that customer, when the accounts app shows it to the
        user (models/cuentas_app.py, the same rule as the app)."""
        if not commercial or commercial.distri_generic_partner:
            return ""
        App = request.env["distri.account.app"]
        try:
            allowed = App._app_allowed(commercial.sudo())
        except AccessError:
            return ""
        return "/cuentas#cuenta/%s" % commercial.id if allowed else ""

    def _collect_link(self, commercial):
        from ..models.cobrar import can_collect
        if not commercial or commercial.distri_generic_partner:
            return ""
        if not can_collect(request.env.user) or not self._may_reach(commercial):
            return ""
        return "/cobro?cliente=%s" % commercial.id

    def _upload_link(self, partner):
        """19.0.1.129.37 (verificacion_v2): «Subir comprobantes» of this
        customer, several at once (controllers/comprobantes.py)."""
        from ..models.comprobante_subir import can_upload
        from ..models.verificacion import verificacion_on
        env = request.env
        if partner.distri_generic_partner or not (verificacion_on(env) and can_upload(env.user)):
            return ""
        return "/comprobantes?cliente_id=%s" % partner.commercial_partner_id.id

    def _render(self, template, kind, record, desde, values, status=200):
        user = request.env.user
        home = _home(user)
        parent = _parent(kind, desde) or home
        base = {
            "dn": kit_context("deposito.css", "fichas.css"),
            "user": user,
            "volver": parent,
            "parent": parent,
            "nav": page_nav(request.env, ""),
            "odoo_url": ODOO_FORMS[kind] % record.id if sees_odoo(user) else "",
            "csrf_token": request.csrf_token(),
            "barra": None,
            # 19.0.1.129.78: «Comprobante» with venta_flexible ON
            "rotular": lambda texto: rotular(request.env, texto),
            "ok": "",
            "error": "",
        }
        base.update(values)
        html = request.env["ir.qweb"]._render(template, base)
        return request.make_response(html, status=status, headers=[
            ("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")])

    # ------------------------------------------------------------ /pedidos/<id>

    def _order_actions(self, order, commercial):
        """Links to the kit screens that already act on an order, each one
        only when that screen would let this user do it."""
        from ..models.asignar_cliente import puede_asignar
        from ..models.revisar import puede_revisar
        from .deposito import deliverable_domain, is_depot
        env = request.env
        user = env.user
        o = order.sudo()
        vivo = o.state != "cancel"
        generic = not o.partner_id or o.partner_id.distri_generic_partner
        acts, liberar = [], ""
        # 19.0.1.129.101: with the header (venta_flexible) «Cobrar»,
        # «Imprimir» and the depot delivery are up there
        from ..models.venta_flexible import venta_flexible_on
        barra = venta_flexible_on(env)
        if puede_revisar(env):
            if vivo and generic and o.partner_id and puede_asignar(env):
                acts.append({"label": "Asignar cliente", "icon": "user", "kind": "outline",
                             "url": "/revisar/%s/asignar" % o.id})
            # 19.0.1.129.80: «Retener» is «Pausar» here, a form on this
            # screen (pausa_url), for any live order, not only today's
            if o.distri_retenido:
                liberar = "/revisar/%s/liberar" % o.id
            if o.distri_revisar_wa_url:
                acts.append({"label": "Abrir chat", "icon": "chat", "kind": "ghost",
                             "url": o.distri_revisar_wa_url, "blank": True})
        if not barra and is_depot(user) and env["sale.order"].sudo().search_count(
                deliverable_domain() + [("id", "=", o.id)], limit=1):
            acts.append({"label": "Entregar en depósito", "icon": "store", "kind": "",
                         "url": "/deposito/entrega/%s" % o.id})
        if vivo and o.state == "sale" and not barra:
            cobro = self._collect_link(commercial)
            if cobro:
                acts.append({"label": "Cobrar", "icon": "cash", "kind": "ghost", "url": cobro})
        cuenta = self._account_link(commercial)
        if cuenta:
            acts.append({"label": "Estado de cuenta", "icon": "chart", "kind": "ghost",
                         "url": cuenta})
        # 19.0.1.129.59.1 (#13): the order's remito, for who may print it
        # (models/hoja_ruta.py _distri_check_remito_access)
        if o.state == "sale" and not barra and order._distri_may_print_remito():
            acts.append({"label": "Remito PDF", "icon": "doc", "kind": "ghost", "blank": True,
                         "url": "/report/pdf/distri_pedido.remito_pedido_documento/%s" % o.id})
        return acts, liberar

    def _despacho_visible(self):
        menu = request.env.ref("distri_pedido.menu_reparto_despacho", raise_if_not_found=False)
        return bool(menu and menu.id in request.env["ir.ui.menu"]._visible_menu_ids())

    @http.route("/pedidos/<int:order_id>", type="http", auth="user", methods=["GET"],
                sitemap=False)
    def pedido(self, order_id, desde="", hecho="", **kw):
        # 19.0.1.129.35: the result of «Aprobar» / «Anular venta» (a fixed
        # text per key: nothing of the URL is shown)
        return self._pedido_page(order_id, desde, ok=HECHO.get(hecho, ""))

    @http.route("/pedidos/<int:order_id>/imprimir/<string:doc>", type="http", auth="user",
                methods=["GET"], sitemap=False)
    def imprimir(self, order_id, doc, **kw):
        """19.0.1.129.101: «Imprimir» of the header, by state: the quotation
        («presupuesto») or the order («pedido») with Odoo's own report, the
        remito (who may print it: models/hoja_ruta.py
        _distri_check_remito_access) and the posted voucher («comprobante»,
        for who may read it), each as a PDF. 404 for an order the user
        cannot read or reach, or a document the sale does not have in this
        state; 403 for a remito he may not print."""
        from .barra_venta import comprobante_de
        self._check()
        order = self._get("sale.order", order_id)
        o = order.sudo()
        Report = request.env["ir.actions.report"]
        if doc in ("presupuesto", "pedido"):
            if (o.state in ("draft", "sent")) != (doc == "presupuesto") or o.state == "cancel":
                raise NotFound()
            pdf, _kind = Report._render_qweb_pdf("sale.action_report_saleorder", order.ids)
            name = "%s %s" % ("Presupuesto" if doc == "presupuesto" else "Pedido", o.name)
        elif doc == "remito":
            # only a packed order has its remito (controllers/barra_venta.py documentos)
            if o.state != "sale" or o.distri_armado != "armado":
                raise NotFound()
            try:
                order._distri_check_remito_access()
            except AccessError as exc:
                raise Forbidden(exc.args[0] if exc.args else None) from None
            pdf, _kind = Report._render_qweb_pdf("distri_pedido.report_remito_pedido", order.ids)
            name = "Remito %s" % (o._distri_remitos_texto() or o.name)
        elif doc == "comprobante":
            move = comprobante_de(order)
            if o.state != "sale" or not move:
                raise NotFound()
            # sudo: `move` is a voucher the user may read; the report also
            # stores its PDF on the voucher
            pdf, _kind = Report.sudo()._render_qweb_pdf("account.account_invoices", move.ids)
            name = "Comprobante %s" % (move.name or o.name)
        else:
            raise NotFound()
        filename = "%s.pdf" % name.replace("/", "-")
        return request.make_response(pdf, headers=[
            ("Content-Type", "application/pdf"), ("Content-Length", str(len(pdf))),
            ("Content-Disposition", http.content_disposition(filename, "inline")),
            ("Cache-Control", "no-store")])

    @http.route("/pedidos/<int:order_id>/pausar", type="http", auth="user", methods=["POST"],
                sitemap=False)
    def pausar(self, order_id, motivo="", **kw):
        """19.0.1.129.80: «Pausar» (administración, gerencia): the hold of
        «Pedidos para revisar» (models/revisar.py distri_retener) from the
        order screen. A paused order nobody took leaves the packer's queue
        until «Liberar»."""
        from ..models.revisar import puede_revisar
        self._check()
        order = self._get("sale.order", order_id)
        if not puede_revisar(request.env):
            raise Forbidden()
        try:
            with request.env.cr.savepoint():
                order.distri_retener(motivo)
        except (UserError, AccessError) as exc:
            return self._pedido_page(order.id, error=exc.args[0] if exc.args else str(exc),
                                     status=400)
        return request.redirect("/pedidos/%s?hecho=pausado" % order.id, 303)

    def _pedido_page(self, order_id, desde="", ok="", error="", status=200, wa=None):
        from ..models.lista_oculta import ve_lista_oculta
        from ..models.mis_ventas import fila
        from ..models.origen_precio import agrupar_por_origen
        self._check()
        order = self._get("sale.order", order_id)
        o = order.sudo()
        here = "/pedidos/%s" % o.id
        row = fila(o)
        commercial = o.partner_id.commercial_partner_id
        generic = not o.partner_id or o.partner_id.distri_generic_partner
        ve_listas = ve_lista_oculta(request.env.user)
        lines = []
        for line in o.order_line:
            if line.display_type:
                lines.append({"section": line.name or ""})
                continue
            uom = line.product_uom_id
            lines.append({
                "section": "",
                "name": line.product_id.display_name or line.name or "",
                "q": cantidad_texto(line.product_uom_qty),
                "unidad": uom.name if uom else "",
                "precio": _money(line.price_unit),
                "sub": _money(line.price_subtotal),
                "falta": cantidad_texto(line.distri_faltante) if line.distri_faltante > 0 else "",
                "monto": line.price_subtotal,
                "origen": line._distri_origen() if ve_listas else False,
            })
        # 19.0.1.129.71: a sale of more than one price list, grouped by it,
        # only for who sees the hidden lists (gerencia, administración, sistemas)
        grupos = ve_listas and all(not l["section"] for l in lines) and agrupar_por_origen(
            lines, monto=lambda l: l["monto"])
        invoices = _readable(request.env["account.move"].browse(o.invoice_ids.ids))
        facturas = [{
            "name": m.name or "Borrador",
            "date": _date(m.invoice_date),
            "state": (estado_pago(m) if m.state == "posted"
                      else MOVE_STATE.get(m.state, ("", ""))),
            "type": m._distri_tipo(),  # 19.0.1.129.78
            "total": _money(m.amount_total),
            "saldo": _money(m.amount_residual) if m.state == "posted" else "",
            "url": ficha_url("factura", m.id, here),
        } for m in invoices.sudo()]
        entregas = [{
            "name": p.name,
            "state": PICKING_STATE.get(p.state, p.state),
            "date": _date(p.date_done or p.scheduled_date),
        } for p in o.picking_ids]
        despacho = self._despacho_visible()
        # 19.0.1.129.74 (owner: «unidades estancas»): a route that left opens
        # its visits on «Rendiciones» (controllers/rendiciones_v2.py) for who
        # sees them; one still loading, the load control as before
        settle = sees_routes(request.env)

        def route_url(route):
            if settle and route.kind == "route" and route.state != "draft":
                return "/rendiciones/ruta/%s" % route.id
            return "/despacho#ruta/%s" % route.id if despacho else ""

        rutas = [{
            "name": s.route_id.display_name,
            "date": _date(s.route_id.date),
            "driver": s.route_id.driver_id.name or "",
            "route_state": _label(s.route_id, "state"),
            "state": _label(s, "delivery_state"),
            "url": route_url(s.route_id),
        } for s in o.distri_stop_ids.sorted(lambda s: (s.route_id.date or s.create_date.date(),
                                                         s.id), reverse=True)]
        acts, liberar = self._order_actions(order, commercial)
        from ..models.deuda_alerta import deuda_alerta, ve_deuda
        from ..models.revisar import MOTIVO_MAX, puede_revisar
        from .revisar import cuando as cuando_corto
        pausa_url = ("/pedidos/%s/pausar" % o.id if puede_revisar(request.env)
                     and o.state != "cancel" and not o.distri_retenido else "")
        aprobar = self._aprobar(order)
        if aprobar and wa and any(wa):
            # 129.49 hotfix: a refused «Aprobar» keeps what was typed
            aprobar.update(area=wa[0], numero=wa[1])
        return self._render("distri_pedido.ficha_pedido", "pedido", o, desde, {
            "o": o,
            "row": row,
            "cliente": row["cliente"],
            "cliente_url": "" if generic else self._customer_link(o.partner_id, ""),
            "generic": bool(generic),
            "vendedor": row["vendedor"],
            "cuando": _when(o.date_order),
            "codigo": o.distri_wa_code or "",
            "lista": o.pricelist_id.name or "",
            "nota": (o.distri_retenido_motivo or "") if o.distri_retenido else "",
            # 19.0.1.129.80: «Pausado» with who, when and why; «Pausar»
            "pausado": {
                "quien": o.distri_retenido_por_id.name or "Automático",
                "cuando": cuando_corto(o.distri_retenido_el),
                "motivo": o.distri_retenido_motivo or "",
            } if o.distri_retenido else None,
            "pausa_url": pausa_url,
            "motivo_max": MOTIVO_MAX,
            # 19.0.1.129.80: the «sirena roja» (models/deuda_alerta.py)
            "deuda": (deuda_alerta(request.env, o.partner_id)
                      if not generic and ve_deuda(request.env.user) else None),
            "total": _money(o.amount_total),
            "lines": lines,
            "grupos": [dict(g, subtotal=_money(g["subtotal"])) for g in grupos or ()],
            "facturas": facturas,
            "entregas": entregas,
            "rutas": rutas,
            "acts": acts,
            "liberar": liberar,
            "presupuesto": o.state in ("draft", "sent"),
            # 19.0.1.129.35 (distri_pedido.nueva_venta): «Aprobar» and
            # «Anular venta» (controllers/anular_venta.py)
            "aprobar": aprobar,
            "anular_url": self._anular_url(order),
            # 19.0.1.129.68 (venta_flexible): the control bar at the top
            "barra": self._barra(order),
            # 129.49 hotfix: «Agregar a este cliente» (a new sale, a new invoice)
            "agregar_url": self._agregar_url(order),
            "anulada": (o.distri_anulada_motivo or "") if o.state == "cancel" else "",
            # 19.0.1.129.102 (owner): a paid sale edited down: «Devolver en
            # efectivo» / «Dejar a favor del cliente», never silently
            "diferencia": self._diferencia(order),
            "ok": ok,
            "error": error,
        }, status=status)

    def _diferencia(self, order):
        """What the order screen offers for the difference in favour of the
        customer nobody decided about yet (models/devolucion_diferencia.py),
        for who may resolve it; None otherwise."""
        from ..models.venta_flexible import puede_editar_ventas
        if not puede_editar_ventas(request.env.user):
            return None
        importe = order._distri_diferencia_pendiente()
        if importe <= 0.005:
            return None
        return {"importe": _money(importe), "url": "/pedidos/%s/diferencia" % order.id,
                "cliente": order.sudo().partner_id.commercial_partner_id.name or ""}

    @http.route("/pedidos/<int:order_id>/diferencia", type="http", auth="user", methods=["POST"],
                sitemap=False)
    def diferencia(self, order_id, modo="", **kw):
        """19.0.1.129.102: «Devolver $ X en efectivo» (modo=efectivo) or
        «Dejar a favor del cliente» (modo=a_favor)."""
        self._check()
        order = self._get("sale.order", order_id)
        try:
            with request.env.cr.savepoint():
                order.distri_resolver_diferencia(modo)
        except (UserError, AccessError) as exc:
            return self._pedido_page(order.id, error=exc.args[0] if exc.args else str(exc),
                                     status=403 if isinstance(exc, AccessError) else 400)
        return request.redirect("/pedidos/%s?hecho=%s" % (
            order.id, "devuelto" if modo == "efectivo" else "a_favor"), 303)

    def _aprobar(self, order):
        """«Aprobar» on a quotation, for whoever may confirm it in the
        backend (write access on it: the same ACLs and record rules), with
        the WhatsApp question when the confirmation would ask it."""
        from ..models.nueva_venta import nueva_venta_on
        o = order.sudo()
        if not nueva_venta_on(request.env) or o.state not in ("draft", "sent"):
            return None
        # 19.0.1.129.102: a draft is confirmed from «Nueva venta» itself
        if o.distri_borrador:
            return None
        if not self._may_reach_record(order):
            return None
        try:
            order.check_access("write")
        except AccessError:
            return None
        pide = order._distri_kit_pide_whatsapp()
        requerido = request.env["distri.pedido.whatsapp.settings"].requires_whatsapp()
        area = numero = ""
        if pide:
            from ..models.ar_phone import ar_national, split_ar_national
            for value in (o.partner_id.phone, o.partner_id.commercial_partner_id.phone):
                national = ar_national(value)
                if national:
                    area, numero = split_ar_national(national)
                    break
        return {"url": "/pedidos/%s/aprobar" % o.id, "bloqueo": order._distri_kit_bloqueo_aprobar(),
                "pide_wa": pide, "sin_wa": pide and not requerido, "area": area,
                "numero": numero}

    def _agregar_url(self, order):
        """129.49 hotfix «Agregar a este cliente»: «Nueva venta» with the
        customer of this confirmed order already picked, for whoever may use
        it; a counter sale suggests «Mostrador» again. What is added is a
        new order with its own invoice: a confirmed order and its invoice
        are never edited (models/bloqueo_factura.py)."""
        return agregar_url(order)

    def _barra(self, order, desde=""):
        from .editar_venta import barra
        return barra(order, desde)

    def _anular_url(self, order):
        from ..models.anular_venta import puede_anular
        from ..models.nueva_venta import nueva_venta_on
        if (nueva_venta_on(request.env) and puede_anular(request.env.user)
                and order.sudo().state != "cancel"):
            return "/pedidos/%s/anular" % order.id
        return ""

    # ------------------------------------------------------------ /facturas/<id>

    @http.route("/facturas/<int:move_id>", type="http", auth="user", methods=["GET"],
                sitemap=False)
    def factura(self, move_id, desde="", **kw):
        from ..models.lista_oculta import ve_lista_oculta
        from ..models.origen_precio import lineas_de_factura
        self._check()
        move = self._get("account.move", move_id)
        m = move.sudo()
        if m.move_type not in INVOICE_TYPES:
            raise NotFound()
        here = "/facturas/%s" % m.id
        commercial = m.partner_id.commercial_partner_id
        if m.state == "posted":
            estado, estado_kind = estado_pago(m, "neutral")
        else:
            estado, estado_kind = MOVE_STATE.get(m.state, ("", "neutral"))
        # 19.0.1.129.73: the lines (and, for gerencia / administración /
        # sistemas, the price-list groups) shared with «Cuentas»
        lines, grupos = lineas_de_factura(m, ve_lista_oculta(request.env.user))
        widget = m.invoice_payments_widget or {}
        # 19.0.1.129.121: applied credit is no new payment
        credito = set(m._distri_partials_saldo_a_favor().ids)
        pagos = [{
            "date": _date(p.get("date")),
            "name": p.get("ref") or p.get("name") or "",
            "journal": " · ".join(x for x in (
                "Saldo a favor" if p.get("partial_id") in credito else "",
                p.get("journal_name") or "") if x),
            "amount": _money(p.get("amount")),
        } for p in (widget.get("content") or []) if isinstance(p, dict)]
        orders = _readable(request.env["sale.order"].browse(
            m.line_ids.sale_line_ids.order_id.ids))
        pedidos = [{"name": o.name, "url": ficha_url("pedido", o.id, here),
                    "total": _money(o.amount_total)} for o in orders.sudo()]
        acts = []
        if m.state == "posted" and m.move_type == "out_invoice" and m.amount_residual > 0.005:
            cobro = self._collect_link(commercial)
            if cobro:
                acts.append({"label": "Cobrar", "icon": "cash", "kind": "", "url": cobro})
        cuenta = self._account_link(commercial)
        if cuenta:
            acts.append({"label": "Estado de cuenta", "icon": "chart", "kind": "ghost",
                         "url": cuenta})
        return self._render("distri_pedido.ficha_factura", "factura", m, desde, {
            "m": m,
            "tipo": m._distri_tipo(),  # 19.0.1.129.78
            "estado": estado,
            "estado_kind": estado_kind,
            "cliente": commercial.name or m.partner_id.name or "",
            "cliente_url": self._customer_link(m.partner_id, ""),
            "fecha": _date(m.invoice_date),
            "vence": _date(m.invoice_date_due),
            "total": _money(m.amount_total),
            "saldo": _money(m.amount_residual),
            "posted": m.state == "posted",
            "lines": lines,
            "grupos": grupos,
            "pagos": pagos,
            "pedidos": pedidos,
            "acts": acts,
            # 19.0.1.129.68: the control bar of its sale («Volver a borrador»)
            "barra": self._barra(orders, here) if len(orders) == 1 else None,
        })

    # ------------------------------------------------------------ /clientes/<id>

    def _balance(self, commercial):
        """The balance /cuentas shows (the account statement), only when the
        accounts app shows this customer to the user."""
        if not self._account_link(commercial):
            return None
        rows = commercial.sudo()._distri_statement_rows()
        return rows[-1]["balance"] if rows else 0.0

    @http.route("/clientes/<int:partner_id>", type="http", auth="user", methods=["GET"],
                sitemap=False)
    def cliente(self, partner_id, desde="", hecho="", todas="", **kw):
        self._check()
        partner = self._get("res.partner", partner_id)
        commercial = partner.sudo().commercial_partner_id
        if commercial.id != partner.id:
            return request.redirect(ficha_url("cliente", commercial.id, desde), 303)
        if not self._may_reach(commercial):
            raise NotFound()
        here = "/clientes/%s" % commercial.id
        p = commercial.sudo()
        env = request.env
        todas = bool(todas)
        orders_domain = [("partner_id", "child_of", p.id), ("distri_borrador", "=", False)]
        try:
            orders = env["sale.order"].search(
                orders_domain, order="date_order desc, id desc",
                limit=ALL_ORDERS if todas else RECENT_ORDERS)
            # the same access as the list: only the orders the user may see
            orders_n = env["sale.order"].search_count(orders_domain)
        except AccessError:
            orders, orders_n = env["sale.order"].browse(), 0
        pedidos = []
        if orders:
            from ..models.mis_ventas import fila
            for o in orders.sudo():
                row = fila(o)
                pedidos.append({"name": o.name, "cuando": _when(o.date_order),
                                "total": row["amount"], "estado": row["estado"],
                                "estado_kind": row["estado_kind"],
                                "pago": row["pago"], "pago_kind": row["pago_kind"],
                                "url": ficha_url("pedido", o.id, here)})
        try:
            invoices = env["account.move"].search([
                ("partner_id", "child_of", p.id), ("move_type", "in", INVOICE_TYPES),
                ("state", "=", "posted"), ("payment_state", "in", ("not_paid", "partial"))],
                order="invoice_date, id", limit=OPEN_INVOICES)
        except AccessError:
            invoices = env["account.move"].browse()
        facturas = [{
            "name": m.name,
            "date": _date(m.invoice_date),
            "vence": _date(m.invoice_date_due),
            "type": m._distri_tipo(),  # 19.0.1.129.78
            "saldo": _money(m.amount_residual),
            "url": ficha_url("factura", m.id, here),
        } for m in invoices.sudo()]
        balance = self._balance(p)
        acts = []
        cobro = self._collect_link(p)
        if cobro:
            acts.append({"label": "Cobrar", "icon": "cash", "kind": "", "url": cobro})
        cuenta = self._account_link(p)
        if cuenta:
            acts.append({"label": "Estado de cuenta", "icon": "chart", "kind": "ghost",
                         "url": cuenta})
        subir = self._upload_link(p)
        if subir:
            acts.append({"label": "Subir comprobantes", "icon": "receipt", "kind": "ghost",
                         "url": subir})
        street = ", ".join(x for x in (p.street, p.street2) if x)
        town = ", ".join(x for x in (p.city, p.state_id.name) if x)
        values = {
            "p": p,
            "datos": [(k, v) for k, v in (
                ("CUIT", p.vat or ""),
                ("Código", p.ref or ""),
                ("WhatsApp", p.distri_whatsapp or ""),
                ("Teléfono", p.phone or ""),
                ("Domicilio", " · ".join(x for x in (street, town) if x)),
                ("Lista de precios", p.property_product_pricelist.name or ""),
                ("Vendedor", p.user_id.name or ""),
                ("Etiquetas", ", ".join(p.category_id.mapped("name"))),
            ) if v],
            "saldo": _money(balance) if balance is not None else "",
            "saldo_kind": ("err" if (balance or 0) > 0.005 else "ok") if balance is not None else "",
            "pedidos": pedidos,
            "pedidos_todas": todas,
            "pedidos_n": orders_n,
            "pedidos_mas_url": "%s?%s" % (here, urlencode(dict(
                {"todas": 1}, **({"desde": desde} if desde else {}))))
            if not todas and orders_n > len(pedidos) else "",
            "pedidos_menos_url": ficha_url("cliente", p.id, desde) if todas else "",
            "facturas": facturas,
            "acts": acts,
        }
        values.update(self._contacto_values(partner, p, hecho))
        return self._render("distri_pedido.ficha_cliente", "cliente", p, desde, values)

    def _contacto_values(self, partner, p, hecho):
        """19.0.1.129.41 («Contactos», controllers/contactos.py): «Editar»
        for whoever may change something (models/contactos.py modo_edicion),
        the delivery data, and «Confirmar» / «Unir con…» on a customer «a
        confirmar» for administración and gerencia."""
        from ..models.cliente_provisorio import can_confirm
        from ..models.contactos import modo_edicion
        from .contactos import HECHO as HECHO_CONTACTO
        env = request.env
        modo = modo_edicion(env, partner)
        entrega = [(k, v) for k, v in (
            ("Recibe", (p.distri_delivery_text or "").replace("Recibe ", "", 1)),
            ("Para el repartidor", p.distri_driver_note or ""),
            ("Email", p.email or ""),
        ) if v]
        provisorio = None
        if p.distri_cliente_provisorio:
            confirma = can_confirm(env)
            provisorio = {
                "quien": p.distri_provisorio_user_id.name or "",
                "cuando": _date(p.distri_provisorio_fecha),
                "nota": p.distri_provisorio_nota or "",
                "confirmar": "/clientes/%s/confirmar" % p.id if confirma else "",
                "unir": "/clientes/%s/unir" % p.id if confirma else "",
            }
        return {
            "editar_url": "/clientes/%s/editar" % p.id if modo else "",
            "editar_parcial": modo == "vendedor",
            "entrega": entrega,
            # 19.0.1.129.105: one row «Ubicación confirmada · Ver en el mapa ·
            # Cómo llegar» from the one resolver (models/ubicacion.py)
            "ubicacion": p._distri_location_card(),
            # 19.0.1.129.123: «Abrir enlace de Google Maps» and the notice of
            # a location Google found by address
            "enlace_mapa": p._distri_maps_link_card(),
            "archivado": not p.active,
            "provisorio": provisorio,
            "ok": HECHO_CONTACTO.get(hecho, ""),
        }
