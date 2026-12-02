"""venta-flexible SU2 (19.0.1.129.68): «Volver a borrador» where the staff
work. The kit screens (the done page of «Nueva venta», its PC summary, the
order of «Mis ventas», the voucher and its row in «Cuentas») carry a control
bar at the top, as a form of the backend: the buttons on the left, the state
on the right. «Volver a borrador» opens /pedidos/<id>/editar, the kit face of
`distri.venta.editar.wizard`: «Confirmar» is the wizard's own
`action_confirmar`, one call to the writer (openspec/changes/venta-flexible:
sale-single-writer R9, S21, R2.3, R2.4, R6.5). Over HTTP, with caja v2 on,
as production. Synthetic data only.
"""
import re
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2, screen_parents
from odoo.addons.distri_pedido.tests.test_vf_su import VfSuCommon

CSRF_RE = re.compile(r'name="csrf-token" content="([^"]+)"')
FETCH = {"X-Distri-Fetch": "1"}
# 19.0.1.129.101: the header also carries chips and reasons after the status
BARRA_RE = re.compile(r'<div class="dn-formbar".*?(?=<main)', re.S)
BOTON = "Volver a borrador"


class VfSu2Case(VfSuCommon, HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "1")

    def _login(self, user):
        self.authenticate(user.login, user.login)

    def _url(self, order, desde=""):
        return "/pedidos/%s/editar%s" % (order.id, "?desde=%s" % desde if desde else "")

    def _get(self, url, status=200):
        res = self.url_open(url, allow_redirects=False)
        self.assertEqual(res.status_code, status, "%s: %s" % (url, res.text[:300]))
        return res.text

    def _before(self, order):
        """The state of the sale once what its fixture left pending is
        written (the tracking messages wait for the commit, and the first
        request commits)."""
        self.env.flush_all()
        self.env.cr.precommit.run()
        return self._state(order)

    def _barra(self, html):
        """The control bar of a kit page: (its buttons, the state that is on)."""
        barra = BARRA_RE.search(html)
        self.assertTrue(barra, "the page has a control bar")
        barra = barra.group(0)
        return (re.findall(r'data-barra="([^"]+)"', barra),
                re.findall(r'<li class="on"[^>]*>([^<]+)</li>', barra))

    def _fields(self, html):
        """The edit form as the browser would post it untouched."""
        csrf = CSRF_RE.search(html).group(1)
        one = lambda name: re.search(r'name="%s"[^>]*? value="([^"]*)"' % name, html)  # noqa: E731
        rows = re.findall(r'<li class="fi-edit__row".*?</li>', html, re.S)
        data = {"csrf_token": csrf, "line_id": [], "product_id": [], "cantidad": [], "precio": []}
        for row in rows:
            for name in ("line_id", "product_id", "cantidad", "precio"):
                data[name].append(re.search(r'name="%s"[^>]*? value="([^"]*)"' % name,
                                            row).group(1))
        for name in ("huella", "fecha", "cobrado", "sigue", "motivo", "desde"):
            found = one(name)
            if found:
                data[name] = found.group(1)
        return data

    def _post(self, order, data, **changes):
        res = self.url_open("/pedidos/%s/editar" % order.id, data=dict(data, **changes),
                            allow_redirects=False, timeout=90)
        self.env.invalidate_all()
        return res


