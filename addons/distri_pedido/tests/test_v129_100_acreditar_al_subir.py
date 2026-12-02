"""19.0.1.129.100 (owner): whoever uploads a receipt from «Comprobantes»
leaves it credited at that moment.

- With distri_pedido.verificacion_v2 on, the multi-file upload sends each
  file with «acreditar» (static/src/comprobantes/comprobantes.js sendEach)
  and each one is credited like a single upload; the defenses (same file,
  operation already credited) still refuse it, and who may not credit only
  uploads.
- When only the amount stops the credit (not read, read with doubt, typed
  differs from read) the upload answer carries «confirm_amount», the
  question the screen asks on the spot. «Sí, acreditar» and «Corregir
  importe» post /comprobantes/<id>/acreditar with «confirmado_importe»: only
  the amount warnings are confirmed, any other warning still needs its own
  «Acreditar igual». Unanswered, the receipt stays pending.
- The report ↔ credited receipt cascade gains «bank» (models/acreditar.py
  BANK_BEFORE): a report income with no payer and no other customer (a bank
  «cvu» transfer) of the same amount, dated up to 24 hours before the credit
  (3 days when it names the card's customer), ties to the credited card when
  the pair is unique both ways, on the report import and on the audit; no
  payment is created, «sin_transferencia» closes. Anything ambiguous goes to
  «Revisar».
Synthetic data only.
"""
import csv
import io
import re
from datetime import timedelta

from odoo import Command, fields
from odoo.modules.module import get_module_path
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import (
    AccountTestInvoicingCommon, AccountTestInvoicingHttpCommon)
from odoo.addons.distri_pedido.models.acreditar import (
    BANK_AFTER, BANK_BEFORE, LEVEL_LABELS, PARAM_CREDIT_WARNING, PARAM_DRIVER_RULE)
from odoo.addons.distri_pedido.models.ocr_comprobante import CONFIDENCE_HIGH, CONFIDENCE_LOW
from odoo.addons.distri_pedido.models.subir_v126_1 import NO_CREDIT_RIGHT
from odoo.addons.distri_pedido.models.verificacion import PARAM_VERIFICACION
from odoo.addons.distri_pedido.tests.test_v126_acreditar import CreditMixin, _local, _png

FETCH = {"X-Distri-Fetch": "1"}
CSRF_RE = re.compile(r'name="csrf-token" content="([^"]+)"')


