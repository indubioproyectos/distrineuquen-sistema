"""19.0.1.129.102 («Nueva venta» redesign, phase 2; owner: «como Odoo»).

- The sale being typed is a draft sale.order saved as it is typed
  (models/borrador_venta.py, controllers/borrador_venta.py): created with the
  customer and the first product, saved in place, several at once, taken up
  again from any device, refused over a newer version; a seller only his own.
- A draft is in no queue of real orders (Armado, «Pedidos para revisar», the
  counter list, «Mis ventas» and its totals, the customer's orders,
  «Repetir», the seller's portfolio, the price-list preview); a «Presupuesto»
  still is.
- The four exits of «Nueva venta» go on with the same record (same id, same
  number) and give exactly the order they gave before; a second post does
  nothing; a discarded draft is a cancelled record that is still flagged.
- «Punto de venta / Entregar en» (models/punto_venta.py): required with two
  or more shops, preselected with one; the search finds a customer by a
  shop; an AgilPedido order gets it when its customer is chosen or assigned.
- The customer's balance read again after a delivery or a charge
  (/nueva-venta/cliente/<id>/saldo; BUG-3 of the 129.101 E2E).
Synthetic data only."""
import json
import re

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.distri_pedido.controllers import tablero
from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.models import mis_ventas
from odoo.addons.distri_pedido.models.borrador_venta import borradores_domain
from odoo.addons.distri_pedido.models.nueva_venta import PARAM_NUEVA_VENTA
from odoo.addons.distri_pedido.models.venta_flexible import PARAM_VENTA_FLEXIBLE

from . import test_v129_30_nueva_venta as t30

FETCH = {"X-Distri-Fetch": "1"}


class _NuevaVentaBase(t30.TestV12930NuevaVenta):
    """The 129.30 setup (catalog, customer, users) without its tests."""


for _name in [n for n in dir(t30.TestV12930NuevaVenta)
              if n.startswith("test_") and callable(getattr(t30.TestV12930NuevaVenta, n))]:
    setattr(_NuevaVentaBase, _name, None)


class V129102Case(_NuevaVentaBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env["res.partner"]
        # two shops: the point of sale has to be chosen
        cls.multi = Partner.create({
            "name": "IVO DOS LOCALES V102", "company_type": "company", "street": "Mitre 102",
            "city": "Neuquén", "distri_whatsapp": "2995001102", "phone": "299 4000102",
            "property_product_pricelist": cls.lista.id})
        cls.oasis = Partner.create({"name": "OASIS V102", "parent_id": cls.multi.id,
                                    "type": "delivery", "street": "Brown 1090",
                                    "city": "Plottier"})
        cls.muster = Partner.create({"name": "LAGO MUSTER V102", "parent_id": cls.multi.id,
                                     "type": "delivery", "street": "Lago Muster 22",
                                     "city": "Neuquén"})
        # one shop, an account holder without a street: preselected
        cls.uno = Partner.create({"name": "TITULAR UN LOCAL V102", "company_type": "company",
                                  "distri_whatsapp": "2995001103",
                                  "property_product_pricelist": cls.lista.id})
        cls.unico = Partner.create({"name": "EL UNICO V102", "parent_id": cls.uno.id,
                                    "type": "delivery", "street": "Unica 1", "city": "Centenario"})
        cls.otro_vendedor = new_test_user(
            cls.env, login="vendedor2_nv102", name="Vendedor Dos Nv102",
            groups="base.group_user,distri_pedido.grupo_vendedor",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])

    def setUp(self):
        super().setUp()
        Param = self.env["ir.config_parameter"].sudo()
        for key in (PARAM_UI_V2, PARAM_NUEVA_VENTA, PARAM_VENTA_FLEXIBLE):
            Param.set_param(key, "1")

    # ------------------------------------------------------------ helpers

    def _datos(self, cart=None, cliente=None, **extra):
        datos = {"cliente": {"id": (cliente or self.cliente).id},
                 "renglones": self._cart() if cart is None else cart,
                 "salida": "armar", "campos": {"comentario": "con hielo"}, "extras": {},
                 "encomienda": False, "pago_destino": False, "lista": ""}
        datos.update(extra)
        return datos

    def _save(self, datos, borrador=None, version=None):
        csrf, _envio = self._tokens()
        data = {"csrf_token": csrf, "datos": json.dumps(datos)}
        if borrador:
            data.update({"borrador_id": str(borrador.id),
                         "version": str(version or borrador.distri_borrador_version)})
        res = self.url_open("/nueva-venta/borrador", data=data, headers=FETCH,
                            allow_redirects=False)
        self.env.invalidate_all()
        return res

    def _draft(self, cart=None, cliente=None, **extra):
        res = self._save(self._datos(cart, cliente, **extra))
        self.assertEqual(res.status_code, 200, res.text[:400])
        self.assertTrue(res.json().get("id"), res.text[:400])
        return self.env["sale.order"].browse(res.json()["id"])

    def _qty(self, order):
        return {l.product_id.product_tmpl_id.id: l.product_uom_qty
                for l in order.sudo().order_line if not l.display_type}

    def _exit(self, salida, borrador, cliente=None, cart=None, **extra):
        return self._post(salida, cart=cart, borrador_id=str(borrador.id),
                          cliente_id=str((cliente or self.cliente).id), **extra)


