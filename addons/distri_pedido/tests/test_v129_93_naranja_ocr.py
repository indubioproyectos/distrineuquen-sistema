"""19.0.1.129.93: Naranja X amounts read from their own band of the photo,
and an uploaded receipt whose doubtful reading differs from the typed
amount keeps the typed one.

The OCR texts below are the shape of real misreadings, anonymized (names,
CUITs, CBUs and codes are made up); the images are synthetic."""
import io
import re
from datetime import datetime, timedelta
from unittest.mock import patch

from PIL import Image

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.distri_pedido.models import ocr_comprobante
from odoo.addons.distri_pedido.models.ocr_comprobante import (
    CONFIDENCE_HIGH, CONFIDENCE_LOW, local_to_utc, naranja_band_amount, naranja_band_vote,
    ocr_available,
    parse_receipt, read_image,
)
from odoo.addons.distri_pedido.models.reparto_cliente import AR_TZ
from odoo.addons.distri_pedido.tests import receipt_images

CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')
FETCH = {"X-Distri-Fetch": "1"}

# the first lines of a Naranja X receipt as the whole-page OCR read them:
# «$ 55.000 00» became «$33.000”» (a bold «5» read as «3») and
# «$ 8.890 00» became «$58.890”» (the small «$» glued as a «5»)
MISREAD_55000 = """NaranjaX
Comprobante de transferencia
Enviaste
$33.000”
25/NOV/2026 - 09:02 h
Cuenta origen
Valeria Gómez
Naranja X
CBU
4530000800019999999999
CUIL
27-11111111-2
Cuenta destino
Martín Sánchez
Mercado Pago
CVU
0000003100090000000018
CUIL
23-99999999-9
Información de la operación
Código de transacción
1a2b3c4d-0000-4000-8000-000000000001"""
MISREAD_8890 = MISREAD_55000.replace("$33.000”", "$58.890”")


def _words(text):
    """Fake Tesseract words, one per line, for `_ocr_words`."""
    return [(10, 40 * row, 200, 30, 92.0, line)
            for row, line in enumerate(text.splitlines())]


