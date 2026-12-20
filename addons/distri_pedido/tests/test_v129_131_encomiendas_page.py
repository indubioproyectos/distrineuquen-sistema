"""19.0.1.129.131: «Encomiendas» on the design system (controllers/
encomiendas.py, views/encomiendas_app.xml).

- /encomiendas for administración, gerencia and Sistemas; sellers and
  drivers get 403, a visitor the login.
- «Sin avisar» (default), «Avisadas», «Todas» with their counters, the
  last 7 days by default (Hoy, 30 días), search by customer, order or guide.
- «Enviar por WhatsApp» runs the 129.129 action (wa.me, guides sent with
  who, when and how, «Cliente avisado», note on the order); «Marcar
  avisada» the «otro medio» one; without a WhatsApp the card says so and
  only offers «Marcar avisada». CSRF and access checked on every POST.
- Guide photos through an access-checked route; the Inicio tile opens
  /encomiendas. Synthetic data."""
import re
from datetime import timedelta
from urllib.parse import unquote

from odoo import Command, fields
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.addons.distri_pedido.controllers import tablero
from odoo.addons.distri_pedido.controllers.kit import HOME, SCREEN_PARENTS
from odoo.addons.distri_pedido.tests.test_v129_128_encomienda_guias import GuiasMixin

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
FETCH = {"X-Distri-Fetch": "1"}


