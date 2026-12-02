"""19.0.1.129.101 («Nueva venta» redesign, phase 1; owner 02/12).

- The header of a sale (controllers/barra_venta.py) on /pedidos/<id>,
  /nueva-venta/hecho/<id>, the PC summary and /deposito/entrega/<id>:
  «Nueva», «Confirmar», «Cobrar», «Imprimir», «Editar», «Cancelar» by state
  and role; a button the state forbids is disabled and says why.
- «Cobrar» on an order already confirmed and not packed packs it complete,
  invoices it and opens the depot delivery with the payment; refused while
  somebody packs it (S00683).
- /pedidos/<id>/imprimir/<doc> by state, with the print permissions.
- «Ventas: ver todas» (implied by administración): every sale in «Mis
  ventas»; a seller only his own.
- The caja closing lists the counter sales nobody finished, with «Ya lo
  vi»; it never blocks the closing nor changes its amounts.
- The depot delivery asks neither the receipt code nor «¿Devolvió algo?».
- Customer suggestions carry the address («Nueva venta») and, loading an
  AgilPedido order, «localidad · dirección».
Synthetic data only."""
import re
from datetime import timedelta
from urllib.parse import unquote

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.distri_pedido.controllers.agilpedido import _cliente_detalle
from odoo.addons.distri_pedido.controllers.barra_venta import (
    COBRAR_ORDEN, SIN_COMPROBANTE, YA_COBRADA)
from odoo.addons.distri_pedido.controllers.caja import PENDIENTES_SIN_VER
from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.models import mis_ventas
from odoo.addons.distri_pedido.models.caja_contabilidad import PARAM_JOURNAL
from odoo.addons.distri_pedido.models.deposito import COUNTER_REASON, DEPOT_REASON
from odoo.addons.distri_pedido.models.nueva_venta import PARAM_NUEVA_VENTA
from odoo.addons.distri_pedido.models.reparto import DEPOT_JOURNAL_CODE
from odoo.addons.distri_pedido.models.venta_flexible import PARAM_VENTA_FLEXIBLE

from . import test_v109_deposito as t109

FETCH = {"X-Distri-Fetch": "1"}
BAR_RE = re.compile(r'<div class="dn-formbar"[^>]*>.*?(?=<main)', re.S)
TAG_RE = re.compile(r'<(?:a|span|button|summary)\b[^>]*\bdata-barra="([^"]+)"[^>]*>')
FORM_TOKEN_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class _DepotBase(t109.TestDepositoApp):
    """The 109 depot setup and helpers, without its tests."""


for _name in [n for n in dir(t109.TestDepositoApp)
              if n.startswith("test_") and callable(getattr(t109.TestDepositoApp, n))]:
    setattr(_DepotBase, _name, None)


class V129101Case(_DepotBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.editor = new_test_user(
            cls.env, login="editor_v101", name="Editora V101",
            groups="base.group_user,distri_pedido.grupo_administracion,"
                   "distri_pedido.grupo_venta_edicion_total",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])
        cls.otro_vendedor = new_test_user(
            cls.env, login="vendedor2_v101", name="Vendedor Dos V101",
            groups="base.group_user,distri_pedido.grupo_vendedor",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])
        # the seller's own customer, with an address
        cls.partner.write({"user_id": cls.vendedor.id, "street": "Mitre 101",
                           "city": "Plottier"})

    def setUp(self):
        super().setUp()
        Param = self.env["ir.config_parameter"].sudo()
        for key in (PARAM_UI_V2, PARAM_NUEVA_VENTA, PARAM_VENTA_FLEXIBLE):
            Param.set_param(key, "1")

    # ------------------------------------------------------------ fixtures

    def _presupuesto(self, user=None):
        order = self._quotation()
        order.user_id = (user or self.vendedor).id
        return order

    def _orden(self, user=None):
        order = self._presupuesto(user)
        order.action_confirm()
        return order

    def _en_armado(self):
        order = self._orden()
        self.assertEqual(order.with_user(self.armador).sudo().distri_tomar(), "")
        return order

    def _armada(self, pickup=True):
        order = self._packed(pickup=pickup)
        order.user_id = self.vendedor.id
        return order

    def _entregada(self, **values):
        order = self._armada()
        action = order.action_distri_depot_delivery()
        self.env["distri.depot.delivery"].with_context(action["context"]).create(
            dict({"transfer": "no", "cash": 1200}, **values)).action_confirm()
        return order

    def _anulada(self):
        order = self._presupuesto()
        order.with_context(disable_cancel_warning=True).action_cancel()
        self.assertEqual(order.state, "cancel")
        return order

    def _bar(self, url):
        """(keys, disabled keys, the bar's HTML) of the page."""
        res = self.url_open(url, allow_redirects=False)
        self.assertEqual(res.status_code, 200, "%s: %s" % (url, res.text[:300]))
        found = BAR_RE.search(res.text)
        self.assertTrue(found, "%s has the header" % url)
        block = found.group(0)
        keys, off = [], []
        for tag in TAG_RE.finditer(block):
            keys.append(tag.group(1))
            if "data-barra-off" in tag.group(0):
                off.append(tag.group(1))
        return keys, off, block

    def _press(self, order, action, **data):
        """A button of the header that posts, as the order page sends it."""
        page = "/pedidos/%s" % order.id
        return self._post("%s/%s" % (page, action), data, fetch=False, page=page)


