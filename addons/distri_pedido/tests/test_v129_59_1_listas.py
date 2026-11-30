"""19.0.1.129.59.1 (#5): «Listas y accesos» customers tab without N+1.

GET /listas computed each customer's category one by one (a browse that
broke the prefetch, a search of the General list and a pricelist compute per
customer: ~2,900 queries for 731 customers). `_categorias` reads them for
the whole recordset; `_categoria` stays as its one-customer wrapper; without
a category filter the page counts and reads only the 200 rows it shows.
Same categories as before. Synthetic data only."""
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.main import LISTA_GENERAL
from odoo.addons.distri_pedido.models.listas_distri import A_REVISAR, GENERAL, GRUPO_LISTAS, OTRA


@tagged("post_install", "-at_install", "distri_v129_59_1")
class TestV129591Listas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env["res.config.settings"].create({"group_product_pricelist": True}).execute()
        currency = env.company.currency_id.id
        Pl = env["product.pricelist"].with_context(active_test=False)
        cls.general = Pl.search([("name", "=", LISTA_GENERAL)], limit=1) or \
            Pl.create({"name": LISTA_GENERAL, "currency_id": currency})
        cls.listas, _hecho = env["distri.listas"]._asegurar_estructura()
        cls.general = env["distri.listas"]._lista("general") or cls.general
        # 19.0.1.129.69: a customer list is a combination («Sarandí 2 + May general»)
        cls.lista2 = cls.listas["c_s2_1"]
        cls.revendedor = Pl.create({"name": "Revendedor Prueba1591", "currency_id": currency,
                                    "distri_mayorista": True})
        cls.propia = Pl.create({"name": "Propia Prueba1591", "currency_id": currency})
        cls.gonzalo = new_test_user(env, login="gonzalo_1591", name="Gonzalo 1591",
                                    groups="base.group_user,distri_pedido.grupo_gerencia,"
                                    + GRUPO_LISTAS)
        Partner = env["res.partner"]
        base = {"company_type": "company", "customer_rank": 1}
        cls.c_general = Partner.create(dict(base, name="Prueba1591 A General",
                                            property_product_pricelist=cls.general.id))
        cls.c_propia = Partner.create(dict(base, name="Prueba1591 B Propia",
                                           property_product_pricelist=cls.propia.id))
        cls.c_lista2 = Partner.create(dict(base, name="Prueba1591 C Lista2",
                                           distri_lista_oculta=True,
                                           property_product_pricelist=cls.lista2.id))
        cls.c_revendedor = Partner.create(dict(base, name="Prueba1591 D Revendedor",
                                               distri_lista_oculta=True,
                                               property_product_pricelist=cls.revendedor.id))
        cls.c_oculta_general = Partner.create(dict(base, name="Prueba1591 E Oculta general",
                                                   distri_lista_oculta=True,
                                                   property_product_pricelist=cls.general.id))
        # a contact of a company: it takes its company's category
        cls.contacto = Partner.create({"name": "Contacto Prueba1591",
                                       "parent_id": cls.c_lista2.id, "type": "contact"})
        cls.socios = (cls.c_general | cls.c_propia | cls.c_lista2 | cls.c_revendedor
                      | cls.c_oculta_general)
        cls.esperado = {
            cls.c_general.id: (GENERAL, cls.general),
            cls.c_propia.id: (A_REVISAR, cls.propia),
            cls.c_lista2.id: ("s2_1", cls.lista2),
            cls.c_revendedor.id: (OTRA, cls.revendedor),
            cls.c_oculta_general.id: (A_REVISAR, cls.general),
            cls.contacto.id: ("s2_1", cls.lista2),
        }

    def _listas(self):
        return self.env["distri.listas"].with_user(self.gonzalo)

    def test_categories_batch_and_wrapper_agree(self):
        Listas = self._listas()
        todos = self.socios | self.contacto
        self.assertEqual(Listas._categorias(todos), self.esperado)
        for socio in todos:
            self.assertEqual(Listas._categoria(socio), self.esperado[socio.id], socio.name)

    def test_clientes_rows_unchanged(self):
        filas = self._listas()._clientes("Prueba1591")
        self.assertEqual([f["socio"] for f in filas], list(self.socios))
        for fila in filas:
            cat, lista = self.esperado[fila["socio"].id]
            self.assertEqual(fila["categoria"], cat)
            self.assertEqual(fila["lista"], lista.name or "General")
        solo2 = self._listas()._clientes("Prueba1591", "s2_1")
        self.assertEqual([f["socio"] for f in solo2], [self.c_lista2])

    def _queries(self, texto):
        self.env.flush_all()
        self.env.invalidate_all()
        cr = self.env.cr
        antes = cr.sql_log_count
        self._listas()._clientes(texto)
        self._listas()._accesos()
        return cr.sql_log_count - antes

    def test_query_count_does_not_grow_with_the_customers(self):
        Partner = self.env["res.partner"]

        def lote(n, desde):
            Partner.create([{"name": "Lote1591 %03d" % i, "customer_rank": 1,
                             "company_type": "company", "distri_lista_oculta": bool(i % 2),
                             "property_product_pricelist": (self.lista2 if i % 2
                                                            else self.general).id}
                            for i in range(desde, desde + n)])

        lote(5, 0)
        pocos = self._queries("Lote1591")
        lote(40, 5)
        muchos = self._queries("Lote1591")
        self.assertLessEqual(muchos, pocos + 5,
                             "%s queries for 5 customers, %s for 45" % (pocos, muchos))

    def test_page_counts_all_and_reads_only_the_page(self):
        filas, total = self._listas()._clientes_pagina("Prueba1591", "", limite=2)
        self.assertEqual(total, 5)
        self.assertEqual([f["socio"] for f in filas], [self.c_general, self.c_propia])
        filas, total = self._listas()._clientes_pagina("Prueba1591", A_REVISAR, limite=1)
        self.assertEqual(total, 2)
        self.assertEqual([f["socio"] for f in filas], [self.c_propia])
