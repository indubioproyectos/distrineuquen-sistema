"""19.0.1.129.92 (owner, 30/11/2026): a receipt uploaded at the depot
credits at once (models/deposito_acreditar.py), like «Subir y acreditar».

- «Entrega en depósito» › «Subir comprobante» by a user who may credit:
  the receipt is credited and the order's invoice is paid;
- a user without «Acreditar comprobantes»: only uploaded, as before;
- «Mis comprobantes a reclamar» › «Subir»: credited, the claim resolved;
- a warning (a big balance in favor) leaves it uploaded and pending, with
  the warning in the page's message;
- the same file again: «ya estaba cargado», never a second credit;
- the uploader's own expired item is credited too and its charge closes.
Synthetic data only.
"""
import io
from datetime import datetime, timedelta
from unittest.mock import patch
from urllib.parse import unquote_plus

from PIL import Image

from odoo import Command, fields
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.addons.distri_pedido.models.deposito_acreditar import (
    DEPOT_CHARGE_CLOSED, DEPOT_CONFIRM_HINT, DEPOT_NO_CREDIT_RIGHT)
from odoo.addons.distri_pedido.models.nueva_venta import PARAM_NUEVA_VENTA
from odoo.addons.distri_pedido.models.ocr_comprobante import CONFIDENCE_HIGH
from odoo.addons.distri_pedido.models.remito import numerar_remitos
from odoo.addons.distri_pedido.models.whatsapp import AR_TZ
from odoo.addons.distri_pedido.tests.test_reparto import RepartoMixin

FETCH = {"X-Distri-Fetch": "1"}
SEED = [92000]


