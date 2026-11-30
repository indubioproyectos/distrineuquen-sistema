"""19.0.1.129.91 (owner, option A): «May general» fed from the AgilPedido
«May …» rows at the end of every catalog sync (models/may_general_agil.py).
Synthetic data only."""
from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.models.may_general_agil import emparejar_may
from odoo.addons.distri_pedido.tests.test_catalogo_agil import AgilMixin, storefront

BASE = {"id": 9910001, "nombre": "Actrón Pruebamay 400 x 10", "precio": 500000,
        "seccion_id": 91001}
# accents, case and spacing aside, the same name as BASE
MAY = {"id": 9910002, "nombre": "May  ACTRON pruebamay 400 x 10", "precio": 400000,
       "seccion_id": 91001}
OTRO = {"id": 9910003, "nombre": "Ibupirac Pruebamay 400", "precio": 300000,
        "seccion_id": 91002}
# no base row with its name: a near miss, reported
MAY_SUELTO = {"id": 9910004, "nombre": "May Ibupirac Pruebamay 600", "precio": 200000,
              "seccion_id": 91002}
FEED = [BASE, MAY, OTRO, MAY_SUELTO]


@tagged("post_install", "-at_install", "distri_may_general_agil")
class TestMayGeneralAgil(AgilMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Listas = cls.env["distri.listas"]
        cls.listas, _hecho = cls.Listas._asegurar_estructura()
        cls.may = cls.listas["may"]
        Tmpl = cls.env["product.template"]
        Item = cls.env["product.pricelist.item"]
        comun = {"type": "consu", "sale_ok": True, "taxes_id": [Command.clear()]}
        # a regular product priced by hand in «May general»: never touched
        cls.regular = Tmpl.create(dict(comun, name="Regular Pruebamay", list_price=900.0))
        cls.regla_regular = Item.create({
            "pricelist_id": cls.may.id, "applied_on": "1_product",
            "product_tmpl_id": cls.regular.id, "compute_price": "fixed", "fixed_price": 700.0})
        # a legacy rule on an archived product: prices nothing, removed
        viejo = Tmpl.create(dict(comun, name="Viejo Pruebamay", list_price=100.0))
        cls.regla_vieja = Item.create({
            "pricelist_id": cls.may.id, "applied_on": "1_product",
            "product_tmpl_id": viejo.id, "compute_price": "fixed", "fixed_price": 80.0})
        viejo.active = False

    def _items(self, lista, plantilla):
        return self.env["product.pricelist.item"].search([
            ("pricelist_id", "=", lista.id), ("product_tmpl_id", "=", plantilla.id)])

    def _precio(self, clave, plantilla):
        return self.listas[clave]._get_product_price(plantilla.product_variant_id, 1.0)

    def test_emparejar(self):
        filas = [{"agil_id": str(f["id"]), "nombre": f["nombre"]} for f in FEED]
        pares, sin_base = emparejar_may(filas)
        self.assertEqual(list(pares), [str(BASE["id"])])
        self.assertEqual(pares[str(BASE["id"])]["agil_id"], str(MAY["id"]))
        self.assertEqual(len(sin_base), 1)
        self.assertIn("May Ibupirac Pruebamay 600", sin_base[0])
        self.assertIn("¿es «Ibupirac Pruebamay 400»?", sin_base[0])
        # spacing around numbers and a units word after a count do not count
        espacios = [{"agil_id": "1", "nombre": "Tafirol Pruebamay 500 x10"},
                    {"agil_id": "2", "nombre": "May tafirol pruebamay 500 X 10 u."},
                    {"agil_id": "3", "nombre": "Tafirol Pruebamay 500mg x10"}]
        pares, sin_base = emparejar_may(espacios)
        self.assertEqual(pares["1"]["agil_id"], "2")
        self.assertFalse(sin_base)
        # two base rows with the same name: never guessed
        doble = filas + [{"agil_id": "x", "nombre": "Actron Pruebamay 400 x 10"}]
        pares, sin_base = emparejar_may(doble)
        self.assertFalse(pares)
        self.assertIn("hay 2 productos con ese nombre", sin_base[0])

    def test_sync_precio_may_en_la_lista(self):
        corrida = self._sync(storefront(FEED))
        base, may_x = self._temporal(BASE), self._temporal(MAY)
        item = self._items(self.may, base)
        self.assertEqual(len(item), 1)
        self.assertEqual((item.applied_on, item.compute_price, item.fixed_price),
                         ("1_product", "fixed", 4000.0))
        self.assertFalse(self._items(self.may, may_x))
        self.assertFalse(self._items(self.may, self._temporal(OTRO)))
        # the regular rule stays, the legacy one is gone
        self.assertTrue(self.regla_regular.exists())
        self.assertFalse(self.regla_vieja.exists())
        self.assertIn("May sin producto base: 1", corrida.resumen)
        self.assertIn("May Ibupirac Pruebamay 600", corrida.resumen)
        self.assertIn("regla(s) viejas sobre productos archivados quitadas", corrida.resumen)
        # prices: General keeps the row price, the «May general» lists the May one
        self.assertEqual(self._precio("general", base), 5000.0)
        self.assertEqual(self._precio("may", base), 4000.0)
        self.assertEqual(self._precio("c_s3_1", base), 4000.0)
        self.assertEqual(self._precio("c_s3_0", base), 5000.0)
        self.assertEqual(self._precio("may", may_x), 4000.0)
        # the combination with Especial mirrors the new item
        espejo = self._items(self.listas["c_s3_1_e"], base)
        self.assertEqual((espejo.compute_price, espejo.base, espejo.base_pricelist_id),
                         ("formula", "pricelist", self.may))
        self.assertEqual(self._precio("c_s3_1_e", base), 4000.0)
        # a customer's list, as the order computes it
        cliente = self.env["res.partner"].create({
            "name": "Cliente Pruebamay", "property_product_pricelist": self.listas["c_s3_1"].id})
        general = self.env["res.partner"].create({
            "name": "General Pruebamay", "property_product_pricelist": self.listas["general"].id})
        for socio, precio in ((cliente, 4000.0), (general, 5000.0)):
            self.assertEqual(socio.property_product_pricelist._get_product_price(
                base.product_variant_id, 1.0), precio)
        # the read-only rows
        filas = [f for f in self.Listas._may_general_filas() if f["agil_id"] == str(BASE["id"])]
        self.assertEqual(filas, [{"producto": base.name, "precio_general": 5000.0,
                                  "precio_may": 4000.0, "agil_id": str(BASE["id"])}])
        # nothing new: no change, no record
        self.assertFalse(self._sync(storefront(FEED)))
        self.assertEqual(self._items(self.may, base), item)

    def test_cambio_de_precio_y_ocultado(self):
        self._sync(storefront(FEED))
        base = self._temporal(BASE)
        item = self._items(self.may, base)
        corrida = self._sync(storefront([BASE, dict(MAY, precio=420000), OTRO, MAY_SUELTO]))
        self.assertEqual(self._items(self.may, base), item)
        self.assertEqual(item.fixed_price, 4200.0)
        self.assertIn("$ 4.000,00 → $ 4.200,00", corrida.resumen)
        self.assertEqual(self._precio("c_s3_1_e", base), 4200.0)
        # «May X» hidden in AgilPedido: the rule and its mirror go away
        corrida = self._sync(storefront([BASE, OTRO, MAY_SUELTO]))
        self.assertFalse(self._items(self.may, base))
        self.assertFalse(self._items(self.listas["c_s3_1_e"], base))
        self.assertIn("quitado de «May general»", corrida.resumen)
        self.assertEqual(self._precio("may", base), 5000.0)
        self.assertTrue(self.regla_regular.exists())
