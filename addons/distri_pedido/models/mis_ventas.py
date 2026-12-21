"""«Mis ventas» (19.0.1.129.18, pendiente 78): each seller looks up the orders
he loaded and how they go. Read only: nothing here writes.

The page (controllers/mis_ventas.py, views/mis_ventas_app.xml) shows the
orders whose salesperson (sale.order.user_id) is the current user; Gerencia
sees everyone's and can pick a seller. The access is decided here, on the
server, from the user's groups: the request never chooses whose orders it
gets unless the user is Gerencia.

Each order shows what already exists in the module, nothing new is stored:
- status: the order state (sin confirmar / confirmado / cancelado) and
  «Retenido» (models/revisar.py);
- armado: sale.order.distri_armado (models/armado.py) and the shortages the
  packer wrote down (sale.order.line.distri_faltante);
- delivery: sale.order.distri_delivery_state (models/reparto_cliente.py,
  the last visit of a route or of the depot) and «Retira en el depósito»;
- payment: the payment state of its posted customer invoices (the cobros
  reconcile the payments with them, oldest first).
"""
from datetime import datetime, time, timedelta

from odoo.fields import Domain

from .reparto import _money
from .semaforo import AR_TZ, UTC

VENDEDOR_GROUP = "distri_pedido.grupo_vendedor"
GERENCIA_GROUP = "distri_pedido.grupo_gerencia"
# 19.0.1.129.101 (owner): «Ventas: ver todas», implied by administración (so
# gerencia): every sale and the «Vendedor» select
TODAS_GROUP = "distri_pedido.grupo_ventas_todas"

# 19.0.1.129.133: the cards of one page; every order of the period is reachable
# page by page (`pagina`), the totals count all of them (129.132)
LIMIT = 100
# 19.0.1.129.109: «Mes pasado» and «Todo» (no date limit), so an older sale
# can be found (and annulled from its sheet); a search ignores the period
PERIODOS = [("hoy", "Hoy"), ("semana", "Esta semana"), ("mes", "Este mes"),
            ("mes_pasado", "Mes pasado"), ("todo", "Todo")]
DEFAULT_PERIODO = "semana"
TODO = "todo"
# 19.0.1.129.102: «Borradores», the sales still being typed in «Nueva venta»
# (models/borrador_venta.py): every one of them, whatever the period; they
# are in no other tab and in no total
BORRADORES = "borradores"
ESTADOS = [("todos", "Todos"), (BORRADORES, "Borradores"), ("sin_confirmar", "Sin confirmar"),
           ("confirmados", "Confirmados"), ("cancelados", "Cancelados")]
DEFAULT_ESTADO = "todos"
_ESTADO_DOMAIN = {
    "todos": [],
    "sin_confirmar": [("state", "in", ["draft", "sent"])],
    "confirmados": [("state", "=", "sale")],
    "cancelados": [("state", "=", "cancel")],
}
# (label, chip kind) of each part of a card
STATE_LABEL = {"draft": ("Sin confirmar", "warn"), "sent": ("Sin confirmar", "warn"),
               "sale": ("Confirmado", "ok"), "cancel": ("Cancelado", "neutral")}
ARMADO_LABEL = {"pendiente": ("Sin armar", "neutral"), "en_armado": ("En armado", "warn"),
                "armado": ("Armado", "ok")}
ENTREGA_LABEL = {
    "unassigned": ("Sin salir todavía", "neutral"),
    "on_route": ("En reparto", "warn"),
    "delivered": ("Entregado", "ok"),
    "pending": ("No se entregó: vuelve a salir", "err"),
    "dispatched": ("Despachado por encomienda", "ok"),
}
PAGO_PAID = ("paid", "in_payment", "reversed")


def ve_todas(user):
    """19.0.1.129.101: sees the sales of every seller (group «Ventas: ver
    todas»; gerencia keeps it even if the implication were removed)."""
    return not user.share and (user.has_group(TODAS_GROUP) or user.has_group(GERENCIA_GROUP))


def puede_ver_mis_ventas(user):
    """Internal sellers and Gerencia (Administración implies the seller
    group: it sees its own orders, like any seller)."""
    return not user.share and not user._is_public() and (
        user.has_group(VENDEDOR_GROUP) or ve_todas(user))


def _utc(day):
    """Naive UTC of 00:00 of `day` in Argentina."""
    return datetime.combine(day, time.min, tzinfo=AR_TZ).astimezone(UTC).replace(tzinfo=None)


def rango_periodo(periodo, now=None):
    """(start, end) naive UTC, both included, Argentine time: «hoy», «esta
    semana» (from Monday) or «este mes» (from the 1st) end now; «mes pasado»
    is the whole previous calendar month; «todo» is (None, None), no limit."""
    if periodo == TODO:
        return None, None
    now = (now or datetime.now(UTC)).astimezone(AR_TZ)
    day = now.date()
    if periodo == "mes_pasado":
        first = day.replace(day=1)
        start = (first - timedelta(days=1)).replace(day=1)
        return _utc(start), _utc(first) - timedelta(seconds=1)
    if periodo == "semana":
        day -= timedelta(days=day.weekday())
    elif periodo == "mes":
        day = day.replace(day=1)
    return _utc(day), now.astimezone(UTC).replace(tzinfo=None)


