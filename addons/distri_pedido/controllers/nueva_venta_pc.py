"""«Nueva venta» on the PC, «estilo planilla» (19.0.1.129.53, owner 26/11/2026:
«en una pantalla cerrar toda la operación»). Behind distri_pedido.nueva_venta
and distri_pedido.ui_v2: with either off every route answers 404 and
/nueva-venta never switches to it.

    /nueva-venta
      /nueva-venta/planilla                 GET   the desktop screen: customer,
                                                  lines table, exit, and after
                                                  «Cargar la venta» the delivery,
                                                  the payment and the summary
        /nueva-venta/planilla/venta/<order> GET   JSON: what was done with the
                                                  sale and what can follow
        /nueva-venta/planilla/cobrar/<order> POST JSON: «Cobrar» of that sale
        /nueva-venta/planilla/corregir/<order> POST JSON (19.0.1.129.56):
                                                  «Corregir la venta» before
                                                  the delivery

Nothing here is a parallel implementation. The screen
(static/src/nueva_venta/planilla.js) calls the endpoints the phone and the
depot already use, by fetch:
- the customer search: /pedido/clientes; his priced catalog:
  /nueva-venta/catalogo (his list, hidden lists, lista 3/4, «a presupuestar»);
  «Nuevo cliente»: /nueva-venta/cliente;
- the sale: /nueva-venta/crear (the 4 exits, the same validations); its JSON
  answer carries the order id since this version;
- the delivery of «Mostrador» with its payment (cash to «Caja depósito»,
  transfer with «Subir comprobante» / «Lo manda después», returns):
  POST /deposito/entrega/<order>?mostrador=1, the depot form's own code
  (wizard distri.depot.delivery);
- «Cobrar» (e.g. «Ya entregado», or what a counter sale left owing): the
  route below, which calls distri.cobro.collect_receipts / collect exactly as
  /cobro/registrar does (same cash box rules, same receipt crediting).
The summary only reads.

19.0.1.129.56 (owner: «cerrar la operación de mostrador en una pantalla»):
- «agregar o sacar algo a último momento»: a counter sale already loaded
  (confirmed, packed, invoiced) and not delivered yet is corrected with
  «Corregir la venta»: the existing «Anular venta» (models/anular_venta.py:
  a credit note that reverses the invoice, the goods back in stock, the
  order cancelled; the customer's balance is back where it was) and the
  screen opens again with the same customer and lines to change and load
  as a new sale. A confirmed order's lines and its invoice are never
  edited (models/bloqueo_factura.py);
- the summary says where the sale stands (`pasos`), what the invoice still
  owes, and carries the remito to print or share.

19.0.1.129.68 (venta-flexible, flag distri_pedido.venta_flexible): the
summary carries the sale's control bar (`barra`: «Volver a borrador»,
«Cancelar venta», «Nuevo», and its state), and for the members of «Ventas:
edición total» «Corregir la venta» cancels nothing: it opens the edit screen
of that same sale (controllers/editar_venta.py). Flag OFF: as 129.56.
"""
from werkzeug.exceptions import NotFound

from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from ..models import nueva_venta as nv
from ..models.anular_venta import puede_anular
from ..models.cobrar import CREDIT_OK, MAX_TRANSFERS, QUESTIONS, can_collect, question_field
from ..models.cobro_efectivo import RouteCashWarning
from ..models.comprobante_subir import MAX_FILE_BYTES
from ..models.reparto import _money
from ..models.venta_flexible import puede_editar_ventas, venta_flexible_on
from .editar_venta import editar_url
from .kit import ui_v2_on
from .nueva_venta import NuevaVenta

SOLO_EDITORES = ("Solo quienes están en «Ventas: edición total» corrigen una venta ya cargada: "
                 "pedíselo a administración.")

TEMPLATE = "distri_pedido.nueva_venta_planilla"
PLANILLA = "/nueva-venta/planilla"
REMITO_PDF = "/report/pdf/distri_pedido.remito_pedido_documento/%s"
# 19.0.1.129.56: the reason «Corregir la venta» leaves on the cancelled sale
MOTIVO_CORREGIR = "Corrección antes de entregar («Nueva venta», mostrador)"
NO_ES_MOSTRADOR = ("Esa venta no está esperando la entrega en el mostrador: no se corrige desde "
                   "acá. Desde el pedido, usá «Rearmar» o «Anular venta».")