@tagged("post_install", "-at_install", "distri_ocr", "distri_v129_93")
class TestNaranjaBand(TransactionCase):

    def test_band_text_to_amount(self):
        for text, amount in (("56.850", 56850), ("55.000", 55000), ("8890", 8890),
                             ("5.480", 5480), ("400.000", 400000), ("$ 130.000", 130000),
                             ("231.900 00", 231900), ("1.160.000", 1160000), ("..89.620 .", 89620),
                             (".303.200", 303200), ("", 0), ("$", 0)):
            self.assertEqual(naranja_band_amount(text), amount, text)

    def test_band_vote(self):
        """Six band readings (three margins, two models): at least three say
        the same amount and no other amount as often."""
        self.assertEqual(naranja_band_vote([55000, 55000, 33000, 55000, 0, 5500]), 55000)
        self.assertEqual(naranja_band_vote([55000, 55000, 33000, 0, 0, 5500]), 0)
        self.assertEqual(naranja_band_vote([55000, 55000, 55000, 33000, 33000, 33000]), 0)
        self.assertEqual(naranja_band_vote([]), 0)

    def test_misread_text_is_naranja(self):
        """The page text alone keeps the misreading: only the band fixes it."""
        result = parse_receipt(MISREAD_55000, 92)
        self.assertEqual(result["bank"], "Naranja X")
        self.assertEqual(result["amount"], 33000)

    def _read(self, page_text, band, second_text=None):
        second_text = page_text if second_text is None else second_text
        def page(data, lang="spa", change=None, psm=3):
            # the first reading is the page; the others, the second readings
            return (page_text if change is None and psm == 3 and lang == "spa"
                    else second_text), 92.0
        with patch.object(ocr_comprobante, "_ocr_words",
                          lambda data, *a, **k: (Image.new("L", (10, 10)), _words(page_text))), \
                patch.object(ocr_comprobante, "_naranja_amount", lambda image, words: band), \
                patch.object(ocr_comprobante, "ocr_image", page):
            return read_image(b"photo")

    def test_band_replaces_a_misread_amount(self):
        for text, band in ((MISREAD_55000, 55000.0), (MISREAD_8890, 8890.0)):
            _text, _conf, reading = self._read(text, band)
            self.assertEqual(reading["amount"], band)
            self.assertTrue(reading["amount_band"])
            # the two band readings are its double check: the whole-page
            # second readings (which repeat the mistake) are not run
            self.assertEqual(reading["amount_confidence"], CONFIDENCE_HIGH)

    def test_band_when_the_page_read_no_amount_is_doubtful(self):
        text = MISREAD_55000.replace("$33.000”", "Ss”")
        _text, _conf, reading = self._read(text, 55000.0, second_text="")
        self.assertEqual(reading["amount"], 55000.0)
        self.assertEqual(reading["amount_confidence"], CONFIDENCE_LOW)

    def test_band_that_agrees_changes_nothing(self):
        text = MISREAD_55000.replace("$33.000”", "$55.000”")
        _text, _conf, reading = self._read(text, 55000.0)
        self.assertEqual(reading["amount"], 55000.0)
        self.assertFalse(reading.get("amount_band"))
        self.assertEqual(reading["amount_confidence"], CONFIDENCE_HIGH)

    def test_band_only_for_naranja(self):
        text = MISREAD_55000.replace("NaranjaX", "Mercado Pago").replace("Naranja X", "")
        _text, _conf, reading = self._read(text, 55000.0)
        self.assertEqual(reading["amount"], 33000)
        self.assertFalse(reading.get("amount_band"))

    @patch.object(ocr_comprobante, "OCR_SECOND_READINGS", ())
    def test_synthetic_naranja_photo(self):
        if not ocr_available():
            self.skipTest("tesseract is not installed")
        for amount in (55000, 8890, 56850):
            data = receipt_images.naranja_x_enviaste(amount)
            _text, _conf, reading = read_image(data)
            self.assertEqual(reading.get("bank"), "Naranja X")
            self.assertEqual(reading.get("amount"), amount)