@tagged("post_install", "-at_install", "distri_v129_100")
class TestV129100AcreditarAlSubir(CreditMixin, AccountTestInvoicingHttpCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from odoo.addons.distri_pedido.tests.test_ocr import TEST_OWN_ACCOUNT
        cls.env["ir.config_parameter"].sudo().set_param("distri_pedido.cuenta_propia",
                                                        TEST_OWN_ACCOUNT)
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_VERIFICACION, "1")
        # the big amounts here leave the customer in favor: no warning for it
        # unless a test lowers the threshold
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_CREDIT_WARNING, "100000000")
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}

        def user(login, groups):
            return new_test_user(cls.env, login=login, name=login.replace("_", " ").title(),
                                 groups="base.group_user," + groups, **company)

        cls.admin = user("admin_v129100", "distri_pedido.grupo_administracion")
        cls.seller = user("vendedor_v129100", "distri_pedido.grupo_vendedor")
        cls.packer = user("armador_v129100", "distri_pedido.grupo_armador")
        cls.partner = cls.env["res.partner"].create({"name": "Almacén Acreditar V129100",
                                                     "company_type": "company"})
        cls.Message = cls.env["distri.whatsapp.message"]

    # ------------------------------------------------------------ helpers

    def _read(self, amount, confidence=CONFIDENCE_HIGH, operation=None):
        CreditMixin.seq += 1
        reading = {"amount": amount, "amount_confidence": confidence,
                   "date": _local(fields.Datetime.now() - timedelta(
                       minutes=2, seconds=CreditMixin.seq))}
        if operation:
            reading["operation"] = operation
        return self._reading(reading)

    def _file(self):
        CreditMixin.seq += 1
        return ("WA%04d.png" % CreditMixin.seq, _png(CreditMixin.seq + 129100))

    def _login(self, user):
        self.authenticate(user.login, user.login)

    def _post(self, path, data=None, files=None):
        page = self.url_open("/comprobantes")
        self.assertEqual(page.status_code, 200, page.text[:300])
        data = dict(data or {}, csrf_token=CSRF_RE.search(page.text).group(1))
        res = self.url_open(path, data=data, files=files, headers=FETCH, allow_redirects=False,
                            timeout=60)
        self.env.invalidate_all()
        self.assertEqual(res.status_code, 200, res.text[:500])
        return res.json()

    def _upload_one(self, name, raw, typed="", read=None, confidence=CONFIDENCE_HIGH,
                    operation=None):
        """What comprobantes.js sends for each file of a multi-file upload."""
        data = {"cliente_id": str(self.partner.id), "importes": typed, "giros": "0",
                "acreditar": "1"}
        with self._read(read or 0.0, confidence, operation):
            [result] = self._post("/comprobantes/subir", data,
                                  files=[("archivos", (name, raw, "image/png"))])["results"]
        return result

    def _msg(self, result):
        return self.Message.sudo().browse(result["id"])

    def _unreadable(self, typed="1432750"):
        name, raw = self._file()
        return self._upload_one(name, raw, typed=typed, read=0.0, confidence=CONFIDENCE_LOW)

    # ------------------------------------------------------------ GAP 1: several files

    def test_js_sends_acreditar_for_each_file(self):
        with open(get_module_path("distri_pedido") +
                  "/static/src/comprobantes/comprobantes.js", encoding="utf-8") as handle:
            source = handle.read()
        each = source[source.index("function sendEach()"):source.index("function completeCard(")]
        self.assertIn("if (mayCredit) { body.append('acreditar', '1'); }", each)
        self.assertIn("confirmado_importe: '1'", source)

    def test_multi_upload_credits_every_file(self):
        self._login(self.admin)
        page = self.url_open("/comprobantes?cliente_id=%s" % self.partner.id).text
        self.assertIn('data-comp-multi="1"', page)
        self.assertIn('data-comp-credit="1"', page)
        payments = len(self._mp_payments())
        results = [self._upload_one(*self._file(), typed="%d" % amount, read=amount)
                   for amount in (21000, 22500, 23750, 24000, 25125)]
        self.assertEqual([r["credit"] for r in results], ["acreditado"] * 5,
                         [r["message"] for r in results])
        for result, amount in zip(results, (21000, 22500, 23750, 24000, 25125)):
            card = self._card(self._msg(result))
            self.assertEqual(card.state, "confirmed")
            self.assertEqual(card.credited_by_id, self.admin)
            self.assertEqual(card.payment_id.amount, amount)
        self.assertEqual(len(self._mp_payments()), payments + 5)

    def test_multi_upload_keeps_the_defenses(self):
        self._login(self.admin)
        name, raw = self._file()
        first = self._upload_one(name, raw, typed="31000", read=31000, operation="12910000001")
        self.assertEqual(first["credit"], "acreditado", first["message"])
        payments = len(self._mp_payments())
        # the same file again: not loaded twice, nothing credited
        again = self._upload_one("copia.png", raw, typed="31000", read=31000,
                                 operation="12910000001")
        self.assertEqual(again["status"], "repetido", again)
        self.assertFalse(again.get("credit") == "acreditado")
        # another file of the same operation: uploaded, refused as a copy
        twin = self._upload_one(*self._file(), typed="31000", read=31000,
                                operation="12910000001")
        self.assertEqual(twin["credit"], "pendiente", twin)
        self.assertIn("no se acreditó", twin["message"])
        self.assertNotIn("confirm_amount", twin)
        self.assertNotEqual(self._card(self._msg(twin)).state, "confirmed")
        self.assertEqual(len(self._mp_payments()), payments, "nothing credited twice")

    def test_without_credit_right_unchanged(self):
        payments = len(self._mp_payments())
        files = [self._file(), self._file()]
        results = []
        for n, item in enumerate(files):
            with self._read(4000 + n):
                results += self.Message.with_user(self.packer)._distri_staff_upload(
                    [item], partner=self.partner, credit=True, amounts=["%d" % (4000 + n)])
        self.assertEqual([(r["status"], r["credit"]) for r in results],
                         [("nuevo", "pendiente")] * 2)
        self.assertEqual({r["message"] for r in results}, {NO_CREDIT_RIGHT})
        self.assertEqual(len(self._mp_payments()), payments)

    # ------------------------------------------------------------ GAP 2: the amount

    def test_unreadable_amount_asks_and_stays_pending(self):
        self._login(self.seller)
        result = self._unreadable()
        self.assertEqual(result["credit"], "aviso", result)
        self.assertEqual(result["confirm_amount"],
                         "No pude leer el importe del comprobante. ¿Confirmás $ 1.432.750 para "
                         "Almacén Acreditar V129100?")
        msg = self._msg(result)
        self.assertEqual(msg.distri_receipt_state, "pending")
        self.assertEqual(self._card(msg).state, "draft", "nothing credited silently")
        self.assertFalse(self._mp_payments())

    def test_confirming_credits_the_typed_amount(self):
        self._login(self.seller)
        result = self._unreadable()
        answer = self._post("/comprobantes/%d/acreditar" % result["id"], {
            "importe": result["amount_text"], "cliente_id": str(result["partner_id"]),
            "confirmado_importe": "1"})
        self.assertTrue(answer["credited"], answer)
        card = self._card(self._msg(result))
        self.assertEqual(card.state, "confirmed")
        self.assertEqual(card.payment_id.amount, 1432750)
        self.assertEqual(card.credited_by_id, self.seller, "who confirmed")
        note = " ".join(card.message_ids.mapped("body"))
        self.assertIn("Acreditado por %s" % self.seller.name, note)
        self.assertIn("No se pudo leer el importe del comprobante", note)
        # the uploader still undoes it the same day
        self.assertEqual(self._msg(result).with_user(self.seller)
                         ._distri_upload_manage_problem(self.seller), "")

    def test_correcting_credits_the_corrected_amount(self):
        self._login(self.seller)
        result = self._unreadable()
        answer = self._post("/comprobantes/%d/acreditar" % result["id"], {
            "importe": "1.423.750", "cliente_id": str(result["partner_id"]),
            "confirmado_importe": "1"})
        self.assertTrue(answer["credited"], answer)
        card = self._card(self._msg(result))
        self.assertEqual(card.payment_id.amount, 1423750)
        self.assertEqual(self._msg(result).distri_amount, 1423750)

    def test_differs_asks_too(self):
        self._login(self.seller)
        differs = self._upload_one(*self._file(), typed="18500", read=15800)
        self.assertEqual(differs["confirm_amount"],
                         "El importe que cargaste ($ 18.500) no es el que leí en el comprobante "
                         "($ 15.800). ¿Confirmás $ 18.500 para Almacén Acreditar V129100?")
        # a doubtful reading the uploader typed the same: credited at once
        doubtful = self._upload_one(*self._file(), typed="16200", read=16200,
                                    confidence=CONFIDENCE_LOW)
        self.assertEqual(doubtful["credit"], "acreditado", doubtful)

    def test_other_warnings_still_need_their_own_confirmation(self):
        self._login(self.seller)
        # unreadable and the customer left $ 150.000 in favor: two warnings
        self.env["ir.config_parameter"].sudo().set_param(PARAM_CREDIT_WARNING, "100000")
        result = self._unreadable(typed="150000")
        self.assertEqual(result["credit"], "aviso")
        self.assertNotIn("confirm_amount", result, "not only the amount")
        self.assertTrue(any("a favor" in w for w in result["warnings"]))
        answer = self._post("/comprobantes/%d/acreditar" % result["id"], {
            "importe": result["amount_text"], "cliente_id": str(result["partner_id"]),
            "confirmado_importe": "1"})
        self.assertFalse(answer["credited"])
        self.assertTrue(any("a favor" in w for w in answer["warnings"]))
        self.assertEqual(self._card(self._msg(result)).state, "draft")
        # «Acreditar igual» confirms them all, as before
        answer = self._post("/comprobantes/%d/acreditar" % result["id"], {
            "importe": result["amount_text"], "cliente_id": str(result["partner_id"]),
            "confirmado": "1"})
        self.assertTrue(answer["credited"], answer)


