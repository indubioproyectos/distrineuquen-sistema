"""19.0.1.129.108 (finding H-19): one rule for typed amounts.

The same text used to be different money on different screens («25,000»
was $ 25.000 in the driver app and $ 25 on /cobro, /deposito and the caja).
models/montos.py is now the only parser on the server and
static/src/kit/montos.js its JavaScript twin, with this same table
(tests/js/test_montos.js, run by test_js_twin_agrees when node exists).

- the rule: «.» thousands, «,» cents; a comma followed by exactly three
  digits is ambiguous and never guessed;
- /cobro/registrar and the depot delivery refuse «25,000» with the
  question «¿Quisiste decir $ 25.000 o $ 25?» (an old cached page cannot
  slip it through) and store «25.000» as 25000;
- every kit page, /cobro and the driver app load montos.js.
Synthetic data only.
"""
import os
import re
import shutil
import subprocess
from unittest import SkipTest

from odoo.exceptions import UserError
from odoo.modules.module import get_module_path
from odoo.tests import BaseCase, HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.models.caja import parse_amount
from odoo.addons.distri_pedido.models.montos import (MontoAmbiguo, MontoInvalido,
                                                     formato_monto, parse_monto)
from odoo.addons.distri_pedido.models.nueva_venta import precio_valido
from odoo.addons.distri_pedido.tests.test_v129_53_planilla import PlanillaCase

# (typed, value): the table of static/src/kit/montos.js and tests/js/test_montos.js
OK = [
    ("25000", 25000), ("25.000", 25000), ("25.000,50", 25000.5), ("25000,5", 25000.5),
    ("$ 25.000", 25000), ("$25.000", 25000), ("1.234.567,89", 1234567.89), ("1,5", 1.5),
    ("25,00", 25), ("1500.5", 1500.5), ("-25.000", -25000), ("0", 0), ("1.500", 1500),
    ("  2.500,75 ", 2500.75), ("25 000", 25000),
]
AMBIGUOS = [("25,000", (25000, 25)), ("1,500", (1500, 1.5)), ("0,500", (500, 0.5)),
            ("-1,500", (-1500, -1.5)), ("$ 25,000", (25000, 25))]
INVALIDOS = ["abc", "1.5", "12.50", "1.250,000", "1,500.50", "25,", ",5", "1,5,0", "1.50.0",
             "25.00.000", "-", "1e5", "0x10", "25,0000"]
VACIOS = ["", "   ", "$", None]


@tagged("post_install", "-at_install", "distri_v129_108")
class TestV129108Parser(BaseCase):

    def test_the_rule(self):
        for typed, value in OK:
            self.assertEqual(parse_monto(typed), value, typed)
        for typed in VACIOS:
            self.assertIsNone(parse_monto(typed), typed)

    def test_ambiguous_is_never_guessed(self):
        for typed, opciones in AMBIGUOS:
            with self.assertRaises(MontoAmbiguo, msg=typed) as caught:
                parse_monto(typed)
            self.assertEqual(caught.exception.opciones, opciones, typed)
        with self.assertRaises(MontoAmbiguo) as caught:
            parse_monto("25,000")
        self.assertIn("¿Quisiste decir $ 25.000 o $ 25?", str(caught.exception))

    def test_garbage_is_refused(self):
        for typed in INVALIDOS:
            with self.assertRaises(MontoInvalido, msg=typed):
                parse_monto(typed)
        for typed in (True, float("nan"), float("inf")):
            with self.assertRaises(MontoInvalido, msg=typed):
                parse_monto(typed)

    def test_numbers_pass_and_format(self):
        self.assertEqual(parse_monto(1500), 1500)
        self.assertEqual(parse_monto(12.345), 12.35)
        self.assertEqual(formato_monto(25000), "$ 25.000")
        self.assertEqual(formato_monto(25000.5), "$ 25.000,50")
        self.assertEqual(formato_monto(-1234567.89), "$ -1.234.567,89")
        # what the screen writes back after the question reads unambiguously
        for _typed, opciones in AMBIGUOS:
            for value in opciones:
                text = formato_monto(value)[2:].replace(".", "")
                self.assertEqual(parse_monto(text), value, text)

    def test_unit_price_of_nueva_venta(self):
        self.assertEqual(precio_valido("1.500"), 1500, "a dot and three digits is thousands now")
        self.assertEqual(precio_valido("1.234,50"), 1234.5)
        self.assertEqual(precio_valido("25.5"), 25.5, "JavaScript's String(25.5)")
        self.assertEqual(precio_valido(25.5), 25.5)
        self.assertIsNone(precio_valido("25,000"), "ambiguous: refused, not $ 25")
        for malo in ("0", "-5", "abc", "", None, "nan", "inf", "1,500.50"):
            self.assertIsNone(precio_valido(malo), malo)

    def test_js_twin_agrees(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("Node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/js/test_montos.js")],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


