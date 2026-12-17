"""19.0.1.129.119 (owner, 14/12/2026): «acreditar siempre».

Every receipt the staff uploads is credited at once and lowers the balance;
what does not add up is a review mark (`credit_mark`), never a block. The
cases of 14/12 (informe comprobantes-sin-acreditar, «Al probar»):

- a receipt from 4 days ago uploaded by a driver who is also a seller;
- a photo whose date was misread (05/03 for 05/12);
- an amount not read (the typed one is credited, marked);
- a photo shared with «Compartir con Distri» (no «acreditar» flag);
- a partial payment in the driver's app (never the whole debt).

Each ends credited with its mark and the report never pays it twice. Also:
a sure «Revisar» income confirms itself (task 3), the report's amount
corrects a credited receipt of the same operation (task 6), the uploader's
customer wins over the CUIT's (task 7) and the duplicate notice credits a
pending receipt (task 8).
Synthetic data only.
"""
import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.distri_pedido.models.acreditar import (
    CUIT_MARK, PARAM_DRIVER_RULE,
)
from odoo.addons.distri_pedido.models.factura_directa import DIRECTA_INTERNA
from odoo.addons.distri_pedido.models.ocr_comprobante import CONFIDENCE_HIGH
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_reparto import RepartoMixin, _uuid
from odoo.addons.distri_pedido.tests.test_v126_1_subir import UploadMixin
from odoo.addons.distri_pedido.tests.test_v126_acreditar import CreditMixin, _local, _png

PAYER_CUIT = "20999111223"