@tagged("post_install", "-at_install", "distri_v129_101")
class TestV129101Barra(V129101Case):
    """The button matrix: state × role, and the reasons."""

    def test_matrix_by_state_and_role(self):
        draft, orden = self._presupuesto(), self._orden()
        tomada, armada = self._en_armado(), self._armada()
        cobrada, anulada = self._entregada(), self._anulada()
        todos = ["nuevo", "confirmar", "cobrar", "imprimir", "editar", "anular"]
        # {state: {role: (keys, disabled)}}
        esperado = {
            # 19.0.1.129.102: «Editar» before the voucher: administración
            # (gerencia) and the seller on his own order; off while packed
            draft: {
                self.vendedor: (["nuevo", "confirmar", "imprimir", "editar"], []),
                self.admin: (todos, []),
                self.gerente: (todos, []),
                self.editor: (todos, []),
            },
            orden: {
                self.vendedor: (["nuevo", "cobrar", "imprimir", "editar"], []),
                self.admin: (["nuevo", "cobrar", "imprimir", "editar", "anular"], []),
                self.gerente: (["nuevo", "cobrar", "imprimir", "editar", "anular"], []),
                self.editor: (["nuevo", "cobrar", "imprimir", "editar", "anular"], []),
            },
            tomada: {
                self.vendedor: (["nuevo", "cobrar", "imprimir", "editar"], ["editar"]),
                self.admin: (["nuevo", "cobrar", "imprimir", "editar", "anular"],
                             ["cobrar", "editar", "anular"]),
                self.gerente: (["nuevo", "cobrar", "imprimir", "editar", "anular"],
                               ["cobrar", "editar", "anular"]),
                self.editor: (["nuevo", "cobrar", "imprimir", "editar", "anular"],
                              ["cobrar", "editar", "anular"]),
            },
            armada: {
                self.vendedor: (["nuevo", "cobrar", "imprimir"], []),
                # not in «Ventas: edición total»: cancelling a sale with its
                # voucher is the editors'
                self.admin: (["nuevo", "cobrar", "imprimir", "anular"], ["anular"]),
                self.gerente: (["nuevo", "cobrar", "imprimir", "anular"], ["anular"]),
                self.editor: (["nuevo", "cobrar", "imprimir", "editar", "anular"], []),
            },
            cobrada: {
                self.vendedor: (["nuevo", "cobrar", "imprimir"], ["cobrar"]),
                self.admin: (["nuevo", "cobrar", "imprimir", "anular"], ["cobrar", "anular"]),
                self.editor: (["nuevo", "cobrar", "imprimir", "editar", "anular"], ["cobrar"]),
            },
            anulada: {
                self.vendedor: (["nuevo"], []),
                self.admin: (["nuevo"], []),
                self.editor: (["nuevo"], []),
            },
        }
        for order, roles in esperado.items():
            for user, (keys, off) in roles.items():
                self._login(user)
                got_keys, got_off, _block = self._bar("/pedidos/%s" % order.id)
                etiqueta = "%s %s/%s as %s" % (order.name, order.state, order.distri_armado,
                                              user.login)
                self.assertEqual(got_keys, keys, etiqueta)
                self.assertEqual(got_off, off, etiqueta)

    def test_status_bar_chips_and_reasons(self):
        draft, tomada, armada = self._presupuesto(), self._en_armado(), self._armada()
        cobrada = self._entregada()
        self._login(self.editor)
        # a quotation: Presupuesto on, no chips; 19.0.1.129.102: «Editar»
        # opens the editor before the voucher
        _keys, _off, block = self._bar("/pedidos/%s" % draft.id)
        self.assertEqual(re.findall(r'<li class="on"[^>]*>([^<]+)</li>', block), ["Presupuesto"])
        self.assertIn("Orden de venta", block)
        self.assertNotIn("data-barra-chips", block)
        self.assertNotIn(SIN_COMPROBANTE, block)
        self.assertIn('href="/pedidos/%s/editar' % draft.id, block)
        self.assertRegex(block, r'action="/pedidos/%s/aprobar"' % draft.id)
        self.assertNotIn("Volver a borrador", block)
        self.assertNotIn("Cancelar venta", block)
        # somebody is packing it: one line per disabled button, with who
        _keys, off, block = self._bar("/pedidos/%s" % tomada.id)
        self.assertEqual(off, ["cobrar", "editar", "anular"])
        self.assertEqual(re.findall(r'<li class="on"[^>]*>([^<]+)</li>', block),
                         ["Orden de venta"])
        armador = tomada.sudo().distri_armador_id.name
        self.assertIn("<b>Cobrar</b>: Lo está armando %s" % armador, block)
        self.assertIn("<b>Editar</b>: Lo está armando %s" % armador, block)
        self.assertIn("<b>Cancelar</b>:", block)
        self.assertRegex(block, r'(?s)data-barra-chip="Armado".*?En armado \(%s\)' % re.escape(armador))
        self.assertNotIn("/pedidos/%s/cobrar" % tomada.id, block)
        # packed, waiting at the depot: «Cobrar» is the depot delivery,
        # «Imprimir» a menu of two, the chips link the voucher
        keys, off, block = self._bar("/pedidos/%s" % armada.id)
        self.assertEqual(off, [])
        self.assertIn('href="/deposito/entrega/%s"' % armada.id, block)
        for doc in ("remito", "comprobante"):
            self.assertIn('href="/pedidos/%s/imprimir/%s"' % (armada.id, doc), block)
        voucher = armada.invoice_ids
        self.assertRegex(block, r'(?s)data-barra-chip="Comprobante".*?href="/facturas/%s[^"]*"[^>]*>%s'
                         % (voucher.id, re.escape(voucher.name)))
        for chip in ("Armado", "Entrega", "Comprobante", "Pago"):
            self.assertIn('data-barra-chip="%s"' % chip, block)
        self.assertIn("A cobrar", block)
        # delivered and paid
        _keys, off, block = self._bar("/pedidos/%s" % cobrada.id)
        self.assertEqual(off, ["cobrar"])
        self.assertIn("<b>Cobrar</b>: %s" % YA_COBRADA, block)
        self.assertIn("Pagado", block)
        self.assertIn("Entregado", block)

    def test_the_header_is_on_every_screen_of_the_sale(self):
        orden, armada = self._orden(), self._armada()
        self._login(self.admin)
        for url in ("/pedidos/%s" % orden.id, "/nueva-venta/hecho/%s" % orden.id):
            keys, off, block = self._bar(url)
            self.assertEqual(keys, ["nuevo", "cobrar", "imprimir", "editar", "anular"], url)
            self.assertEqual(off, [], url)
            self.assertIn('action="/pedidos/%s/cobrar"' % orden.id, block)
            self.assertIn('data-dn-confirm="%s"' % COBRAR_ORDEN, block)
            self.assertIn('href="/pedidos/%s/imprimir/pedido"' % orden.id, block)
        # the done page: its bottom buttons moved to the header
        hecho = self.url_open("/nueva-venta/hecho/%s" % orden.id).text
        self.assertNotIn("Cargar otra venta", hecho)
        self.assertNotIn("data-nv-paso", hecho)
        # the order screen: the old places are gone
        page = self.url_open("/pedidos/%s" % armada.id).text
        self.assertNotIn("Remito PDF", page)
        self.assertNotIn("Entregar en depósito", page)
        self.assertNotIn('class="fi-steps"', page)
        # the depot delivery form is the sale's «Cobrar»: the rest of the header
        keys, _off, _block = self._bar("/deposito/entrega/%s" % armada.id)
        self.assertEqual(keys, ["nuevo", "imprimir", "anular"])
        # the voucher
        keys, _off, _block = self._bar("/facturas/%s" % armada.invoice_ids.id)
        self.assertEqual(keys, ["nuevo", "cobrar", "imprimir", "anular"])
        # the PC summary of «Nueva venta»
        venta = self.url_open("/nueva-venta/planilla/venta/%s" % orden.id).json()
        barra = venta["barra"]
        self.assertEqual(barra["estado"], "Orden de venta")
        self.assertEqual([a["key"] for a in barra["acts"]],
                         ["nuevo", "cobrar", "imprimir", "editar", "anular"])
        cobrar = barra["acts"][1]
        self.assertEqual((cobrar["url"], cobrar["post"], cobrar["confirm"], cobrar["off"]),
                         ("/pedidos/%s/cobrar" % orden.id, True, COBRAR_ORDEN, False))
        self.assertEqual([c["label"] for c in barra["chips"]],
                         ["Armado", "Entrega", "Comprobante", "Pago"])
        planilla = self.url_open("/nueva-venta/planilla").text
        for piece in ('id="pl-barra"', 'id="pl-b-acts"', 'id="pl-b-chips"', 'id="pl-b-motivos"'):
            self.assertIn(piece, planilla)
        js = self.url_open("/dn/planilla.js")
        if js.status_code == 200:
            self.assertIn("pintarBarra", js.text)

    def test_flag_off_keeps_the_old_page(self):
        orden = self._armada()
        self.env["ir.config_parameter"].sudo().set_param(PARAM_VENTA_FLEXIBLE, "0")
        self._login(self.admin)
        page = self.url_open("/pedidos/%s" % orden.id).text
        self.assertNotIn("dn-formbar", page)
        self.assertIn("Remito PDF", page)
        self.assertIn("Entregar en depósito", page)

    def test_confirmar_from_the_header(self):
        draft = self._presupuesto()
        self._login(self.vendedor)
        res = self._press(draft, "aprobar")
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertEqual(draft.state, "sale")
        # somebody else's quotation does not exist for a seller
        ajeno = self._presupuesto(self.admin)
        ajeno.partner_id = self.partner_b.id
        self._login(self.otro_vendedor)
        self.assertEqual(self.url_open("/pedidos/%s" % ajeno.id).status_code, 404)


