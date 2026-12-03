"""19.0.1.129.103: a visit already saved that is opened and saved again
(route 193, 01/12/2026: the return taken off twice, a credited transfer lost
and a false charge to the driver).

The phone computes «Le toca pagar» as the stop's `v2_due` minus the returns
and credit notes of the visit on screen (static/src/reparto/app5.js `dueOf`).
Until 129.102 `v2_due` was the order's residual of now even for a stop already
visited: after the first save that residual already had the visit's own
return («Devolución informada»), its cash «a rendir» and its credited receipt
off, so a phone that downloaded the route again (reopened by administración,
«Actualizar la ruta», another phone) showed too little or nothing to collect
and the visit saved again lost money that was really paid. Now a visited stop
carries what was due before the visit (models/reparto_v2.py
`_distri_v2_due_before_visit`), the same base the charges use.

Run as production: venta-flexible, caja v2 and reparto v2 on, the driver's
cash «a rendir» as a payment at the visit. Synthetic data only.
"""
import json
import os
import shutil
import subprocess
import uuid
from unittest import SkipTest

from odoo.modules.module import get_module_path
from odoo.tests import tagged

from odoo.addons.distri_pedido.models.reparto_v2 import PARAM_REPARTO_V2
from odoo.addons.distri_pedido.tests.test_comprobante_app import _png, photo_url
from odoo.addons.distri_pedido.tests.test_v129_79_nc_repartidor import NcRepartidorCommon

TAGS = ("post_install", "-at_install", "distri_v129_103")
FIRST = "2026-09-26T15:00:00.000Z"
AGAIN = "2026-09-27T11:45:00.000Z"


def _uuid():
    return str(uuid.uuid4())