def vendedores(env):
    """The sellers Gerencia can pick: internal users of the seller group."""
    group = env.ref(VENDEDOR_GROUP)
    return env["res.users"].sudo().search(
        [("share", "=", False), ("all_group_ids", "in", group.ids)], order="name")


def _cantidad(qty):
    return ("%g" % qty).replace(".", ",")


def _cuando(moment):
    from ..controllers.revisar import cuando
    return cuando(moment)


def _cliente(order):
    if not order.partner_id or order.partner_id.distri_generic_partner:
        return order._distri_nombre_web("Sin cliente asignado")
    return order.partner_id.name or ""


def _facturas(order):
    return order.invoice_ids.filtered(
        lambda m: m.state == "posted" and m.move_type == "out_invoice")


def _importes(order):
    """(invoiced, residual) of the order's posted invoices: what the totals
    need, without the label (19.0.1.129.136: the label of «Pagado con saldo
    a favor» read every invoice's reconciliations, ~4 queries per invoice of
    the whole period)."""
    invoices = _facturas(order)
    return (sum(invoices.mapped("amount_total_signed")),
            sum(invoices.mapped("amount_residual_signed")))


def _precargar(orders):
    """19.0.1.129.136: reads in a few queries what fila() and _pago() read
    of `orders` (their invoices, receivable lines and reconciliations), so
    the cards of a page do not query order by order."""
    invoices = orders.sudo().invoice_ids.filtered(
        lambda m: m.state == "posted" and m.move_type == "out_invoice")
    invoices.mapped("amount_residual_signed")
    lines = invoices.line_ids
    lines.mapped("account_id.account_type")
    lines.matched_credit_ids.mapped("amount")
    lines.matched_credit_ids.mapped("distri_saldo_a_favor")
    orders.order_line.mapped("distri_faltante")


def _pago(order):
    """(label, kind, invoiced, residual) from the order's posted invoices."""
    invoices = _facturas(order)
    if not invoices:
        return ("Sin facturar", "neutral", 0.0, 0.0)
    invoiced, residual = _importes(order)
    states = set(invoices.mapped("payment_state"))
    # 19.0.1.129.121: what applied credit paid says so (models/saldo_a_favor.py)
    if states <= set(PAGO_PAID) or residual <= 0.005:
        return (invoices._distri_con_saldo_a_favor("Pagado", "Pagado"), "ok", invoiced, 0.0)
    if residual < invoiced - 0.005:
        return (invoices._distri_con_saldo_a_favor("Pago parcial · falta %s" % _money(residual)),
                "warn", invoiced, residual)
    return ("A cobrar", "err", invoiced, residual)


def fila(order):
    """What the card of one order shows (views/mis_ventas_app.xml)."""
    o = order.sudo()
    vivo = o.state != "cancel"
    estado, estado_kind = STATE_LABEL.get(o.state, (o.state, "neutral"))
    row = {
        "id": o.id,
        "name": o.name,
        # 19.0.1.129.102: a draft is taken up again in «Nueva venta»
        "seguir": "/nueva-venta?borrador=%s" % o.id if o.distri_borrador and o.state == "draft"
        else "",
        "cliente": _cliente(o),
        # 19.0.1.129.109: what the search box of the page matches as you
        # type, the same fields as the search of the server (buscar)
        "buscar": " ".join(x for x in (
            o.name, _cliente(o), o.partner_id.name, o.distri_nombre, o.distri_comercio,
            o.client_order_ref) if x).lower(),
        "vendedor": _vendedor_nombre(o),
        "cuando": _cuando(o.date_order),
        "amount": _money(o.amount_total),
        "amount_raw": o.amount_total if vivo else 0.0,
        "estado": estado,
        "estado_kind": estado_kind,
        "cancelado": not vivo,
        "retenido": vivo and bool(o.distri_retenido),
        "armado": "", "armado_kind": "", "faltantes": [],
        "entrega": "", "entrega_kind": "",
        "pago": "", "pago_kind": "", "facturado": 0.0, "a_cobrar": 0.0,
    }
    if row["seguir"]:
        row["estado"], row["estado_kind"] = "Borrador", "neutral"
    if not vivo:
        return row
    if o.state == "sale":
        row["armado"], row["armado_kind"] = ARMADO_LABEL.get(o.distri_armado, ("", ""))
        row["faltantes"] = ["%s × %s" % (_cantidad(line.distri_faltante), line.product_id.name)
                            for line in o.order_line if line.distri_faltante > 0]
        if o.distri_armado == "armado":
            state = o.distri_delivery_state
            if state == "unassigned" and o.distri_entrega == "retira":
                row["entrega"], row["entrega_kind"] = "Para retirar en el depósito", "neutral"
            else:
                row["entrega"], row["entrega_kind"] = ENTREGA_LABEL.get(state, ("", ""))
        row["pago"], row["pago_kind"], row["facturado"], row["a_cobrar"] = _pago(o)
    return row