def _png(color, size=(40, 30)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


@tagged("post_install", "-at_install", "distri_v129_93", "distri_comprobantes")
class TestTypedAmountWins(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        new_test_user(cls.env, login="vendedor_v129_93", name="Vendedor V129 93",
                      groups="base.group_user,distri_pedido.grupo_vendedor")
        cls.Message = cls.env["distri.whatsapp.message"].sudo()
        cls.env["ir.config_parameter"].sudo().set_param(
            "distri_pedido.cuenta_propia", "23-99999999-9, 0000003100090000000018")
        cls.when = datetime(2026, 11, 25, 9, 2)
        # The base the suite runs on is a copy of real data, and it holds the
        # very transfer these receipts imitate: a pending $ 55.000 income at
        # 09:02:34. Inside TYPED_INCOME_WINDOW it rightly makes the typed
        # amount win, so the incomes of that day are put aside: each test
        # sees only the incomes it creates.
        start = local_to_utc(cls.when, AR_TZ) - timedelta(days=1)
        cls.env.flush_all()
        cls.env.cr.execute(
            "UPDATE distri_mp_collection SET state = 'ignored' WHERE kind = 'income' "
            "AND state = 'draft' AND date BETWEEN %s AND %s",
            [start, start + timedelta(days=2)])
        cls.env.invalidate_all()

    def _upload(self, color, typed):
        self.authenticate("vendedor_v129_93", "vendedor_v129_93")
        page = self.url_open("/comprobantes")
        csrf = CSRF.search(page.text).group(1)
        res = self.url_open("/comprobantes/subir", headers=FETCH, data=[
            ("csrf_token", csrf), ("no_en_sistema", "1"), ("remitente", "Cliente de prueba"),
            ("importes", typed)], files=[("archivos", ("a.png", _png(color), "image/png"))])
        self.assertEqual(res.status_code, 200, res.text[:300])
        return self.Message.browse([r["id"] for r in res.json()["results"]
                                    if r["status"] == "nuevo"])

    def _read(self, msg, reading):
        reading = dict({"date": self.when, "bank": "Naranja X",
                        "destination": "0000003100090000000018"}, **reading)
        with patch.object(type(self.Message), "_distri_file_reading",
                          lambda m: ("texto leído", dict(reading))):
            self.Message._distri_read_app_receipts()
        msg.invalidate_recordset()

    def test_doubtful_reading_keeps_the_typed_amount(self):
        msg = self._upload((90, 0, 0), "55.000")
        self._read(msg, {"amount": 33000.0, "amount_confidence": CONFIDENCE_LOW})
        self.assertEqual(msg.distri_amount, 55000.0, "the typed amount wins")
        self.assertEqual(msg.distri_read_amount, 33000.0)
        self.assertEqual(msg.distri_amount_confidence, CONFIDENCE_LOW)
        self.assertTrue(msg.distri_amount_typed_differs, "still flagged for administración")
        self.assertTrue(msg.distri_amount_typed_kept)
        self.assertEqual(msg.distri_amount_typed_note, "Cargado: $ 55.000 · leído: $ 33.000")

    def test_sure_reading_still_wins(self):
        """A sure reading stays (a typo like 4.000.000 for $ 400.000)."""
        msg = self._upload((91, 0, 0), "4.000.000")
        self._read(msg, {"amount": 400000.0, "amount_confidence": CONFIDENCE_HIGH})
        self.assertEqual(msg.distri_amount, 400000.0)
        self.assertTrue(msg.distri_amount_typed_differs)
        self.assertFalse(msg.distri_amount_typed_kept)

    def _income(self, amount, when):
        return self.env["distri.mp.collection"].sudo().create({
            "kind": "income", "source_id": "93%010d" % int(amount), "amount": amount,
            "date": when, "method_type": "bank_transfer"})

    def test_sure_reading_gives_way_to_an_income_of_the_typed_amount(self):
        self._income(55000.0, local_to_utc(self.when, AR_TZ) + timedelta(minutes=3))
        msg = self._upload((92, 0, 0), "55.000")
        self._read(msg, {"amount": 33000.0, "amount_confidence": CONFIDENCE_HIGH})
        self.assertEqual(msg.distri_amount, 55000.0)
        self.assertTrue(msg.distri_amount_typed_kept)

    def test_income_too_far_or_other_account_does_not_count(self):
        self._income(55000.0, local_to_utc(self.when, AR_TZ) + timedelta(minutes=20))
        msg = self._upload((93, 0, 0), "55.000")
        self._read(msg, {"amount": 33000.0, "amount_confidence": CONFIDENCE_HIGH})
        self.assertEqual(msg.distri_amount, 33000.0, "20 minutes away: the reading stays")
        self._income(56850.0, local_to_utc(self.when, AR_TZ))
        msg2 = self._upload((94, 0, 0), "56.850")
        self._read(msg2, {"amount": 36850.0, "amount_confidence": CONFIDENCE_HIGH,
                          "destination": "0000003100011111111111"})
        self.assertEqual(msg2.distri_amount, 36850.0, "addressed to another account")

    def test_matched_receipt_never_moves(self):
        msg = self._upload((95, 0, 0), "55.000")
        msg.with_context(distri_receipt_matching=True).write({
            "distri_amount": 33000.0, "distri_amount_confidence": CONFIDENCE_HIGH,
            "distri_receipt_state": "matched"})
        vals = msg._distri_file_values({"amount": 33500.0, "amount_confidence": CONFIDENCE_LOW},
                                       0.0)
        self.assertNotIn("distri_amount", vals)
