"""19.0.1.129.52 (owner, 26/11/2026): «Listas y accesos» (models/listas_distri.py,
controllers/listas.py) and the restructured price lists.

- Structure: «Distribuidoras» renamed «May general» (same record), keys,
  since 19.0.1.129.69 the chain Sarandí N -> May cigarrillos -> May general
  -> General, «Sarandí Lista 2» created, Lista 3/4 reactivated and renamed;
  idempotent.
- Prices per category for a FARMACIA item, a General-only item (wine), a
  cigarette with and without a price in the list (19.0.1.129.69, owner
  confirmed 16/12/2026: without a price in the customer's lists a cigarette
  takes the General price, no more «a presupuestar» price 0).
- Category changes (chatter, open orders opt-in, packed orders untouched),
  cigarette grid, «usar precio May», CSV initial load (idempotent).
- Web access (login «distrineuquen-<n>» since 129.90) with conflicts;
  group-only on every public method, also through call_kw; /listas 200 / 403; Inicio tile.
- /pedido: the logged-in customer sees his list, the General price for a
  cigarette without a price in it; visitors and sellers see General
  (cigarettes «a presupuestar»: no public price).
- New internal users get inbox notifications; portal users keep e-mail.
- The ledger fingerprint never moves. Synthetic data only."""
import json
import re

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.main import (
    CATEGORIAS_A_PRESUPUESTAR, LISTA_GENERAL, LISTA_OCULTA, LISTA_OCULTA_ANTERIOR, lista_general,
    lista_oculta,
)
from odoo.addons.distri_pedido.controllers.listas import ListasAccesos
from odoo.addons.distri_pedido.controllers.tablero import staff_tiles
from odoo.addons.distri_pedido.models.listas_distri import (
    A_REVISAR, GENERAL, GRUPO_LISTAS, NOMBRES_POR_CLAVE, OTRA, MENSAJE_SIN_PERMISO, puede_listas,
)
from odoo.addons.distri_pedido.models.notificaciones import poner_bandeja
from odoo.addons.distri_pedido.tests.common_pedido import PedidoAbiertoMixin

P_LISTA_FARMACIA = 1000.0
P_MAY_FARMACIA = 700.0
P_LISTA_VINO = 2000.0
P_GENERAL_VINO = 1800.0
P_LISTA_CIG = 9000.0
P_LISTA3_CIG = 8500.0
P_MAY_PRODUCTO_L3 = 8400.0
CUIT = "30-71234567-9"