def _png():
    SEED[0] += 1
    seed = SEED[0]
    buffer = io.BytesIO()
    Image.new("RGB", (30 + seed % 50, 20 + seed // 50 % 50), (seed % 255, 92, 40)).save(
        buffer, format="PNG")
    return buffer.getvalue()


@tagged("post_install", "-at_install", "distri_v129_92")
class TestDepositoSubirAcreditar(RepartoMixin, AccountTestInvoicingHttpCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from odoo.addons.distri_pedido.tests.test_ocr import TEST_OWN_ACCOUNT
        cls.env["ir.config_parameter"].sudo().set_param("distri_pedido.cuenta_propia",
                                                        TEST_OWN_ACCOUNT)
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_NUEVA_VENTA, "1")
        (cls.product_a | cls.product_b).write({"invoice_policy": "order"})
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_reparto()
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}
        cls.admin = new_test_user(cls.env, login="admin_v1292", name="Admin V1292",
                                  groups="base.group_user,distri_pedido.grupo_administracion",
                                  **company)
        cls.armador = new_test_user(cls.env, login="armador_v1292", name="Armador V1292",
                                    groups="base.group_user,distri_pedido.grupo_armador",
                                    **company)
        cls.partner = cls.partner_a
        cls.partner.write({"distri_whatsapp": "2995001292", "name": "Almacen Deposito V1292"})
        cls.pricelist = cls.env["product.pricelist"].create({
            "name": "Deposito v1292", "company_id": cls.env.company.id,
            "currency_id": cls.env.company.currency_id.id})
        numerar_remitos(cls.env)
        cls.Message = cls.env["distri.whatsapp.message"].sudo()
        cls.Promise = cls.env["distri.promised.transfer"].sudo()

    # ------------------------------------------------------------ helpers

    def _read_as(self, amount):
        """The reading of every file: `amount` with high confidence."""
        # the OCR reads the receipt's local (Argentine) time: in UTC, after
        # 21:00 it was a receipt of tomorrow («posterior a hoy»)
        now_ar = datetime.now(AR_TZ).replace(tzinfo=None)
        reading = {"amount": amount, "amount_confidence": CONFIDENCE_HIGH,
                   "date": now_ar - timedelta(minutes=2)}
        Message = type(self.env["distri.whatsapp.message"])
        return patch.object(Message, "_distri_file_reading",
                            lambda msg: ("texto leído", dict(reading)))

    def _packed_and_invoiced(self):
        """A packed order of $ 380 («retira») with its posted invoice."""
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id, "pricelist_id": self.pricelist.id,
            "order_line": [
                Command.create({"product_id": self.product_a.id, "product_uom_qty": 3,
                                "price_unit": 100.0, "tax_ids": [Command.clear()]}),
                Command.create({"product_id": self.product_b.id, "product_uom_qty": 2,
                                "price_unit": 40.0, "tax_ids": [Command.clear()]}),
            ]})
        order.distri_entrega = "retira"
        order.action_confirm()
        self.assertEqual(order.distri_tomar(), "")
        self.assertEqual(order.distri_terminar(2), "")
        # packing invoices the order (models/factura_sin_armar.py), else here
        invoice = order.invoice_ids.filtered(lambda m: m.state != "cancel")[:1] \
            or order._create_invoices()
        if invoice.state == "draft":
            invoice.action_post()
        self.assertEqual(invoice.amount_residual, 380)
        return order, invoice

    def _post(self, path, data=None, files=None):
        page = self.url_open("/deposito")
        self.assertEqual(page.status_code, 200, page.text[:300])
        token = page.text.split('name="csrf-token" content="')[1].split('"')[0]
        res = self.url_open(path, data=dict(data or {}, csrf_token=token), files=files,
                            headers=FETCH, allow_redirects=False, timeout=60)
        self.env.invalidate_all()
        return res

    def _deliver(self, order, raws=(), amount="380", **values):
        data = {"devolvio": "none", "codigo_op": "without_code", "transferencia": "yes",
                "importe_transf": amount, "comprobante": "subir"}
        data.update(values)
        files = [("comprobantes", ("t%d.png" % n, raw, "image/png"))
                 for n, raw in enumerate(raws)]
        return self._post("/deposito/entrega/%s" % order.id, data, files=files or None)

    def _message(self, res):
        return unquote_plus(res.json()["url"])

    def _receipts(self, order):
        return self.Message.search([("distri_order_ref", "=", order.name),
                                    ("distri_upload", "=", True)], order="id")

    def _card(self, msg):
        return self.env["distri.mp.collection"].sudo().search(
            [("kind", "=", "verify"), ("receipt_id", "=", msg.id)], order="id desc", limit=1)

    def _payments(self):
        journal = self.env["account.journal"]._distri_mp_journal()
        return self.env["account.payment"].sudo().search([
            ("journal_id", "=", journal.id), ("partner_id", "=", self.partner.id),
            ("state", "not in", ("draft", "canceled"))])

    # ------------------------------------------------------------ tests

    def test_depot_upload_credits_and_pays_the_invoice(self):
        order, invoice = self._packed_and_invoiced()
        self.authenticate(self.admin.login, self.admin.login)
        with self._read_as(380):
            res = self._deliver(order, [_png()])
        self.assertTrue(res.json()["ok"], res.text)
        text = self._message(res)
        self.assertIn("1 comprobante subido", text)
        self.assertIn("Acreditado: $ 380 a %s." % self.partner.name, text)
        msg = self._receipts(order)
        self.assertEqual(len(msg), 1)
        card = self._card(msg)
        self.assertEqual(card.state, "confirmed")
        self.assertEqual(card.credited_by_id, self.admin)
        self.assertEqual(card.payment_id.amount, 380)
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        promise = self.Promise.search([("order_id", "=", order.id)])
        self.assertEqual(promise.state, "fulfilled", "the claim is resolved as before")
        self.assertEqual(promise.receipt_id, msg)

    def test_user_who_cannot_credit_only_uploads(self):
        order, invoice = self._packed_and_invoiced()
        payments = self._payments()
        Message = self.env["distri.whatsapp.message"].with_user(self.armador)
        with self._read_as(380):
            [result] = Message._distri_depot_upload(order, [("a.png", _png())], amount=380)
        self.assertEqual((result["status"], result["credit"]), ("nuevo", "pendiente"))
        self.assertEqual(result["message"], DEPOT_NO_CREDIT_RIGHT)
        msg = self.Message.browse(result["id"])
        self.assertEqual(msg.distri_receipt_state, "pending")
        self.assertNotEqual(self._card(msg).state, "confirmed")
        self.assertEqual(self._payments(), payments, "no payment")
        self.assertEqual(invoice.amount_residual, 380)

    def test_claim_upload_credits(self):
        order, invoice = self._packed_and_invoiced()
        self.authenticate(self.admin.login, self.admin.login)
        res = self._deliver(order, comprobante="despues")
        self.assertTrue(res.json()["ok"], res.text)
        promise = self.Promise.search([("order_id", "=", order.id)])
        self.assertEqual((promise.state, promise.driver_id), ("open", self.admin))
        with self._read_as(380):
            res = self._post("/deposito/reclamar/%s/subir" % promise.id,
                             files=[("comprobantes", ("tarde.png", _png(), "image/png"))])
        self.assertTrue(res.json()["ok"], res.text)
        self.assertIn("Acreditado: $ 380", self._message(res))
        self.assertEqual(promise.state, "fulfilled")
        self.assertEqual(self._card(self._receipts(order)).state, "confirmed")
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertEqual(self.Promise._distri_user_summary(self.admin), (0, 0.0))

    def test_own_charge_is_credited_and_closes(self):
        """Owner (30/11): the expired «Lo manda después» at the uploader's
        name is credited by him too; his charge closes and its chatter says
        who credited it."""
        order, invoice = self._packed_and_invoiced()
        self.authenticate(self.admin.login, self.admin.login)
        self.assertTrue(self._deliver(order, comprobante="despues").json()["ok"])
        promise = self.Promise.search([("order_id", "=", order.id)])
        promise.captured_at = fields.Datetime.now() - timedelta(days=3)
        self.Promise._distri_cron_expire()
        case = promise.charge_case_id
        self.assertEqual(case.state, "open")
        Message = self.env["distri.whatsapp.message"].with_user(self.admin)
        with self._read_as(380):
            [result] = Message._distri_depot_upload(order, [("mio.png", _png())], amount=380)
        self.assertEqual(result["credit"], "acreditado", result["message"])
        self.assertEqual(promise.state, "fulfilled")
        self.assertEqual(case.state, "closed")
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertTrue(case.message_ids.filtered(
            lambda m: DEPOT_CHARGE_CLOSED % (self.admin.name, order.name) in (m.body or "")))

    def test_warning_is_credited_and_marked(self):
        """19.0.1.129.119 (owner, 14/12): a warning no longer keeps the
        receipt pending: credited, marked for review."""
        order, invoice = self._packed_and_invoiced()
        payments = self._payments()
        self.authenticate(self.admin.login, self.admin.login)
        with self._read_as(150380):
            res = self._deliver(order, [_png()], amount="150380")
        self.assertTrue(res.json()["ok"], res.text)
        text = self._message(res)
        self.assertIn("Acreditado: $ 150.380", text)
        self.assertIn("Queda marcado para revisar", text)
        self.assertIn("a favor", text)
        msg = self._receipts(order)
        self.assertEqual(self._card(msg).state, "confirmed")
        self.assertIn("a favor", self._card(msg).credit_mark)
        self.assertEqual(len(self._payments()), len(payments) + 1)
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def test_no_double_credit(self):
        order, invoice = self._packed_and_invoiced()
        raw = _png()
        self.authenticate(self.admin.login, self.admin.login)
        with self._read_as(380):
            self.assertTrue(self._deliver(order, [raw]).json()["ok"])
        payments = self._payments()
        self.assertEqual(len(payments), 1)
        # the same file at another delivery: «ya estaba cargado», nothing credited
        again, _invoice = self._packed_and_invoiced()
        with self._read_as(380):
            res = self._deliver(again, [raw])
        self.assertTrue(res.json()["ok"], res.text)
        text = self._message(res)
        self.assertIn("1 ya estaba cargado", text)
        self.assertNotIn("Acreditado", text)
        self.assertEqual(self._payments(), payments)
        # crediting the first upload's result again does nothing either
        msg = self._receipts(order)
        Message = self.env["distri.whatsapp.message"].with_user(self.admin)
        [result] = Message._distri_depot_credit(order, [{"id": msg.id, "status": "nuevo"}])
        self.assertEqual(result["credit"], "pendiente")
        self.assertEqual(self._payments(), payments)
