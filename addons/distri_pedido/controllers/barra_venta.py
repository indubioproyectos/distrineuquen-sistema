"""19.0.1.129.101 («Nueva venta» redesign, phase 1; owner 02/12: «que funcione
como el formulario del sistema»): the header of a sale, one builder for every
screen that shows a saved sale (/pedidos/<id>, /facturas/<id>,
/nueva-venta/hecho/<id>, the PC summary of «Nueva venta» and
/deposito/entrega/<id>).

`barra_de_venta(order, desde)` answers, or None with distri_pedido.
venta_flexible OFF (the pages of 129.60):

    {"acts":    [{key, label, url, kind, off, motivo, post, confirm, ok,
                  menu, blank}],
     "estados": [(label, on)],           Presupuesto → Orden de venta
     "chips":   [{label, valor, kind, url}],   Armado, Entrega, Comprobante,
                                               Pago (a confirmed sale)
     "motivos": [(label, motivo)],       why each disabled button is off
     "editar":  bool}                    «Editar» is available

The buttons, top left, in this order: «Nueva», «Confirmar», «Cobrar»,
«Imprimir», «Editar», «Cancelar». A button the role never has is not in
`acts`; one the state forbids comes with `off` and a one-line `motivo`. No
button decides anything here: each one is the entry of the mechanism that
already does it, and that mechanism checks again.

    «Nueva»      /nueva-venta
    «Confirmar»  POST /pedidos/<id>/aprobar (`distri_kit_aprobar`); with the
                 WhatsApp question, the small form of the order screen
                 (#fi-aprobar)
    «Cobrar»     a quotation or a confirmed order nobody packed: POST
                 /pedidos/<id>/cobrar (`action_distri_counter_sale`, then the
                 depot delivery form), administración and gerencia;
                 packed and waiting at the depot: /deposito/entrega/<id>;
                 otherwise /cobro while its voucher owes
    «Imprimir»   /pedidos/<id>/imprimir/<doc>: presupuesto, pedido, remito,
                 comprobante, by state (one link, or a menu of two)
    «Editar»     /pedidos/<id>/editar (`distri_editar_venta`), members of
                 «Ventas: edición total»
    «Cancelar»   /pedidos/<id>/anular («Anular venta»)
"""
from odoo.exceptions import UserError
from odoo.http import request

from ..models.venta_flexible import puede_editar_ventas, venta_flexible_on
from .kit import ui_v2_on

ESTADOS = (("draft", "Presupuesto"), ("sale", "Orden de venta"))
ANULADA = "Anulada"
# 19.0.1.129.102: a sale still being typed in «Nueva venta» (models/
# borrador_venta.py), the step before «Presupuesto»
BORRADOR = "Borrador"
DESCARTADO = "Borrador descartado"
DESCARTAR = "¿Descartar el borrador %s? No se puede deshacer."
COBRAR_PRESUPUESTO = ("Se confirma el pedido, se arma completo tal como se pidió, se valida el "
                      "remito y sale la factura. Después registrás la entrega y el cobro. "
                      "¿Seguimos?")
COBRAR_ORDEN = "Se arma completo, sale la factura y registrás el cobro. ¿Seguimos?"
YA_COBRADA = "Ya está cobrada."
NADA_PARA_COBRAR = "Todavía no hay nada para cobrar."
SIN_COMPROBANTE = "Se edita cuando tenga su comprobante, después del armado."
DOCS = {"presupuesto": "Presupuesto", "pedido": "Pedido", "remito": "Remito",
        "comprobante": "Comprobante"}


def estado(order):
    """The step of the status bar this sale is on."""
    if order.sudo().distri_borrador:
        return BORRADOR if order.state == "draft" else DESCARTADO
    if order.state == "cancel":
        return ANULADA
    return dict(ESTADOS)["sale" if order.state == "sale" else "draft"]


def _facturas(o):
    return o.invoice_ids.filtered(lambda m: m.move_type == "out_invoice" and m.state == "posted")


def documentos(order):
    """What «Imprimir» offers for this sale to this user, by state:
    [(doc, label)]. The route checks each one again."""
    o = order.sudo()
    if o.state in ("draft", "sent"):
        return [("presupuesto", DOCS["presupuesto"])]
    if o.state != "sale":
        return []
    docs = []
    if o.distri_armado == "armado":
        if order._distri_may_print_remito():
            docs.append(("remito", DOCS["remito"]))
        if comprobante_de(order):
            docs.append(("comprobante", DOCS["comprobante"]))
    return docs or [("pedido", DOCS["pedido"])]