@tagged("post_install", "-at_install", "distri_v129_102")
class TestV129102Borradores(V129102Case):

    def test_autosave_creates_and_saves_in_place(self):
        self._login(self.vendedor)
        Order = self.env["sale.order"]
        before = Order.search_count([])
        # the customer alone: nothing to keep yet
        res = self._save(self._datos(cart=[]))
        self.assertEqual((res.status_code, res.json().get("vacio")), (200, True))
        self.assertEqual(Order.search_count([]), before)
        # the first product: the draft exists, with its number
        res = self._save(self._datos())
        self.assertEqual(res.status_code, 200, res.text[:400])
        data = res.json()
        draft = Order.browse(data["id"])
        self.assertEqual(Order.search_count([]), before + 1)
        self.assertEqual((data["nombre"], data["version"], data["borradores"]),
                         (draft.name, 1, 1))
        self.assertRegex(data["guardado"], r"^\d\d:\d\d$")
        self.assertTrue(draft.distri_borrador)
        self.assertEqual((draft.state, draft.partner_id, draft.partner_shipping_id,
                          draft.user_id, draft.create_uid),
                         ("draft", self.cliente, self.cliente, self.vendedor, self.vendedor))
        self.assertEqual(self._qty(draft), {self.p1.id: 2, self.p2.id: 3})
        # priced with the customer's list, as the screen shows it
        self.assertEqual(draft.amount_untaxed, 2 * 36000 + 3 * 15000)
        self.assertEqual(draft.pricelist_id, self.lista)
        # nothing of a real order yet
        self.assertFalse(draft.distri_wa_state)
        self.assertFalse(draft.distri_original)
        self.assertFalse(draft.distri_receipt_hash)
        self.assertFalse(draft.distri_envio_clave)
        # the next save changes it in place
        linea = draft.order_line.filtered(lambda l: l.product_id.product_tmpl_id == self.p1)
        res = self._save(self._datos(cart=[{"id": self.p1.id, "cantidad": 7}], salida="presupuesto"),
                         draft)
        self.assertEqual((res.status_code, res.json()["version"]), (200, 2), res.text[:300])
        self.assertEqual(Order.search_count([]), before + 1)
        self.assertEqual(self._qty(draft), {self.p1.id: 7})
        self.assertEqual(draft.order_line, linea, "the same line, another quantity")
        # an old screen (another tab, the other device) never overwrites it
        res = self._save(self._datos(cart=[{"id": self.p2.id, "cantidad": 1}]), draft, version=1)
        self.assertEqual(res.status_code, 409)
        self.assertTrue(res.json()["viejo"])
        self.assertEqual(self._qty(draft), {self.p1.id: 7})
        # a seller never types a price
        res = self._save(self._datos(cart=[{"id": self.p1.id, "cantidad": 7, "precio": 1}]), draft)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(draft.order_line.price_unit, 36000)

    def test_resume_on_another_device_and_several_drafts(self):
        self._login(self.vendedor)
        uno = self._draft(salida="presupuesto",
                          campos={"comentario": "con hielo", "entrega": "retira"})
        dos = self._draft(cart=[{"id": self.p2.id, "cantidad": 9}])
        self.assertNotEqual(uno, dos)
        self.assertTrue(uno.distri_borrador and dos.distri_borrador)
        # the same draft as any screen reads it (phone or PC)
        res = self.url_open("/nueva-venta/borrador/%s" % uno.id)
        self.assertEqual(res.status_code, 200, res.text[:300])
        datos = res.json()["datos"]
        self.assertEqual(datos["cliente"], {"id": self.cliente.id, "nombre": self.cliente.name})
        self.assertEqual(datos["renglones"], [{"id": self.p1.id, "cantidad": 2},
                                              {"id": self.p2.id, "cantidad": 3}])
        self.assertEqual((datos["salida"], datos["campos"]["comentario"],
                          datos["campos"]["entrega"]), ("presupuesto", "con hielo", "retira"))
        self.assertEqual(datos["srv"], {"id": uno.id, "v": 1, "nombre": uno.name})
        # the list and the badges
        page = self.url_open("/nueva-venta/borradores").text
        for draft in (uno, dos):
            self.assertIn('data-nv-borrador="%s"' % draft.id, page)
            self.assertIn('href="/nueva-venta?borrador=%s"' % draft.id, page)
        self.assertLess(page.index(uno.name), page.index(dos.name), "oldest first")
        self.assertRegex(self.url_open("/nueva-venta").text, r'id="nv-b-n"[^>]*>\(2\)<')
        self.assertRegex(self.url_open("/nueva-venta/planilla").text, r'id="pl-d-n"[^>]*>\(2\)<')
        # another seller neither reads nor saves nor lists them
        self._login(self.otro_vendedor)
        self.assertEqual(self.url_open("/nueva-venta/borrador/%s" % uno.id).status_code, 404)
        res = self._save(self._datos(cart=[{"id": self.p1.id, "cantidad": 50}]), uno)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self._qty(uno), {self.p1.id: 2, self.p2.id: 3})
        self.assertNotIn(uno.name, self.url_open("/nueva-venta/borradores").text)
        # administración sees everybody's and goes on with one
        self._login(self.admin)
        page = self.url_open("/nueva-venta/borradores").text
        self.assertIn(uno.name, page)
        self.assertIn(self.vendedor.name, page)
        res = self._save(self._datos(cart=[{"id": self.p1.id, "cantidad": 4, "precio": 30000}]),
                         uno)
        self.assertEqual(res.status_code, 200, res.text[:300])
        linea = uno.order_line
        self.assertEqual((linea.product_uom_qty, linea.price_unit, linea.distri_precio_manual),
                         (4, 30000, True))
        datos = self.url_open("/nueva-venta/borrador/%s" % uno.id).json()["datos"]
        self.assertEqual(datos["renglones"], [{"id": self.p1.id, "cantidad": 4, "precio": 30000}])

    def test_a_draft_is_in_no_queue_and_a_presupuesto_still_is(self):
        self._login(self.vendedor)
        draft = self._draft()
        presupuesto = self._order_of(self._post("presupuesto"))[0]
        self.assertFalse(presupuesto.distri_borrador)
        Order = self.env["sale.order"].sudo()
        # Armado
        self.assertFalse(draft.sudo()._distri_armable())
        draft.sudo().distri_original = "[]"
        self.assertFalse(draft.sudo()._distri_armable(), "never, whatever it carries")
        self.assertFalse(draft.sudo()._distri_para_armar())
        # 19.0.1.129.106 (owner): a «Presupuesto» of «Nueva venta» waits out of
        # Armado until it is confirmed (tests/test_v129_106_decisiones.py)
        self.assertFalse(presupuesto.sudo()._distri_armable())
        # «Pedidos para revisar» and its tablero badge
        en_lista = Order.search([("distri_revisar_en_lista", "=", True)])
        self.assertNotIn(draft, en_lista)
        self.assertIn(presupuesto, en_lista)
        self.assertFalse(draft.sudo().distri_revisar_en_lista)
        self.assertNotIn(draft, Order.search([("distri_revisar_hoy", "=", True)]))
        self.assertNotIn(draft, Order.search(tablero.pendientes_domain(self.env)))
        # «Mis ventas»: not in any tab but its own, nor in the totals
        env = self.env(user=self.vendedor)
        for estado in ("todos", "sin_confirmar", "confirmados", "cancelados"):
            data = mis_ventas.buscar(env, periodo="hoy", estado=estado)
            self.assertNotIn(draft.id, [r["id"] for r in data["rows"]], estado)
        todos = mis_ventas.buscar(env, periodo="hoy", estado="todos")
        self.assertEqual((todos["totales"]["n"], todos["borradores_n"]), (1, 1))
        self.assertIn(presupuesto.id, [r["id"] for r in todos["rows"]])
        suyos = mis_ventas.buscar(env, periodo="hoy", estado="borradores")
        self.assertEqual([r["id"] for r in suyos["rows"]], [draft.id])
        self.assertEqual((suyos["rows"][0]["estado"], suyos["rows"][0]["seguir"]),
                         ("Borrador", "/nueva-venta?borrador=%s" % draft.id))
        page = self.url_open("/mis-ventas?estado=borradores").text
        self.assertIn('href="/nueva-venta?borrador=%s"' % draft.id, page)
        self.assertIn("Borradores (1)", page)
        # the caja warning, the counter list, the customer's orders, «Repetir»
        self.assertNotIn(draft.name, [r["name"] for r in Order._distri_pendientes_mostrador()])
        catalogo = self.url_open("/nueva-venta/catalogo?cliente_id=%s" % self.cliente.id).json()
        self.assertNotIn(draft.name, [a["nombre"] for a in catalogo["anteriores"]])
        self.assertIn(presupuesto.name, [a["nombre"] for a in catalogo["anteriores"]])
        self.assertNotIn(draft, self.env["distri.listas"].sudo()._pedidos_abiertos(self.cliente))
        self.assertIn(presupuesto, self.env["distri.listas"].sudo()._pedidos_abiertos(self.cliente))
        self._login(self.admin)
        mostrador = self.url_open("/deposito/mostrador").text
        self.assertNotIn(draft.name, mostrador)
        self.assertIn(presupuesto.name, mostrador)
        ficha = self.url_open("/clientes/%s" % self.cliente.id).text
        self.assertNotIn(draft.name, ficha)
        self.assertIn(presupuesto.name, ficha)
        # the header of a draft: «Borrador», taken up again in «Nueva venta»
        page = self.url_open("/pedidos/%s" % draft.id).text
        self.assertRegex(page, r'<li class="on"[^>]*>Borrador</li>')
        self.assertIn('href="/nueva-venta?borrador=%s"' % draft.id, page)
        self.assertIn('action="/nueva-venta/borrador/%s/descartar"' % draft.id, page)
        self.assertNotIn('action="/pedidos/%s/aprobar"' % draft.id, page)
        self.assertNotIn('action="/pedidos/%s/cobrar"' % draft.id, page)
        # neither confirmed nor sold at the counter from outside «Nueva venta»
        self.assertIn("borrador", draft.sudo()._distri_kit_bloqueo_aprobar())
        self.assertIn("borrador", draft.sudo()._distri_counter_sale_bloqueo())

    def test_a_draft_does_not_widen_the_sellers_portfolio(self):
        self._login(self.vendedor)
        antes = self.vendedor._distri_chosen_customers()
        draft = self._draft(cliente=self.multi, campos={"entrega_id": str(self.oasis.id)})
        self.assertEqual(draft.partner_shipping_id, self.oasis)
        self.assertEqual(self.vendedor._distri_chosen_customers(), antes)
        self.assertEqual(self.env["sale.order"].sudo().search(borradores_domain(
            self.vendedor.with_env(self.env(user=self.vendedor)))), draft)

    def test_armar_goes_on_with_the_same_record(self):
        self._login(self.vendedor)
        Order = self.env["sale.order"]
        draft = self._draft(cart=[{"id": self.p1.id, "cantidad": 9}])
        nombre, before = draft.name, Order.search_count([])
        envio = self._tokens()[1]
        res = self._exit("armar", draft, envio=envio)
        order, url = self._order_of(res)
        self.assertEqual((order, order.name), (draft, nombre), "same record, same number")
        self.assertEqual(url, "/nueva-venta/hecho/%s" % draft.id)
        self.assertEqual(Order.search_count([]), before, "no second order")
        self.assertEqual((order.state, order.distri_borrador, order.distri_wa_state),
                         ("sale", False, "staff"))
        self.assertFalse(order.distri_borrador_datos)
        self.assertEqual(self._qty(order), {self.p1.id: 2, self.p2.id: 3},
                         "what was posted, not what the draft had")
        self.assertTrue(order.distri_original)
        self.assertTrue(order.distri_receipt_hash)
        self.assertTrue(order.sudo()._distri_armable())
        # exactly the order «Nueva venta» made before this version
        viejo = self._order_of(self._post("armar"))[0]
        self._same_order(order, viejo)
        # a second tap of the same form does nothing
        res = self._exit("armar", draft, envio=envio)
        self.assertEqual(self._order_of(res)[0], draft)
        self.assertEqual(Order.search_count([]), before + 1)
        # another form that still names it (a screen left open elsewhere):
        # what it carries is a new sale, never lost behind the old one
        otra = self._order_of(self._exit("presupuesto", draft))[0]
        self.assertNotEqual(otra, draft)
        self.assertEqual(Order.search_count([]), before + 2)
        self.assertEqual(draft.state, "sale")
        # an autosave that arrives late changes nothing
        res = self._save(self._datos(cart=[{"id": self.p1.id, "cantidad": 1}]), draft, version=1)
        self.assertEqual(res.status_code, 409)
        self.assertTrue(res.json()["cerrado"])
        self.assertEqual(self._qty(draft), {self.p1.id: 2, self.p2.id: 3})

    def test_presupuesto_keeps_the_record_and_enters_the_queues(self):
        self._login(self.vendedor)
        draft = self._draft()
        order, _url = self._order_of(self._exit("presupuesto", draft))
        self.assertEqual(order, draft)
        self.assertEqual((order.state, order.distri_borrador), ("draft", False))
        self.assertTrue(order.sudo().distri_revisar_en_lista)
        viejo = self._order_of(self._post("presupuesto"))[0]
        self._same_order(order, viejo)

    def test_mostrador_keeps_the_record_and_the_typed_price(self):
        self._login(self.admin)
        Order = self.env["sale.order"]
        cart = [{"id": self.p1.id, "cantidad": 2, "precio": 30000}]
        draft = self._draft(cart=cart, salida="mostrador")
        self.assertEqual(draft.amount_untaxed, 60000)
        nombre, before = draft.name, Order.search_count([])
        envio = self._tokens()[1]
        order, url = self._order_of(self._exit("mostrador", draft, cart=cart, envio=envio))
        self.assertEqual((order, order.name), (draft, nombre))
        self.assertEqual(Order.search_count([]), before)
        self.assertIn("/deposito/entrega/%s" % draft.id, url)
        self.assertEqual((order.state, order.distri_borrador, order.distri_armado),
                         ("sale", False, "armado"))
        invoice = order.sudo().invoice_ids
        self.assertEqual((invoice.state, invoice.amount_untaxed), ("posted", 60000))
        notas = " ".join(m.body or "" for m in order.sudo().message_ids)
        self.assertIn("Precios cambiados por", notas)
        # the second tap goes where the first one went
        res = self._exit("mostrador", draft, cart=cart, envio=envio)
        self.assertEqual(self._order_of(res)[0], draft)
        self.assertEqual(Order.search_count([]), before)
        self.assertEqual(len(order.sudo().invoice_ids), 1)

    def test_discard_and_the_backends_confirm(self):
        self._login(self.vendedor)
        draft = self._draft()
        csrf, _envio = self._tokens()
        res = self.url_open("/nueva-venta/borrador/%s/descartar" % draft.id,
                            data={"csrf_token": csrf}, headers=FETCH)
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertEqual(res.json()["borradores"], 0)
        self.env.invalidate_all()
        self.assertEqual((draft.state, draft.distri_borrador), ("cancel", True))
        self.assertIn("Borrador descartado por %s" % self.vendedor.name,
                      " ".join(m.body or "" for m in draft.sudo().message_ids))
        env = self.env(user=self.vendedor)
        cancelados = mis_ventas.buscar(env, periodo="hoy", estado="cancelados")
        self.assertNotIn(draft.id, [r["id"] for r in cancelados["rows"]],
                         "it never was a sale: not a cancelled one either")
        self.assertNotIn(draft.name, self.url_open("/nueva-venta/borradores").text)
        # what was typed on a discarded draft is not lost: a new order
        order, _url = self._order_of(self._exit("presupuesto", draft))
        self.assertNotEqual(order, draft)
        self.assertEqual(draft.state, "cancel")
        # another seller's draft cannot be discarded
        ajeno = self._draft()
        self._login(self.otro_vendedor)
        csrf, _envio = self._tokens()
        res = self.url_open("/nueva-venta/borrador/%s/descartar" % ajeno.id,
                            data={"csrf_token": csrf}, headers=FETCH)
        self.assertEqual(res.status_code, 404)
        self.assertEqual(ajeno.state, "draft")
        # the safety net: confirmed in the backend, it is an order
        ajeno.sudo().action_confirm()
        self.assertEqual((ajeno.state, ajeno.distri_borrador), ("sale", False))
        self.assertTrue(ajeno.sudo()._distri_armable())

    def test_screens_carry_what_the_scripts_use(self):
        self._login(self.admin)
        phone = self.url_open("/nueva-venta").text
        for piece in ('id="nv-dbar"', 'id="nv-b-nueva"', 'id="nv-b-borradores"', 'id="nv-b-n"',
                      'id="nv-b-descartar"', 'id="nv-b-estado"', 'id="nv-borrador-id"',
                      'name="borrador_id"', 'id="nv-card"', 'id="nv-card-dir"',
                      'id="nv-card-tel"', 'id="nv-card-wa"', 'id="nv-saldo"',
                      'id="nv-entrega-local"', 'id="nv-entrega-id"', 'id="nv-punto-txt"',
                      'id="nv-punto-err"', "Punto de venta / Entregar en", "borrador_venta.js"):
            self.assertIn(piece, phone)
        self.assertLess(phone.index('id="nv-entrega-id"'), phone.index('id="nv-paso-carrito"'),
                        "the point of sale is under the customer, not in the last step")
        pc = self.url_open("/nueva-venta/planilla").text
        for piece in ('id="pl-dbar"', 'id="pl-d-nueva"', 'id="pl-d-borradores"', 'id="pl-d-n"',
                      'id="pl-d-descartar"', 'id="pl-d-estado"', 'id="pl-borrador-id"',
                      'id="pl-card"', 'id="pl-card-dir"', 'id="pl-card-tel"', 'id="pl-card-wa"',
                      'id="pl-entrega-local"', 'id="pl-entrega-id"', 'id="pl-punto-txt"',
                      'id="pl-punto-err"', "borrador_venta.js"):
            self.assertIn(piece, pc)
        self.assertRegex(pc, r'<select id="pl-entrega-id"[^>]*form="pl-form"')
        for name in ("borrador_venta.js", "nueva_venta.js", "planilla.js"):
            res = self.url_open("/dn/%s" % name)
            self.assertEqual(res.status_code, 200, name)
        self.assertIn("DNBorrador", self.url_open("/dn/borrador_venta.js").text)


