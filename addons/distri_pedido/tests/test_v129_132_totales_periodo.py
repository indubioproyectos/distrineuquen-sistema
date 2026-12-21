"""19.0.1.129.132: the totals of «Mis ventas» count the whole period.

LIMIT caps only the cards drawn. Before, the totals were those of the last
LIMIT orders, so «Este mes» (800 orders) showed about the same as «Esta
semana» (300).
"""
import re

from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.distri_pedido.models import mis_ventas

from .test_v129_18_mis_ventas import MisVentasDatos


@tagged("post_install", "-at_install", "distri_v129_132")
class TestMisVentasTotalesPeriodo(MisVentasDatos, TransactionCase):

    def test_totals_count_orders_past_the_limit(self):
        full = self.buscar(self.vendedor, periodo="todo")
        self.assertFalse(full["full"])
        self.patch(mis_ventas, "LIMIT", 2)
        capped = self.buscar(self.vendedor, periodo="todo")
        self.assertEqual(len(capped["rows"]), 2, "only LIMIT cards are drawn")
        self.assertTrue(capped["full"])
        self.assertEqual(capped["totales"], full["totales"],
                         "the totals are those of the whole period")
        self.assertEqual(capped["totales"]["n"], 4, "the cancelled one is not counted")
        self.assertEqual(capped["totales"]["importe"], "$ 2.000")
        self.assertEqual(capped["totales"]["cancelados"], 1)

    def test_search_totals_count_every_match(self):
        full = self.buscar(self.vendedor, periodo="semana", q="las lilas")
        self.patch(mis_ventas, "LIMIT", 1)
        capped = self.buscar(self.vendedor, periodo="semana", q="las lilas")
        self.assertEqual(len(capped["rows"]), 1)
        self.assertEqual(capped["totales"], full["totales"])


@tagged("post_install", "-at_install", "distri_v129_133")
class TestMisVentasPaginas(MisVentasDatos, TransactionCase):
    """19.0.1.129.133: every order of the period is reachable, LIMIT per page."""

    def test_pages_cover_every_order_once(self):
        todos = self.names(self.buscar(self.vendedor, periodo="todo"))
        self.patch(mis_ventas, "LIMIT", 2)
        first = self.buscar(self.vendedor, periodo="todo")
        self.assertEqual((first["pagina"], first["paginas"]), (1, 3))
        self.assertEqual((first["desde"], first["hasta"], first["total_pedidos"]), (1, 2, 5))
        seen = []
        for n in (1, 2, 3):
            seen += [r["name"] for r in self.buscar(self.vendedor, periodo="todo", pagina=n)["rows"]]
        self.assertEqual(len(seen), 5)
        self.assertEqual(set(seen), todos, "no order is left out, none repeats")
        last = self.buscar(self.vendedor, periodo="todo", pagina=3)
        self.assertEqual((last["desde"], last["hasta"]), (5, 5))
        self.assertEqual(last["totales"], first["totales"], "totals of the whole period on every page")

    def test_bad_or_out_of_range_page(self):
        self.patch(mis_ventas, "LIMIT", 2)
        self.assertEqual(self.buscar(self.vendedor, periodo="todo", pagina="x")["pagina"], 1)
        self.assertEqual(self.buscar(self.vendedor, periodo="todo", pagina=0)["pagina"], 1)
        self.assertEqual(self.buscar(self.vendedor, periodo="todo", pagina=99)["pagina"], 3)
        one = self.buscar(self.vendedor, periodo="mes_pasado", pagina=5)
        self.assertEqual((one["pagina"], one["paginas"]), (1, 1))
        self.assertFalse(one["full"])


@tagged("post_install", "-at_install", "distri_v129_133")
class TestMisVentasPaginasHttp(MisVentasDatos, HttpCase):

    def test_pager_links_keep_the_filters(self):
        self.patch(mis_ventas, "LIMIT", 2)
        self.authenticate(self.vendedor.login, self.vendedor.login)
        res = self.url_open("/mis-ventas?periodo=todo&estado=todos")
        self.assertEqual(res.status_code, 200)
        self.assertIn("data-mv-pager", res.text)
        self.assertIn("Página <b>1</b> de <b>3</b>", res.text)
        link = re.search(r'<a[^>]*rel="next"[^>]*>', res.text).group(0)
        nxt = re.search(r'href="([^"]*)"', link).group(1).replace("&amp;", "&")
        for part in ("periodo=todo", "pagina=2"):
            self.assertIn(part, nxt)
        res = self.url_open(nxt)
        self.assertIn("Página <b>2</b> de <b>3</b>", res.text)
        self.assertIn('rel="prev"', res.text)
        # a period that fits in one page has no pager
        self.patch(mis_ventas, "LIMIT", 100)
        self.assertNotIn("data-mv-pager", self.url_open("/mis-ventas?periodo=todo").text)
