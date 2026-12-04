"""19.0.1.129.108 (finding H-20): a truthful «not saved» in «Nueva venta».

A timeout on the PC used to say «no se guardó» although the server may have
saved the sale; the user typed it again and made a duplicate. Now:

- /nueva-venta/crear stores the sale's token (`envio`, made once per sale on
  the device) and its exit, hashed with the user id in sale.order.distri_idem_clave
  (indexed, unique); the same key again returns that sale, even with the
  cart touched in between (distri_envio_clave alone depended on the cart and
  the session);
- /nueva-venta/verificar answers by that key whether it was saved, behind
  the screen's own gate (flag, sellers); another user never finds it.
Synthetic data only.
"""
import json
import os

from odoo.tests import tagged

from odoo.addons.distri_pedido.tests.test_v129_53_planilla import FETCH, PlanillaCase


@tagged("post_install", "-at_install", "distri_v129_108")
class TestV129108Idempotencia(PlanillaCase):

    def _ventas(self, cliente=None):
        return self.env["sale.order"].search_count([("partner_id", "=", (cliente or self.cliente).id)])

    def _verificar(self, envio, salida="presupuesto"):
        return self.url_open("/nueva-venta/verificar?envio=%s&salida=%s" % (envio, salida),
                             headers=FETCH, allow_redirects=False)

    def test_same_key_returns_the_same_sale(self):
        self._flags()
        self._login(self.admin)
        for salida in ("presupuesto", "armar", "mostrador"):
            envio = os.urandom(16).hex()
            antes = self._ventas()
            first = self._order_of(self._crear(salida, envio=envio))
            self.assertTrue(first.distri_idem_clave, salida)
            # the retry after a lost answer, with the cart touched meanwhile
            otro_carrito = json.dumps([{"id": self.p1.id, "cantidad": 5}])
            again = self._order_of(self._crear(salida, envio=envio, renglones=otro_carrito))
            self.assertEqual(again, first, salida)
            self.assertEqual(self._ventas(), antes + 1, "%s: never a second sale" % salida)
            self.assertEqual(first.order_line.filtered(
                lambda l: l.product_id.product_tmpl_id == self.p1).product_uom_qty, 2,
                "%s: the saved sale is not changed by the retry" % salida)
        # another key is another sale
        antes = self._ventas()
        self._order_of(self._crear("presupuesto"))
        self.assertEqual(self._ventas(), antes + 1)

    def test_check_endpoint(self):
        self._flags()
        self._login(self.admin)
        envio = os.urandom(16).hex()
        res = self._verificar(envio)
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertEqual(res.json(), {"ok": True, "guardada": False})
        order = self._order_of(self._crear("presupuesto", envio=envio))
        data = self._verificar(envio).json()
        self.assertTrue(data["guardada"], data)
        self.assertEqual(data["order_id"], order.id)
        self.assertEqual(data["nombre"], order.name)
        self.assertEqual(data["url"], "/nueva-venta/hecho/%s" % order.id)
        # the same token with another exit is another sale (as since 129.30)
        self.assertEqual(self._verificar(envio, "mostrador").json(), {"ok": True, "guardada": False})
        self.assertEqual(self._verificar("corta").status_code, 400, "a key too short")
        # another seller with the same token finds nothing (the key carries the user)
        self._login(self.vendedor)
        self.assertEqual(self._verificar(envio).json(), {"ok": True, "guardada": False})
        # not a seller: refused, like the screen
        self._login(self.armador)
        self.assertEqual(self._verificar(envio).status_code, 403)
        # flag off: the screen does not exist
        self._flags(nueva_venta=False)
        self._login(self.admin)
        self.assertEqual(self._verificar(envio).status_code, 404)
        # logged out: to the login, nothing answered
        self._flags()
        self.authenticate(None, None)
        res = self._verificar(envio)
        self.assertIn(res.status_code, (302, 303))
        self.assertIn("/web/login", res.headers.get("Location", ""))

    def test_screens_say_they_verify(self):
        self._flags()
        self._login(self.admin)
        for path in ("/distri_pedido/static/src/nueva_venta/planilla.js",
                     "/distri_pedido/static/src/nueva_venta/nueva_venta.js"):
            js = self.url_open(path).text
            self.assertIn("No sabemos si se guardó. Verificando…", js, path)
            self.assertIn("/nueva-venta/verificar?envio=", js, path)