@tagged("post_install", "-at_install", "distri_vf_su2")
class TestVfSu2Entradas(VfSu2Case):
    """The entry points."""

    def test_the_bar_is_on_every_screen_of_the_sale(self):
        order, _payment, _caja = self._counter()
        voucher = order.invoice_ids
        self._login(self.duena)
        # the order («Mis ventas» opens it)
        html = self._get("/pedidos/%s" % order.id)
        # 19.0.1.129.101: «Nueva», «Cobrar», «Imprimir», «Editar», «Cancelar»
        keys, on = self._barra(html)
        self.assertEqual(on, ["Orden de venta"])
        self.assertEqual(keys, ["nuevo", "cobrar", "imprimir", "editar", "anular"])
        self.assertIn('href="%s" data-barra="editar"' % self._url(order), html)
        self.assertIn('href="/pedidos/%s/anular" data-barra="anular"' % order.id, html)
        self.assertIn('href="/nueva-venta" data-barra="nuevo"', html)
        self.assertEqual(html.count("/pedidos/%s/anular" % order.id), 1, "one way to cancel")
        self.assertNotIn("Agregar a este cliente", html, "an editor adds to the same sale")
        self.assertLess(html.index('class="dn-formbar"'), html.index("<main"), "at the top")
        # the done page of «Nueva venta» (phone)
        hecho = "/nueva-venta/hecho/%s" % order.id
        html = self._get(hecho)
        self.assertEqual(self._barra(html)[1], ["Orden de venta"])
        self.assertIn('href="%s" data-barra="editar"' % self._url(order, hecho), html)
        # the voucher
        html = self._get("/facturas/%s" % voucher.id)
        self.assertIn('href="%s" data-barra="editar"' % self._url(
            order, "/facturas/%s" % voucher.id), html)
        # the PC summary of «Nueva venta»
        venta = self.url_open("/nueva-venta/planilla/venta/%s" % order.id).json()
        self.assertEqual({k: venta["barra"][k] for k in ("editar", "anular", "estado")}, {
            "editar": self._url(order, "/nueva-venta/planilla"),
            "anular": "/pedidos/%s/anular" % order.id, "estado": "Orden de venta"})
        self.assertEqual([a["key"] for a in venta["barra"]["acts"]],
                         ["nuevo", "cobrar", "imprimir", "editar", "anular"])
        page = self._get("/nueva-venta/planilla")
        for key in ('id="pl-barra"', 'id="pl-b-acts"', 'id="pl-b-estado"'):
            self.assertIn(key, page)
        # the voucher's row in «Cuentas»
        App = self.env["distri.account.app"].with_user(self.duena)
        key = "account.move:%s" % voucher.id
        self.assertEqual(App.app_line(self.cliente.id, key)["venta"], {
            "editar_url": self._url(order, "/cuentas"), "estado": "Orden de venta"})
        self.assertNotIn("venta", App.app_line(
            self.cliente.id, "account.move:%s" % _payment.move_id.id), "a payment is not a sale")
        self.assertEqual(screen_parents("/pedidos/%s/editar" % order.id), ("/pedidos/<id>",))

    def test_outside_the_group_and_with_the_flag_off_there_is_no_way_in(self):
        order, payment, _caja = self._counter()
        voucher, before = order.invoice_ids, self._before(order)
        key = "account.move:%s" % voucher.id
        self._login(self.cajera)
        html = self._get("/pedidos/%s" % order.id)
        keys, on = self._barra(html)
        self.assertEqual(on, ["Orden de venta"])
        self.assertNotIn("editar", keys)
        self.assertIn("anular", keys)
        self.assertIn('data-barra-off=""', html, "cancelling a sale with its voucher is the "
                                                   "editors': the button says why")
        for url in ("/pedidos/%s" % order.id, "/nueva-venta/hecho/%s" % order.id,
                    "/facturas/%s" % voucher.id):
            self.assertNotIn(BOTON, self._get(url), url)
        venta = self.url_open("/nueva-venta/planilla/venta/%s" % order.id).json()
        self.assertEqual(venta["barra"]["editar"], "")
        App = self.env["distri.account.app"]
        self.assertNotIn("venta", App.with_user(self.cajera).app_line(self.cliente.id, key))
        self._get(self._url(order), 403)
        self._get(self._url(order) + "/productos?q=yerba", 403)
        csrf = CSRF_RE.search(html).group(1)
        res = self._post(order, {"csrf_token": csrf, "huella": "x", "fecha": str(self.hoy),
                                 "line_id": [self._line(order, self.p1).id], "product_id": [""],
                                 "cantidad": ["1"], "precio": ["1"], "cobrado": "1"})
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self._state(order), before)
        # the flag OFF: the pages of 129.60, and no route
        self._flag("0")
        self._login(self.duena)
        for url in ("/pedidos/%s" % order.id, "/nueva-venta/hecho/%s" % order.id,
                    "/facturas/%s" % voucher.id):
            html = self._get(url)
            self.assertNotIn(BOTON, html, url)
            self.assertNotIn("dn-formbar", html, url)
        html = self._get("/pedidos/%s" % order.id)
        self.assertIn("data-fi-anular", html)
        csrf = CSRF_RE.search(html).group(1)
        self.assertNotIn("barra", self.url_open(
            "/nueva-venta/planilla/venta/%s" % order.id).json())
        self.assertNotIn("venta", App.with_user(self.duena).app_line(self.cliente.id, key))
        self._get(self._url(order), 404)
        self.assertEqual(self._post(order, {"csrf_token": csrf}).status_code, 404)
        self.assertEqual(self._state(order), before)
        self.assertEqual(payment.amount, 12500)

    def test_corregir_la_venta_goes_to_the_same_screen(self):
        """«Corregir la venta» of the PC layout: for the editors, the edit
        screen instead of cancelling the sale and loading it again."""
        order, other = self._packed(), self._packed()
        self._login(self.duena)
        url = self._url(order, "/nueva-venta/planilla")
        venta = self.url_open("/nueva-venta/planilla/venta/%s" % order.id).json()
        self.assertEqual(venta["corregir"], {"editar": url, "pasos": [], "motivo": ""})
        csrf = CSRF_RE.search(self._get("/nueva-venta/planilla")).group(1)
        res = self.url_open("/nueva-venta/planilla/corregir/%s" % order.id,
                            data={"csrf_token": csrf}, headers=FETCH, timeout=90)
        self.assertEqual(res.json(), {"ok": True, "editar": url})
        self.env.invalidate_all()
        self.assertEqual((order.state, order.invoice_ids.state), ("sale", "posted"))
        # 129.77: nobody else cancels and reloads a sale (test_vf_s5b.py)
        self._login(self.cajera)
        venta = self.url_open("/nueva-venta/planilla/venta/%s" % other.id).json()
        self.assertNotIn("editar", venta["corregir"])
        self.assertEqual(venta["corregir"]["pasos"], [])


