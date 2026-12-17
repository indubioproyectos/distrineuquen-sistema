"""19.0.1.129.123 («Enlace de Google Maps»): the customer's location taken
from a Google Maps link pasted on the contact form.

- models/enlace_mapa.py reads the point of a full URL (the place's
  !3d…!4d… first, the @lat,lng map centre last), of the q= / search/ forms,
  of «lat, lng» text and of a short link resolved hop by hop (https only,
  Google's hosts only); a point outside the delivery area is refused.
- /clientes/<id>/editar: a new link confirms the location (fuente
  enlace_google), wins over the typed coordinates, a refusal keeps the
  form's values and saves nothing, an emptied link keeps the location; a
  seller cannot use it.
- The customer card shows «Abrir enlace de Google Maps» and the notice of a
  location Google found by address.
No real network: every HTTP request is mocked. Synthetic data only.
"""
from unittest.mock import MagicMock, patch

import requests

from odoo.tests import TransactionCase, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.addons.distri_pedido.models import enlace_mapa as em

from .test_v129_41_contactos import V12941Mixin

HEAD = "odoo.addons.distri_pedido.models.enlace_mapa._http_head"
# the owner's example (General Roca), as Google answered it on 17/12/2026
SHORT = "https://maps.app.goo.gl/2xNa7wqLyaC8m4Fn9"
FULL = ("https://www.google.com/maps/place/Quinta+25,+R8332+Gral.+Roca,+R%C3%ADo+Negro/"
        "data=!4m6!3m5!1s0x960a1ccb16136c8d:0xe3b7b3f25e259ce7!7e2!8m2!3d-39.004092899999996"
        "!4d-67.57246789999999!18m1!1e1?entry=tts&g_ep=EgoyMDI1MTIxNC4wIPu8ASoASAFQAw%3D%3D")
ROCA = (-39.0040929, -67.5724679)
AVISO = "Ubicación tomada de una búsqueda por dirección en Google: conviene verificarla."


def _redirect(location, status=302):
    response = MagicMock()
    response.status_code = status
    response.headers = {"Location": location} if location else {}
    return response