def comprobante_de(order):
    """The posted voucher of the sale the user may read (the latest one), or
    an empty recordset."""
    from .fichas import _readable
    moves = _readable(request.env["account.move"].browse(_facturas(order.sudo()).ids))
    return moves.sorted("id")[-1:]


def _cobrar(order):
    """«Cobrar» for this user and this state: an act without key/label, or
    None when the role never has it here."""
    from ..models import nueva_venta as nv
    from ..models.cobrar import can_collect
    from .deposito import is_depot
    from .fichas import Fichas
    env = request.env
    user, o = env.user, order.sudo()
    if o.state == "cancel":
        return None
    depot = is_depot(user)
    cobro = Fichas()._collect_link(o.partner_id.commercial_partner_id)
    facturas = _facturas(o)
    debe = sum(facturas.mapped("amount_residual"))
    a_cuenta = {"url": cobro, "kind": ""} if cobro and debe > 0.005 else None
    if o.state in ("draft", "sent") or o.distri_armado != "armado":
        # the counter sale: packs, invoices and opens delivery + payment
        if depot and nv.nueva_venta_on(env) and ui_v2_on(env):
            motivo = order._distri_counter_sale_bloqueo()
            if not motivo:
                return {"url": "/pedidos/%s/cobrar" % o.id, "post": True, "ok": "Sí, cobrar",
                        "kind": "" if o.state == "sale" else "outline",
                        "confirm": COBRAR_ORDEN if o.state == "sale" else COBRAR_PRESUPUESTO}
            return a_cuenta or {"motivo": motivo}
        if o.state == "sale" and cobro:
            return {"url": cobro, "kind": "ghost"}
        return None
    motivo = ""
    entregado = o.distri_delivery_state in ("delivered", "dispatched") or o.distri_entregado_fuera
    if depot and not entregado:
        try:
            order._distri_check_depot_delivery()
        except UserError as exc:
            motivo = exc.args[0] if exc.args else str(exc)
        else:
            return {"url": "/deposito/entrega/%s" % o.id, "kind": "", "down": True}
    if not depot and not entregado and order._distri_mi_mostrador():
        # 19.0.1.129.140: his own counter sale («Venta en el local»)
        return {"url": "/deposito/entrega/%s?mostrador=1&nv=1" % o.id, "kind": "", "down": True}
    if a_cuenta:
        return a_cuenta
    if not (depot or can_collect(user)):
        return None
    if facturas and debe <= 0.005:
        return {"motivo": YA_COBRADA}
    return {"motivo": motivo or NADA_PARA_COBRAR}


def _editar(order, desde):
    from ..models.deposito import EN_ARMADO
    o = order.sudo()
    url = order._distri_editar_url(desde)
    if url:
        return {"url": url, "down": True}
    if o.state != "cancel" and ui_v2_on(request.env) and order._distri_previa_aplica():
        # 19.0.1.129.102: before the voucher (models/editar_previa.py): not
        # drawn for who never edits this order; else why not now
        if order._distri_previa_sin_rol():
            return None
        motivos = order._distri_previa_motivos()
        return {"motivo": motivos[0]} if motivos else None
    if o.state == "cancel" or not ui_v2_on(request.env) \
            or not puede_editar_ventas(request.env.user):
        return None
    if o.state == "sale" and o.distri_armado == "en_armado":
        return {"motivo": EN_ARMADO % (o.distri_armador_id.name or "otra persona")}
    if o.state != "sale" or not o._distri_editar_comprobante():
        return {"motivo": SIN_COMPROBANTE}
    motivos = order._distri_editar_motivos()
    return {"motivo": motivos[0]} if motivos else None


def _chips(order):
    """Armado, Entrega, Comprobante and Pago of a confirmed sale, derived
    from its documents (models/mis_ventas.py `fila`)."""
    from ..models.mis_ventas import fila
    from .fichas import ficha_url
    o = order.sudo()
    if o.state != "sale":
        return []
    row = fila(o)
    armado = row["armado"]
    if o.distri_armado == "en_armado" and o.distri_armador_id:
        armado = "%s (%s)" % (armado, o.distri_armador_id.name)
    entrega, entrega_kind = row["entrega"], row["entrega_kind"]
    if o.distri_entregado_fuera:
        entrega, entrega_kind = "Entregado", "ok"
    voucher = comprobante_de(order)
    chips = [
        {"label": "Armado", "valor": armado or "Sin armar", "kind": row["armado_kind"]},
        {"label": "Entrega", "valor": entrega or "Sin salir", "kind": entrega_kind},
        {"label": "Comprobante", "valor": voucher.name or "Sin facturar",
         "kind": "ok" if voucher else "",
         "url": ficha_url("factura", voucher.id, "/pedidos/%s" % o.id) if voucher else ""},
        {"label": "Pago", "valor": row["pago"] or "Sin facturar", "kind": row["pago_kind"]},
    ]
    for chip in chips:
        chip.setdefault("url", "")
        chip["kind"] = chip["kind"] or "neutral"
    return chips