@tagged("post_install", "-at_install", "distri_vf_su2")
class TestVfSu2Pantalla(VfSu2Case):
    """The edit screen."""

    def test_the_screen_shows_the_sale_and_confirmar_is_one_call(self):
        order, payment, _caja = self._counter()
        voucher, name, before = order.invoice_ids, order.invoice_ids.name, self._before(order)
        self._login(self.duena)
        html = self._get(self._url(order))
        self.assertEqual(self._barra(html), (["confirmar", "descartar"], ["Borrador"]))
        self.assertLess(html.index('data-barra="descartar"'), html.index('class="fi-edit__row"'),
                        "the buttons that control the form are above it")
        self.assertIn('href="/pedidos/%s" data-barra="descartar"' % order.id, html)
        data = self._fields(html)
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        self.assertEqual(
            (data["line_id"], data["cantidad"], data["precio"], data["fecha"], data["cobrado"],
             data["sigue"], data["huella"]),
            ([str(l1.id), str(l2.id)], ["10", "5"], ["1000", "500"], str(self.hoy), "12500",
             "1", order.sudo()._distri_editar_plan({})["huella"]))
        self.assertEqual(self._state(order), before, "opening the screen writes nothing")
        # what «Agregar producto» offers: the price of the order's list
        found = self.url_open(self._url(order) + "/productos?q=Yerba VF S0").json()
        self.assertEqual(found, {"ok": True, "productos": [
            {"id": self.p3.id, "nombre": self.p3.display_name, "precio": 200.0}]})
        # one more product; «Cobrado» was not touched: it follows the total
        calls, real = [], type(order).distri_editar_venta

        def spy(orders, cambios, motivo="", huella=""):
            calls.append((cambios, motivo, huella))
            return real(orders, cambios, motivo=motivo, huella=huella)

        with patch.object(type(order), "distri_editar_venta", spy):
            res = self._post(order, data, motivo="Se llevó yerba",
                             line_id=data["line_id"] + [""],
                             product_id=data["product_id"] + [str(self.p3.id)],
                             cantidad=data["cantidad"] + ["10"],
                             precio=data["precio"] + ["200"])
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertTrue(res.headers["Location"].endswith("/pedidos/%s?hecho=editada" % order.id))
        self.assertEqual(len(calls), 1)
        cambios, motivo, huella = calls[0]
        self.assertEqual((cambios["fecha"], cambios["cobrado"], motivo, huella),
                         (self.hoy, 14500, "Se llevó yerba", data["huella"]))
        self.assertIn({"product_id": self.p3.id, "cantidad": 10, "precio": 200}, cambios["lineas"])
        self.assertEqual((self._same(order), voucher.name, voucher.state, voucher.amount_residual),
                         (voucher, name, "posted", 0))
        self.assertEqual(self._cash(order, payment), (14500,) * 5)
        self.assertIn("Listo: la venta quedó editada.", self._get(res.headers["Location"]))
        # the same screen again, already old: refused, and it says so on the screen
        res = self._post(order, data)
        self.assertEqual(res.status_code, 400)
        self.assertIn("cambió mientras la editabas", res.text)
        self.assertEqual(self._cash(order, payment), (14500,) * 5)
        # the amount typed by hand, a row at 0 and the way back
        desde = "/nueva-venta/hecho/%s" % order.id
        html = self._get(self._url(order, desde))
        self.assertIn('href="%s" data-barra="descartar"' % desde, html)
        data = self._fields(html)
        self.assertEqual(data["cantidad"], ["10", "5", "10"])
        res = self._post(order, data, cantidad=["10", "5", "0"], cobrado="12000", sigue="0")
        self.assertEqual((res.status_code, res.headers["Location"].endswith(desde)), (303, True))
        self.assertEqual(self._line(order, self.p3).product_uom_qty, 0)
        self.assertEqual(self._cash(order, payment), (12000,) * 5)
        self.assertEqual(voucher.amount_residual, 500)

    def test_a_refusal_keeps_what_was_typed_and_changes_nothing(self):
        order, _payment, _caja = self._counter()
        before = self._before(order)
        self._login(self.duena)
        data = self._fields(self._get(self._url(order)))
        # nothing left to sell: the writer's own words
        res = self._post(order, data, cantidad=["0", "0"], motivo="Se arrepintió")
        self.assertEqual(res.status_code, 400)
        self.assertIn("Anular venta", res.text)
        typed = self._fields(res.text)
        self.assertEqual((typed["cantidad"], typed["motivo"], typed["huella"]),
                         (["0", "0"], "Se arrepintió", data["huella"]))
        # not a number, a product that is not sold, a way back to somewhere else
        res = self._post(order, data, cantidad=["diez", "5"])
        self.assertEqual(res.status_code, 400)
        self.assertIn("tienen que ser números", res.text)
        no_vendible = self.p3.copy({"sale_ok": False})
        res = self._post(order, data, line_id=data["line_id"] + [""], cantidad=data["cantidad"]
                         + ["1"], product_id=data["product_id"] + [str(no_vendible.id)],
                         precio=data["precio"] + ["1"])
        self.assertEqual(res.status_code, 400)
        self.assertIn("no está a la venta", res.text)
        html = self._get(self._url(order) + "?desde=https://example.com/x")
        self.assertIn('href="/pedidos/%s" data-barra="descartar"' % order.id, html)
        self.assertEqual(self._state(order), before)
        # a sale that cannot be edited now says why, with nothing to confirm
        busy = self._packed()
        busy.sudo().distri_armado = "en_armado"
        html = self._get(self._url(busy))
        self.assertIn("lo están armando", html)
        self.assertNotIn('data-barra="confirmar"', html)
        self.assertEqual(self._post(busy, data).status_code, 400)

    def test_frozen_money_is_shown_and_never_posted(self):
        """SSW R6.5: the box is settled."""
        order, payment = self._paid()
        self._login(self.duena)
        html = self._get(self._url(order))
        self.assertIn("Lo cobrado no se cambia: su caja ya está rendida.", html)
        data = self._fields(html)
        self.assertNotIn("cobrado", data, "nothing to type")
        res = self._post(order, data, cantidad=["12", "5"], cobrado="1", sigue="1")
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertIn("no se reabrió", res.text, "what the writer has to tell, on the order")
        self.assertEqual((payment.amount, order.invoice_ids.amount_total,
                          order.invoice_ids.amount_residual), (12500, 14500, 2000))