@tagged("post_install", "-at_install", "distri_v129_101")
class TestV129101Cobrar(V129101Case):
    """«Cobrar» on an order already confirmed and not packed."""

    def test_replay_s00683(self):
        """Presupuesto → Confirmar → Cobrar → efectivo: packed complete,
        invoiced, delivered at the depot and the cash recorded."""
        self.env["ir.config_parameter"].sudo().set_param(
            PARAM_JOURNAL, self.company_data["default_journal_cash"].code)
        draft = self._presupuesto(self.admin_cajero)
        self._login(self.admin_cajero)
        caja = self.env["distri.caja"].with_user(self.admin_cajero).open_session("0")
        self.assertEqual(self._press(draft, "aprobar").status_code, 303)
        order = draft
        self.assertEqual((order.state, order.distri_armado), ("sale", "pendiente"))
        self.assertFalse(order.invoice_ids)

        res = self._press(order, "cobrar")
        self.assertEqual(res.status_code, 303, res.text[:400])
        self.assertTrue(res.headers["Location"].endswith(
            "/deposito/entrega/%s?mostrador=1&nv=1" % order.id), res.headers["Location"])
        self.assertEqual((order.state, order.distri_armado), ("sale", "armado"))
        for line in order.order_line:
            self.assertEqual(line.qty_delivered, line.product_uom_qty, "packed as ordered")
        self.assertEqual(order.picking_ids.filtered(lambda p: p.state == "done").mapped("state"),
                         ["done"])
        invoice = order.invoice_ids
        self.assertEqual((len(invoice), invoice.state, invoice.amount_total), (1, "posted", 1200))
        self.assertTrue(any("desde una orden ya confirmada" in (m.body or "")
                            for m in order.message_ids))

        # a second tap: refused, still one invoice
        again = self._press(order, "cobrar")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(len(order.invoice_ids), 1)

        # the delivery form: no code, no returns; then the cash
        form = self.url_open("/deposito/entrega/%s?mostrador=1&nv=1" % order.id).text
        for gone in ('name="codigo"', 'name="codigo_op"', 'name="devolvio"', "Devolvió",
                     "Código de recibido", 'name="presente"'):
            self.assertNotIn(gone, form, gone)
        res = self._deliver(order, mostrador="1", nv="1", bultos="1", modo_efectivo="order",
                            efectivo="1200")
        self.assertTrue(res.json()["ok"], res.text)
        self.assertEqual(res.json()["url"], "/nueva-venta/hecho/%s?mostrador=1" % order.id)
        stop = self._stop(order)
        self.assertEqual((stop.state, stop.cash_amount), ("paid", 1200))
        self.assertEqual((stop.delivery_state, stop.no_code_reason, stop.returns_answer),
                         ("delivered_no_code", COUNTER_REASON, "none"))
        self.assertFalse(stop.return_ids)
        self.assertFalse(stop.code_mismatch)
        self.assertEqual(order.distri_delivery_state, "delivered")
        payment = stop.route_id.payment_ids
        self.assertEqual((payment.amount, payment.journal_id.code), (1200, DEPOT_JOURNAL_CODE))
        self.assertEqual(invoice.amount_residual, 0)
        # the cash is in the cashier's open session
        self.url_open("/caja/cierre")
        self.env.invalidate_all()
        self.assertEqual(caja.expected, 1200)
        # and the done page says so, with nothing left to collect
        keys, off, block = self._bar("/nueva-venta/hecho/%s?mostrador=1" % order.id)
        self.assertEqual(off, ["cobrar"] + (["anular"] if "anular" in off else []))
        self.assertIn(YA_COBRADA, block)

    def test_refused_while_somebody_packs_it_and_other_refusals(self):
        tomada = self._en_armado()
        self._login(self.admin)
        res = self._press(tomada, "cobrar")
        self.assertEqual(res.status_code, 400)
        self.assertIn("Lo está armando %s" % tomada.sudo().distri_armador_id.name, res.text)
        self.assertEqual(tomada.distri_armado, "en_armado")
        self.assertFalse(tomada.invoice_ids)
        with self.assertRaisesRegex(UserError, "Lo está armando"):
            tomada.with_user(self.admin).action_distri_counter_sale()
        # paused
        pausada = self._orden()
        pausada.sudo().distri_retenido = True
        with self.assertRaisesRegex(UserError, "pausado"):
            pausada.with_user(self.admin).action_distri_counter_sale()
        # on a route
        en_ruta = self._orden()
        self._route(en_ruta)
        with self.assertRaisesRegex(UserError, "ruta"):
            en_ruta.with_user(self.admin).action_distri_counter_sale()
        _keys, off, block = self._bar("/pedidos/%s" % en_ruta.id)
        self.assertIn("cobrar", off)
        self.assertIn("sacalo de la ruta", block)
        # cancelled, and already packed
        with self.assertRaises(UserError):
            self._anulada().with_user(self.admin).action_distri_counter_sale()
        with self.assertRaises(UserError):
            self._armada().with_user(self.admin).action_distri_counter_sale()
        # a seller never packs at the counter
        orden = self._orden()
        self._login(self.vendedor)
        self.assertEqual(self._press(orden, "cobrar").status_code, 403)
        self.assertEqual(orden.distri_armado, "pendiente")
        with self.assertRaises(UserError):
            orden.with_user(self.vendedor).action_distri_counter_sale()

    def test_the_quotation_path_is_unchanged_and_the_list_offers_both(self):
        draft, orden, tomada = self._presupuesto(), self._orden(), self._en_armado()
        self._login(self.admin)
        page = self.url_open("/deposito/mostrador").text
        self.assertIn(draft.name, page)
        self.assertIn("%s · Orden de venta" % orden.name, page)
        self.assertNotIn(tomada.name, page)
        action = draft.with_user(self.admin).action_distri_counter_sale()
        self.assertEqual(action["res_model"], "distri.depot.delivery")
        self.assertEqual((draft.state, draft.distri_armado), ("sale", "armado"))
        self.assertFalse(any("desde una orden ya confirmada" in (m.body or "")
                             for m in draft.message_ids))