def _barra_borrador(order, acts, act, kit):
    from ..models.borrador_venta import puede_ver_borrador
    o = order.sudo()
    vivo = o.state == "draft"
    if vivo and kit and puede_ver_borrador(request.env.user, order):
        act("editar", "Editar", {"url": "/nueva-venta?borrador=%s" % o.id}, kind="")
        if ui_v2_on(request.env):
            act("imprimir", "Imprimir", {"url": "/pedidos/%s/imprimir/presupuesto" % o.id,
                                          "blank": True})
        act("anular", "Cancelar", {"url": "/nueva-venta/borrador/%s/descartar" % o.id,
                                    "post": True, "confirm": DESCARTAR % o.name,
                                    "ok": "Sí, descartar"})
    actual = estado(o)
    estados = [BORRADOR] + [label for _key, label in ESTADOS] if vivo else [DESCARTADO]
    return {"acts": acts, "editar": False,
            "estados": [(label, label == actual) for label in estados],
            "chips": [], "motivos": []}


def barra_de_venta(order, desde=""):
    """The header of a screen that shows this sale (see the module
    docstring), or None with the flag OFF."""
    from ..models import nueva_venta as nv
    from ..models.anular_venta import puede_anular
    from .fichas import Fichas
    env = request.env
    if not venta_flexible_on(env):
        return None
    o, user, acts = order.sudo(), env.user, []
    kit = nv.nueva_venta_on(env) and ui_v2_on(env)

    def act(key, label, spec, kind="ghost"):
        if spec is None:
            return
        item = {"key": key, "label": label, "kind": kind, "url": "", "post": False,
                "confirm": "", "ok": "", "menu": [], "blank": False, "down": False, "motivo": ""}
        item.update(spec)
        item["off"] = bool(item["motivo"])
        acts.append(item)

    if nv.nueva_venta_on(env) and nv.puede_nueva_venta(user):
        act("nuevo", "Nueva", {"url": "/nueva-venta?nueva=1" if o.distri_borrador
                               else "/nueva-venta"})
    if o.distri_borrador:
        # 19.0.1.129.102: a draft is typed, confirmed and charged in «Nueva
        # venta» itself: here only «Editar» (take it up again there),
        # «Imprimir» and «Cancelar» (discard it)
        return _barra_borrador(order, acts, act, kit)
    aprobar = Fichas()._aprobar(order) if kit else None
    if aprobar:
        if aprobar["bloqueo"]:
            act("confirmar", "Confirmar", {"motivo": aprobar["bloqueo"]})
        elif aprobar["pide_wa"]:
            # the WhatsApp question is the small form of the order screen
            act("confirmar", "Confirmar", {"url": "/pedidos/%s#fi-aprobar" % o.id}, kind="")
        else:
            act("confirmar", "Confirmar", {"url": aprobar["url"], "post": True}, kind="")
    act("cobrar", "Cobrar", _cobrar(order))
    docs = documentos(order) if ui_v2_on(env) else []
    if docs:
        menu = [{"label": label, "url": "/pedidos/%s/imprimir/%s" % (o.id, doc)}
                for doc, label in docs]
        act("imprimir", "Imprimir", {"url": menu[0]["url"], "blank": True,
                                      "menu": menu if len(menu) > 1 else []})
    editar = _editar(order, desde)
    primary = any(a["kind"] == "" and not a["off"] for a in acts)
    act("editar", "Editar", editar, kind="ghost" if primary else "")
    if kit and puede_anular(user) and o.state != "cancel":
        refusals = o._distri_anular_plan()["refusals"]
        act("anular", "Cancelar", {"motivo": refusals[0]} if refusals
            else {"url": "/pedidos/%s/anular" % o.id, "down": True})
    actual = estado(o)
    estados = [label for _key, label in ESTADOS] + ([ANULADA] if actual == ANULADA else [])
    return {"acts": acts,
            "editar": bool(editar and not editar.get("motivo")),
            "estados": [(label, label == actual) for label in estados],
            "chips": _chips(order),
            "motivos": [(a["label"], a["motivo"]) for a in acts if a["off"]]}