@tagged("post_install", "-at_install", "distri_v129_108")
class TestV129108CashAmount(PlanillaCase):
    """The server side of every amount screen: /cobro, the caja and the
    depot delivery go through distri.cash.collection._cash_amount."""

    def test_cash_amount_and_caja(self):
        Cash = self.env["distri.cash.collection"]
        self.assertEqual(Cash._cash_amount("25.000"), 25000)
        self.assertEqual(Cash._cash_amount("25.000,50"), 25000.5)
        self.assertEqual(Cash._cash_amount("$ 1500.5"), 1500.5)
        with self.assertRaisesRegex(UserError, r"¿Quisiste decir \$ 25\.000 o \$ 25\?"):
            Cash._cash_amount("25,000")
        for malo in ("1.5", "abc", "0", "-5", ""):
            with self.assertRaises(UserError, msg=malo):
                Cash._cash_amount(malo)
        self.assertEqual(parse_amount(self.env, "0", allow_zero=True), 0)
        self.assertEqual(parse_amount(self.env, "1.500"), 1500)
        with self.assertRaisesRegex(UserError, "Quisiste decir"):
            parse_amount(self.env, "1,500")

    def test_depot_delivery_refuses_ambiguous_and_stores_thousands(self):
        self._flags()
        self._login(self.admin)
        order = self._order_of(self._crear("mostrador"))
        self.assertEqual(order.amount_total, 10500)
        res = self._entregar(order, efectivo="10,500")
        data = res.json()
        self.assertFalse(data["ok"], data)
        self.assertIn("¿Quisiste decir $ 10.500 o $ 10,50?", data["error"])
        self.assertFalse(self._venta(order)["entregado"], "nothing was delivered nor collected")
        res = self._entregar(order, efectivo="10.500")
        self.assertTrue(res.json()["ok"], res.text[:500])
        v = self._venta(order)
        self.assertTrue(v["entregado"])
        self.assertEqual(v["residual"], 0, "10.500 is ten thousand five hundred")


@tagged("post_install", "-at_install", "distri_v129_108")
class TestV129108Pages(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({
            "name": "KIOSCO MONTOS V108", "ref": "MON-108", "customer_rank": 1})
        cls.env["distri.cuenta.movimiento"].sudo().create({
            "partner_id": cls.partner.id, "fecha": "2026-01-10", "comprobante": "0001/2026/10801",
            "tipo": "factura", "debe": 50000.0})
        new_test_user(cls.env, login="cobro_v108", name="Cobro V108",
                      groups="base.group_user,distri_pedido.grupo_vendedor")

    def _cash(self):
        return self.env["distri.cash.collection"].sudo().search([("partner_id", "=", self.partner.id)])

    def test_cobro_refuses_ambiguous_and_loads_the_helper(self):
        self.authenticate("cobro_v108", "cobro_v108")
        page = self.url_open("/cobro?cliente=%d" % self.partner.id).text
        self.assertRegex(page, r'<script src="/dn/montos\.js\?v=\w+"')
        self.assertIn("hayAmbiguo", page)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        data = {"csrf_token": csrf, "cliente": self.partner.id, "importe": "25,000", "factura": ""}
        res = self.url_open("/cobro/registrar", data=data, allow_redirects=False)
        self.assertNotEqual(res.status_code, 303)
        self.assertIn("¿Quisiste decir $ 25.000 o $ 25?", res.text)
        self.assertFalse(self._cash(), "an old cached page cannot slip «25,000» through")
        data["importe"] = "25.000"
        res = self.url_open("/cobro/registrar", data=data, allow_redirects=False)
        self.assertEqual(res.status_code, 303, res.text[:500])
        self.assertEqual(self._cash().amount, 25000)

    def test_helper_is_served_and_cached_by_the_driver_app(self):
        res = self.url_open("/dn/montos.js")
        self.assertEqual(res.status_code, 200)
        self.assertIn("DNMonto", res.text)
        sw = self.url_open("/reparto/sw.js").text
        self.assertIn("/distri_pedido/static/src/kit/montos.js?v=", sw)