@tagged("post_install", "-at_install", "distri_v129_101")
class TestV129101Imprimir(V129101Case):

    def _pdf(self, order, doc, status=200):
        res = self.url_open("/pedidos/%s/imprimir/%s" % (order.id, doc), allow_redirects=False)
        self.assertEqual(res.status_code, status, "%s %s: %s" % (order.name, doc, res.text[:300]))
        if status == 200:
            self.assertEqual(res.headers["Content-Type"], "application/pdf")
            self.assertTrue(res.content)
        return unquote(res.headers.get("Content-Disposition", ""))

    def test_documents_by_state(self):
        draft, orden, armada = self._presupuesto(), self._orden(), self._armada()
        self._login(self.admin)
        self.assertIn("Presupuesto %s" % draft.name,
                      self._pdf(draft, "presupuesto"))
        for doc in ("pedido", "remito", "comprobante"):
            self._pdf(draft, doc, 404)
        self.assertIn("Pedido %s" % orden.name,
                      self._pdf(orden, "pedido"))
        self._pdf(orden, "presupuesto", 404)
        self._pdf(orden, "comprobante", 404)
        # E2E 02/12: a confirmed order not packed yet has no remito
        self._pdf(orden, "remito", 404)
        self.assertIn("Remito", self._pdf(armada, "remito"))
        self.assertIn("Comprobante", self._pdf(armada, "comprobante"))
        self._pdf(armada, "otro", 404)
        self._pdf(self._anulada(), "presupuesto", 404)

    def test_permissions(self):
        draft, armada = self._presupuesto(), self._armada()
        # the seller prints his quotation and his order, never the remito
        self._login(self.vendedor)
        self._pdf(draft, "presupuesto")
        self._pdf(armada, "remito", 403)
        keys, _off, block = self._bar("/pedidos/%s" % armada.id)
        self.assertNotIn("/imprimir/remito", block)
        # an order he cannot reach does not exist
        ajeno = self._presupuesto(self.admin)
        ajeno.partner_id = self.partner_b.id
        self._login(self.otro_vendedor)
        self._pdf(ajeno, "presupuesto", 404)
        # roles without the kit screens
        self._login(self.armador)
        self._pdf(armada, "remito", 403)
        # the cashier's own permission is the remito's rule, as before
        self.assertTrue(armada.with_user(self.admin)._distri_may_print_remito())
        self.assertFalse(armada.with_user(self.vendedor)._distri_may_print_remito())