@tagged("post_install", "-at_install", "distri_v129_102")
class TestV129102PuntoDeVenta(V129102Case):

    def test_card_and_points_of_sale(self):
        self._login(self.admin)

        def cliente(partner):
            return self.url_open("/nueva-venta/catalogo?cliente_id=%s" % partner.id).json()[
                "cliente"]

        c = cliente(self.multi)
        self.assertEqual((c["domicilio"], c["telefono"], c["wa_url"]),
                         ("Mitre 102, Neuquén", "299 4000102", "https://wa.me/5492995001102"))
        self.assertIn("saldo", c)
        pv = c["puntos"]
        self.assertEqual((pv["requerido"], pv["elegido"]), (True, False))
        self.assertEqual([(p["id"], p["propio"]) for p in pv["puntos"]],
                         [(self.muster.id, False), (self.oasis.id, False), (self.multi.id, True)])
        self.assertEqual(pv["puntos"][1]["domicilio"], "Brown 1090, Plottier")
        # one shop: preselected; the holder has no street, so it is no place
        pv = cliente(self.uno)["puntos"]
        self.assertEqual((pv["requerido"], pv["elegido"]), (False, self.unico.id))
        self.assertEqual([p["id"] for p in pv["puntos"]], [self.unico.id])
        # no shop: the customer himself
        pv = cliente(self.cliente)["puntos"]
        self.assertEqual((pv["requerido"], pv["elegido"]), (False, self.cliente.id))
        self.assertEqual([p["id"] for p in pv["puntos"]], [self.cliente.id])

    def test_required_with_two_shops_on_every_exit(self):
        self._login(self.admin)
        Order = self.env["sale.order"]
        before = Order.search_count([])
        for salida in ("armar", "presupuesto", "mostrador", "entregado"):
            res = self._post(salida, cliente_id=str(self.multi.id), motivo="Ya entregado")
            self.assertEqual(res.status_code, 400, "%s: %s" % (salida, res.text[:300]))
            self.assertIn("Elegí el punto de venta", res.json()["error"])
        res = self._post("armar", cliente_id=str(self.multi.id), entrega_id=str(self.cliente.id))
        self.assertEqual(res.status_code, 400)
        self.assertIn("no es del cliente", res.json()["error"])
        self.assertEqual(Order.search_count([]), before)
        order, _url = self._order_of(self._post("armar", cliente_id=str(self.multi.id),
                                                entrega_id=str(self.oasis.id), domicilio=""))
        self.assertEqual((order.partner_id, order.partner_shipping_id, order.state),
                         (self.multi, self.oasis, "sale"))
        self.assertEqual(order.distri_domicilio, "Brown 1090, Plottier")
        order, _url = self._order_of(self._post("mostrador", cliente_id=str(self.multi.id),
                                                entrega_id=str(self.muster.id)))
        self.assertEqual(order.partner_shipping_id, self.muster)
        self.assertEqual(order.sudo().picking_ids.partner_id, self.muster)
        # one shop: it is that shop without asking
        order, _url = self._order_of(self._post("presupuesto", cliente_id=str(self.uno.id),
                                                domicilio=""))
        self.assertEqual((order.partner_id, order.partner_shipping_id), (self.uno, self.unico))

    def test_a_draft_waits_for_the_choice(self):
        self._login(self.admin)
        draft = self._draft(cliente=self.multi)
        self.assertEqual(draft.partner_shipping_id, self.multi, "not chosen yet")
        self.assertEqual(self.url_open("/nueva-venta/borrador/%s" % draft.id).json()["datos"][
            "campos"]["entrega_id"], "")
        res = self._exit("armar", draft, cliente=self.multi)
        self.assertEqual(res.status_code, 400)
        self.env.invalidate_all()
        self.assertTrue(draft.distri_borrador, "refused: it is still the draft")
        self.assertEqual(self._qty(draft), {self.p1.id: 2, self.p2.id: 3})
        res = self._save(self._datos(cliente=self.multi,
                                     campos={"entrega_id": str(self.oasis.id)}), draft)
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertEqual(draft.partner_shipping_id, self.oasis)
        self.assertEqual(self.url_open("/nueva-venta/borrador/%s" % draft.id).json()["datos"][
            "campos"]["entrega_id"], str(self.oasis.id))
        order, _url = self._order_of(self._exit("armar", draft, cliente=self.multi,
                                                entrega_id=str(self.oasis.id), domicilio=""))
        self.assertEqual((order, order.partner_shipping_id, order.state),
                         (draft, self.oasis, "sale"))

    def test_search_finds_the_customer_by_a_shop(self):
        self._login(self.admin)
        rows = self.url_open("/pedido/clientes?locales=1&q=OASIS V102").json()
        fila = [r for r in rows if r.get("local")]
        self.assertEqual(len(fila), 1, rows)
        self.assertEqual((fila[0]["id"], fila[0]["nombre"], fila[0]["local"]),
                         (self.multi.id, self.multi.name,
                          {"id": self.oasis.id, "nombre": "OASIS V102"}))
        self.assertEqual(fila[0]["direccion"], "Brown 1090, Plottier")
        # by the shop's address too
        rows = self.url_open("/pedido/clientes?locales=1&q=Lago Muster 22").json()
        self.assertEqual([r["local"]["id"] for r in rows if r.get("local")], [self.muster.id])
        # /pedido's own search is as before
        rows = self.url_open("/pedido/clientes?q=OASIS V102").json()
        self.assertEqual(rows, [])
        # an external seller only his customers, also by a shop
        self._login(self.externo)
        rows = self.url_open("/pedido/clientes?locales=1&q=OASIS V102").json()
        self.assertEqual(rows, [])

    def test_agilpedido_loads_and_assigns_with_the_point_of_sale(self):
        Order = self.env["sale.order"]
        unidad = self.p1.uom_id
        imp = self.env["distri.importar.pedido"].create({
            "mensaje": "pedido V102", "partner_id": self.multi.id,
            "linea_ids": [Command.create({"product_tmpl_id": self.p1.id, "cantidad": 2,
                                          "product_uom_id": unidad.id})]})
        with self.assertRaises(UserError) as error:
            imp.action_crear_presupuesto()
        self.assertIn("Elegí el punto de venta", error.exception.args[0])
        imp.entrega_id = self.oasis
        order = Order.browse(imp.action_crear_presupuesto()["res_id"])
        self.assertEqual((order.partner_id, order.partner_shipping_id), (self.multi, self.oasis))
        # one shop: his shop, without asking
        imp = imp.copy({"partner_id": self.uno.id, "entrega_id": False, "linea_ids": [
            Command.create({"product_tmpl_id": self.p1.id, "cantidad": 1,
                            "product_uom_id": unidad.id})]})
        order = Order.browse(imp.action_crear_presupuesto()["res_id"])
        self.assertEqual(order.partner_shipping_id, self.unico)
        # the load screen: the card and what stops «Crear el presupuesto»
        self._login(self.admin)
        imp = self.env["distri.importar.pedido"].with_user(self.admin).create({
            "mensaje": "pedido V102", "linea_ids": [Command.create({
                "product_tmpl_id": self.p1.id, "cantidad": 2, "product_uom_id": unidad.id})]})
        csrf = self._tokens()[0]
        url = "/agilpedido/cargar/%s/datos" % imp.id
        res = self.url_open(url, data={"csrf_token": csrf, "partner_id": str(self.multi.id)},
                            headers=FETCH)
        self.assertEqual(res.status_code, 200, res.text[:300])
        ficha = res.json()["ficha"]
        for piece in ("IVO DOS LOCALES V102", "Mitre 102, Neuquén", "data-ag-punto",
                      "Elegí el punto de venta", "OASIS V102", "LAGO MUSTER V102"):
            self.assertIn(piece, ficha)
        self.assertIn("Elegí el punto de venta", res.json()["board"] + self.url_open(
            "/agilpedido/cargar/%s" % imp.id).text)
        res = self.url_open(url, data={"csrf_token": csrf, "entrega_id": str(self.unico.id)},
                            headers=FETCH)
        self.assertEqual(res.status_code, 400, "a shop of another customer")
        res = self.url_open(url, data={"csrf_token": csrf, "entrega_id": str(self.oasis.id)},
                            headers=FETCH)
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.env.invalidate_all()
        self.assertEqual(imp.entrega_id, self.oasis)
        self.assertRegex(res.json()["ficha"],
                         r'value="%s"\s+selected="selected"' % self.oasis.id)
        # «Asignar cliente» of an order that came without one
        generico = self.env["res.partner"].search(
            [("distri_generic_partner", "=", True)], limit=1) or self.env["res.partner"].create(
            {"name": "A asignar V102", "distri_generic_partner": True,
             "distri_generic_kind": "retail"})
        web = Order.sudo().create({
            "partner_id": generico.id, "distri_nombre": "Ivo",
            "order_line": [Command.create({"product_id": self.p1.product_variant_id.id,
                                           "product_uom_qty": 1})]})
        Wizard = self.env["distri.asignar.cliente"].with_user(self.admin)
        with self.assertRaises(UserError) as error:
            Wizard.create({"order_id": web.id, "modo": "existente",
                           "partner_id": self.multi.id}).action_asignar()
        self.assertIn("Elegí el punto de venta", error.exception.args[0])
        self.assertTrue(web.distri_partner_generic)
        Wizard.create({"order_id": web.id, "modo": "existente", "partner_id": self.multi.id,
                       "entrega_id": self.muster.id}).action_asignar()
        self.assertEqual((web.partner_id, web.partner_shipping_id), (self.multi, self.muster))
        # the kit screen offers the choice on the candidate's card
        otro = web.copy({"partner_id": generico.id, "distri_nombre": "IVO DOS LOCALES V102"})
        page = self.url_open("/revisar/%s/asignar?busqueda=IVO DOS LOCALES V102&elegido=%s" % (
            otro.id, self.multi.id)).text
        self.assertIn('name="entrega_id"', page)
        self.assertIn("Punto de venta / Entregar en", page)
        self.assertIn("OASIS V102", page)