@tagged("post_install", "-at_install", "distri_encomiendas", "distri_v129_131")
class TestV129131EncomiendasPage(GuiasMixin, AccountTestInvoicingHttpCommon):

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
        ]})
        cls._setup_encomiendas()
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}

        def user(login, groups):
            return new_test_user(cls.env, login=login, name=login.replace("_", " ").title(),
                                 groups="base.group_user," + groups, **company)

        cls.admin = user("admin_v131", "distri_pedido.grupo_administracion")
        cls.gerente = user("gerente_v131", "distri_pedido.grupo_gerencia")
        cls.sistemas = user("sistemas_v131", "base.group_system")
        cls.vendedor = user("vendedor_v131", "distri_pedido.grupo_vendedor")
        cls.chofer = user("chofer_v131", "distri_pedido.grupo_reparto")

    # ------------------------------------------------------------ helpers

    def _parcel(self, numbers=("000123-4",), partner=None, days_ago=0):
        order = self._parcel_order(partner=partner)
        route = self._route(order)
        stop = route.stop_ids
        res = self._dispatch_guides(route, stop, [self._guide(n) for n in numbers])
        self.assertEqual(res[0]["status"], "ok", res)
        parcel = stop.parcel_id
        parcel.sudo().write({"dispatched_at": fields.Datetime.now() - timedelta(days=days_ago)})
        self.env.flush_all()
        return parcel

    def _login(self, user):
        self.authenticate(user.login, user.login)

    def _page(self, query=""):
        res = self.url_open("/encomiendas" + query)
        self.assertEqual(res.status_code, 200, res.text[:500])
        return res.text

    def _csrf(self):
        return CSRF_RE.search(self._page("?estado=todas&dias=30")).group(1)

    def _post(self, url, fetch=False, **data):
        data.setdefault("csrf_token", self._csrf())
        return self.url_open(url, data=data, headers=FETCH if fetch else None,
                             allow_redirects=False)

    def _counter(self, html, label):
        match = re.search(r"%s <b>(\d+)</b>" % label, html)
        self.assertTrue(match, label)
        return int(match.group(1))

    # ------------------------------------------------------------ access

    def test_page_access_per_role(self):
        self._parcel()
        for user in (self.admin, self.gerente, self.sistemas):
            self._login(user)
            html = self._page()
            self.assertIn("Encomiendas", html, user.login)
            self.assertIn('data-page="encomiendas"', html)
        for user in (self.vendedor, self.chofer):
            self._login(user)
            self.assertEqual(self.url_open("/encomiendas").status_code, 403, user.login)
        self.authenticate(None, None)
        res = self.url_open("/encomiendas", allow_redirects=False)
        self.assertIn(res.status_code, (302, 303))
        self.assertIn("/web/login", res.headers["Location"])

    def test_actions_refused_without_access_or_csrf(self):
        parcel = self._parcel()
        self._login(self.vendedor)
        for action in ("whatsapp", "avisada"):
            res = self.url_open("/encomiendas/%s/%s" % (parcel.id, action),
                                data={"csrf_token": "x"}, allow_redirects=False)
            self.assertIn(res.status_code, (400, 403), action)
        self.assertEqual(self.url_open("/encomiendas/guia/%s" % parcel.guide_ids.id).status_code,
                         403)
        self._login(self.admin)
        for action in ("whatsapp", "avisada"):
            res = self.url_open("/encomiendas/%s/%s" % (parcel.id, action),
                                data={"csrf_token": "bad"}, allow_redirects=False)
            self.assertEqual(res.status_code, 400, action)
        parcel.invalidate_recordset()
        self.assertFalse(parcel.notified)
        self.assertFalse(parcel.guide_ids.wa_sent_at)

    def test_screen_parent_and_tile_url(self):
        self.assertEqual(SCREEN_PARENTS["/encomiendas"], (HOME,))
        guides = self.env.ref("distri_pedido.menu_reparto_parcel_guides")
        for user in (self.admin, self.gerente, self.sistemas):
            tiles = tablero.staff_tiles(self.env(user=user))
            [tile] = [t for t in tiles if t["key"] == "encomiendas"]
            self.assertEqual(tile["url"], "/encomiendas", user.login)
            self.assertEqual(tile["menu_id"], guides.id)
        for user in (self.vendedor, self.chofer):
            keys = [t["key"] for t in tablero.staff_tiles(self.env(user=user))]
            self.assertNotIn("encomiendas", keys, user.login)
        # the backend menus stay as they were
        self.assertEqual(guides.action, self.env.ref("distri_pedido.action_parcel_guide_send"))
        self._login(self.admin)
        self.assertIn('href="/encomiendas"', self.url_open("/tablero").text)

    # ------------------------------------------------------------ filters

    def test_filters_counters_and_dates(self):
        fresh = self._parcel(numbers=("000111-1",))
        told = self._parcel(numbers=("000222-2",), days_ago=2)
        told.guide_ids.action_mark_sent()
        old = self._parcel(numbers=("000333-3",), days_ago=12)
        self._login(self.admin)
        html = self._page()
        self.assertIn('id="enc-%s"' % fresh.id, html)
        self.assertNotIn('id="enc-%s"' % told.id, html)
        self.assertNotIn('id="enc-%s"' % old.id, html, "older than 7 days")
        self.assertEqual(self._counter(html, "Sin avisar"), 1)
        self.assertEqual(self._counter(html, "Avisadas"), 1)
        self.assertEqual(self._counter(html, "Todas"), 2)
        html = self._page("?estado=avisadas")
        self.assertIn('id="enc-%s"' % told.id, html)
        self.assertNotIn('id="enc-%s"' % fresh.id, html)
        html = self._page("?estado=todas&dias=30")
        for parcel in (fresh, told, old):
            self.assertIn('id="enc-%s"' % parcel.id, html)
        html = self._page("?estado=todas&dias=1")
        self.assertIn('id="enc-%s"' % fresh.id, html)
        self.assertNotIn('id="enc-%s"' % told.id, html, "Hoy only")
        # an unknown filter is the default one
        self.assertIn('id="enc-%s"' % fresh.id, self._page("?estado=x&dias=99"))

    def test_search_by_customer_order_and_guide(self):
        other = self.env["res.partner"].create({"name": "Z - KIOSCO EL MIRADOR",
                                                "phone": "2942 405555"})
        first = self._parcel(numbers=("000456-7",))
        second = self._parcel(numbers=("000999-1",), partner=other)
        self._login(self.admin)
        html = self._page("?q=000999")
        self.assertIn('id="enc-%s"' % second.id, html)
        self.assertNotIn('id="enc-%s"' % first.id, html)
        html = self._page("?q=mirador")
        self.assertIn('id="enc-%s"' % second.id, html)
        self.assertNotIn('id="enc-%s"' % first.id, html)
        html = self._page("?q=%s" % first.order_id.name)
        self.assertIn('id="enc-%s"' % first.id, html)
        html = self._page("?q=nadie-asi")
        self.assertIn("Ninguna encomienda coincide", html)

    def test_card_content(self):
        parcel = self._parcel(numbers=("000123-4", "000777-1"))
        self._login(self.admin)
        html = self._page()
        self.assertIn("Z - ALMACEN LA MESETA", html)
        self.assertIn(parcel.order_id.name, html)
        self.assertIn("Vía %s" % parcel.carrier_id.name, html)
        self.assertIn("Paga Distri" if parcel.payer == "distri" else "Paga el cliente en destino",
                      html)
        self.assertIn(parcel.driver_id.name, html)
        for guide in parcel.guide_ids:
            self.assertIn('src="/encomiendas/guia/%s?ancho=320"' % guide.id, html)
            self.assertIn(guide.guide_number, html)
        self.assertIn("Descargar guías (2)", html)
        self.assertIn('action="/encomiendas/%s/whatsapp"' % parcel.id, html)
        self.assertIn("Marcar avisada", html)

    # ------------------------------------------------------------ actions

    def test_whatsapp_marks_the_guides_sent(self):
        parcel = self._parcel(numbers=("000123-4", "000777-1"))
        self._login(self.admin)
        res = self._post("/encomiendas/%s/whatsapp" % parcel.id, fetch=True)
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertTrue(data["ok"], data)
        self.assertTrue(data["url"].startswith("https://wa.me/"), data)
        text = unquote(data["url"])
        self.assertIn("Guías N° 000123-4, 000777-1", text)
        self.assertIn("/p/%s" % parcel.order_id.distri_link_token, text)
        parcel.invalidate_recordset()
        parcel.guide_ids.invalidate_recordset()
        self.assertTrue(parcel.notified)
        for guide in parcel.guide_ids:
            self.assertTrue(guide.wa_sent_at)
            self.assertEqual(guide.wa_sent_by_id, self.admin)
            self.assertEqual(guide.wa_sent_how, "whatsapp")
        notes = parcel.order_id.message_ids.filtered(
            lambda m: "enviada al cliente por WhatsApp" in (m.body or ""))
        self.assertEqual(len(notes), 1)
        # now under «Avisadas», with who and how, and «Reenviar»
        html = self._page("?estado=avisadas")
        self.assertIn("Avisó %s por WhatsApp" % self.admin.name, html)
        self.assertIn("Reenviar", html)
        # without JavaScript the form post goes straight to WhatsApp
        res = self._post("/encomiendas/%s/whatsapp" % parcel.id, estado="avisadas")
        self.assertEqual(res.status_code, 303)
        self.assertTrue(res.headers["Location"].startswith("https://wa.me/"))

    def test_mark_notified_by_other_means(self):
        parcel = self._parcel()
        self._login(self.gerente)
        res = self._post("/encomiendas/%s/avisada" % parcel.id, q="MESETA")
        self.assertEqual(res.status_code, 303)
        self.assertIn("/encomiendas?", res.headers["Location"])
        self.assertIn("q=MESETA", res.headers["Location"])
        self.assertIn("ok=", res.headers["Location"])
        parcel.invalidate_recordset()
        parcel.guide_ids.invalidate_recordset()
        self.assertTrue(parcel.notified)
        self.assertEqual(parcel.guide_ids.wa_sent_by_id, self.gerente)
        self.assertEqual(parcel.guide_ids.wa_sent_how, "other")
        self.assertTrue(parcel.order_id.message_ids.filtered(
            lambda m: "por otro medio" in (m.body or "")))
        self.assertIn("Avisó %s por otro medio" % self.gerente.name,
                      self._page("?estado=avisadas"))

    def test_sistemas_can_send(self):
        parcel = self._parcel()
        self._login(self.sistemas)
        res = self._post("/encomiendas/%s/avisada" % parcel.id, fetch=True)
        self.assertEqual(res.status_code, 200, res.text)
        parcel.guide_ids.invalidate_recordset()
        self.assertEqual(parcel.guide_ids.wa_sent_by_id, self.sistemas)

    def test_without_whatsapp_only_mark_notified(self):
        nobody = self.env["res.partner"].create({"name": "Z - DESPENSA SIN TELEFONO"})
        parcel = self._parcel(numbers=("000888-8",), partner=nobody)
        self._login(self.admin)
        html = self._page()
        card = html[html.index('id="enc-%s"' % parcel.id):]
        card = card[:card.index("</article>")]
        self.assertIn("El cliente no tiene WhatsApp cargado", card)
        self.assertNotIn("/whatsapp", card)
        self.assertIn('action="/encomiendas/%s/avisada"' % parcel.id, card)
        res = self._post("/encomiendas/%s/whatsapp" % parcel.id, fetch=True)
        self.assertEqual(res.status_code, 400)
        self.assertIn("no tiene WhatsApp cargado", res.json()["error"])
        parcel.invalidate_recordset()
        self.assertFalse(parcel.notified)
        res = self._post("/encomiendas/%s/whatsapp" % parcel.id)
        self.assertEqual(res.status_code, 303)
        self.assertIn("error=", res.headers["Location"])

    # ------------------------------------------------------------ photos

    def test_guide_photo_route(self):
        guide = self._parcel(numbers=("000444-4",)).guide_ids
        self._login(self.admin)
        res = self.url_open("/encomiendas/guia/%s?ancho=320" % guide.id)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.headers["Content-Type"].startswith("image/"))
        res = self.url_open("/encomiendas/guia/%s?descargar=1" % guide.id)
        self.assertEqual(res.status_code, 200)
        self.assertIn("attachment", res.headers.get("Content-Disposition", ""))
        self.assertIn("000444-4", res.headers.get("Content-Disposition", ""))
        self.assertEqual(self.url_open("/encomiendas/guia/999999").status_code, 404)

    def test_novedades_entry(self):
        self._login(self.vendedor)
        html = self.url_open("/novedades").text
        self.assertIn('href="/novedades/encomiendas"', html)
        res = self.url_open("/novedades/encomiendas")
        self.assertEqual(res.status_code, 200)
        self.assertIn('href="/encomiendas"', res.text)
        self.assertIn('data-parent="/novedades"', res.text)