@tagged("post_install", "-at_install", "distri_v129_101")
class TestV129101MisVentas(V129101Case):

    def test_administracion_sees_every_sale_sellers_their_own(self):
        grupo = "distri_pedido.grupo_ventas_todas"
        self.assertTrue(self.admin.has_group(grupo), "implied by administración")
        self.assertTrue(self.gerente.has_group(grupo), "so by gerencia")
        self.assertFalse(self.vendedor.has_group(grupo))
        self.assertFalse(self.cajero.has_group(grupo))
        mio, de_admin = self._orden(self.vendedor), self._orden(self.admin)
        otro = self._orden(self.otro_vendedor)

        def nombres(user, **kw):
            data = mis_ventas.buscar(self.env(user=user), periodo="hoy", **kw)
            return {r["name"] for r in data["rows"]}, data["gerencia"]

        for user in (self.admin, self.gerente):
            names, todas = nombres(user)
            self.assertTrue(todas, user.login)
            self.assertTrue({mio.name, de_admin.name, otro.name} <= names, user.login)
            self.assertEqual(nombres(user, vendedor=self.vendedor.id)[0] & {
                mio.name, de_admin.name, otro.name}, {mio.name})
        names, todas = nombres(self.vendedor)
        self.assertFalse(todas)
        self.assertIn(mio.name, names)
        self.assertFalse({de_admin.name, otro.name} & names)
        # a seller cannot ask for somebody else's
        self.assertEqual(nombres(self.vendedor, vendedor=self.otro_vendedor.id)[0], names)
        self.assertTrue(mis_ventas.puede_ver_mis_ventas(self.admin))
        self.assertFalse(mis_ventas.puede_ver_mis_ventas(self.armador))
        # over HTTP: the «Vendedor» select only for who sees all
        self._login(self.admin)
        page = self.url_open("/mis-ventas?periodo=hoy").text
        self.assertIn('name="vendedor"', page)
        self.assertIn(otro.name, page)
        self._login(self.vendedor)
        page = self.url_open("/mis-ventas?periodo=hoy").text
        self.assertNotIn('name="vendedor"', page)
        self.assertNotIn(otro.name, page)


