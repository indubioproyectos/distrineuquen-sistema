"""19.0.1.129.94: «Contactos», compact search (slice S1 of the redesign).

- /contactos: the search box comes first; the filters fold under
  «Filtros (n)» (a details block, closed by default, that works without
  JS); the active filters show as removable tags under the box (each one a
  link to the list without it); the results follow the form and «Nuevo
  contacto» moves below them. /contactos/buscar (JSON) is unchanged.
- /clientes/<id>: a long address no longer prints over «Domicilio» (the
  card's .fi-kv keeps the label's width and lets the value wrap; the other
  .dp-kv keep their amounts on one line).
- The edit form's WhatsApp area/number inputs line up at the bottom.
Synthetic data only; the ledger is unchanged."""
import re

from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.addons.distri_pedido.models.factura_directa import DIRECTA_INTERNA
from odoo.addons.distri_pedido.tests.test_v129_41_contactos import V12941Mixin

LARGA = ("Avenida Doctor Arturo Umberto Illia 1234 entre Calle Bartolomé Mitre "
         "y Pasaje Los Aromos, Barrio Villa Florencia Sector Norte")
TAG_RE = re.compile(r'<a class="ct-tag" href="([^"]*)" data-ct-quitar="([^"]*)"[^>]*>'
                    r'<span>([^<]*)</span>')