@tagged("post_install", "-at_install", "distri_v126")
class TestV129119AcreditarSiempre(UploadMixin, RepartoMixin, AccountTestInvoicingCommon):

    ROUTE_ON_ROAD = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from odoo.addons.distri_pedido.tests.test_ocr import TEST_OWN_ACCOUNT
        cls.env["ir.config_parameter"].sudo().set_param("distri_pedido.cuenta_propia",
                                                        TEST_OWN_ACCOUNT)
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_DRIVER_RULE, "")
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("distri_pedido.grupo_cobros").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_reparto()

        def user(login, groups):
            return new_test_user(cls.env, login=login, name=login.replace("_", " ").title(),
                                 groups="base.group_user," + groups,
                                 company_id=cls.env.company.id,
                                 company_ids=[Command.set(cls.env.company.ids)])
        cls.seller = user("vendedor_v119", "distri_pedido.grupo_vendedor")
        cls.cashier = user("cajero_v119", "distri_pedido.grupo_cajero")
        # Italo / Simón: driver and seller
        cls.dual = user("italo_v119", "distri_pedido.grupo_reparto,distri_pedido.grupo_vendedor")
        cls.partner = cls.env["res.partner"].create({"name": "Almacén Prueba V119",
                                                     "company_type": "company"})
        cls.other_partner = cls.env["res.partner"].create({"name": "Kiosco Prueba V119",
                                                           "company_type": "company"})
        cls.Collection = cls.env["distri.mp.collection"]
        cls.Report = cls.env["distri.mp.report"]
        cls.product_a.invoice_policy = "order"

    # ------------------------------------------------------------ helpers

    def _invoice(self, amount, partner=None):
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": (partner or self.partner).id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [Command.create({
                "name": "mercadería", "quantity": 1, "price_unit": amount,
                "tax_ids": [Command.clear()]})],
        })
        invoice.with_context(**{DIRECTA_INTERNA: True}).action_post()
        return invoice

    def _report(self, *rows):
        header = ("TRANSACTION_DATE;SOURCE_ID;PAYMENT_METHOD_TYPE;TRANSACTION_TYPE;"
                  "TRANSACTION_AMOUNT;PAYER_NAME;PAYMENT_METHOD;PAYER_ID_TYPE;PAYER_ID_NUMBER")
        lines = [header]
        for source, when, amount, cuit in rows:
            local = _local(when).strftime("%Y-%m-%dT%H:%M:%S.000-03:00")
            lines.append(";".join([local, source, "bank_transfer", "SETTLEMENT",
                                   "%.2f" % amount, "PAGADOR PRUEBA", "bank_transfer",
                                   "CUIT" if cuit else "", cuit or ""]))
        CreditMixin.seq += 1
        return self.Report._import_file("v119-%s.csv" % CreditMixin.seq,
                                        ("\n".join(lines) + "\n").encode())

    def _income(self, source):
        return self.Collection.sudo().search([("source_id", "=", source)])

    def _upload_read(self, user, reading, partner=None, amount="", raw=None, credit=True,
                     via="pantalla"):
        """`_distri_staff_upload` of one file read as `reading`."""
        CreditMixin.seq += 1
        files = [("c%s.png" % CreditMixin.seq, raw or _png(CreditMixin.seq + 5000))]
        Message = self.env["distri.whatsapp.message"].with_user(user)
        with self._reading(reading):
            return Message._distri_staff_upload(files, partner=partner or self.partner,
                                                credit=credit, amounts=[amount], via=via)

    def _marks(self, msg):
        return self._card(msg).credit_mark or ""

    # ------------------------------------------------------------ task 1

    def test_receipt_of_4_days_ago_by_a_driver_is_credited_and_marked(self):
        self._invoice(90000)
        when = fields.Datetime.now() - timedelta(days=4)
        msg = self._receipt(90000, user=self.dual, operation="119000000001", when=when)
        before = self._balance()
        self._credit(msg, user=self.dual)
        card = self._card(msg)
        self.assertEqual(card.state, "confirmed")
        self.assertEqual(card.audit_state, "pendiente")
        self.assertIn("Comprobante del %s" % fields.Date.to_date(_local(when)).strftime("%d/%m"),
                      card.credit_mark)
        self.assertAlmostEqual(self._balance(), before - 90000)
        # the admin list shows it until the report verifies it
        marked = self.Collection.sudo().search([
            ("kind", "=", "verify"), ("credited_at", "!=", False), ("credit_mark", "!=", False),
            ("audit_state", "=", "pendiente")])
        self.assertIn(card, marked)
        # the report brings it: tied, no second payment
        self._report(("119000000001", when, 90000, None))
        income = self._income("119000000001")
        self.assertEqual(income.state, "confirmed")
        self.assertEqual(income.payment_id, card.payment_id)
        self.assertEqual(card.audit_state, "verificado")
        self.assertEqual(len(self._mp_payments()), 1)
        self.assertAlmostEqual(self._balance(), before - 90000)

    def test_misread_date_uses_the_arrival(self):
        # Pollomanía: 05/03 read for a receipt uploaded within the minute
        misread = fields.Datetime.now() - timedelta(days=280)
        results = self._upload_read(self.seller, {
            "amount": 39990, "amount_confidence": CONFIDENCE_HIGH, "date": _local(misread),
            "operation": "119000000002"})
        self.assertEqual(results[0]["credit"], "acreditado", results[0]["message"])
        msg = self.env["distri.whatsapp.message"].browse(results[0]["id"])
        card = self._card(msg)
        self.assertEqual(card._distri_credit_day(), today_ar())
        self.assertNotIn("Comprobante del", card.credit_mark or "")
        self.assertEqual(card.payment_id.date, today_ar())

    def test_unread_amount_credits_the_typed_one_marked(self):
        self._invoice(156000)
        results = self._upload_read(self.seller, {
            "amount": 0, "amount_confidence": "none",
            "date": _local(fields.Datetime.now() - timedelta(minutes=5))}, amount="156000")
        self.assertEqual(results[0]["credit"], "acreditado", results[0]["message"])
        self.assertIn("marcado para revisar", results[0]["message"])
        msg = self.env["distri.whatsapp.message"].browse(results[0]["id"])
        card = self._card(msg)
        self.assertEqual(card.amount, 156000)
        self.assertIn("Importe a verificar", card.credit_mark)

    def test_no_amount_at_all_stays_pending(self):
        results = self._upload_read(self.seller, {
            "amount": 0, "amount_confidence": "none",
            "date": _local(fields.Datetime.now() - timedelta(minutes=5))})
        self.assertEqual(results[0]["credit"], "pendiente")
        msg = self.env["distri.whatsapp.message"].browse(results[0]["id"])
        self.assertEqual(self._card(msg).state, "draft")

    def test_doubtful_amount_is_credited_marked(self):
        results = self._upload_read(self.seller, {
            "amount": 1701, "amount_confidence": "low",
            "date": _local(fields.Datetime.now() - timedelta(minutes=5))}, amount="114100")
        self.assertEqual(results[0]["credit"], "acreditado", results[0]["message"])
        msg = self.env["distri.whatsapp.message"].browse(results[0]["id"])
        self.assertIn("Importe a verificar", self._marks(msg))

    def test_balance_in_favor_is_always_marked(self):
        self._invoice(10000)
        msg = self._receipt(15000)
        self._credit(msg)
        self.assertLess(self._balance(), 0)
        self.assertIn("a favor", self._marks(msg))
        # what is not in favor and adds up carries no mark
        self._invoice(50000, partner=self.other_partner)
        clean = self._receipt(20000, partner=self.other_partner)
        self._credit(clean, partner=self.other_partner)
        self.assertFalse(self._card(clean).credit_mark)

    def test_no_balance_in_favor_without_a_mark(self):
        self._invoice(5000)
        for amount in (3000, 4000):
            self._credit(self._receipt(amount))
        favor = self.Collection.sudo().search([
            ("kind", "=", "verify"), ("credited_at", "!=", False),
            ("partner_id", "=", self.partner.id)], order="id desc", limit=1)
        self.assertLess(self._balance(), 0)
        self.assertIn("a favor", favor.credit_mark)

    def test_the_double_payment_guards_still_block(self):
        first = self._receipt(7000, operation="119000000003")
        self._credit(first)
        copy = self._receipt(7000, operation="119000000003")
        self.assertEqual(copy.distri_receipt_state, "duplicate", "closed «Ya recibido»")
        twin = self._receipt(7000, operation="119000000009")
        with self.assertRaisesRegex(UserError, "ya se acreditó"):
            self._credit(twin)
        self.assertEqual(self._card(twin).state, "draft")

    def test_a_hand_registered_bank_twin_blocks_who_is_not_an_approver(self):
        """19.0.1.129.119 (owner, 16/12): a payment registered by hand in a
        bank journal that may be this transfer still blocks (double credit);
        an approver credits it, marked."""
        bank = self.company_data["default_journal_bank"]
        manual = self.env["account.payment"].sudo().create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": self.partner.id,
            "amount": 6600, "journal_id": bank.id, "date": fields.Date.today()})
        manual.action_post()
        msg = self._receipt(6600)
        for user in (self.seller, self.cashier):
            with self.assertRaisesRegex(UserError, "cargado a mano"):
                self._credit(msg, user=user)
        self.assertEqual(self._card(msg).state, "draft")
        approver = new_test_user(
            self.env, login="admin_v119_twin", name="Admin V119",
            groups="base.group_user,distri_pedido.grupo_administracion",
            company_id=self.env.company.id, company_ids=[Command.set(self.env.company.ids)])
        self._credit(msg, user=approver)
        card = self._card(msg)
        self.assertEqual(card.state, "confirmed")
        self.assertIn("Puede estar cargado a mano: %s" % manual.name, card.credit_mark)

    def test_the_board_wizard_still_asks(self):
        msg = self._receipt(8000, read=0, confidence="none")
        card = self._card(msg)
        wizard = self.env["distri.mp.credit"].browse(card.with_user(self.seller).action_credit()
                                                     ["res_id"]).with_user(self.seller)
        wizard.amount = 8000
        with self.assertRaisesRegex(UserError, "Revisá las advertencias"):
            wizard.action_apply()
        wizard.confirm = True
        wizard.action_apply()
        self.assertEqual(card.state, "confirmed")
        self.assertIn("Importe a verificar", card.credit_mark)

    # ------------------------------------------------------------ task 2

    def test_shared_photo_is_credited_without_the_flag(self):
        results = self._upload_read(self.seller, {
            "amount": 110700, "amount_confidence": CONFIDENCE_HIGH,
            "date": _local(fields.Datetime.now() - timedelta(minutes=1))},
            amount="110700", credit=False, via="compartido")
        self.assertEqual(results[0]["credit"], "acreditado", results[0]["message"])

    # ------------------------------------------------------------ task 5

    def _app_receipt(self, typed, read, due, driver=None, partner=None):
        driver = driver or self.driver
        order = self._order(partner or self.partner, self.product_a, qty=1, price=due)
        route = self._route(order, driver=driver)
        CreditMixin.seq += 1
        Message = self.env["distri.whatsapp.message"].sudo()
        msg = Message._distri_app_receipt_create(
            route.stop_ids, driver, base64.b64encode(_png(CreditMixin.seq + 6000)).decode(),
            _uuid(), fields.Datetime.now() - timedelta(minutes=2), typed)
        reading = {"amount": read, "amount_confidence": CONFIDENCE_HIGH if read else "none",
                   "date": _local(fields.Datetime.now() - timedelta(minutes=3))}
        with self._reading(reading):
            Message._distri_read_app_receipts()
        msg.invalidate_recordset()
        return msg

    def test_partial_payment_in_the_app_credits_the_read_amount(self):
        # Pinilla: owes 388.920, sends 200.000 now; the driver types nothing
        msg = self._app_receipt(0, 200000, 388920)
        card = self._card(msg)
        self.assertEqual(card.state, "confirmed")
        self.assertEqual(card.amount, 200000)
        self.assertEqual(card.credited_by_id, self.driver)

    def test_app_typed_amount_differing_from_the_photo_is_marked(self):
        msg = self._app_receipt(388920, 200000, 388920, partner=self.other_partner)
        self.assertEqual(msg.distri_amount_typed, 388920)
        card = self._card(msg)
        self.assertEqual(card.state, "confirmed")
        self.assertEqual(card.amount, 200000, "the sure reading wins over the typed amount")
        self.assertIn("Importe a verificar", card.credit_mark)
        promise = self.env["distri.promised.transfer"].sudo().new({"receipt_id": msg.id})
        self.assertIn("Escribiste", promise._distri_amount_note())

    def test_app_amount_not_read_credits_what_the_driver_typed(self):
        msg = self._app_receipt(8100, 0, 8100)
        card = self._card(msg)
        self.assertEqual(card.state, "confirmed")
        self.assertEqual(card.amount, 8100)
        self.assertIn("Importe a verificar", card.credit_mark)

    # ------------------------------------------------------------ task 3

    def _confirmed_history(self, partner, cuit, amount=1234):
        CreditMixin.seq += 1
        source = "1191%08d" % CreditMixin.seq
        self._report((source, fields.Datetime.now() - timedelta(days=3), amount, cuit))
        income = self._income(source)
        income.write({"partner_id": partner.id, "proposal": "manual"})
        income.action_confirm()
        self.assertEqual(income.state, "confirmed")
        return income

    def test_sure_review_income_confirms_itself(self):
        self._confirmed_history(self.partner, PAYER_CUIT)
        when = fields.Datetime.now() - timedelta(hours=2)
        # uploaded and not credited (the case of before 19.0.1.129.119)
        msg = self._receipt(52000, operation="119000000010", when=when)
        self.assertEqual(self._card(msg).state, "draft")
        self._report(("119000000010", when, 52000, PAYER_CUIT))
        income = self._income("119000000010")
        self.assertEqual(income.state, "confirmed")
        self.assertEqual(income.partner_id, self.partner)
        self.assertEqual(len(self._mp_payments().filtered(lambda p: p.amount == 52000)), 1)

    def test_review_income_without_cuit_history_waits(self):
        when = fields.Datetime.now() - timedelta(hours=2)
        msg = self._receipt(53000, operation="119000000011", when=when,
                            partner=self.other_partner)
        self.assertTrue(msg)
        self._report(("119000000011", when, 53000, "20111222333"))
        income = self._income("119000000011")
        self.assertEqual(income.state, "draft")
        self.assertEqual(income.column, "review")

    def test_review_income_of_another_amount_waits(self):
        self._confirmed_history(self.partner, PAYER_CUIT)
        when = fields.Datetime.now() - timedelta(hours=2)
        self._receipt(54900, operation="119000000012", when=when)
        self._report(("119000000012", when, 55000, PAYER_CUIT))
        self.assertEqual(self._income("119000000012").state, "draft")

    # ------------------------------------------------------------ task 6

    def test_report_amount_corrects_a_credited_receipt_of_the_same_operation(self):
        self._invoice(60000)
        when = fields.Datetime.now() - timedelta(hours=1)
        msg = self._receipt(54900, operation="119000000020", when=when)
        self._credit(msg)
        card = self._card(msg)
        payment = card.payment_id
        self.assertEqual(payment.amount, 54900)
        self._report(("119000000020", when, 55000, None))
        income = self._income("119000000020")
        self.assertEqual(payment.amount, 55000)
        self.assertIn(payment.state, ("in_process", "paid"))
        self.assertEqual(card.amount, 55000)
        self.assertEqual(msg.distri_amount, 55000)
        self.assertEqual(card.audit_state, "verificado")
        self.assertEqual(income.state, "confirmed")
        self.assertEqual(income.payment_id, payment)
        self.assertEqual(len(self._mp_payments()), 1)
        self.assertAlmostEqual(self._balance(), 5000)
        self.assertTrue(any("Importe corregido" in (m.body or "") for m in card.message_ids))

    # ------------------------------------------------------------ task 7

    def _learn_cuit(self):
        self.env["distri.payer.identity"].sudo()._learn("cuit", PAYER_CUIT, self.partner,
                                                         "Pagador Prueba")

    def test_uploader_customer_wins_over_the_cuit_and_is_a_conflict(self):
        self._learn_cuit()
        when = fields.Datetime.now() - timedelta(hours=1)
        self._receipt(647500, operation="119000000030", when=when, partner=self.other_partner)
        self._report(("119000000030", when, 647500, PAYER_CUIT))
        income = self._income("119000000030")
        self.assertEqual(income.state, "draft")
        self.assertEqual(income.partner_id, self.other_partner)
        self.assertIn("propone", income.conflict_note)
        self.assertEqual(income.column, "review")

    def test_crediting_against_the_cuit_customer_is_marked(self):
        self._learn_cuit()
        msg = self._receipt(30000, partner=self.other_partner,
                            extra={"payer_cuit": PAYER_CUIT})
        self._credit(msg, partner=self.other_partner)
        card = self._card(msg)
        self.assertEqual(card.state, "confirmed")
        self.assertIn(CUIT_MARK % self.partner.name, card.credit_mark)

    # ------------------------------------------------------------ task 8

    def test_duplicate_notice_credits_the_pending_receipt(self):
        raw = _png(7777)
        pending = self._receipt(41000, raw=raw)
        self.assertEqual(self._card(pending).state, "draft")
        results = self._upload_read(self.cashier, {
            "amount": 41000, "amount_confidence": CONFIDENCE_HIGH,
            "date": _local(fields.Datetime.now() - timedelta(minutes=1))}, raw=raw)
        result = results[0]
        self.assertEqual(result["status"], "repetido")
        offer = result.get("credit_offer")
        self.assertTrue(offer)
        self.assertEqual(offer["amount"], 41000)
        attempt = self.env["distri.receipt.upload.attempt"].sudo().browse(result["attempt_id"])
        # someone else's attempt does not credit it
        with self.assertRaises(UserError):
            self.env["distri.whatsapp.message"].with_user(self.seller).browse(
                pending.id)._distri_duplicate_credit(attempt)
        done = self.env["distri.whatsapp.message"].with_user(self.cashier).browse(
            pending.id)._distri_duplicate_credit(attempt)
        self.assertEqual(done["credit"], "acreditado", done["message"])
        self.assertEqual(self._card(pending).state, "confirmed")
        # once credited the notice offers nothing
        again = self._upload_read(self.cashier, {
            "amount": 41000, "amount_confidence": CONFIDENCE_HIGH,
            "date": _local(fields.Datetime.now() - timedelta(minutes=1))}, raw=raw)
        self.assertFalse(again[0].get("credit_offer"))