@tagged("post_install", "-at_install", "distri_v129_101")
class TestV129101Caja(V129101Case):
    """The caja closing warning."""

    def _pendientes(self):
        rows = self.env["sale.order"]._distri_pendientes_mostrador()
        return {r["name"]: r["kind"] for r in rows}

    def _hace(self, order, **delta):
        order.sudo().write({"date_order": fields.Datetime.now() - timedelta(**delta)})

    def test_what_is_listed_and_when_it_leaves(self):
        # confirmed by staff and never packed (S00683 before the packer)
        vieja = self._orden()
        self._hace(vieja, hours=3)
        reciente = self._orden()
        web = self._orden()
        self._hace(web, hours=5)
        web.sudo().distri_wa_state = "direct"
        en_ruta = self._orden()
        self._hace(en_ruta, hours=5)
        self._route(en_ruta)
        # packed and invoiced, never delivered (S00683 as it is today)
        armada = self._armada(pickup=False)
        self._hace(armada, days=1)
        retira_hoy = self._armada(pickup=True)
        retira_ayer = self._armada(pickup=True)
        self._hace(retira_ayer, days=1, hours=2)
        presupuesto = self._presupuesto()
        got = self._pendientes()
        self.assertEqual(got.get(vieja.name), "sin_armar")
        self.assertEqual(got.get(armada.name), "sin_entregar")
        self.assertEqual(got.get(retira_ayer.name), "sin_entregar")
        for order, why in ((reciente, "confirmed less than two hours ago"),
                           (web, "a customer's web order waits for its route"),
                           (en_ruta, "on a route"), (retira_hoy, "he picks it up, today's"),
                           (presupuesto, "not confirmed")):
            self.assertNotIn(order.name, got, why)
        fila = next(r for r in self.env["sale.order"]._distri_pendientes_mostrador()
                    if r["name"] == armada.name)
        self.assertIn(armada.name, fila["linea"])
        self.assertIn(self.partner.name, fila["linea"])
        self.assertIn("$ 1.200", fila["linea"])
        self.assertIn("armada, sin entregar ni cobrar", fila["linea"])
        self.assertIn("confirmada ayer", fila["linea"])
        # each one leaves at its transition
        action = armada.action_distri_depot_delivery()
        self.env["distri.depot.delivery"].with_context(action["context"]).create(
            {"transfer": "no", "no_payment": True}).action_confirm()
        got = self._pendientes()
        self.assertEqual(got.get(armada.name), "no_pago", "delivered today and he did not pay")
        vieja.action_distri_counter_sale()
        self.assertEqual(self._pendientes().get(vieja.name), "sin_entregar")
        self._route(retira_ayer)
        self.assertNotIn(retira_ayer.name, self._pendientes())

    def test_closing_warns_with_a_tick_and_never_blocks_nor_changes_totals(self):
        self.env["ir.config_parameter"].sudo().set_param(
            PARAM_JOURNAL, self.company_data["default_journal_cash"].code)
        pendiente = self._armada(pickup=False)
        self._hace(pendiente, days=1)
        self._login(self.admin_cajero)
        Caja = self.env["distri.caja"].with_user(self.admin_cajero)
        caja = Caja.open_session("1000")
        antes = (caja.expected, caja.counted, caja.difference)
        page = self.url_open("/caja/cierre")
        self.assertEqual(page.status_code, 200, page.text[:300])
        text = page.text
        self.assertIn("Antes de cerrar: 1 venta de mostrador sin terminar", text)
        self.assertIn('data-caja-pendiente="%s"' % pendiente.name, text)
        self.assertIn('name="pendientes_vistos" value="1"', text)
        self.assertIn("Ya lo vi", text)
        self.assertIn('href="/deposito/entrega/%s"' % pendiente.id, text)
        self.assertIn('href="/pedidos/%s"' % pendiente.id, text)
        self.env.invalidate_all()
        self.assertEqual((caja.expected, caja.counted, caja.difference), antes,
                         "the warning is not part of the count")
        token = FORM_TOKEN_RE.search(text).group(1)
        bill = self.env["distri.caja.denominacion"].search([("value", "=", 1000)], limit=1)
        data = {"csrf_token": token, "cant_%s" % bill.id: "1", "queda": "0",
                "esperado": str(caja.expected), "pendientes_mostrados": "1"}
        # without the tick: only the tick is asked, nothing is closed
        res = self.url_open("/caja/cierre", data=data, headers=FETCH)
        self.assertEqual(res.status_code, 400)
        self.assertEqual((res.json()["error"], res.json()["field"]),
                         (PENDIENTES_SIN_VER, "pendientes_vistos"))
        self.env.invalidate_all()
        self.assertEqual(caja.state, "open")
        # with it: closed, with the pending sale in the closing note
        res = self.url_open("/caja/cierre", data=dict(data, pendientes_vistos="1"),
                            headers=FETCH)
        self.assertTrue(res.json()["ok"], res.text)
        self.env.invalidate_all()
        self.assertEqual(caja.state, "closed")
        self.assertEqual((caja.expected, caja.counted, caja.difference), (1000, 1000, 0))
        nota = [m.body for m in caja.message_ids if "sin terminar" in (m.body or "")]
        self.assertEqual(len(nota), 1)
        self.assertIn(pendiente.name, nota[0])
        self.assertIn("marcó «Ya lo vi»", nota[0])
        self.assertEqual(pendiente.distri_delivery_state, "unassigned", "the sale is untouched")

    def test_the_model_never_refuses_and_says_when_nobody_ticked(self):
        self.env["ir.config_parameter"].sudo().set_param(
            PARAM_JOURNAL, self.company_data["default_journal_cash"].code)
        pendiente = self._orden()
        self._hace(pendiente, hours=4)
        Caja = self.env["distri.caja"].with_user(self.admin_cajero)
        caja = Caja.open_session("0")
        caja.close_session({}, left="0")
        self.assertEqual(caja.state, "closed")
        self.assertEqual((caja.expected, caja.counted, caja.difference), (0, 0, 0))
        nota = [m.body for m in caja.message_ids if "sin terminar" in (m.body or "")]
        self.assertEqual(len(nota), 1)
        self.assertIn("sin la marca «Ya lo vi»", nota[0])
        self.assertIn("sin armar ni cobrar", nota[0])
        # nothing pending: no note
        pendiente.with_context(disable_cancel_warning=True).action_cancel()
        caja.action_reopen("Prueba")
        caja.close_session({}, left="0")
        self.assertEqual(len([m for m in caja.message_ids if "sin terminar" in (m.body or "")]), 1)