YA_ENTREGADA = ("Esa venta ya se entregó: no se corrige desde acá. Si devuelve algo, usá "
                "«Devolver»; si se lleva algo más, hacé otra venta a este cliente.")


def planilla_on(env):
    """The PC layout: «Nueva venta» and the design system both on."""
    return nv.nueva_venta_on(env) and ui_v2_on(env)


class NuevaVentaPlanilla(http.Controller):
    """Uses «Nueva venta»'s own helpers (an instance of its controller, as
    it uses /pedido's) instead of copying them."""

    def _nv(self):
        return NuevaVenta()

    def _json(self, data, status=200):
        return self._nv()._json(data, status=status)

    def _check_pc(self):
        user = self._nv()._check()
        if not ui_v2_on(request.env):
            raise NotFound()
        return user

    # ---------------------------------------------------------------- screen

    @http.route("/nueva-venta/planilla", type="http", auth="user", methods=["GET"],
                sitemap=False)
    def planilla(self, **kw):
        user = self._check_pc()
        from .kit import kit_context
        base = self._nv()
        return base._render(TEMPLATE, {
            # 19.0.1.129.102: the autosave of the draft, before the page's script
            "dn": kit_context("planilla.css", "borrador_venta.js", "planilla.js"),
            "borradores": base._borradores_n(user),
            "salidas": [s for s in nv.SALIDAS if s[0] in nv.salidas_de(user)],
            "uid": user.id,
            "wa_requerido": base._wa_requerido(),
            "localidades": base._pedido()._localidades_encomienda(),
            "motivo": nv.MOTIVO_ENTREGADO,
            "max_transf": MAX_TRANSFERS,
            # 19.0.1.129.59: «Cambiar el precio» and «Producto nuevo»
            "precios": nv.puede_cambiar_precios(user),
        })

    # ---------------------------------------------------------------- the sale

    def _venta(self, order_id):
        """The order as «/nueva-venta/hecho» reads it: 404 for one the user
        cannot read or reach."""
        order = request.env["sale.order"].browse(int(order_id)).exists()
        if not order:
            raise NotFound()
        try:
            order.check_access("read")
        except AccessError:
            raise NotFound() from None
        if not request.env.user._distri_may_reach_record(order):
            raise NotFound()
        return order

    @http.route("/nueva-venta/planilla/venta/<int:order_id>", type="http", auth="user",
                methods=["GET"], sitemap=False)
    def venta(self, order_id, **kw):
        self._check_pc()
        return self._json(dict(self._resumen(self._venta(order_id)), ok=True))

    def _facturas(self, o):
        return o.invoice_ids.filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted")

    def _entrega(self, order):
        """The depot delivery form's data while the user may deliver it now
        (the backend button's own checks, nothing written), else None."""
        from .deposito import is_depot
        user = request.env.user
        # 19.0.1.129.140: or his own counter sale («Venta en el local»)
        local = not is_depot(user) and order._distri_mi_mostrador()
        if not is_depot(user) and not local:
            return None
        try:
            (order.sudo() if local else order)._distri_check_depot_delivery()
        except UserError:
            return None
        Wizard = request.env["distri.depot.delivery"].sudo(local).with_context(
            default_order_id=order.id, default_counter_sale=True)
        values = Wizard.default_get(["order_id", "counter_sale", "parcels", "order_amount",
                                     "previous_debt"])
        # 19.0.1.129.101: no receipt code and no returns at the counter
        return {
            "pedido": values.get("order_amount") or 0.0,
            "deuda": values.get("previous_debt") or 0.0,
            "bultos": values.get("parcels") or 0,
        }

    def _pagos(self, o, facturas):
        """What was collected for this sale, read only: the depot visit
        (cash, transfer) and the one-step collections on its invoices."""
        rows = []
        stops = o.distri_stop_ids.filtered(
            lambda s: s.route_id.kind == "depot" and s.state != "pending")
        for stop in stops:
            if stop.cash_amount:
                rows.append("Efectivo %s en %s" % (_money(stop.cash_amount),
                                                    stop.route_id.journal_id.name or "la caja"))
            if stop.transfer == "yes":
                rows.append("Transferencia %s: comprobante pendiente hasta que se verifique"
                            % _money(stop.transfer_amount))
            if stop.state == "not_paid":
                # 19.0.1.129.56: «Cuenta corriente» on the PC layout
                rows.append("En la entrega no pagó: queda en su cuenta corriente")
        if facturas:
            cobros = request.env["distri.cobro"].sudo().search(
                [("invoice_id", "in", facturas.ids)], order="id")
            for cobro in cobros:
                rows.append("Cobro %s: %s" % (_money(cobro.amount), cobro.memo or ""))
        return rows

    def _resumen(self, order):
        """What the summary shows: the documents (to open in a new tab), the
        payments, and the steps still possible on this screen."""
        o = order.sudo()
        titulo, texto = NuevaVenta._titulo_texto(o)
        facturas = self._facturas(o)
        debe = round(sum(facturas.mapped("amount_residual")), 2)
        entregado = o.distri_delivery_state == "delivered" or bool(o.distri_entregado_fuera)
        if o.state == "sale" and o.distri_delivery_state == "delivered" and not o.distri_entregado_fuera:
            titulo, texto = "Venta en mostrador", "Entregada en el depósito, con su factura."
        elif o.state == "sale" and facturas and not entregado:
            titulo, texto = ("Venta en mostrador", "Confirmada, armada y facturada. Falta "
                             "registrar la entrega en el depósito.")
        if o.state == "cancel":
            titulo, texto = "Venta anulada", o.distri_anulada_motivo or ""
        documentos = []
        from .fichas import ficha_url
        for factura in facturas:
            documentos.append({"tipo": "Factura", "nombre": factura.name or "borrador",
                               "url": ficha_url("factura", factura.id)})
        remitos = o._distri_remitos_texto()
        if remitos:
            documentos.append({"tipo": "Remito", "nombre": remitos, "url": REMITO_PDF % o.id})
        documentos.append({"tipo": "Pedido", "nombre": o.name,
                           "url": ficha_url("pedido", o.id)})
        envios = self._nv()._envios(o)
        user = request.env.user
        # a transfer declared at the delivery is not a payment yet (its
        # receipt is pending): «Cobrar» offers only what is really left
        en_camino = sum(o.distri_stop_ids.filtered(
            lambda s: s.route_id.kind == "depot" and s.transfer == "yes").mapped("transfer_amount"))
        # 19.0.1.129.119 (owner, 14/12): the receipt is credited on upload;
        # what it paid is no longer «on its way» (never paid and pending at
        # once): only what the invoice still owes can be
        en_camino = min(en_camino, debe)
        debe = round(max(debe - en_camino, 0.0), 2)
        cobrar = None
        if debe > 0.005 and can_collect(user):
            cobrar = {"debe": debe, "debe_texto": _money(debe), "factura_id": facturas[:1].id,
                      "max": MAX_TRANSFERS}
        entrega = None if entregado else self._entrega(order)
        residual = round(sum(facturas.mapped("amount_residual")), 2)
        resumen = {
            "id": o.id, "nombre": o.name, "cliente": o.partner_id.name or "",
            "cliente_id": o.partner_id.id,
            "total": o.amount_total, "total_texto": _money(o.amount_total),
            "titulo": titulo, "texto": texto, "estado": o.state,
            "entregado": entregado,
            "entrega": entrega,
            "cobrar": cobrar,
            "pagos": self._pagos(o, facturas),
            "documentos": documentos,
            # 19.0.1.129.59.1 (#6): «Enviar al cliente» / «Enviar a la empresa»
            "enviar": envios["enviar"],
            "enviar_empresa": envios["enviar_empresa"],
            "enviado_url": envios["enviado_url"],
            # 19.0.1.129.56
            "facturada": bool(facturas),
            # delivered «a cuenta corriente»: «Cobrar» stays at hand but is
            # neither prefilled nor focused (nothing was paid)
            "a_cuenta": any(s.state == "not_paid" for s in o.distri_stop_ids
                            if s.route_id.kind == "depot"),
            "residual": residual, "residual_texto": _money(residual),
            "en_camino": round(en_camino, 2), "en_camino_texto": _money(en_camino),
            "remito": {"nombre": remitos, "url": REMITO_PDF % o.id,
                       "archivo": "Remito %s.pdf" % remitos.replace("/", "-")} if remitos else None,
            "corregir": self._corregir(order) if entrega else None,
        }
        # 19.0.1.129.68 (venta_flexible): the control bar of the summary
        from .editar_venta import barra, estado
        bar = barra(order, PLANILLA)
        if bar is not None:
            urls = {a["key"]: a["url"] for a in bar["acts"]}
            # 19.0.1.129.101: the whole header (planilla.js pintarBarra);
            # `editar` / `anular` stay for «Corregir la venta»
            resumen["barra"] = {"editar": urls.get("editar", ""), "anular": urls.get("anular", ""),
                                "estado": estado(o), "acts": bar["acts"], "chips": bar["chips"],
                                "motivos": [list(m) for m in bar["motivos"]]}
        return resumen

    # ---------------------------------------------------------------- «Corregir la venta»

    @staticmethod
    def _renglones(o):
        """The sale's lines as the screen posts them: [{id: product
        template, cantidad}] in the unit of sale. 19.0.1.129.59: a price
        typed in «Nueva venta» comes back with the line (precio, and the
        product's row for one outside the catalog), so the corrected sale
        keeps it."""
        out = []
        for line in o.order_line.filtered(lambda l: not l.display_type and l.product_uom_qty > 0):
            qty = line.product_uom_qty
            renglon = {"id": line.product_id.product_tmpl_id.id,
                       "cantidad": int(qty) if float(qty).is_integer() else qty}
            if line.distri_precio_manual:
                renglon["precio"] = line.price_unit
                renglon["fila"] = NuevaVenta._fila_extra(line.product_id.product_tmpl_id,
                                                         line.price_unit)
            out.append(renglon)
        return out

    @staticmethod
    def _solo_editores():
        """19.0.1.129.77: with venta_flexible ON a sale is corrected by its
        editors only, on the edit screen; nobody cancels and reloads it."""
        env = request.env
        return venta_flexible_on(env) and not puede_editar_ventas(env.user)

    def _corregir(self, order):
        """What «Corregir la venta» would do with a counter sale not
        delivered yet, for whoever may cancel a sale: the steps of «Anular
        venta» (models/anular_venta.py), or why it cannot be corrected."""
        editar = editar_url(order, PLANILLA)
        if editar:
            # 19.0.1.129.68: the editors change the sale itself
            return {"editar": editar, "pasos": [], "motivo": ""}
        if not puede_anular(request.env.user):
            return None
        if self._solo_editores():
            return {"pasos": [], "motivo": SOLO_EDITORES}
        plan = order.sudo()._distri_anular_plan()
        return {"pasos": plan["steps"], "motivo": plan["refusals"][0] if plan["refusals"] else ""}

    @http.route("/nueva-venta/planilla/corregir/<int:order_id>", type="http", auth="user",
                methods=["POST"], sitemap=False)
    def corregir(self, order_id, **kw):
        """«Corregir la venta» («agregar o sacar algo a último momento»): a
        counter sale waiting for its delivery is cancelled by «Anular venta»
        (credit note, goods back in stock, order cancelled) and its lines
        come back to load it again, changed, as a new sale. Never after the
        delivery or a payment («Anular venta» refuses an invoice with
        payments)."""
        user = self._check_pc()
        order = self._venta(order_id)
        editar = editar_url(order, PLANILLA)
        if editar:
            # 19.0.1.129.68 (venta_flexible): nothing is cancelled; the
            # screen goes to «Volver a borrador» of this same sale
            return self._json({"ok": True, "editar": editar})
        if not puede_anular(user):
            return self._json({"ok": False, "error": "Solo administración y gerencia corrigen "
                                                     "una venta ya cargada."}, status=403)
        if self._solo_editores():
            return self._json({"ok": False, "error": SOLO_EDITORES}, status=403)
        o = order.sudo()
        if o.state == "cancel":
            # a second tap, or a retry after a lost answer: the lines again
            return self._json({"ok": True, "renglones": self._renglones(o), "nombre": o.name,
                               "texto": "%s ya estaba anulada." % o.name})
        if o.distri_delivery_state == "delivered" or o.distri_entregado_fuera:
            return self._json({"ok": False, "error": YA_ENTREGADA}, status=400)
        if self._entrega(order) is None:
            return self._json({"ok": False, "error": NO_ES_MOSTRADOR}, status=400)
        nota = " ".join((request.httprequest.form.get("motivo") or "").split())[:120]
        motivo = MOTIVO_CORREGIR + (": %s" % nota if nota else "")
        renglones = self._renglones(o)
        try:
            with request.env.cr.savepoint():
                order.distri_anular_venta(motivo)
        except (UserError, AccessError) as exc:
            return self._json({"ok": False, "error": exc.args[0] if exc.args else str(exc)},
                              status=400)
        return self._json({
            "ok": True, "renglones": renglones, "nombre": o.name,
            "texto": "%s se anuló con su nota de crédito y la mercadería volvió al stock. "
                     "Cambiá lo que haga falta y cargala de nuevo." % o.name})

    # ---------------------------------------------------------------- «Cobrar»

    def _transfers(self):
        """The transfer slots: «comprobante_N» (file), «recibo_N» (a receipt
        stored by an earlier try), «importe_transf_N»; /cobro's shape."""
        form, files = request.httprequest.form, request.httprequest.files
        out = []
        for n in range(1, MAX_TRANSFERS + 1):
            storage = files.get("comprobante_%d" % n)
            raw_file = None
            if storage and storage.filename:
                raw_file = (storage.filename[:120], storage.read(MAX_FILE_BYTES + 1))
            out.append({"amount": form.get("importe_transf_%d" % n) or "",
                        "receipt_id": form.get("recibo_%d" % n) or False,
                        "file": raw_file, "rotation": 0})
        return out

    @staticmethod
    def _recibos(stored):
        return [{"n": n, "receipt_id": t["receipt"].id,
                 "nombre": t["receipt"].media_filename or "comprobante"}
                for n, t in enumerate(stored, 1)]

    @http.route("/nueva-venta/planilla/cobrar/<int:order_id>", type="http", auth="user",
                methods=["POST"], sitemap=False)
    def cobrar(self, order_id, **kw):
        """«Cobrar» on the summary: /cobro/registrar's two phases
        (controllers/cobro.py) for the sale's customer, to its invoice
        («factura», the default while it owes) or «A cuenta». The questions
        come back as 409 with the flag that confirms them; the receipts
        stored by a try come back so the next one does not attach them
        again."""
        user = self._check_pc()
        order = self._venta(order_id)
        if not can_collect(user):
            return self._json({"ok": False, "error": "Tu usuario no registra cobros."},
                              status=403)
        form = request.httprequest.form
        cliente = order.sudo().partner_id.commercial_partner_id.id
        facturas = self._facturas(order.sudo()).filtered(lambda m: m.amount_residual > 0.005)
        destination, invoice_id = "account", False
        if form.get("destino") != "cuenta" and facturas:
            destination, invoice_id = "lab", facturas[:1].id
        Cobro = request.env["distri.cobro"]
        try:
            stored = Cobro.collect_receipts(cliente, self._transfers())
        except (UserError, AccessError) as exc:
            return self._json({"ok": False, "error": exc.args[0] if exc.args else str(exc)},
                              status=400)
        recibos = self._recibos(stored)
        try:
            with request.env.cr.savepoint():
                cobro = Cobro.collect(
                    cliente, destination, invoice_id=invoice_id,
                    cash_amount=form.get("efectivo") or "", transfers=stored,
                    note=form.get("nota") or "", confirmed=form.get("confirmado") == "1",
                    route_ok=form.get("ruta_ok") == "1", force=form.get("forzar") == "1",
                    over_ok=form.get("deuda_ok") == "1", credit_ok=form.get(CREDIT_OK) == "1")
        except QUESTIONS as exc:
            campo = question_field(exc)
            if isinstance(exc, RouteCashWarning):
                campo = exc.field
            return self._json({"ok": False, "pregunta": exc.args[0], "campo": campo,
                               "error": exc.args[0], "recibos": recibos}, status=409)
        except (UserError, AccessError) as exc:
            return self._json({"ok": False, "error": exc.args[0] if exc.args else str(exc),
                               "recibos": recibos}, status=400)
        texto = "Cobrado %s: %s." % (_money(cobro.amount), cobro.memo or "")
        if cobro.caja_notice:
            texto += " %s" % cobro.caja_notice
        return self._json({"ok": True, "cobro_id": cobro.id, "texto": texto,
                           "venta": self._resumen(order)})