@tagged("post_install", "-at_install", "distri_v129_123")
class TestV129123EnlaceParser(TransactionCase):
    """The reader alone (no database needed, no network)."""

    def _read(self, text):
        with patch(HEAD) as head:
            head.side_effect = AssertionError("no request for a full link")
            return em.leer_enlace(text)

    def _refused(self, text, message=em.ERROR_ILEGIBLE):
        with self.assertRaises(em.EnlaceError) as caught:
            self._read(text)
        self.assertEqual(caught.exception.args[0], message)

    def test_full_place_url_takes_the_place_point_and_is_an_address_search(self):
        self.assertEqual(self._read(FULL), ROCA + ("direccion",))

    def test_place_point_wins_over_the_map_centre(self):
        url = ("https://www.google.com.ar/maps/place/Kiosco/@-38.9000000,-68.0000000,17z/"
               "data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d-38.9512345!4d-68.0598765")
        self.assertEqual(self._read(url), (-38.9512345, -68.0598765, "direccion"))

    def test_map_centre_only(self):
        self.assertEqual(self._read("https://www.google.com/maps/@-38.9516,-68.0591,17z"),
                         (-38.9516, -68.0591, "pin"))

    def test_query_parameters(self):
        self.assertEqual(self._read("https://maps.google.com/?q=-38.9516,-68.0591"),
                         (-38.9516, -68.0591, "pin"))
        self.assertEqual(self._read(
            "https://www.google.com/maps/search/?api=1&query=-38.951600,-68.059100"),
            (-38.9516, -68.0591, "pin"))
        self.assertEqual(self._read(
            "https://www.google.com/maps/dir/?api=1&destination=-38.9516%2C-68.0591"),
            (-38.9516, -68.0591, "pin"))

    def test_search_and_place_with_coordinates_are_a_pin(self):
        self.assertEqual(self._read("https://www.google.com/maps/search/-38.9516,+-68.0591?entry=tts"),
                         (-38.9516, -68.0591, "pin"))
        self.assertEqual(self._read(
            "https://www.google.com/maps/place/38%C2%B057'05.8%22S+68%C2%B003'32.8%22W/"
            "@-38.95,-68.05,17z"), (-38.9516111, -68.0591111, "pin"))

    def test_plain_coordinates(self):
        self.assertEqual(self._read("-39.0040929, -67.5724679"), ROCA + ("pin",))
        self.assertEqual(self._read("  -39.0040929 -67.5724679 "), ROCA + ("pin",))

    def test_shared_text_with_the_link_inside(self):
        self.assertEqual(self._read("Quinta 25 en Google Maps: %s" % FULL), ROCA + ("direccion",))

    def test_refusals(self):
        self._refused("https://example.com/maps/@-38.9516,-68.0591,17z")
        self._refused("https://www.google.com.evil.com/maps/@-38.9516,-68.0591,17z")
        self._refused("https://www.google.com/maps/place/Neuqu%C3%A9n")
        self._refused("la casa de la esquina")
        self._refused("")
        self._refused("https://www.google.com/maps/@-34.6037,-58.3816,15z", em.ERROR_FUERA)
        self._refused("-34.6037, -58.3816", em.ERROR_FUERA)

    def test_short_link_is_resolved_hop_by_hop(self):
        with patch(HEAD, return_value=_redirect(FULL)) as head:
            self.assertEqual(em.leer_enlace(SHORT), ROCA + ("direccion",))
        head.assert_called_once_with(SHORT)
        hops = [_redirect("https://maps.app.goo.gl/otro"), _redirect(FULL)]
        with patch(HEAD, side_effect=hops) as head:
            self.assertEqual(em.leer_enlace("https://goo.gl/maps/abc123"), ROCA + ("direccion",))
        self.assertEqual(head.call_count, 2)

    def test_short_link_guards(self):
        with patch(HEAD) as head:
            # http (not https): never requested
            with self.assertRaises(em.EnlaceError):
                em.leer_enlace("http://maps.app.goo.gl/2xNa7wqLyaC8m4Fn9")
            # goo.gl outside /maps is no maps link
            with self.assertRaises(em.EnlaceError):
                em.leer_enlace("https://goo.gl/abc")
        head.assert_not_called()
        # a redirect to another host is not followed
        with patch(HEAD, return_value=_redirect("https://example.com/maps/@-38.95,-68.05,17z")) \
                as head:
            with self.assertRaises(em.EnlaceError) as caught:
                em.leer_enlace(SHORT)
        self.assertEqual(caught.exception.args[0], em.ERROR_ILEGIBLE)
        head.assert_called_once()
        # endless short hops stop after MAX_HOPS
        with patch(HEAD, return_value=_redirect("https://maps.app.goo.gl/loop")) as head:
            with self.assertRaises(em.EnlaceError):
                em.leer_enlace(SHORT)
        self.assertEqual(head.call_count, em.MAX_HOPS)

    def test_short_link_network_failure(self):
        for effect in (requests.ConnectionError("down"), requests.Timeout("slow")):
            with patch(HEAD, side_effect=effect):
                with self.assertRaises(em.EnlaceError) as caught:
                    em.leer_enlace(SHORT)
            self.assertEqual(caught.exception.args[0], em.ERROR_RED)
        with patch(HEAD, return_value=_redirect(None, status=404)):
            with self.assertRaises(em.EnlaceError) as caught:
                em.leer_enlace(SHORT)
        self.assertEqual(caught.exception.args[0], em.ERROR_RED)

    def test_the_request_never_follows_redirects(self):
        with patch.object(em.requests, "head", return_value=_redirect(FULL)) as head:
            em.leer_enlace(SHORT)
        head.assert_called_once_with(SHORT, allow_redirects=False, timeout=em.TIMEOUT)