def _totales(orders, rows):
    """The totals of every order of `orders` (19.0.1.129.132), not only of
    the `rows` drawn: the same sums as the cards (fila), cancelled ones
    left out; «Cobrado» and «A cobrar» are of what is already invoiced."""
    drawn = {r["id"]: r for r in rows}
    n = cancelados = 0
    importe = facturado = a_cobrar = 0.0
    for order in orders:
        row = drawn.get(order.id)
        if row is None:
            vivo = order.state != "cancel"
            amount = order.amount_total if vivo else 0.0
            invoiced = residual = 0.0
            if order.state == "sale":
                invoiced, residual = _importes(order)
        else:
            vivo = not row["cancelado"]
            amount, invoiced, residual = row["amount_raw"], row["facturado"], row["a_cobrar"]
        if not vivo:
            cancelados += 1
            continue
        n += 1
        importe += amount
        facturado += invoiced
        a_cobrar += residual
    return {
        "n": n,
        "importe": _money(importe),
        "cobrado": _money(facturado - a_cobrar),
        "a_cobrar": _money(a_cobrar),
        "cancelados": cancelados,
    }


def de_vendedor(user_id):
    """The orders of one seller: the one the customer picked in «Mi vendedor
    es» (distri.vendedor.web linked to a user) wins over the salesperson
    (user_id), which often stays the user who loaded or confirmed the order.
    Each order belongs to one seller only, so the totals never count it
    twice."""
    return (Domain("distri_vendedor_web_id.user_id", "=", user_id)
            | (Domain("user_id", "=", user_id)
               & (Domain("distri_vendedor_web_id", "=", False)
                  | Domain("distri_vendedor_web_id.user_id", "=", False))))


def _vendedor_nombre(order):
    web = order.distri_vendedor_web_id
    if web.user_id:
        return web.user_id.name or web.name
    return order.user_id.name or ""


def buscar(env, q="", periodo=DEFAULT_PERIODO, estado=DEFAULT_ESTADO, vendedor=None, now=None,
           pagina=1):
    """The orders of the page and its totals. `vendedor` (a res.users id)
    counts only for who sees every sale (`ve_todas`: administración,
    gerencia); anybody else always gets his own orders. The key `gerencia`
    of the result keeps its name for the template.

    19.0.1.129.109: a search (`q`) looks in every date, whatever the period
    (an older sale was unreachable even by its number); the status, the
    seller and LIMIT still apply."""
    user = env.user
    gerencia = ve_todas(user)
    periodo = periodo if periodo in dict(PERIODOS) else DEFAULT_PERIODO
    estado = estado if estado in dict(ESTADOS) else DEFAULT_ESTADO
    q = (q or "").strip()[:80]
    from .borrador_venta import borradores_domain
    borradores = Domain(borradores_domain(user))
    if estado == BORRADORES:
        domain = borradores
    else:
        domain = Domain("distri_borrador", "=", False) & Domain(_ESTADO_DOMAIN[estado])
        start, end = (None, None) if q else rango_periodo(periodo, now)
        if start:
            domain &= Domain([("date_order", ">=", start), ("date_order", "<=", end)])
    vendedor_id = 0
    if gerencia:
        try:
            vendedor_id = int(vendedor or 0)
        except (TypeError, ValueError):
            vendedor_id = 0
        if vendedor_id:
            domain &= de_vendedor(vendedor_id)
    elif estado != BORRADORES:
        domain &= de_vendedor(user.id)
    if q:
        domain &= (Domain("name", "ilike", q) | Domain("partner_id.name", "ilike", q)
                   | Domain("distri_nombre", "ilike", q) | Domain("distri_comercio", "ilike", q)
                   | Domain("client_order_ref", "ilike", q))
    # sudo: the domain above is the access (own orders, or Gerencia)
    # 19.0.1.129.132: LIMIT caps only the cards drawn; the totals count every
    # order of the period (a month of 800 orders showed the totals of its last
    # 300, about the same as the week). 19.0.1.129.133: LIMIT is a page.
    orders = env["sale.order"].sudo().search(domain, order="date_order desc, id desc")
    # 19.0.1.129.133: LIMIT cards per page, newest first; a page past the
    # last one shows the last one
    paginas = max(1, -(-len(orders) // LIMIT))
    try:
        pagina = min(max(int(pagina or 1), 1), paginas)
    except (TypeError, ValueError):
        pagina = 1
    desde = (pagina - 1) * LIMIT
    page = orders[desde:desde + LIMIT]
    _precargar(page)
    rows = [fila(o) for o in page]
    full = paginas > 1
    totales = _totales(orders, rows)
    return {
        "rows": rows,
        "full": full,
        "pagina": pagina,
        "paginas": paginas,
        "desde": desde + 1 if rows else 0,
        "hasta": desde + len(rows),
        "total_pedidos": len(orders),
        "q": q,
        "periodo": periodo,
        # 19.0.1.129.109: the period does not apply to a search
        "todas_fechas": bool(q),
        "estado": estado,
        "gerencia": gerencia,
        "vendedor_id": vendedor_id,
        "borradores_n": env["sale.order"].sudo().search_count(borradores),
        "totales": totales,
    }