@tagged("post_install", "-at_install", "distri_v129_101")
class TestV129101Clientes(V129101Case):

    def test_nueva_venta_suggestions_carry_the_address(self):
        self._login(self.admin)
        rows = self.url_open("/pedido/clientes?q=Don Pepe DP109").json()
        row = next(r for r in rows if r["id"] == self.partner.id)
        self.assertEqual(row["direccion"], "Mitre 101, Plottier")
        self.assertEqual((row["domicilio"], row["ciudad"]), ("Mitre 101", "Plottier"))
        self.partner.street = False
        rows = self.url_open("/pedido/clientes?q=Don Pepe DP109").json()
        self.assertEqual(next(r for r in rows if r["id"] == self.partner.id)["direccion"],
                         "Plottier")
        # both layouts paint it
        for name in ("nueva_venta.js", "planilla.js"):
            with open(__file__.rsplit("/tests/", 1)[0] + "/static/src/nueva_venta/" + name,
                      encoding="utf-8") as source:
                self.assertIn("f.direccion", source.read(), name)

    def test_agilpedido_second_line_is_localidad_and_direccion(self):
        self.partner.property_product_pricelist = self.pricelist.id
        self.assertEqual(_cliente_detalle(self.partner), "Plottier · Mitre 101")
        self.assertNotIn(self.pricelist.name, _cliente_detalle(self.partner))
        sin_calle = self.env["res.partner"].create({"name": "Sin Calle V101", "city": "Zapala"})
        self.assertEqual(_cliente_detalle(sin_calle), "Zapala")
        self.assertEqual(_cliente_detalle(self.env["res.partner"].create({"name": "Nada V101"})),
                         "")
        # over HTTP, the search of the loading screen
        imp = self.env["distri.importar.pedido"].with_user(self.admin).create(
            {"mensaje": "Pedido de prueba"})
        self._login(self.admin)
        res = self.url_open("/agilpedido/cargar/%s/clientes?q=Don Pepe DP109" % imp.id)
        self.assertEqual(res.status_code, 200, res.text[:300])
        fila = next(c for c in res.json()["clientes"] if c["id"] == self.partner.id)
        self.assertEqual(fila["detail"], "Plottier · Mitre 101")