@tagged(*TAGS)
class TestV129103VisitasReabiertas(NcRepartidorCommon):

    # ------------------------------------------------------------ helpers

    def _stop_payload(self, route):
        """The stop as the driver's phone downloads it."""
        self.env.invalidate_all()
        return route.with_user(route.driver_id).sudo()._app_payload()["stops"][0]

    def _phone_due(self, data, visit=None):
        """app5.js `dueOf`: `v2_due` minus the returns and the credit notes
        of the visit on screen (the one the server restores by default)."""
        visit = data["visit"] if visit is None else visit
        price = {line["id"]: line["unit_price"] for line in data["lines"]}
        returned = sum(price[r["line_id"]] * r["qty"] for r in visit.get("returns") or [])
        credited = sum(c["amount"] for c in visit.get("credits") or [] if c["state"] != "rejected")
        return max(round(data["v2_due"] - returned - credited, 2), 0)

    def _save(self, route, payload, captured):
        res = self._sync([self._event(route, "visit", dict(payload), captured=captured)])[0]
        self.assertEqual(res["status"], "ok", res)
        return res

    def _resave_payload(self, data):
        """The visit the phone sends when the driver opens the saved visit
        and saves it again without touching anything (app3.js visitPayload
        over the visit restored from the server)."""
        visit = data["visit"]
        return {
            "visit_uuid": visit["visit_uuid"], "stop_id": data["id"], "outcome": visit["outcome"],
            "reason": visit["reason"], "returns_answer": visit["returns_answer"],
            "returns": visit["returns"] if visit["returns_answer"] == "yes" else [],
            "code": "", "without_code": visit["without_code"], "code_attempts": 0,
            "code_already_ok": visit["code_ok"], "cash": visit["cash"],
            "transfer": visit["transfer"],
            "transfer_amount": visit["transfer_amount"] if visit["transfer"] == "yes" else 0,
            "receipt_answer": visit["receipt_answer"] if visit["transfer"] == "yes" else None,
            "no_payment": visit["no_payment"], "comment": visit["comment"],
            "already_paid": visit["already_paid"], "to_confirm": False,
            "credits": visit.get("credits", []),
        }

    def _reopen(self, route):
        """Closed on the phone, reopened by administración (the only ones
        who reopen a route since 25/11/2026)."""
        res = self._sync([self._event(route, "close", {}, captured="2026-09-26T21:00:00.000Z")])
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(route.state, "closed")
        route.with_user(self.jefa)._distri_reopen(self.jefa, via="backend")
        self.assertEqual((route.state, route.reopen_count), ("on_route", 1))

    def _cash_payments(self, stop):
        return self.env["account.payment"].sudo().search([("distri_driver_stop_id", "=", stop.id)])

    def _snapshot(self, order, stop):
        """Everything a second save must leave as it was."""
        self.env.flush_all()
        self.env.invalidate_all()
        stop = stop.sudo()
        invoice = order.sudo().invoice_ids
        live = stop._distri_driver_cash_payment()
        promise = self.env["distri.promised.transfer"].sudo().search([("stop_id", "=", stop.id)])
        return {
            "stop": (stop.state, stop.cash_amount, stop.transfer, stop.transfer_amount,
                     stop.receipt_answer, stop.returns_answer, stop.returns_amount,
                     stop.driver_credit_amount, stop.expected_balance, stop.has_receipt_photo,
                     stop.receipt_photo_count),
            "due": stop._distri_v2_due(),
            "returns": sorted((r.uuid, r.order_line_id.id, r.quantity, r.amount)
                              for r in stop.return_ids),
            "cash": [(p.id, p.amount, p.state, p.distri_driver_cash_state) for p in live],
            "payments_ever": len(self._cash_payments(stop)),
            "residual": invoice.mapped("amount_residual"),
            "credit": self.cliente.credit,
            "short": self._short(stop).mapped("amount"),
            "promise": [(p.kind, p.state, p.amount) for p in promise],
            "charges": sorted(self.env["distri.route.case"].sudo().search(
                [("route_id", "=", stop.route_id.id)]).mapped(lambda c: (c.kind, c.amount, c.state))),
        }

    # ------------------------------------------------------------ returns once

    def test_return_is_taken_off_once_when_the_visit_is_saved_again(self):
        """Gerega · S00672: the return already lowered what the server said
        was due and the phone took it off again."""
        order = self._packed()  # 10 × 1.000 + 5 × 500 = 12.500
        route = self._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        line = self._line(order, self.p1)
        self.assertEqual(self._stop_payload(route)["v2_due"], 12500)
        returns = [{"uuid": _uuid(), "line_id": line.id, "qty": 2, "reason": "Faltante"}]
        self._save(route, self._visit(stop, returns_answer="yes", returns=returns, cash=10500), FIRST)
        self.assertEqual((stop.state, stop.returns_amount, stop._distri_v2_due()),
                         ("paid", 2000, 10500))
        self.assertFalse(self._short(stop))
        before = self._snapshot(order, stop)
        self.assertEqual((before["residual"], len(before["cash"])), ([2000], 1))
        # the order's residual of now is not what this visit had to collect
        self.assertEqual(stop._app_payments()["due"], 0)

        self._reopen(route)
        data = self._stop_payload(route)
        self.assertEqual(data["v2_due"], 12500, "what was due before the visit")
        self.assertEqual(data["visit"]["returns"][0]["uuid"], returns[0]["uuid"])
        self.assertEqual(self._phone_due(data), 10500, "the return counts once on the phone")
        self.assertEqual(self._phone_due(data), stop._distri_v2_due())

        self._save(route, self._resave_payload(data), AGAIN)
        self.assertEqual(self._snapshot(order, stop), before, "saving again changes nothing")
        # and once more: still the same
        self._resave_once_more(route, order, stop, before)

    def _resave_once_more(self, route, order, stop, before):
        data = self._stop_payload(route)
        self._save(route, self._resave_payload(data), "2026-09-27T11:50:00.000Z")
        self.assertEqual(self._snapshot(order, stop), before)

    def test_credit_note_replaced_by_a_return_keeps_the_cash(self):
        """What the driver did on route 193: the first visit had a credit
        note «a confirmar»; reopened, he replaced it by the return of the
        product. What he collected does not change."""
        order = self._packed()
        route = self._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        line = self._line(order, self.p1)
        payload = self._visit(stop, cash=10500, credits=[self._nc("otro", amount=2000, note="Faltante")])
        self._save(route, payload, FIRST)
        self.assertEqual((stop.driver_credit_amount, stop._distri_v2_due()), (2000, 10500))
        self._reopen(route)
        data = self._stop_payload(route)
        self.assertEqual((data["v2_due"], self._phone_due(data)), (12500, 10500))
        # on the phone: the credit note out, the return in; «Le toca pagar» is the same
        again = self._resave_payload(data)
        again.update(returns_answer="yes", credits=[], returns=[
            {"uuid": _uuid(), "line_id": line.id, "qty": 2, "reason": "Faltante"}])
        self.assertEqual(self._phone_due(data, again), 10500)
        self._save(route, again, AGAIN)
        self.assertEqual((stop.state, stop.cash_amount, stop.returns_amount, stop.driver_credit_amount,
                          stop._distri_v2_due()), ("paid", 10500, 2000, 0, 10500))
        self.assertFalse(self._short(stop), "no charge: he collected what was due")
        live = stop._distri_driver_cash_payment()
        self.assertEqual((len(live), live.amount, len(self._cash_payments(stop))), (1, 10500, 1),
                         "the same «a rendir» payment, never a second one")
        data = self._stop_payload(route)
        self.assertEqual((data["v2_due"], self._phone_due(data)), (12500, 10500))

    # ------------------------------------------------------------ the transfer stays

    def test_credited_transfer_survives_the_second_save(self):
        """Daiana · S00638: cash plus a transfer with its photo, credited
        the same day. Saved again after the reopening, the transfer was gone
        and its amount was charged to the driver."""
        order = self._packed()
        route = self._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        line = self._line(order, self.p1)
        returns = [{"uuid": _uuid(), "line_id": line.id, "qty": 2, "reason": "No era lo pedido"}]
        visit = self._visit(stop, returns_answer="yes", returns=returns, cash=4000, transfer="yes",
                            transfer_amount=6500, receipt_answer="photo")
        self._save(route, visit, FIRST)
        res = self._sync([self._event(route, "receipt", {
            "photo_uuid": _uuid(), "stop_id": stop.id, "visit_uuid": visit["visit_uuid"],
            "transfer_amount": 6500, "photo": photo_url(_png((10, 103, 200)))},
            captured="2026-09-26T15:00:01.000Z")])
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertTrue(stop.has_receipt_photo)
        # administración credits the transfer: the order has nothing left to pay
        invoice = order.sudo().invoice_ids
        bank = self.env["account.journal"].sudo().search(
            [("type", "=", "bank"), ("company_id", "=", self.env.company.id)], limit=1)
        self.env["account.payment.register"].sudo().with_context(
            active_model="account.move", active_ids=invoice.ids).create({
                "journal_id": bank.id, "amount": 6500}).action_create_payments()
        before = self._snapshot(order, stop)
        self.assertEqual(before["residual"], [2000], "only the return «informada» is left")
        self.assertFalse(before["short"])

        self._reopen(route)
        data = self._stop_payload(route)
        self.assertEqual(data["v2_due"], 12500)
        self.assertEqual(self._phone_due(data), 10500,
                         "not 0: the visit's own cash and transfer are not taken off what it had "
                         "to collect")
        visit_again = data["visit"]
        self.assertEqual((visit_again["cash"], visit_again["transfer"], visit_again["transfer_amount"],
                          visit_again["receipt_answer"], visit_again["receipt_photo"]),
                         (4000, "yes", 6500, "photo", True))
        # what the phone marks as the way of paying (app5.js modeOf): not «Parcial»
        self.assertGreaterEqual(visit_again["cash"] + visit_again["transfer_amount"] + 1,
                                self._phone_due(data))

        self._save(route, self._resave_payload(data), AGAIN)
        after = self._snapshot(order, stop)
        self.assertEqual(after, before, "the transfer, its photo and the cash are still there")
        self.assertEqual(after["stop"][2:5], ("yes", 6500, "photo"))
        self.assertFalse(self._short(stop), "no false charge to the driver")

    # ------------------------------------------------------------ nothing else moves

    def test_a_visit_never_saved_gets_the_same_due_as_before(self):
        order = self._packed()
        invoice = order.sudo().invoice_ids
        bank = self.env["account.journal"].sudo().search(
            [("type", "=", "bank"), ("company_id", "=", self.env.company.id)], limit=1)
        self.env["account.payment.register"].sudo().with_context(
            active_model="account.move", active_ids=invoice.ids).create({
                "journal_id": bank.id, "amount": 2500}).action_create_payments()
        route = self._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        data = self._stop_payload(route)
        # pending: the residual of now, as 129.102
        self.assertEqual((data["v2_due"], data["payments_due"], stop.v2_due_at_download),
                         (10000, 10000, 10000))
        self.assertIsNone(data["visit"])
        # a partial payment is charged from the same base as before
        self._save(route, self._visit(stop, cash=9000), FIRST)
        self.assertEqual(self._short(stop).amount, -1000)
        data = self._stop_payload(route)
        self.assertEqual((data["v2_due"], self._phone_due(data), stop._distri_v2_due()),
                         (10000, 10000, 10000))
        self.assertEqual(data["payments_due"], 1000, "the informative residual is still the live one")

    def test_visited_without_a_snapshot_falls_back_to_the_order(self):
        """A stop visited before any phone downloaded the route with the
        flag on has no snapshot: the order, as `_distri_v2_due` does."""
        order = self._packed()
        route = super(NcRepartidorCommon, self)._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        self.assertFalse(stop.v2_due_known)
        line = self._line(order, self.p1)
        self._save(route, self._visit(stop, cash=11500, returns_answer="yes", returns=[
            {"uuid": _uuid(), "line_id": line.id, "qty": 1, "reason": "Roto"}]), FIRST)
        data = self._stop_payload(route)
        self.assertFalse(stop.v2_due_known, "a visited stop never gets a snapshot afterwards")
        self.assertEqual((data["v2_due"], self._phone_due(data), stop._distri_v2_due()),
                         (12500, 11500, 11500))

    def test_flag_off_has_no_v2_due(self):
        self.env["ir.config_parameter"].sudo().set_param(PARAM_REPARTO_V2, "0")
        order = self._packed()
        route = super(NcRepartidorCommon, self)._route([order], on_road=True)
        self._save(route, self._visit(route.stop_ids, cash=12500), FIRST)
        self.assertNotIn("v2_due", self._stop_payload(route))

    # ------------------------------------------------------------ app (node)

    def test_app_in_node(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/reparto_v129_103.js"), root],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        money = {"cash": 300, "transfer": "yes", "amount": 500, "receipt": "not_yet",
                 "returns": [[1, 2]], "no_payment": False, "already_paid": False}
        self.assertEqual((out["firstAdd"], out["firstDue"], out["first"]), ("", 800, money))
        # the route downloaded again: the return off once, the same way of paying
        self.assertEqual(out["reopened"], {"due": 800, "card": True, "mixed": True, "short": 0,
                                           "noHint": True})
        self.assertEqual(out["resave"], money, "saved again: the same visit")
        self.assertEqual(out["resaveConfirm"], out["firstConfirm"])
        self.assertTrue(out["sameVisit"])
        # a phone that lost the visit: restored from the server, photo and all
        self.assertEqual(out["restored"], {"due": 800, "photoReady": True})
        self.assertEqual(out["restoredSave"], dict(money, receipt="photo"))
        self.assertTrue(out["restoredSameVisit"])
        # the block changes: the money of the saved visit stays, with a hint
        self.assertEqual(out["secondReturn"], "")
        self.assertEqual(out["afterAdd"], {"due": 700, "cash": 300, "amount": 500, "transfer": "yes",
                                           "over": True})
        self.assertEqual(out["afterDel"], {"due": 1000, "cash": 300, "amount": 500,
                                           "transfer": "yes", "receipt": "photo"})
        # the transfer only goes by the driver's own tap, and the confirmation says it
        self.assertEqual(out["droppedInfo"], {"amount": 500, "receipt": True})
        self.assertIn("OJO: esta visita tenía una transferencia de $ 500 con comprobante",
                      out["dropConfirm"])
        self.assertIn("efectivo $ 300 + transferencia $ 700", out["keptConfirm"])
        self.assertNotIn("OJO", out["keptConfirm"])
        # the witness: with the residual of now (a server before 129.103) nothing was due
        self.assertEqual(out["oldServerDue"], 0)
        # never saved: the amounts follow what is due, as before
        self.assertEqual(out["fresh"]["cash"], [1000, 800, 1000])
        self.assertEqual(out["fresh"]["confirm"], "KIOSCO 801: entregó todo, efectivo $ 1.000.")
        self.assertEqual(out["freshSave"], {"cash": 1000, "transfer": "no", "amount": 0,
                                            "receipt": None, "returns": [], "no_payment": False,
                                            "already_paid": False})
        self.assertTrue(out["paidNeverVisited"])