@tagged("post_install", "-at_install", "distri_v129_102")
class TestV129102Saldo(V129102Case):

    def test_balance_endpoint_follows_the_account(self):
        """BUG-3 of the 129.101 E2E: the PC screen kept the debt it read
        when the customer was picked."""
        self._login(self.admin)
        url = "/nueva-venta/cliente/%s/saldo" % self.cliente.id
        antes = self.url_open(url).json()
        self.assertTrue(antes["ok"])
        self.assertEqual(antes["id"], self.cliente.id)
        self.assertIn("deuda", antes)
        # a counter sale: its voucher is his debt until it is collected
        order, _url = self._order_of(self._post("mostrador"))
        total = order.sudo().invoice_ids.amount_total
        self.assertEqual(total, 2 * 36000 + 3 * 15000)
        despues = self.url_open(url).json()
        self.assertEqual(round(despues["saldo"] - (antes["saldo"] or 0.0), 2), total)
        self.assertIn("117.000", despues["saldo_texto"])
        catalogo = self.url_open(
            "/nueva-venta/catalogo?cliente_id=%s" % self.cliente.id).json()["cliente"]
        self.assertEqual((catalogo["saldo"], catalogo["deuda"]),
                         (despues["saldo"], despues["deuda"]))
        # a seller who may not sell to him gets nothing
        self._login(self.externo)
        self.assertEqual(self.url_open(url).status_code, 403)
        js = self.url_open("/dn/planilla.js").text
        self.assertIn("refrescarSaldo", js)