@tagged("post_install", "-at_install", "distri_v129_100")
class TestV129100BankTie(CreditMixin, AccountTestInvoicingCommon):
    """«bank»: the bank transfer with no payer ties to its credited card."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from odoo.addons.distri_pedido.tests.test_ocr import TEST_OWN_ACCOUNT
        params = cls.env["ir.config_parameter"].sudo()
        params.set_param("distri_pedido.cuenta_propia", TEST_OWN_ACCOUNT)
        params.set_param(PARAM_DRIVER_RULE, "")
        params.set_param(PARAM_CREDIT_WARNING, "100000000")
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}
        cls.seller = new_test_user(cls.env, login="vendedor_v129100b", name="Vendedor V129100b",
                                   groups="base.group_user,distri_pedido.grupo_vendedor",
                                   **company)
        cls.partner = cls.env["res.partner"].create({"name": "Almacén Banco V129100",
                                                     "company_type": "company"})
        cls.other_partner = cls.env["res.partner"].create({"name": "Kiosco Banco V129100",
                                                           "company_type": "company"})
        cls.Collection = cls.env["distri.mp.collection"].sudo()
        cls.Report = cls.env["distri.mp.report"]
        cls.Audit = cls.env["distri.mp.audit"]
        cls.Anomaly = cls.env["distri.mp.anomaly"].sudo()

    # ------------------------------------------------------------ helpers

    def _credited(self, amount, partner=None, receipt_ago=timedelta(hours=1)):
        msg = self._receipt(amount, partner=partner,
                            when=fields.Datetime.now() - receipt_ago)
        self._credit(msg, partner=partner or self.partner, amount=amount, confirmed=True)
        card = self._card(msg)
        self.assertEqual(card.state, "confirmed")
        return card

    def _cvu_report(self, *rows):
        """A report of bank «cvu» transfers with no payer: (source, when, amount)."""
        CreditMixin.seq += 1
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";", lineterminator="\n")
        writer.writerow(["TRANSACTION_DATE", "SOURCE_ID", "PAYMENT_METHOD_TYPE",
                         "TRANSACTION_TYPE", "TRANSACTION_AMOUNT", "PAYER_NAME",
                         "PAYMENT_METHOD", "PAYER_ID_TYPE", "PAYER_ID_NUMBER"])
        for source, when, amount in rows:
            writer.writerow([_local(when).strftime("%Y-%m-%dT%H:%M:%S.000-03:00"), source,
                             "bank_transfer", "SETTLEMENT", "%.2f" % amount, "", "cvu", "", ""])
        return self.Report._import_file("v129100-%s.csv" % CreditMixin.seq,
                                        out.getvalue().encode())

    def _income(self, source):
        return self.Collection.search([("source_id", "=", source)])

    def _new_income(self, source, when, amount, partner=None):
        """An income as the report leaves it, without running the cascade."""
        return self.Collection.create({
            "kind": "income", "state": "draft", "source_id": source, "date": when,
            "amount": amount, "method_type": "bank_transfer", "method": "cvu",
            "company_id": self.env.company.id,
            "partner_id": partner.id if partner else False})

    def _payments(self):
        return len(self._mp_payments()) + len(self._mp_payments(self.other_partner))

    # ------------------------------------------------------------ ties

    def test_unique_cvu_income_before_the_credit_ties_on_import(self):
        card = self._credited(6202000.0, receipt_ago=timedelta(hours=4))
        payments = self._payments()
        self._cvu_report(("129100000001", card.credited_at - timedelta(hours=3), 6202000.0))
        income = self._income("129100000001")
        self.assertEqual(card.income_id, income)
        self.assertEqual(card.audit_state, "verificado")
        self.assertEqual(income.state, "confirmed")
        self.assertEqual(income.payment_id, card.payment_id)
        self.assertIn(LEVEL_LABELS["bank"], income.proposal_note)
        self.assertEqual(self._payments(), payments, "no new payment")

    def test_audit_ties_it_and_closes_the_missing_transfer(self):
        card = self._credited(61234.5)
        # a report covering now, without the transfer: «sin_transferencia»
        self._cvu_report(("129100000011", fields.Datetime.now(), 1.11))
        self.Audit._run(company=self.env.company)
        self.assertEqual(card.audit_state, "sin_transferencia")
        missing = self.Anomaly.search([("kind", "=", "sin_transferencia"),
                                       ("card_id", "=", card.id)])
        self.assertEqual(missing.state, "open")
        income = self._new_income("129100000012", card.credited_at - timedelta(hours=20),
                                  61234.5)
        payments = self._payments()
        run = self.Audit._run(company=self.env.company)
        self.assertEqual(card.income_id, income)
        self.assertEqual(card.audit_state, "verificado")
        self.assertEqual(income.payment_id, card.payment_id)
        self.assertGreaterEqual(run.tied_count, 1)
        self.assertEqual(missing.state, "resolved")
        self.assertEqual(self._payments(), payments)

    def test_same_customer_on_the_income_widens_the_window(self):
        card = self._credited(43210.0)
        income = self._new_income("129100000021", card.credited_at - timedelta(hours=31),
                                  43210.0, partner=self.partner)
        income._match_credited()
        self.assertEqual(card.income_id, income)

    # ------------------------------------------------------------ not tied

    def test_two_incomes_in_the_window_go_to_review(self):
        card = self._credited(52345.0)
        self._cvu_report(("129100000031", card.credited_at - timedelta(hours=3), 52345.0),
                         ("129100000032", card.credited_at - timedelta(hours=5), 52345.0))
        incomes = self._income("129100000031") | self._income("129100000032")
        self.assertFalse(card.income_id)
        self.assertEqual(set(incomes.mapped("state")), {"draft"})
        self.assertEqual(set(incomes.mapped("proposal")), {"credited"}, "«Revisar»")

    def test_an_older_income_still_counts_against_the_new_one(self):
        card = self._credited(52346.0)
        older = self._new_income("129100000035", card.credited_at - timedelta(hours=10),
                                 52346.0)
        self._cvu_report(("129100000036", card.credited_at - timedelta(hours=2), 52346.0))
        self.Audit._run(company=self.env.company)
        self.assertFalse(card.income_id, "two incomes in the window: not unique")
        self.assertEqual(older.state, "draft")
        self.assertFalse(self._income("129100000036").partner_id, "no customer guessed")

    def test_two_credited_cards_go_to_review(self):
        first = self._credited(54321.0)
        second = self._credited(54321.0, partner=self.other_partner,
                                receipt_ago=timedelta(minutes=50))
        self._cvu_report(("129100000041", first.credited_at - timedelta(hours=2), 54321.0))
        income = self._income("129100000041")
        self.assertFalse((first | second).income_id)
        self.assertEqual(income.state, "draft")
        self.assertEqual(income.proposal, "credited", "«Revisar»")
        self.Audit._run(company=self.env.company)
        self.assertFalse((first | second).income_id, "the audit does not tie it either")

    def test_another_customer_on_the_income_is_not_tied(self):
        card = self._credited(65432.0)
        income = self._new_income("129100000051", card.credited_at - timedelta(hours=2),
                                  65432.0, partner=self.other_partner)
        income._match_credited()
        self.Audit._run(company=self.env.company)
        self.assertFalse(card.income_id)
        self.assertEqual(income.state, "draft")

    def test_outside_the_window_is_not_tied(self):
        card = self._credited(76543.0)
        before = self._new_income("129100000061", card.credited_at - BANK_BEFORE
                                  - timedelta(hours=1), 76543.0)
        after = self._new_income("129100000062", card.credited_at + BANK_AFTER
                                 + timedelta(minutes=10), 76543.0)
        (before | after)._match_credited()
        self.Audit._run(company=self.env.company)
        self.assertFalse(card.income_id)
        self.assertEqual((before | after).mapped("state"), ["draft", "draft"])

    def test_payer_on_the_income_is_not_tied(self):
        card = self._credited(87654.0)
        income = self._new_income("129100000071", card.credited_at - timedelta(hours=3),
                                  87654.0)
        income.write({"payer_name": "OTRA PERSONA"})
        income._match_credited()
        self.assertFalse(card.income_id)
