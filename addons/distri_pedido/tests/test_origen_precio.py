"""19.0.1.129.71 (owner): sale lines grouped by the price list their price
came from (models/origen_precio.py).

- Each sale.order.line stores distri_origen_precio: «general», «especial» or
  «distribuidora», resolved through the «based on» chain of the order's list
  down to the base list whose own rule matched (Sarandí 2/3/4, May
  cigarrillos, May general and any other hidden list: distribuidora; no rule
  at all: General). A lista 3/4 product is distribuidora.
- A typed price keeps the origin of the list it replaced; «Actualizar
  precios» / the «Nueva venta» list chooser recompute it (not for a typed
  price, which they keep).
- _distri_remito_values still groups its lines under «Lista
  distribuidora», «Lista especial», «Lista general», each with a subtotal,
  only when the sale mixes origins; 19.0.1.129.107 (owner): the printed
  remito shows one plain list, without those headings or subtotals.
- Screens: /pedidos/<id>, /pedidos/<id>/editar and the «Nueva venta» catalog
  give the grouping only to gerencia, administración and sistemas.
- A line stored before 129.71 (NULL) is resolved best-effort on read, never
  written; a line that cannot be resolved means no grouping.
Synthetic data only.
"""
from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.models.origen_precio import agrupar_por_origen
from odoo.addons.distri_pedido.tests.test_listas_especial import EspecialMixin
from odoo.addons.distri_pedido.tests.test_v129_53_planilla import PlanillaCase
from odoo.addons.distri_pedido.tests.test_vf_su2 import VfSu2Case

TAGS = ("post_install", "-at_install", "distri_listas_origen")
P_SARANDI = 9000.0


class OrigenMixin(EspecialMixin):

    @classmethod
    def _fixtures_origen(cls):
        cls._fixtures()
        env = cls.env
        # Sarandí Lista 3 has its own price for Kiel (the combos mirror it)
        env["product.pricelist.item"].create({
            "pricelist_id": cls.listas["lista3"].id, "applied_on": "1_product",
            "product_tmpl_id": cls.kiel.id, "compute_price": "fixed",
            "fixed_price": P_SARANDI})
        cls.cliente = env["res.partner"].create({"name": "Kiosco Origen 171"})

    def _order(self, lista, renglones):
        return self.env["sale.order"].create({
            "partner_id": self.cliente.id, "pricelist_id": lista.id,
            "order_line": [Command.create({"product_id": t.product_variant_id.id,
                                           "product_uom_qty": q}) for t, q in renglones]})

    def _origenes(self, order):
        return {l.product_id.product_tmpl_id: l.distri_origen_precio for l in order.order_line}

    def _line(self, order, plantilla):
        return order.order_line.filtered(lambda l: l.product_id.product_tmpl_id == plantilla)