@tagged("post_install", "-at_install", "distri_v129_94")
class TestV12994ContactosBusqueda(V12941Mixin, AccountTestInvoicingHttpCommon):

    @classmethod
    def init_invoice(cls, *args, post=False, **kwargs):
        """The mixin's posted invoice, posted the way the module's own tools
        do (DIRECTA_INTERNA): on a production copy «Nueva venta» is on and a
        hand-made invoice is refused (test_deposito.py does the same)."""
        move = super().init_invoice(*args, post=False, **kwargs)
        if post:
            move.with_context(**{DIRECTA_INTERNA: True}).action_post()
        return move

    def setUp(self):
        super().setUp()
        self._flag()

    def _page(self, url):
        res = self.url_open(url)
        self.assertEqual(res.status_code, 200, res.text[:300])
        return res.text

    def _css(self, html, name):
        url = re.search(r'href="([^"]*%s[^"]*)"' % re.escape(name), html).group(1)
        res = self.url_open(url.replace("&amp;", "&"))
        self.assertEqual(res.status_code, 200, url)
        return res.text

    # ------------------------------------------------------------ the list

    def test_search_box_first_filters_folded_results_then_new(self):
        before = self._ledger()
        self._login(self.admin)
        html = self._page("/contactos?q=pelado")
        main = html[html.index("<main"):]
        order = [main.index(mark) for mark in (
            'id="ct-q"', 'id="ct-filtros"', 'id="ct-activos"', 'id="ct-list"',
            'data-ct-nuevo=""')]
        self.assertEqual(order, sorted(order),
                         "box, filters, tags, results and «Nuevo contacto» last")
        details = re.search(r'<details[^>]*id="ct-filtros"[^>]*>', main).group(0)
        self.assertNotIn("open", details, "the filters start closed")
        block = main[main.index('id="ct-filtros"'):main.index("</details>")]
        for inner in ('class="ct-chips"', 'name="localidad"', 'name="tipo"', 'name="vendedor"',
                      'name="mios"', 'class="dn-btn dn-btn--outline ct-aplicar"'):
            self.assertIn(inner, block, inner)
        self.assertIn('data-ct-id="%s"' % self.pelado.id, main, "results present")
        self.assertEqual(TAG_RE.findall(main), [], "no active filter, no tag")
        self.assertRegex(main, r'Filtros<span data-ct-nfiltros="">\s*</span>')
        self.assertEqual(self._ledger(), before)

    def test_active_filters_show_as_removable_tags(self):
        self._login(self.admin)
        html = self._page("/contactos?q=V141&deuda=1&localidad=Plottier&vendedor=%s"
                          % self.vendedor.id)
        tags = TAG_RE.findall(html)
        self.assertEqual([(campo, texto) for _url, campo, texto in tags], [
            ("deuda", "Con deuda"),
            ("localidad", "Localidad: Plottier"),
            ("vendedor", "Cartera de: %s" % self.vendedor.name),
        ])
        self.assertIn('Filtros<span data-ct-nfiltros=""> (3)</span>', html)
        urls = {campo: url.replace("&amp;", "&") for url, campo, _t in tags}
        self.assertEqual(urls["deuda"], "/contactos?q=V141&localidad=Plottier&vendedor=%s"
                         % self.vendedor.id)
        self.assertEqual(urls["localidad"], "/contactos?q=V141&vendedor=%s&deuda=1"
                         % self.vendedor.id)
        self.assertEqual(urls["vendedor"], "/contactos?q=V141&localidad=Plottier&deuda=1")
        # still folded with active filters: the tags say what is on
        details = re.search(r'<details[^>]*id="ct-filtros"[^>]*>', html).group(0)
        self.assertNotIn("open", details)
        self.assertIn('data-ct-id="%s"' % self.pelado.id, html)
        # following a tag's link drops only that filter
        sin = self._page(urls["deuda"])
        self.assertEqual([c for _u, c, _t in TAG_RE.findall(sin)], ["localidad", "vendedor"])
        # a supplier list: the type is a tag too, its «×» goes back to customers
        prov = self._page("/contactos?q=V141&tipo=proveedores")
        tags = TAG_RE.findall(prov)
        self.assertEqual([(c, t) for _u, c, t in tags], [("tipo", "Tipo: Proveedores")])
        self.assertEqual(tags[0][0].replace("&amp;", "&"), "/contactos?q=V141")

    def test_seller_sees_only_his_filters_as_tags(self):
        self._login(self.vendedor)
        # mayorista/archivados are administración's: ignored, never a tag
        html = self._page("/contactos?q=V141&mios=1&mayorista=1&archivados=1&tipo=proveedores")
        self.assertEqual([c for _u, c, _t in TAG_RE.findall(html)], ["mios"])
        self.assertNotIn('name="vendedor"', html)
        self.assertNotIn('name="tipo"', html)

    def test_json_search_unchanged(self):
        self._login(self.admin)
        data = self._buscar(q="pelado")
        self.assertEqual(sorted(data), ["filas", "mas", "ms", "ok", "page", "total"])
        self.assertEqual((data["ok"], data["total"], data["mas"], data["page"]),
                         (True, 1, False, 0))
        self.assertEqual(sorted(data["filas"][0]), [
            "archivado", "calle", "codigo", "confirmar", "deuda", "id", "localidad", "nombre",
            "saldo", "url", "vendedor", "whatsapp"])
        self.assertEqual(self._names(q="V141", deuda=1), ["Almacen Pelado V141"])

    def test_list_css_and_js(self):
        self._login(self.admin)
        html = self._page("/contactos")
        css = self._css(html, "contactos.css")
        self.assertIn(".ct-filtros>summary{", css)
        self.assertIn(".ct-activos:not(:has(.ct-tag)){display:none}", css)
        self.assertIn(".ct-grid2,.ct-wa-grid{align-items:end}", css)
        js = self._css(html.replace("src=", "href="), "contactos.js")
        for mark in ("activeTags", "data-ct-quitar", "ct-aplicar", "renderTags"):
            self.assertIn(mark, js, mark)

    # ------------------------------------------------------------ the card

    def test_customer_card_long_address_wraps_under_its_label(self):
        before = self._ledger()
        self.pelado.write({"street": LARGA})
        self._login(self.admin)
        html = self._page("/clientes/%s" % self.pelado.id)
        dl = re.search(r'<dl class="dp-kv fi-kv">(.*?)</dl>', html, re.S).group(1)
        self.assertRegex(dl, r"<dt>Domicilio</dt>\s*<dd>%s · Plottier</dd>" % re.escape(LARGA))
        css = self._css(html, "fichas.css")
        self.assertIn(".dp-kv.fi-kv{grid-template-columns:auto minmax(0,1fr)}", css)
        self.assertIn(".dp-kv.fi-kv dt{white-space:nowrap}", css)
        self.assertIn(".dp-kv.fi-kv dd{white-space:normal}", css)
        # the amounts elsewhere keep their single line
        self.assertIn(".dp-kv dd,.dp-nw{white-space:nowrap}", self._css(html, "deposito.css"))
        self.assertEqual(self._ledger(), before)