@tagged("post_install", "-at_install", "distri_v129_52")
class TestV12952Listas(PedidoAbiertoMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env["res.config.settings"].create({"group_product_pricelist": True}).execute()
        env["website"].search([]).company_id = env.company
        currency = env.company.currency_id.id
        Pl = env["product.pricelist"].with_context(active_test=False)
        # a production copy already has the structure (keys, names, chains):
        # set it aside, so these lists are built from the 26/11/2026 ones
        # (renamed in every language: the lookup searches the user's one)
        nombres = [n for nombres in NOMBRES_POR_CLAVE.values() for n in nombres]
        idiomas = {"en_US"} | {code for code, _name in env["res.lang"].get_installed()}
        aparte = Pl.browse()
        for idioma in idiomas:
            aparte |= Pl.with_context(lang=idioma).search(
                ["|", ("distri_clave", "!=", False), ("name", "in", nombres)])
        for lista in aparte:
            lista.distri_clave = False
            lista.update_field_translations("name", {
                idioma: "%s (aparte %s)" % (lista.with_context(lang=idioma).name, lista.id)
                for idioma in idiomas})
        Categ = env["product.category"]
        cls.categ_cig = Categ.search([("name", "=", CATEGORIAS_A_PRESUPUESTAR[0])], limit=1) or \
            Categ.create({"name": CATEGORIAS_A_PRESUPUESTAR[0]})
        # production's AgilPedido section category (26/11/2026)
        cls.categ_agil = Categ.search([("name", "=", "CIGARRILLOS y relacionados")], limit=1) or \
            Categ.create({"name": "CIGARRILLOS y relacionados"})
        base = {"type": "consu", "sale_ok": True, "is_published": True,
                "taxes_id": [Command.clear()], "invoice_policy": "order"}
        Tmpl = env["product.template"]
        cls.farmacia = Tmpl.create(dict(base, name="Ibuprofeno Prueba152",
                                        list_price=P_LISTA_FARMACIA))
        cls.vino = Tmpl.create(dict(base, name="Vino Prueba152", list_price=P_LISTA_VINO))
        cls.cig = Tmpl.create(dict(base, name="Cigarrillo Prueba152 A 20",
                                   list_price=P_LISTA_CIG, categ_id=cls.categ_cig.id))
        cls.cig_sin = Tmpl.create(dict(base, name="Cigarrillo Prueba152 B 20",
                                       list_price=9500.0, categ_id=cls.categ_cig.id))
        cls.may_l3 = Tmpl.create(dict(base, name="May Cigarrillo Prueba152 A 20 - lista 3",
                                      list_price=P_MAY_PRODUCTO_L3, is_published=False,
                                      categ_id=cls.categ_cig.id))
        # production as it is on 26/11/2026
        cls.general = Pl.search([("name", "=", LISTA_GENERAL)], limit=1) or \
            Pl.create({"name": LISTA_GENERAL, "currency_id": currency})
        env["product.pricelist.item"].create({
            "pricelist_id": cls.general.id, "applied_on": "1_product",
            "product_tmpl_id": cls.vino.id, "compute_price": "fixed",
            "fixed_price": P_GENERAL_VINO})
        cls.may = Pl.create({
            "name": LISTA_OCULTA_ANTERIOR, "currency_id": currency, "distri_mayorista": True,
            "item_ids": [Command.create({
                "applied_on": "1_product", "product_tmpl_id": cls.farmacia.id,
                "compute_price": "fixed", "fixed_price": P_MAY_FARMACIA})]})
        cls.lista3 = Pl.create({
            "name": "Lista 3", "currency_id": currency, "distri_mayorista": True, "active": False,
            "item_ids": [
                Command.create({"applied_on": "1_product", "product_tmpl_id": cls.cig.id,
                                "compute_price": "fixed", "fixed_price": P_LISTA3_CIG}),
                Command.create({"applied_on": "3_global", "compute_price": "formula",
                                "base": "pricelist", "base_pricelist_id": cls.may.id})]})
        cls.lista4 = Pl.create({"name": "Lista 4", "currency_id": currency,
                                "distri_mayorista": True, "active": False})
        cls.revendedor = Pl.create({
            "name": "Revendedor Prueba152", "currency_id": currency, "distri_mayorista": True,
            "item_ids": [Command.create({"applied_on": "3_global", "compute_price": "formula",
                                         "base": "pricelist", "base_pricelist_id": cls.may.id})]})
        cls.listas, cls.hecho = env["distri.listas"]._asegurar_estructura()
        cls.lista2 = cls.listas["lista2"]
        # 19.0.1.129.69: the customer list «Sarandí 2 + May general»
        cls.combo2 = cls.listas["c_s2_1"]

        def user(login, groups, **kw):
            return new_test_user(env, login=login, name=login.replace("_", " ").title(),
                                 groups="base.group_user," + groups, **kw)

        cls.gonzalo = user("gonzalo_152", "distri_pedido.grupo_gerencia," + GRUPO_LISTAS)
        cls.gerente = user("gerente_152", "distri_pedido.grupo_gerencia")
        cls.administracion = user("admin_152", "distri_pedido.grupo_administracion")
        cls.vendedor = user("vendedor_152", "distri_pedido.grupo_vendedor")
        Partner = env["res.partner"]
        cls.cliente = Partner.create({"name": "Kiosco Prueba152", "company_type": "company",
                                      "customer_rank": 1, "vat": CUIT,
                                      "property_product_pricelist": cls.general.id})
        cls.cliente_l3 = Partner.create({
            "name": "Distribuidora Prueba152", "company_type": "company", "customer_rank": 1,
            "distri_lista_oculta": True, "property_product_pricelist": cls.lista3.id})
        contacto = Partner.create({"name": "Contacto Prueba152", "parent_id": cls.cliente_l3.id,
                                   "type": "contact"})
        new_test_user(env, login="portal_152", groups="base.group_portal",
                      partner_id=contacto.id)

    # ------------------------------------------------------------ helpers

    def _ledger(self):
        return self.env["distri.promised.transfer"]._distri_ledger_fingerprint()

    def _precio(self, lista, plantilla):
        return lista._get_product_price(plantilla.product_variant_id, 1.0)

    def _listas(self):
        return self.env["distri.listas"].with_user(self.gonzalo)

    # ------------------------------------------------------------ structure

    def test_structure_renamed_chained_and_idempotent(self):
        may = self.listas["may"]
        self.assertEqual(may, self.may, "the same record, renamed")
        self.assertEqual(may.name, LISTA_OCULTA)
        self.assertEqual(may.distri_clave, "may")
        self.assertEqual(lista_oculta(self.env), may)
        self.assertEqual(lista_general(self.env), self.general)
        self.assertEqual(self.general.distri_clave, "general")
        # 19.0.1.129.69: Sarandí N -> May cigarrillos -> May general ->
        # General. «Cigarrillos a presupuestar» keeps one 0 rule per product
        # with «precio por lista obligatorio» but is in no chain any more; no
        # category rules
        def base(lista):
            return lista.item_ids.filtered(lambda i: i.applied_on == "3_global").base_pricelist_id
        presupuestar = self.listas["presupuestar"]
        maycig = self.listas["maycig"]
        self.assertEqual(base(may), self.general)
        self.assertEqual(base(maycig), may)
        self.assertEqual(base(presupuestar), self.general)
        for lista in self.listas.values():
            self.assertNotIn(presupuestar, lista.item_ids.base_pricelist_id, lista.name)
        self.assertFalse(may.item_ids.filtered(lambda i: i.applied_on == "2_product_category"))
        ceros = presupuestar.item_ids.filtered(lambda i: i.applied_on == "1_product")
        self.assertEqual(set(ceros.mapped("fixed_price")), {0.0})
        self.assertIn(self.cig, ceros.product_tmpl_id)
        self.assertIn(self.cig_sin, ceros.product_tmpl_id)
        self.assertNotIn(self.farmacia, ceros.product_tmpl_id)
        self.assertTrue(presupuestar.distri_mayorista and presupuestar._distri_es_oculta())
        for clave, lista in (("lista2", self.lista2), ("lista3", self.lista3),
                             ("lista4", self.lista4)):
            self.assertEqual(self.listas[clave], lista)
            self.assertTrue(lista.active and lista.distri_mayorista)
            self.assertTrue(lista._distri_es_oculta())
            self.assertEqual(base(lista), maycig)
        self.assertEqual((self.lista2.name, self.lista3.name, self.lista4.name),
                         ("Sarandí Lista 2", "Sarandí Lista 3", "Sarandí Lista 4"))
        # a rename cannot break the lookup any more
        may.name = "Otro nombre"
        self.assertEqual(lista_oculta(self.env), may)
        may.name = LISTA_OCULTA
        cuenta = self.env["product.pricelist.item"].search_count([])
        listas, hecho = self.env["distri.listas"]._asegurar_estructura()
        self.assertEqual(hecho, [])
        self.assertEqual(self.env["product.pricelist.item"].search_count([]), cuenta)
        self.assertEqual(listas, self.listas)

    def test_prices_per_category(self):
        """FARMACIA: May price on every hidden list. Wine: General price.
        Cigarette with a Lista 3 price: only there. 19.0.1.129.69 (owner
        confirmed 16/12/2026): a cigarette without a price in the list takes
        the General price everywhere, never 0 («a presupuestar»)."""
        maycig = self.listas["maycig"]
        esperado = {
            self.general: (P_LISTA_FARMACIA, P_GENERAL_VINO, P_LISTA_CIG, 9500.0),
            self.may: (P_MAY_FARMACIA, P_GENERAL_VINO, P_LISTA_CIG, 9500.0),
            maycig: (P_MAY_FARMACIA, P_GENERAL_VINO, P_LISTA_CIG, 9500.0),
            self.lista2: (P_MAY_FARMACIA, P_GENERAL_VINO, P_LISTA_CIG, 9500.0),
            self.lista3: (P_MAY_FARMACIA, P_GENERAL_VINO, P_LISTA3_CIG, 9500.0),
            self.lista4: (P_MAY_FARMACIA, P_GENERAL_VINO, P_LISTA_CIG, 9500.0),
            self.revendedor: (P_MAY_FARMACIA, P_GENERAL_VINO, P_LISTA_CIG, 9500.0),
        }
        for lista, precios in esperado.items():
            got = tuple(self._precio(lista, p) for p in (self.farmacia, self.vino, self.cig,
                                                          self.cig_sin))
            self.assertEqual(got, precios, lista.name)

    def test_seller_cannot_read_hidden_lists(self):
        visibles = self.env["product.pricelist"].with_user(self.vendedor).search([])
        self.assertIn(self.general, visibles)
        for lista in (self.may, self.lista2, self.lista3, self.lista4):
            self.assertNotIn(lista, visibles)
        items = self.env["product.pricelist.item"].with_user(self.vendedor).search([])
        self.assertFalse(items.filtered(lambda i: i.pricelist_id == self.lista2))

    # ------------------------------------------------------------ categories

    def test_apply_category_posts_chatter_and_reprices_opt_in_orders(self):
        ledger = self._ledger()
        Order = self.env["sale.order"]
        abierto = Order.create({"partner_id": self.cliente.id, "pricelist_id": self.general.id,
                                "order_line": [Command.create({"product_id":
                                                               self.farmacia.product_variant_id.id,
                                                               "product_uom_qty": 2})]})
        otro = Order.create({"partner_id": self.cliente.id, "pricelist_id": self.general.id,
                             "order_line": [Command.create({"product_id":
                                                            self.farmacia.product_variant_id.id,
                                                            "product_uom_qty": 1})]})
        armado = Order.create({"partner_id": self.cliente.id, "pricelist_id": self.general.id,
                               "order_line": [Command.create({"product_id":
                                                              self.farmacia.product_variant_id.id,
                                                              "product_uom_qty": 1})]})
        armado.sudo().write({"distri_armado": "armado"})
        self.assertEqual(abierto.amount_untaxed, 2 * P_LISTA_FARMACIA)
        previa = self._listas()._vista_previa(self.cliente, "s2_1")
        self.assertEqual(previa["categoria_antes"], GENERAL)
        self.assertEqual(previa["lista"], self.combo2.name)
        self.assertTrue(previa["oculta"] and previa["cambia"])
        self.assertEqual({p["id"] for p in previa["pedidos"]}, {abierto.id, otro.id})
        self.assertEqual(self.cliente.property_product_pricelist, self.general, "preview writes nothing")
        resultado = self._listas()._aplicar_categoria(self.cliente, "s2_1",
                                                      pedido_ids=[abierto.id, armado.id])
        self.assertTrue(resultado["cambio"])
        self.assertEqual(self.cliente.property_product_pricelist, self.combo2)
        self.assertTrue(self.cliente.distri_lista_oculta)
        self.assertEqual(self.env["distri.listas"]._categoria(self.cliente)[0], "s2_1")
        self.assertEqual(abierto.pricelist_id, self.combo2)
        self.assertEqual(abierto.amount_untaxed, 2 * P_MAY_FARMACIA)
        self.assertEqual(otro.pricelist_id, self.general, "not opted in")
        self.assertEqual(otro.amount_untaxed, P_LISTA_FARMACIA)
        self.assertEqual(armado.pricelist_id, self.general, "packed orders are never touched")
        mensaje = self.cliente.message_ids[:1]
        self.assertIn("Sarandí 2 + May general", mensaje.body)
        self.assertIn("General", mensaje.body)
        self.assertIn(self.gonzalo.name, mensaje.body)
        self.assertEqual(mensaje.author_id, self.gonzalo.partner_id)
        self.assertIn(abierto.name, mensaje.body)
        # back to «General», not hidden
        self._listas()._aplicar_categoria(self.cliente, GENERAL)
        self.assertEqual(self.cliente.property_product_pricelist, self.general)
        self.assertFalse(self.cliente.distri_lista_oculta)
        # «Otra lista» needs a hidden list that is not a system one
        with self.assertRaises(UserError):
            self._listas()._aplicar_categoria(self.cliente, OTRA, self.general.id)
        with self.assertRaises(UserError):
            self._listas()._aplicar_categoria(self.cliente, OTRA, self.lista3.id)
        self._listas()._aplicar_categoria(self.cliente, OTRA, self.revendedor.id)
        self.assertEqual(self.env["distri.listas"]._categoria(self.cliente)[0], OTRA)
        with self.assertRaises(UserError):
            self._listas()._aplicar_categoria(self.cliente, "9")
        self.assertEqual(self._ledger(), ledger)

    def test_legacy_general_with_flag_is_a_revisar(self):
        socio = self.env["res.partner"].create({
            "name": "Legado Prueba152", "company_type": "company", "distri_lista_oculta": True,
            "property_product_pricelist": self.general.id})
        self.assertEqual(self.env["distri.listas"]._categoria(socio)[0], A_REVISAR)

    # ------------------------------------------------------------ cigarette grid

    def test_grid_save_clear_and_use_may_price(self):
        Listas = self._listas()
        n = Listas._guardar_precios({("lista2", self.cig_sin.id): 9100.0})
        self.assertEqual(n, 1)
        self.assertEqual(self._precio(self.lista2, self.cig_sin), 9100.0)
        self.assertIn("9.100", self.lista2.message_ids[:1].body)
        self.assertEqual(Listas._guardar_precios({("lista2", self.cig_sin.id): 9100.0}), 0)
        Listas._guardar_precios({("lista2", self.cig_sin.id): None})
        # 19.0.1.129.69: no list price -> the General price again
        self.assertEqual(self._precio(self.lista2, self.cig_sin), self.cig_sin.list_price,
                         "General price again")
        with self.assertRaises(UserError):
            Listas._guardar_precios({("lista2", self.farmacia.id): 1.0})
        # «May X - lista 3» linked to its cigarette
        Listas._vincular(self.may_l3, self.cig)
        fila = [f for f in Listas._grilla()["filas"] if f["id"] == self.cig.id][0]
        self.assertEqual(fila["lista3"], P_LISTA3_CIG)
        self.assertEqual(fila["may_lista3"]["precio"], P_MAY_PRODUCTO_L3)
        self.assertIsNone(fila["lista2"])
        self.assertNotIn(self.may_l3.id, [f["id"] for f in Listas._grilla()["filas"]])
        # only this test's cigarette: a production copy has «May X - lista 3»
        # products of its own
        self.assertEqual(Listas._usar_precio_may("lista3", {self.cig.id}), 1)
        self.assertEqual(self._precio(self.lista3, self.cig), P_MAY_PRODUCTO_L3)
        with self.assertRaises(UserError):
            Listas._usar_precio_may("lista2")

    def test_related_items_and_cigarettes_take_general_without_list_price(self):
        """Owner, 26/11/2026: papers, filters and rolling tobacco share the
        AgilPedido category with the cigarettes. In a hidden list they take
        the General price unless the list prices them. 19.0.1.129.69 (owner
        confirmed 16/12/2026): so do the products with «Precio por lista
        obligatorio» (no more «a presupuestar» price 0); the toggle of the
        grid only keeps their 0 rule in «Cigarrillos a presupuestar», which is
        in no chain."""
        base = {"type": "consu", "sale_ok": True, "is_published": True,
                "categ_id": self.categ_agil.id}
        Tmpl = self.env["product.template"]
        ocb = Tmpl.create(dict(base, name="OCB Premium Prueba152", list_price=1500.0))
        pack = Tmpl.create(dict(base, name="Golden blue Prueba152 20", list_price=9000.0))
        self.assertFalse(ocb.distri_precio_por_lista, "papers: by name")
        self.assertTrue(pack.distri_precio_por_lista, "a pack in the cigarette category")
        self.assertEqual(self._precio(self.lista3, ocb), 1500.0, "General price")
        self.assertEqual(self._precio(self.may, ocb), 1500.0)
        self.assertEqual(self._precio(self.lista3, pack), 9000.0, "General price too")
        Listas = self._listas()
        Listas._guardar_precios({("lista3", ocb.id): 1200.0, ("lista3", pack.id): 8100.0})
        self.assertEqual(self._precio(self.lista3, ocb), 1200.0, "its list price")
        self.assertEqual(self._precio(self.lista3, pack), 8100.0)
        self.assertEqual(self._precio(self.lista4, ocb), 1500.0)
        self.assertEqual(self._precio(self.lista4, pack), 9000.0)
        presupuestar = self.listas["presupuestar"]

        def ceros():
            return presupuestar.item_ids.filtered(
                lambda i: i.applied_on == "1_product").product_tmpl_id
        self.assertIn(pack, ceros())
        self.assertNotIn(ocb, ceros())
        # the toggle: the 0 rules follow it, the prices stay General
        self.assertEqual(Listas._guardar_obligatorio({ocb.id: True, pack.id: False}), 2)
        self.assertIn(ocb, ceros())
        self.assertNotIn(pack, ceros())
        self.assertEqual(self._precio(self.lista4, ocb), 1500.0)
        self.assertEqual(self._precio(self.lista4, pack), 9000.0)
        self.assertTrue(ocb.distri_precio_por_lista_fijado and pack.distri_precio_por_lista_fijado)
        self.assertIn("OCB Premium Prueba152", self.listas["presupuestar"].message_ids[:1].body)
        with self.assertRaises(AccessError):
            self.env["distri.listas"].with_user(self.gerente)._guardar_obligatorio({ocb.id: False})
        fila = [f for f in Listas._grilla()["filas"] if f["id"] == ocb.id][0]
        self.assertTrue(fila["obligatorio"])

    def test_grid_toggle_over_http(self):
        base = {"type": "consu", "sale_ok": True, "is_published": True,
                "categ_id": self.categ_agil.id}
        filtro = self.env["product.template"].create(dict(base, name="Filtro Prueba152 x 150",
                                                          list_price=700.0))
        self.assertFalse(filtro.distri_precio_por_lista)
        self.authenticate("gonzalo_152", "gonzalo_152")
        # 19.0.1.129.55: nothing per list, so only under «Ver todos»
        html = self.url_open("/listas/cigarrillos?todos=1").text
        self.assertIn('name="f_%s"' % filtro.id, html)
        # 19.0.1.129.69: no «a presupuestar» any more, General in every case
        self.assertIn("Sin precio en las listas del cliente: precio General", html)
        token = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)
        res = self.url_open("/listas/cigarrillos", data={
            "csrf_token": token, "fo_%s" % filtro.id: "0", "f_%s" % filtro.id: "1"})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(filtro.distri_precio_por_lista)
        self.assertEqual(self._precio(self.lista2, filtro), 700.0)
        res = self.url_open("/listas/cigarrillos", data={
            "csrf_token": token, "fo_%s" % filtro.id: "1"})
        self.assertFalse(filtro.distri_precio_por_lista)
        self.assertEqual(self._precio(self.lista2, filtro), 700.0)

    def test_migration_marks_precio_por_lista_without_overwriting(self):
        base = {"type": "consu", "sale_ok": True}
        Tmpl = self.env["product.template"]
        viejo = Tmpl.create(dict(base, name="Viejo Prueba152 20", categ_id=self.categ_cig.id))
        papel = Tmpl.create(dict(base, name="Celulosa Prueba152 x 20", categ_id=self.categ_cig.id))
        ocb = Tmpl.create(dict(base, name="OCB X PERT Prueba152", categ_id=self.categ_agil.id))
        tabaco = Tmpl.create(dict(base, name="Tabaco Cuatro Leguas Prueba152 x 10 x 50g.",
                                  categ_id=self.categ_agil.id))
        pack = Tmpl.create(dict(base, name="Red Point Prueba152 Box 20",
                                categ_id=self.categ_agil.id))
        manual = Tmpl.create(dict(base, name="Golden Prueba152 manual 20",
                                  categ_id=self.categ_agil.id))
        otro = Tmpl.create(dict(base, name="Ibuprofeno otro Prueba152"))
        todos = viejo | papel | ocb | tabaco | pack | manual | otro
        todos.write({"distri_precio_por_lista": False})
        manual.write({"distri_precio_por_lista_fijado": True})
        marcados = self.env["distri.listas"]._marcar_precio_por_lista()
        self.assertTrue(viejo.distri_precio_por_lista, "the old CIGARRILLOS category")
        self.assertFalse(papel.distri_precio_por_lista, "papers by name, whatever the category")
        self.assertFalse(ocb.distri_precio_por_lista)
        self.assertFalse(tabaco.distri_precio_por_lista)
        self.assertTrue(pack.distri_precio_por_lista)
        self.assertFalse(manual.distri_precio_por_lista, "set by hand: untouched")
        self.assertFalse(otro.distri_precio_por_lista, "not a cigarette category")
        self.assertIn(ocb, marcados[False])
        self.assertIn(tabaco, marcados[False])
        self.assertIn(pack, marcados[True])
        self.assertNotIn(manual, marcados[True] | marcados[False])
        self.assertNotIn(otro, marcados[True] | marcados[False])
        segunda = self.env["distri.listas"]._marcar_precio_por_lista()
        self.assertFalse(segunda[True] | segunda[False], "idempotent")
        # 19.0.1.129.69: both take the General price without a list price
        self.assertEqual(self._precio(self.lista3, pack), pack.list_price)
        self.assertEqual(self._precio(self.lista3, ocb), ocb.list_price, "General price")

    def test_migration_links_may_products_by_price(self):
        self.may_l3.list_price = P_LISTA3_CIG
        hechos = self.env["distri.listas"]._sugerir_vinculos()
        self.assertIn((self.may_l3, self.cig), hechos)
        self.assertEqual(self.may_l3.distri_cigarrillo_ids, self.cig)
        self.assertEqual(self.env["distri.listas"]._sugerir_vinculos(), [])

    def test_one_may_product_for_two_cigarettes_red_and_green(self):
        """Owner, 26/11/2026: «May Milenio RED / GREEN 20 - lista 3» is the
        price of two cigarettes, RED and GREEN («Milenio Mint»). The migration
        links both and «usar precio del producto May» fills both rows;
        idempotent. The new AgilPedido section category counts as cigarettes."""
        base = {"type": "consu", "sale_ok": True, "is_published": True,
                "categ_id": self.categ_agil.id}
        Tmpl = self.env["product.template"]
        # production names: the GREEN one is called «Milenio Mint» (owner)
        red = Tmpl.create(dict(base, name="MILENIO RED Box X 20", list_price=16900.0))
        green = Tmpl.create(dict(base, name="Milenio Mint", list_price=16900.0))
        Tmpl.create(dict(base, name="Milenio Gold", list_price=16900.0))
        Tmpl.create(dict(base, name="MILENIO ICERGY x 20", list_price=19400.0))
        may_rg = Tmpl.create(dict(base, name="May Milenio RED / GREEN 20 - lista 3",
                                  list_price=16000.0, is_published=False))
        self.assertEqual(may_rg.distri_lista_personal, "lista_3")
        self.assertTrue(red.distri_precio_por_lista and green.distri_precio_por_lista)
        self.assertEqual(self.env["distri.listas"]._variantes_nombre(may_rg.name),
                         ["milenio red 20", "milenio green 20"])
        hechos = self.env["distri.listas"]._sugerir_vinculos()
        self.assertIn((may_rg, red), hechos)
        self.assertIn((may_rg, green), hechos)
        self.assertEqual(may_rg.distri_cigarrillo_ids, red | green)
        self.assertEqual(self.env["distri.listas"]._sugerir_vinculos(), [], "idempotent")
        Listas = self._listas()
        filas = {f["id"]: f for f in Listas._grilla()["filas"]}
        self.assertEqual(filas[red.id]["may_lista3"]["id"], may_rg.id)
        self.assertEqual(filas[green.id]["may_lista3"]["id"], may_rg.id)
        self.assertEqual(Listas._usar_precio_may("lista3", {red.id, green.id}), 2)
        self.assertEqual(self._precio(self.lista3, red), 16000.0)
        self.assertEqual(self._precio(self.lista3, green), 16000.0)
        self.assertEqual(Listas._usar_precio_may("lista3", {red.id, green.id}), 0, "idempotent")
        self.assertEqual(self._precio(self.lista4, red), red.list_price,
                         "Lista 4 untouched: the General price")
        # a cigarette taken by another product of the same list leaves this one
        otro = Tmpl.create(dict(base, name="May Otro Prueba152 - lista 3", list_price=1.0,
                                is_published=False))
        Listas._vincular(otro, green)
        self.assertEqual(may_rg.distri_cigarrillo_ids, red)
        self.assertEqual(otro.distri_cigarrillo_ids, green)

    def test_link_screen_accepts_several_cigarettes(self):
        base = {"type": "consu", "sale_ok": True, "is_published": True,
                "categ_id": self.categ_cig.id}
        red = self.env["product.template"].create(dict(base, name="Rojo Prueba152 20"))
        self.authenticate("gonzalo_152", "gonzalo_152")
        html = self.url_open("/listas/cigarrillos/vincular").text
        token = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)
        campo = "v_%s" % self.may_l3.id
        res = self.url_open("/listas/cigarrillos/vincular", data=[
            ("csrf_token", token), (campo, "#%s %s" % (self.cig.id, self.cig.name)),
            (campo, "#%s %s" % (red.id, red.name)), (campo, "")])
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.may_l3.distri_cigarrillo_ids, self.cig | red)
        res = self.url_open("/listas/cigarrillos/vincular", data=[
            ("csrf_token", token), (campo, "#%s %s" % (red.id, red.name))])
        self.assertEqual(self.may_l3.distri_cigarrillo_ids, red)

    # ------------------------------------- 19.0.1.129.55: «May» column

    def _items(self):
        """Every price list rule as it is (to prove nothing moved)."""
        return {(i.id, i.pricelist_id.id, i.applied_on, i.product_tmpl_id.id, i.compute_price,
                 i.fixed_price, i.base_pricelist_id.id)
                for i in self.env["product.pricelist.item"].sudo().with_context(
                    active_test=False).search([])}

    def _fila_grilla(self, Listas, plantilla):
        return [f for f in Listas._grilla()["filas"] if f["id"] == plantilla.id][0]

    def test_plain_may_product_shows_in_may_column_and_changes_no_price(self):
        """Owner, 26/11/2026: «Agregá una columna más que diga May, así vemos
        de dónde sale». A plain «May …» product (no lista 3/4) links to a
        cigarette; the grid shows its price in the «May» column. No rule is
        created or changed, «usar precio del producto May» still takes the
        «May X - lista 3» product, and both links live side by side."""
        Tmpl = self.env["product.template"]
        suelto = Tmpl.create({"name": "May Cigarrillo Prueba152 A", "type": "consu",
                              "sale_ok": True, "list_price": 8300.0})
        otro_suelto = Tmpl.create({"name": "MAY cigarrillo Prueba152 A box", "type": "consu",
                                   "sale_ok": True, "list_price": 8200.0})
        self.assertFalse(suelto.distri_lista_personal)
        Listas = self._listas()
        # a production copy has «May X - lista 3» products of its own: their
        # prices go in first, so the count below is this test's cigarette
        Listas._usar_precio_may("lista3")
        self.assertTrue(Listas._es_may_suelto(suelto))
        self.assertFalse(Listas._es_may_suelto(self.may_l3))
        self.assertFalse(Listas._es_may_suelto(self.farmacia))
        self.assertIsNone(self._fila_grilla(Listas, self.cig)["may"])
        Listas._vincular(self.may_l3, self.cig)
        antes = self._items()
        precios = {lista: self._precio(lista, self.cig)
                   for lista in (self.general, self.may, self.lista2, self.lista3, self.lista4)}
        self.assertTrue(Listas._vincular(suelto, self.cig))
        fila = self._fila_grilla(Listas, self.cig)
        self.assertEqual(fila["may"], {"id": suelto.id, "nombre": suelto.name, "precio": 8300.0})
        self.assertEqual(fila["may_lista3"]["id"], self.may_l3.id, "the lista 3 link stays")
        self.assertEqual(self.may_l3.distri_cigarrillo_ids, self.cig)
        self.assertEqual(self._items(), antes, "no price list rule moved")
        for lista, precio in precios.items():
            self.assertEqual(self._precio(lista, self.cig), precio, lista.name)
        # «usar precio del producto May» is still the «- lista 3» product
        self.assertEqual(Listas._usar_precio_may("lista3"), 1)
        self.assertEqual(self._precio(self.lista3, self.cig), P_MAY_PRODUCTO_L3)
        self.assertEqual(self._fila_grilla(Listas, self.cig)["may"]["id"], suelto.id)
        # one plain May product per cigarette: the other one takes it
        self.assertTrue(Listas._vincular(otro_suelto, self.cig))
        self.assertFalse(suelto.distri_cigarrillo_ids)
        self.assertEqual(self.may_l3.distri_cigarrillo_ids, self.cig)
        self.assertEqual(self._fila_grilla(Listas, self.cig)["may"]["id"], otro_suelto.id)
        # a «- lista 3» product taking the cigarette leaves the plain one alone
        may_l3_b = Tmpl.create({"name": "May Cigarrillo Prueba152 A bis - lista 3",
                                "type": "consu", "sale_ok": True, "list_price": 1.0})
        Listas._vincular(may_l3_b, self.cig)
        self.assertFalse(self.may_l3.distri_cigarrillo_ids)
        self.assertEqual(otro_suelto.distri_cigarrillo_ids, self.cig)
        # neither a product that is no «May …» nor an archived one
        with self.assertRaises(UserError):
            Listas._vincular(self.farmacia, self.cig)
        suelto.active = False
        with self.assertRaises(UserError):
            Listas._vincular(suelto, self.cig)
        with self.assertRaises(AccessError):
            self.env["distri.listas"].with_user(self.gerente)._vincular(otro_suelto, self.cig_sin)

    def test_may_column_and_plain_may_links_over_http(self):
        Tmpl = self.env["product.template"]
        suelto = Tmpl.create({"name": "May Cigarrillo Prueba152 B", "type": "consu",
                              "sale_ok": True, "list_price": 7300.0})
        ajeno = Tmpl.create({"name": "May Ibuprofeno Prueba155", "type": "consu",
                             "sale_ok": True, "list_price": 500.0})
        self.authenticate("gonzalo_152", "gonzalo_152")
        html = self.url_open("/listas/cigarrillos/vincular").text
        self.assertIn("Productos May (farmacia y varios)", html)
        self.assertIn('name="v_%s"' % suelto.id, html, "same brand as a cigarette")
        self.assertNotIn('name="v_%s"' % ajeno.id, html, "no cigarette brand: not offered")
        token = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)
        antes = self._items()
        res = self.url_open("/listas/cigarrillos/vincular", data=[
            ("csrf_token", token), ("v_%s" % suelto.id, "#%s %s" % (self.cig_sin.id,
                                                                   self.cig_sin.name))])
        self.assertEqual(res.status_code, 200)
        self.assertEqual(suelto.distri_cigarrillo_ids, self.cig_sin)
        self.assertEqual(self._items(), antes)
        # the grid: Sarandí 4, 3, 2 and (19.0.1.129.69) «May cigarrillos»;
        # 19.0.1.129.89 (owner): no read-only «May» column any more, the link
        # only keeps the row in the grid
        html = self.url_open("/listas/cigarrillos").text
        cabecera = re.search(r"<thead>(.*?)</thead>", html, re.S).group(1)
        columnas = re.findall(r"<th[^>]*>([^<]*)</th>", cabecera)
        self.assertEqual(columnas, ["Cigarrillo", "Sarandí 4", "Sarandí 3", "Sarandí 2",
                                    "May cigarrillos", "Especial"])
        fila = re.search(r'<tr data-cig="%s">(.*?)</tr>' % self.cig_sin.id, html, re.S).group(1)
        self.assertNotIn(suelto.name, fila)
        fila = re.search(r'<tr data-cig="%s">(.*?)</tr>' % self.cig.id, html, re.S).group(1)
        self.assertNotIn("sin producto May", fila)
        self.assertIn('data-label="Sarandí 4"', fila)

    def test_grid_lists_only_per_list_rows_unless_todos(self):
        """19.0.1.129.55 (owner): the grid hides what takes the General price
        (nothing per list) unless «Ver todos» (?todos=1); a linked plain
        «May …» product counts as per list."""
        filtro = self.env["product.template"].create({
            "name": "Filtro Prueba155 x 100", "type": "consu", "sale_ok": True,
            "categ_id": self.categ_agil.id, "list_price": 600.0})
        self.assertFalse(filtro.distri_precio_por_lista)
        Listas = self._listas()
        fila = self._fila_grilla(Listas, filtro)
        self.assertFalse(ListasAccesos._fila_por_lista(fila))
        self.assertTrue(ListasAccesos._fila_por_lista(dict(fila, obligatorio=True)))
        self.assertTrue(ListasAccesos._fila_por_lista(dict(fila, lista4=100.0)))
        self.assertTrue(ListasAccesos._fila_por_lista(dict(fila, may_lista3={"id": 1})))
        self.assertTrue(ListasAccesos._fila_por_lista(self._fila_grilla(Listas, self.cig)))
        self.authenticate("gonzalo_152", "gonzalo_152")
        html = self.url_open("/listas/cigarrillos").text
        self.assertNotIn('data-cig="%s"' % filtro.id, html)
        self.assertIn('data-cig="%s"' % self.cig.id, html)
        self.assertIn("/listas/cigarrillos?todos=1", html)
        html = self.url_open("/listas/cigarrillos?todos=1").text
        self.assertIn('data-cig="%s"' % filtro.id, html)
        suelto = self.env["product.template"].create({
            "name": "May Filtro Prueba155 x 100", "type": "consu", "sale_ok": True,
            "list_price": 450.0})
        Listas._vincular(suelto, filtro)
        self.assertTrue(ListasAccesos._fila_por_lista(self._fila_grilla(Listas, filtro)))
        html = self.url_open("/listas/cigarrillos").text
        self.assertIn('data-cig="%s"' % filtro.id, html)

    # ------------------------------------------------------------ web access

    def test_access_login_format_and_conflict(self):
        # 19.0.1.129.90: the login is «distrineuquen-<n>», not the CUIT
        self.cliente.distri_lista_oculta = True
        login = "distrineuquen-%s" % self.cliente.id
        otro = new_test_user(self.env, login=login, name="Mismo Login Prueba152")
        socio = self.cliente.with_user(self.gonzalo)
        usuarios = self.env["res.users"].with_context(active_test=False).search_count([])
        with self.assertRaisesRegex(UserError, "Mismo Login Prueba152"):
            socio._distri_crear_acceso()
        self.assertEqual(self.env["res.users"].with_context(active_test=False).search_count([]),
                         usuarios, "nothing created")
        otro.login = "otro_login_152"
        usuario, clave = socio._distri_crear_acceso()
        self.assertEqual(usuario.login, login)
        self.assertTrue(usuario.share and usuario.distri_debe_cambiar_clave)
        self.assertEqual(self.cliente.distri_usuario_id, usuario)
        self.assertEqual(len(clave), 10)
        self.assertIn(login, self.cliente.message_ids[:1].body)
        self.assertEqual(usuario.notification_type, "email", "portal users keep e-mail")
        # with an Odoo Online code: its number
        sin = self.env["res.partner"].create({"name": "Sin Cuit Prueba152", "ref": "ODOO-9152",
                                              "company_type": "company"})
        usuario2, _clave = sin.with_user(self.gonzalo)._distri_crear_acceso()
        self.assertEqual(usuario2.login, "distrineuquen-9152")
        # regenerate, deactivate, reactivate
        _u, clave2 = socio._distri_regenerar_clave()
        self.assertNotEqual(clave2, clave)
        self.assertTrue(socio._distri_desactivar_acceso())
        self.assertFalse(usuario.active)
        socio._distri_regenerar_clave()
        self.assertTrue(usuario.active)
        acciones = self.cliente.message_ids.mapped("body")
        self.assertTrue(any("desactivado" in b for b in acciones))
        filas = self._listas()._accesos()
        fila = [f for f in filas if f["socio"] == self.cliente][0]
        self.assertEqual((fila["login"], fila["activo"]), (login, True))

    def test_only_the_group_may_call_the_methods(self):
        socio = self.cliente
        for usuario in (self.gerente, self.administracion, self.vendedor):
            self.assertFalse(puede_listas(usuario))
            for metodo in ("action_crear_acceso_web", "action_regenerar_clave_web",
                           "action_desactivar_acceso_web"):
                with self.assertRaises(AccessError, msg="%s %s" % (usuario.login, metodo)):
                    getattr(socio.with_user(usuario), metodo)()
            Listas = self.env["distri.listas"].with_user(usuario)
            for llamada in (lambda: Listas._aplicar_categoria(socio, "ninguno_1"),
                            lambda: Listas._vista_previa(socio, "ninguno_1"),
                            lambda: Listas._grilla(),
                            lambda: Listas._guardar_precios({("lista2", self.cig.id): 1.0}),
                            lambda: Listas._accesos(),
                            lambda: Listas._leer_csv(b"%s,2" % str(socio.id).encode())):
                with self.assertRaises(AccessError):
                    llamada()
        self.assertFalse(socio.distri_usuario_id)
        self.assertEqual(socio.property_product_pricelist, self.general)
        self.assertTrue(puede_listas(self.gonzalo))

    def _call_kw(self, model, method, args):
        res = self.url_open("/web/dataset/call_kw/%s/%s" % (model, method), data=json.dumps({
            "jsonrpc": "2.0", "method": "call", "id": 1,
            "params": {"model": model, "method": method, "args": args, "kwargs": {}}}),
            headers={"Content-Type": "application/json"})
        return res.json()

    def test_rpc_call_kw_is_refused_outside_the_group(self):
        for login in ("gerente_152", "admin_152", "vendedor_152"):
            self.authenticate(login, login)
            for metodo in ("action_crear_acceso_web", "action_regenerar_clave_web",
                           "action_desactivar_acceso_web"):
                respuesta = self._call_kw("res.partner", metodo, [[self.cliente.id]])
                self.assertIn("error", respuesta, (login, metodo))
                self.assertEqual(respuesta["error"]["data"]["name"],
                                 "odoo.exceptions.AccessError", (login, metodo))
            # private helpers are never callable remotely
            respuesta = self._call_kw("res.partner", "_distri_crear_acceso", [[self.cliente.id]])
            self.assertIn("error", respuesta)
            respuesta = self._call_kw("distri.listas", "_aplicar_categoria",
                                      [self.cliente.id, "ninguno_1"])
            self.assertIn("error", respuesta)
        self.authenticate("gerente_152", "gerente_152")
        gerente_err = self._call_kw("res.partner", "action_crear_acceso_web", [[self.cliente.id]])
        self.assertIn(MENSAJE_SIN_PERMISO, gerente_err["error"]["data"]["message"])
        self.assertFalse(self.cliente.distri_usuario_id)
        # the member can
        self.authenticate("gonzalo_152", "gonzalo_152")
        respuesta = self._call_kw("res.partner", "action_crear_acceso_web", [[self.cliente.id]])
        self.assertNotIn("error", respuesta)
        self.assertEqual(self.cliente.distri_usuario_id.login,
                         "distrineuquen-%s" % self.cliente.id)

    # ------------------------------------------------------------ screens

    def test_listas_pages_200_for_the_group_403_for_others(self):
        paginas = ("/listas", "/listas/cliente/%s" % self.cliente.id,
                   "/listas/cliente/%s?categoria=ninguno_1" % self.cliente.id, "/listas/cigarrillos",
                   "/listas/cigarrillos/vincular", "/listas/accesos", "/listas/carga")
        self.authenticate("gonzalo_152", "gonzalo_152")
        for url in paginas:
            res = self.url_open(url)
            self.assertEqual(res.status_code, 200, url)
        html = self.url_open("/listas?q=Prueba152").text
        self.assertIn("Kiosco Prueba152", html)
        self.assertIn("Distribuidora Prueba152", html)
        html = self.url_open("/listas/cigarrillos").text
        self.assertIn(self.cig.name, html)
        self.assertNotIn(self.farmacia.name, html)
        self.assertIn("precio General", html)
        self.assertIn("listas", [t["key"] for t in staff_tiles(self.env(user=self.gonzalo))])
        for login in ("gerente_152", "admin_152", "vendedor_152"):
            self.authenticate(login, login)
            for url in paginas:
                self.assertEqual(self.url_open(url).status_code, 403, (login, url))
            user = self.env["res.users"].search([("login", "=", login)])
            self.assertNotIn("listas", [t["key"] for t in staff_tiles(self.env(user=user))])
        self.authenticate("gerente_152", "gerente_152")
        res = self.url_open("/listas/cliente/%s" % self.cliente.id,
                            data={"categoria": "ninguno_1", "csrf_token": http_csrf(self)})
        self.assertEqual(res.status_code, 403)
        self.assertFalse(self.cliente.distri_lista_oculta)

    def test_apply_from_the_screen(self):
        self.authenticate("gonzalo_152", "gonzalo_152")
        html = self.url_open("/listas/cliente/%s?cig=s3&mg=1" % self.cliente.id).text
        self.assertIn("Sarandí 3 + May general", html)
        token = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)
        res = self.url_open("/listas/cliente/%s" % self.cliente.id,
                            data={"categoria": "s3_1", "lista": "", "csrf_token": token})
        self.assertEqual(res.status_code, 200)
        self.assertIn("lista aplicada", res.text)
        self.assertEqual(self.cliente.property_product_pricelist, self.listas["c_s3_1"])
        self.assertTrue(self.cliente.distri_lista_oculta)
        # the access screen creates the user and shows the password once
        res = self.url_open("/listas/accesos/%s" % self.cliente.id,
                            data={"accion": "crear", "csrf_token": token})
        self.assertEqual(res.status_code, 200)
        self.assertIn("distrineuquen-%s" % self.cliente.id, res.text)
        self.assertEqual(self.cliente.distri_usuario_id.login,
                         "distrineuquen-%s" % self.cliente.id)

    # ------------------------------------------------------------ CSV

    def test_csv_preview_apply_idempotent(self):
        ledger = self._ledger()
        archivado = self.env["res.partner"].create({"name": "Archivado Prueba152",
                                                    "active": False})
        contenido = "\n".join([
            "id;categoria;lista",
            "%s;May general;" % self.cliente.id,
            "%s;Otra lista;%s" % (self.cliente_l3.id, self.revendedor.name),
            "999999;May general;",
            "%s;7;" % self.cliente.id,
            "%s;Sarandí 2 + May general;" % self.cliente.id,
            "%s;May general;" % archivado.id,
            "abc;1;",
        ]).encode()
        filas = self._listas()._leer_csv(contenido)
        estados = [(f["linea"], f["estado"]) for f in filas]
        self.assertEqual(estados, [(2, "ok"), (3, "ok"), (4, "error"), (5, "error"),
                                   (6, "error"), (7, "error"), (8, "error")])
        self.assertIn("desconocido", filas[2]["mensaje"])
        self.assertIn("repetido", filas[3]["mensaje"])
        self.assertIn("repetido", filas[4]["mensaje"])
        self.assertIn("archivado", filas[5]["mensaje"])
        self.assertEqual(self.cliente.property_product_pricelist, self.general, "preview only")
        aplicadas, _filas = self._listas()._aplicar_csv(contenido)
        self.assertEqual(aplicadas, 2)
        self.assertEqual(self.cliente.property_product_pricelist, self.may)
        self.assertEqual(self.cliente_l3.property_product_pricelist, self.revendedor)
        self.assertIn("carga inicial", self.cliente.message_ids[:1].body)
        aplicadas, filas = self._listas()._aplicar_csv(contenido)
        self.assertEqual(aplicadas, 0)
        self.assertEqual(filas[0]["estado"], "igual")
        bad = self._listas()._leer_csv(("%s,Otra lista,No existe" % self.cliente.id).encode())
        self.assertIn("Lista desconocida", bad[0]["mensaje"])
        self.assertEqual(self._ledger(), ledger)

    # ------------------------------------------------------------ /pedido

    def _fila(self, html, plantilla):
        m = re.search(r'data-id="%s"([^>]*)>' % plantilla.id, html)
        return m.group(1) if m else None

    def test_pedido_prices_for_customer_visitor_and_seller(self):
        self.authenticate("portal_152", "portal_152")
        html = self.url_open("/pedido").text
        self.assertIn('data-precio="%s"' % P_MAY_FARMACIA, self._fila(html, self.farmacia))
        self.assertIn('data-precio="%s"' % P_LISTA3_CIG, self._fila(html, self.cig))
        # 19.0.1.129.69: no price in his list -> the General price
        fila = self._fila(html, self.cig_sin)
        self.assertIn('data-precio="%s"' % self.cig_sin.list_price, fila)
        self.assertIn('data-sinprecio=""', fila)
        self.assertIn('data-precio="%s"' % P_GENERAL_VINO, self._fila(html, self.vino))
        for login in (None, "vendedor_152"):
            self.authenticate(login, login)
            html = self.url_open("/pedido").text
            self.assertIn('data-precio="%s"' % P_LISTA_FARMACIA, self._fila(html, self.farmacia))
            self.assertIn('data-sinprecio="1"', self._fila(html, self.cig))
            self.assertNotIn("%s" % P_LISTA3_CIG, html)

    # ------------------------------------------------------------ notifications

    def test_new_internal_users_get_inbox_notifications(self):
        interno = new_test_user(self.env, login="nuevo_152", groups="base.group_user")
        self.assertEqual(interno.notification_type, "inbox")
        explicito = self.env["res.users"].create({"name": "Mail 152", "login": "mail_152",
                                                  "notification_type": "email",
                                                  "group_ids": [Command.set(
                                                      [self.env.ref("base.group_user").id])]})
        self.assertEqual(explicito.notification_type, "inbox")
        portal = new_test_user(self.env, login="portalnuevo_152", groups="base.group_portal")
        self.assertEqual(portal.notification_type, "email")
        self.env.cr.execute("UPDATE res_users SET notification_type = 'email' WHERE id = %s",
                            (interno.id,))
        interno.invalidate_recordset(["notification_type"])
        self.assertEqual(poner_bandeja(interno | portal), interno)
        self.assertEqual(interno.notification_type, "inbox")
        self.assertFalse(poner_bandeja(interno | portal), "idempotent")


def http_csrf(case):
    html = case.url_open("/mi-correo").text
    m = re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html)
    return m.group(1) if m else "x"