@tagged("post_install", "-at_install", "distri_v129_123")
class TestV129123EnlaceContacto(V12941Mixin, AccountTestInvoicingHttpCommon):
    """The contact form and the customer card."""

    def _url(self, partner=None):
        return "/clientes/%s/editar" % (partner or self.kiosco).id

    def _save(self, partner=None, **data):
        partner = partner or self.kiosco
        data = dict({"nombre": partner.name, "cartera": str(self.tag.id)}, **data)
        return self._post(self._url(partner), **data)

    def _loc(self, partner=None):
        self.env.invalidate_all()
        return (partner or self.kiosco)._distri_location()

    def test_form_offers_the_link_field(self):
        self._flag()
        self._login(self.admin)
        page = self.url_open(self._url()).text
        self.assertIn('name="enlace_mapa"', page)
        self.assertIn("Enlace de Google Maps", page)
        self.assertIn("Al guardar, la ubicación se toma del enlace.", page)

    def test_short_link_sets_a_confirmed_location_and_the_notice(self):
        self._flag()
        self._login(self.admin)
        with patch(HEAD, return_value=_redirect(FULL)):
            res = self._save(enlace_mapa=SHORT, lat="-38.900000", lng="-68.000000")
        self.assertEqual(res.status_code, 303, res.text[:500])
        loc = self._loc()
        # the link wins over the coordinates typed in the same save
        self.assertEqual((loc["estado"], loc["lat"], loc["lng"], loc["fuente"], loc["por"]),
                         ("confirmada", round(ROCA[0], 6), round(ROCA[1], 6), "enlace_google",
                          self.admin.name))
        rec = self.env["distri.ubicacion"].sudo().search([("partner_id", "=", self.kiosco.id)])
        self.assertEqual((rec.latitude, rec.longitude, rec.confianza), ROCA + ("alta",))
        self.assertEqual((self.kiosco.distri_maps_link, self.kiosco.distri_maps_link_kind),
                         (SHORT, "direccion"))
        note = self.kiosco.message_ids.filtered(lambda m: "en «Contactos»" in (m.body or ""))[:1]
        self.assertIn("Ubicación (enlace de Google)", note.body)
        html = self.url_open("/clientes/%s" % self.kiosco.id).text
        self.assertIn("data-fi-enlace-aviso", html)
        self.assertIn(AVISO, html)
        self.assertIn('href="%s"' % SHORT, html)
        self.assertIn("Abrir enlace de Google Maps", html)
        # the form shows the saved link; saving it again changes nothing
        page = self.url_open(self._url()).text
        self.assertIn('value="%s"' % SHORT, page)
        with patch(HEAD) as head:
            res = self._save(enlace_mapa=SHORT, lat="%.6f" % ROCA[0], lng="%.6f" % ROCA[1])
        self.assertEqual(res.status_code, 303, res.text[:500])
        head.assert_not_called()
        # the notice goes once the location comes from somewhere else
        res = self._save(enlace_mapa=SHORT, lat="-39.010000", lng="-67.580000")
        self.assertEqual(res.status_code, 303, res.text[:500])
        self.assertEqual(self._loc()["fuente"], "administracion")
        html = self.url_open("/clientes/%s" % self.kiosco.id).text
        self.assertNotIn(AVISO, html)
        self.assertIn("Abrir enlace de Google Maps", html)

    def test_pin_link_has_no_notice_and_emptying_keeps_the_location(self):
        self._flag()
        self._login(self.admin)
        link = "https://www.google.com/maps/search/-38.951600,+-68.059100?entry=tts"
        res = self._save(enlace_mapa=link)
        self.assertEqual(res.status_code, 303, res.text[:500])
        self.assertEqual(self.kiosco.distri_maps_link_kind, "pin")
        loc = self._loc()
        self.assertEqual((loc["lat"], loc["lng"], loc["fuente"]),
                         (-38.9516, -68.0591, "enlace_google"))
        html = self.url_open("/clientes/%s" % self.kiosco.id).text
        self.assertNotIn(AVISO, html)
        self.assertIn("Abrir enlace de Google Maps", html)
        # emptied: the link goes, the location stays
        res = self._save(enlace_mapa="", lat="-38.951600", lng="-68.059100")
        self.assertEqual(res.status_code, 303, res.text[:500])
        self.assertFalse(self.kiosco.distri_maps_link)
        loc = self._loc()
        self.assertEqual((loc["estado"], loc["lat"], loc["fuente"]),
                         ("confirmada", -38.9516, "enlace_google"))
        self.assertNotIn("Abrir enlace de Google Maps",
                         self.url_open("/clientes/%s" % self.kiosco.id).text)

    def test_refusals_keep_the_form_and_save_nothing(self):
        self._flag()
        self._login(self.admin)
        before = self._loc()
        cases = (
            ("https://www.google.com/maps/@-34.6037,-58.3816,15z", None, em.ERROR_FUERA),
            ("cualquier cosa", None, em.ERROR_ILEGIBLE),
            (SHORT, requests.ConnectionError("down"), em.ERROR_RED),
        )
        for link, effect, message in cases:
            with patch(HEAD, side_effect=effect):
                res = self._save(enlace_mapa=link, calle="Mitre 123", lat="-38.900000",
                                 lng="-68.000000")
            self.assertEqual(res.status_code, 400, link)
            self.assertIn(message, res.text)
            # the posted values are shown again
            self.assertIn('value="Mitre 123"', res.text)
            self.assertIn('value="%s"' % link, res.text)
            loc = self._loc()
            self.assertEqual((loc["lat"], loc["lng"], loc["fuente"]),
                             (before["lat"], before["lng"], before["fuente"]), link)
            self.assertFalse(self.kiosco.distri_maps_link)
            self.assertNotEqual(self.kiosco.street, "Mitre 123")

    def test_a_seller_cannot_set_it(self):
        self._flag()
        self._login(self.vendedor)
        before = self._loc(self.pelado)
        res = self._post(self._url(self.pelado), wa_area="299", wa_numero="4140140",
                         calle="Alem 41", ciudad="Plottier",
                         enlace_mapa="https://www.google.com/maps/@-38.9516,-68.0591,17z")
        self.assertEqual(res.status_code, 303, res.text[:500])
        loc = self._loc(self.pelado)
        self.assertEqual((loc["lat"], loc["fuente"]), (before["lat"], before["fuente"]))
        self.assertFalse(self.pelado.distri_maps_link)