@tagged(*TAGS)
class TestOrigenPrecio(OrigenMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._fixtures_origen()

    def test_origin_is_the_base_list_whose_own_rule_matched(self):
        s3_mg = self.listas["c_s3_1"]
        order = self._order(s3_mg, [(self.kiel, 2), (self.f, 1), (self.p, 3)])
        self.assertEqual([l.price_unit for l in order.order_line], [P_SARANDI, 2700.0, 2000.0])
        self.assertEqual(self._origenes(order), {
            self.kiel: "distribuidora", self.f: "distribuidora", self.p: "general"})
        especial = self._order(self.listas["especial"], [(self.kiel, 1), (self.p, 1)])
        self.assertEqual(self._origenes(especial), {self.kiel: "especial", self.p: "general"})
        general = self._order(self.listas["general"], [(self.kiel, 1), (self.f, 1)])
        self.assertEqual(set(self._origenes(general).values()), {"general"})
        # «Otra lista» (a hidden Revendedor list) is distribuidora; a plain
        # list of its own, General
        Pl = self.env["product.pricelist"]
        regla = [Command.create({"applied_on": "1_product", "product_tmpl_id": self.p.id,
                                 "compute_price": "fixed", "fixed_price": 1900.0})]
        revendedor = Pl.create({"name": "Revendedor Origen 171", "distri_mayorista": True,
                                "item_ids": regla})
        comun = Pl.create({"name": "Promo Origen 171", "item_ids": [Command.create(
            {"applied_on": "1_product", "product_tmpl_id": self.p.id,
             "compute_price": "fixed", "fixed_price": 1950.0})]})
        self.assertEqual(self._origenes(self._order(revendedor, [(self.p, 1)])),
                         {self.p: "distribuidora"})
        self.assertEqual(self._origenes(self._order(comun, [(self.p, 1)])), {self.p: "general"})
        # a lista 3/4 product keeps its own price: distribuidora
        personal = self.env["product.template"].create({
            "name": "May Prueba Origen 20 - lista 3", "type": "consu", "list_price": 8000.0})
        self.assertEqual(personal.distri_lista_personal, "lista_3")
        self.assertEqual(self._origenes(self._order(self.listas["general"], [(personal, 1)])),
                         {personal: "distribuidora"})

    def test_typed_price_keeps_its_origin_and_reprice_recomputes(self):
        order = self._order(self.listas["c_s3_1"], [(self.kiel, 1), (self.f, 1), (self.p, 1)])
        # administración types prices (Nueva venta): the list they replaced
        order._distri_nueva_venta_precios({self.f.id: 2500.0, self.p.id: 1500.0})
        self.assertEqual(self._line(order, self.f).price_unit, 2500.0)
        self.assertEqual(self._origenes(order), {
            self.kiel: "distribuidora", self.f: "distribuidora", self.p: "general"})
        self._line(order, self.f).product_uom_qty = 4
        self.assertEqual(self._line(order, self.f).distri_origen_precio, "distribuidora")
        # the list chooser reprices: Kiel takes Especial; the typed prices stay
        self.assertTrue(order._distri_nueva_venta_lista(self.listas["especial"]))
        self.assertEqual(self._line(order, self.kiel).price_unit, 11750.0)
        self.assertEqual(self._origenes(order), {
            self.kiel: "especial", self.f: "distribuidora", self.p: "general"})
        # back to General with «Actualizar precios»
        order.pricelist_id = self.listas["general"]
        order._recompute_prices()
        self.assertEqual(self._line(order, self.kiel).distri_origen_precio, "general")

    def test_grouping_needs_two_origins_and_every_line_known(self):
        items = [{"origen": "general", "subtotal": 10.0},
                 {"origen": "distribuidora", "subtotal": 5.0},
                 {"origen": "general", "subtotal": 1.0}]
        grupos = agrupar_por_origen(items)
        self.assertEqual([(g["titulo"], g["subtotal"], len(g["items"])) for g in grupos],
                         [("Lista distribuidora", 5.0, 1), ("Lista general", 11.0, 2)])
        self.assertIsNone(agrupar_por_origen(items[:1] + items[2:]))
        self.assertIsNone(agrupar_por_origen(items + [{"origen": False, "subtotal": 1.0}]))
        self.assertIsNone(agrupar_por_origen([]))

    def _html(self, order):
        html = self.env["ir.actions.report"]._render_qweb_html(
            "distri_pedido.report_remito_pedido", order.ids)[0]
        return html.decode() if isinstance(html, bytes) else html

    def test_remito_groups_a_mixed_sale_and_leaves_the_rest_as_it_was(self):
        order = self._order(self.listas["c_s3_1"], [(self.p, 3), (self.kiel, 2), (self.f, 1)])
        values = order._distri_remito_values()
        self.assertEqual(values["total"], "$ 26.700")
        self.assertEqual([(g["titulo"], g["subtotal_text"], [l["product"] for l in g["lines"]])
                          for g in values["groups"]],
                         [("Lista distribuidora", "$ 20.700",
                           [self.kiel.display_name, self.f.display_name]),
                          ("Lista general", "$ 6.000", [self.p.display_name])])
        html = self._html(order)
        # 19.0.1.129.107: the printed remito is one plain list
        self.assertNotIn("Lista distribuidora", html)
        self.assertNotIn("Subtotal Lista", html)
        self.assertIn(self.kiel.name, html)
        self.assertIn("$ 26.700", html)
        self.assertIn("Total del remito", html)
        especial = self._order(self.listas["especial"], [(self.p, 1), (self.kiel, 1)])
        self.assertEqual([g["titulo"] for g in especial._distri_remito_values()["groups"]],
                         ["Lista especial", "Lista general"])
        # one origin: no headings, the remito of before
        uno = self._order(self.listas["general"], [(self.kiel, 1), (self.p, 1)])
        self.assertFalse(uno._distri_remito_values()["groups"])
        html = self._html(uno)
        self.assertNotIn("Lista general", html)
        self.assertNotIn("Subtotal Lista", html)

    def test_line_of_before_is_resolved_on_read_never_written(self):
        order = self._order(self.listas["c_s3_1"], [(self.kiel, 1), (self.p, 1)])
        self.env.flush_all()
        self.env.cr.execute("UPDATE sale_order_line SET distri_origen_precio = NULL "
                            "WHERE order_id = %s", (order.id,))
        self.env.invalidate_all()
        self.assertEqual([l._distri_origen() for l in order.order_line],
                         ["distribuidora", "general"])
        self.assertEqual([g["titulo"] for g in order._distri_remito_values()["groups"]],
                         ["Lista distribuidora", "Lista general"])
        self.env.flush_all()
        self.env.cr.execute("SELECT COUNT(*) FROM sale_order_line WHERE order_id = %s "
                            "AND distri_origen_precio IS NOT NULL", (order.id,))
        self.assertEqual(self.env.cr.fetchone()[0], 0)


@tagged(*TAGS)
class TestOrigenPantallas(PlanillaCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.listas, _hecho = cls.env["distri.listas"]._asegurar_estructura()
        cls.env["product.pricelist"].union(*cls.listas.values()).sudo().write(
            {"company_id": False, "currency_id": cls.env.company.currency_id.id})
        cls.bulto = cls.env["product.template"].create({
            "name": "Bulto Planilla Origen", "type": "consu", "list_price": 35000.0})
        cls.p1.write({"distri_bulto_especial_id": cls.bulto.id, "distri_unidades_bulto": 10})

    def _mixta(self):
        order = self.env["sale.order"].create({
            "partner_id": self.cliente.id, "user_id": self.vendedor.id,
            "pricelist_id": self.listas["especial"].id,
            "order_line": [Command.create({"product_id": self.p1.product_variant_id.id,
                                           "product_uom_qty": 2}),
                           Command.create({"product_id": self.p2.product_variant_id.id,
                                           "product_uom_qty": 1})]})
        self.assertEqual(order.order_line.mapped("distri_origen_precio"), ["especial", "general"])
        return order

    def test_order_screen_groups_only_for_the_staff_that_sees_the_lists(self):
        self._flags()
        order = self._mixta()
        self._login(self.admin)
        html = self.url_open("/pedidos/%s" % order.id).text
        self.assertLess(html.index("Lista especial"), html.index("Lista general"))
        self.assertIn("$ 7.000", html)  # subtotal of Especial: 2 x 3.500
        # a seller: a sale of a hidden list is not even reachable (129.115
        # rule), so nothing of the lists shows
        self._login(self.vendedor)
        res = self.url_open("/pedidos/%s" % order.id)
        self.assertIn(res.status_code, (403, 404))
        self.assertNotIn("Lista especial", res.text)
        # one origin: the plain list, as before, for the staff too
        order.order_line[:1].sudo().distri_origen_precio = "general"
        self._login(self.admin)
        html = self.url_open("/pedidos/%s" % order.id).text
        self.assertIn(self.p1.name, html)
        self.assertNotIn("Lista general", html)

    def test_catalog_carries_the_origin_only_for_that_staff(self):
        self._flags()
        url = "/nueva-venta/catalogo?cliente_id=%s&lista_tipo=especial" % self.cliente.id
        self._login(self.admin)
        origen = {p["id"]: p.get("origen") for p in self.url_open(url).json()["productos"]}
        self.assertEqual((origen[self.p1.id], origen[self.p2.id]), ("especial", "general"))
        self._login(self.vendedor)
        data = self.url_open(url).json()
        self.assertFalse([p for p in data["productos"] if "origen" in p])


@tagged(*TAGS)
class TestOrigenEditar(VfSu2Case):

    def test_edit_page_groups_a_mixed_sale(self):
        order, _payment, _caja = self._counter()
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        l1.sudo().distri_origen_precio = "distribuidora"
        l2.sudo().distri_origen_precio = "general"
        self._login(self.duena)
        html = self._get(self._url(order))
        self.assertLess(html.index("Lista distribuidora"), html.index("Lista general"))
        self.assertIn('data-fi-subtotal="distribuidora"', html)
        # the form posts the same rows
        self.assertEqual(self._fields(html)["line_id"], [str(l1.id), str(l2.id)])
        l1.sudo().distri_origen_precio = "general"
        html = self._get(self._url(order))
        self.assertNotIn("Lista general", html)
