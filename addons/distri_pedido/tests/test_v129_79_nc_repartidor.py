"""19.0.1.129.79: «Nota de crédito del repartidor» (models/nota_credito_repartidor.py).

At the visit the driver gives the customer a credit for any concept, with a
mandatory reason (rotura, devolución, error de precio, otro). It travels in
the visit payload of the phone (one uuid per credit note, so an offline visit
sent twice makes it once), stays «A confirmar» and already lowers what the
visit has to collect, so the driver is not short. At the route settlement
(/rendiciones/ruta/<id>) a superior confirms it (posted credit note applied
to the sale's own voucher first; rotura/devolución also go back to stock, a
DEV return) or rejects it with a reason. Run as production: venta-flexible,
caja v2 and reparto v2 on. Synthetic data only.
"""
import json
import os
import re
import shutil
import subprocess
import uuid
from unittest import SkipTest

from odoo import Command
from odoo.exceptions import UserError
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.models.reparto_v2 import PARAM_REPARTO_V2
from odoo.addons.distri_pedido.tests.test_vf_s4c import VfS4cCommon

TAGS = ("post_install", "-at_install", "distri_v129_79")


def _uuid():
    return str(uuid.uuid4())


class NcRepartidorCommon(VfS4cCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.jefa = new_test_user(
            cls.env, login="jefa_v129_79", name="Jefa V12979",
            groups="base.group_user,distri_pedido.grupo_administracion",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAM_REPARTO_V2, "1")
        self.Credit = self.env["distri.route.credit"].sudo()

    def _nc(self, kind="rotura", line=None, qty=1, amount=None, note="", key=None):
        item = {"uuid": key or _uuid(), "kind": kind, "note": note}
        if line:
            item.update(line_id=line.id, qty=qty)
        if amount is not None:
            item["amount"] = amount
        return item

    def _visit_with(self, route, credits, captured="2026-09-26T15:00:00.000Z", visit_uuid=None,
                    **visit):
        payload = self._visit(route.stop_ids, credits=credits, **visit)
        if visit_uuid:
            payload["visit_uuid"] = visit_uuid
        return self._sync([self._event(route, "visit", payload, captured=captured)])[0]

    def _route(self, orders, driver=None, on_road=None):
        """The route as the phone downloads it: what was due is known."""
        route = super()._route(orders, driver=driver, on_road=on_road)
        route.with_user(route.driver_id).sudo()._app_payload()
        self.assertTrue(all(route.stop_ids.mapped("v2_due_known")))
        return route

    def _short(self, stop):
        return self.env["distri.route.case"].sudo().search(
            [("stop_id", "=", stop.id), ("kind", "=", "short"), ("state", "=", "open")])

    def _refunds(self):
        return self.env["account.move"].sudo().search([
            ("move_type", "=", "out_refund"),
            ("partner_id.commercial_partner_id", "=", self.cliente.id)])


@tagged(*TAGS)
class TestV12979NotaCredito(NcRepartidorCommon):

    def test_draft_lowers_what_the_visit_collects(self):
        order = self._packed()  # 10 × 1.000 + 5 × 500
        route = self._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        l1 = self._line(order, self.p1)
        res = self._visit_with(route, [self._nc("rotura", l1, qty=1, note="lata rota")],
                               cash=11500)
        self.assertEqual(res["status"], "ok", res)
        credit = self.Credit.search([("stop_id", "=", stop.id)])
        self.assertEqual((credit.state, credit.kind, credit.quantity, credit.amount),
                         ("draft", "rotura", 1, 1000))
        self.assertEqual(credit.unit_price, 1000)
        # the visit's balance and what it had to collect count the draft
        self.assertEqual(stop.driver_credit_amount, 1000)
        self.assertEqual(stop.expected_balance, 11500)
        self.assertEqual(stop._distri_v2_due(), 11500)
        self.assertFalse(self._short(stop), "paying 11.500 is not short")
        # nothing posted, nothing moved yet
        self.assertFalse(self._refunds())
        self.assertEqual(self._on_hand(self.p1), 90)

    def test_confirm_posts_applies_and_rotura_keeps_stock(self):
        """Owner (30/11/2026): «Rotura» discounts the amount but the broken
        goods never go back to stock (no DEV return)."""
        order = self._packed()
        voucher = order.invoice_ids
        route = self._route([order], on_road=True)
        l1 = self._line(order, self.p1)
        self._visit_with(route, [self._nc("rotura", l1, qty=2, amount=1500, note="2 latas")],
                         cash=11000)
        credit = self.Credit.search([("stop_id", "=", route.stop_ids.id)])
        self.assertEqual(credit.amount, 1500, "editable down from 2 × 1.000")
        # the driver himself never confirms it
        with self.assertRaises(UserError):
            credit.with_user(self.driver)._distri_confirm()
        credit.with_user(self.jefa)._distri_confirm()
        refund = credit.credit_note_id
        self.assertEqual((credit.state, credit.decided_by_id), ("confirmed", self.jefa))
        self.assertEqual((refund.move_type, refund.state, refund.amount_total),
                         ("out_refund", "posted", 1500))
        # applied to its own voucher first: 12.500 - 11.000 cash - 1.500
        self.env.invalidate_all()
        self.assertEqual(voucher.amount_residual, 0)
        self.assertEqual(refund.amount_residual, 0)
        self.assertEqual(voucher.state, "posted", "the guard let the credit note through")
        # a broken can is not stock: no DEV return
        self.assertFalse(credit.return_picking_id)
        self.assertFalse(self.env["stock.picking"].sudo().search([
            ("origin", "ilike", route.name), ("picking_type_code", "=", "incoming")]))
        self.assertEqual(self._on_hand(self.p1), 90)
        # a second confirmation does nothing
        with self.assertRaises(UserError):
            credit.with_user(self.jefa)._distri_confirm()
        # and the route settles
        self._settle(route, 11000)

    def test_price_error_needs_a_note_and_reject_charges_the_driver(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        res = self._visit_with(route, [self._nc("precio", amount=500)], cash=12000)
        self.assertEqual(res["status"], "error")
        self.assertIn("nota", res["error"].lower())
        res = self._visit_with(route, [self._nc("precio", amount=500, note="la gaseosa a 950")],
                               cash=12000)
        self.assertEqual(res["status"], "ok", res)
        credit = self.Credit.search([("stop_id", "=", stop.id)])
        self.assertEqual((credit.kind, credit.amount, credit.product_id),
                         ("precio", 500, self.env["product.product"]))
        self.assertFalse(self._short(stop))
        with self.assertRaises(UserError):
            credit.with_user(self.jefa)._distri_reject("")
        credit.with_user(self.jefa)._distri_reject("No corresponde: el precio estaba bien")
        self.assertEqual(credit.state, "rejected")
        self.assertFalse(credit.credit_note_id)
        self.assertFalse(self._refunds())
        self.assertIn("No corresponde", " ".join(credit.message_ids.mapped("body")))
        self.assertIn("No corresponde", " ".join(route.message_ids.mapped("body")))
        # rejected: the 500 the driver did not collect are his again
        self.assertEqual(stop.expected_balance, 12500)
        self.assertEqual(self._short(stop).amount, -500)

    def test_settle_waits_for_every_draft(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        self._visit_with(route, [self._nc("otro", amount=300, note="bonificación")],
                         cash=12200)
        self._sync([self._event(route, "close", {})])
        route.sudo().write({"cash_counted": 12200, "journal_id": self.cash_journal.id})
        with self.assertRaisesRegex(UserError, "nota de crédito"):
            route.sudo().action_settle()
        self.Credit.search([("route_id", "=", route.id)]).with_user(self.jefa)._distri_confirm()
        route.sudo().action_settle()
        self.assertEqual(route.state, "settled")

    def test_offline_resend_makes_it_once(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        stop = route.stop_ids
        l1 = self._line(order, self.p1)
        key, visit_uuid = _uuid(), _uuid()
        payload = self._visit(stop, credits=[self._nc("devolucion", l1, qty=1, key=key)],
                              cash=11500)
        payload["visit_uuid"] = visit_uuid
        event = self._event(route, "visit", payload)
        res = self._sync([event, event])
        self.assertEqual([r["status"] for r in res], ["ok", "duplicate"])
        # the phone saves the visit again (a new event): the same credit note
        res = self._visit_with(route, [self._nc("devolucion", l1, qty=1, amount=800, key=key)],
                               captured="2026-09-26T15:05:00.000Z", visit_uuid=visit_uuid,
                               cash=11700)
        self.assertEqual(res["status"], "ok", res)
        credit = self.Credit.search([("stop_id", "=", stop.id)])
        self.assertEqual((len(credit), credit.amount), (1, 800))
        # dropped from the visit while «a confirmar»: gone
        self._visit_with(route, [], captured="2026-09-26T15:06:00.000Z", visit_uuid=visit_uuid,
                         cash=12500)
        self.assertFalse(credit.exists())
        # confirmed, it can no longer change from the phone
        self._visit_with(route, [self._nc("devolucion", l1, qty=1, key=key)],
                         captured="2026-09-26T15:07:00.000Z", visit_uuid=visit_uuid, cash=11500)
        credit = self.Credit.search([("stop_id", "=", stop.id)])
        credit.with_user(self.jefa)._distri_confirm()
        res = self._visit_with(route, [], captured="2026-09-26T15:08:00.000Z",
                               visit_uuid=visit_uuid, cash=12500)
        self.assertEqual(res["status"], "error")
        self.assertIn("confirm", res["error"])
        # a visit without the key (an older app) leaves it alone
        payload = self._visit(stop, cash=11500)
        payload["visit_uuid"] = visit_uuid
        res = self._sync([self._event(route, "visit", payload,
                                      captured="2026-09-26T15:09:00.000Z")])
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertEqual(credit.state, "confirmed")

    def test_refusals(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        l1 = self._line(order, self.p1)
        cases = [
            ([self._nc("rotura", l1, qty=1, amount=1001)], "más"),
            ([self._nc("rotura", l1, qty=11)], "más"),
            ([self._nc("rotura")], "producto"),
            ([self._nc("regalo", amount=10, note="x")], "motivo"),
            ([self._nc("otro", amount=0, note="x")], "importe"),
            ([self._nc("otro", amount=99999, note="x")], "más"),
        ]
        for credits, text in cases:
            res = self._visit_with(route, credits, cash=12500)
            self.assertEqual(res["status"], "error", credits)
            self.assertIn(text, res["error"].lower(), res)
        # a product another customer bought
        other = self.env["res.partner"].create({"name": "Otro cliente V12979"})
        foreign = self._order(other, self.p1, qty=3, price=1000)
        res = self._visit_with(route, [self._nc("devolucion", foreign.order_line, qty=1)],
                               cash=12500)
        self.assertEqual(res["status"], "error")
        self.assertFalse(self.Credit.search([("route_id", "=", route.id)]))

    def test_return_of_an_earlier_sale(self):
        earlier = self._packed()
        order = self._packed()
        route = self._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        data = stop.with_user(self.driver)._app_payload()
        old_line = self._line(earlier, self.p2)
        offered = {l["id"]: l for l in data["credit_lines"]}
        self.assertIn(old_line.id, offered)
        self.assertEqual(offered[old_line.id]["unit_price"], 500)
        self.assertEqual(offered[old_line.id]["order"], earlier.name)
        self.assertFalse(set(offered) & set(order.order_line.ids), "today's lines go in «lines»")
        res = self._visit_with(route, [self._nc("devolucion", old_line, qty=2)], cash=11500)
        self.assertEqual(res["status"], "ok", res)
        credit = self.Credit.search([("stop_id", "=", stop.id)])
        self.assertEqual((credit.amount, credit.order_line_id.order_id), (1000, earlier))
        # restored on a phone that lost it
        restored = stop.with_user(self.driver)._app_payload()["visit"]["credits"]
        self.assertEqual([(c["uuid"], c["line_id"], c["qty"], c["amount"], c["state"])
                          for c in restored],
                         [(credit.uuid, old_line.id, 2, 1000, "draft")])
        credit.with_user(self.jefa)._distri_confirm()
        # back to stock against the earlier sale's remito; applied to today's voucher
        self.assertEqual(credit.return_picking_id.state, "done")
        self.assertIn(earlier.name, credit.return_picking_id.origin + " " + " ".join(
            credit.return_picking_id.move_ids.mapped("origin_returned_move_id.picking_id.origin")))
        self.assertEqual(self._on_hand(self.p2), 92)  # 100 - 5 - 5 + 2
        self.env.invalidate_all()
        self.assertEqual((order.invoice_ids.amount_residual, earlier.invoice_ids.amount_residual),
                         (0, 12500))

    def test_one_block_return_and_credits_in_the_same_visit(self):
        """Owner (30/11/2026): one «¿Devolvió algo?» block. A «Devolución» of
        this order's line still travels as the visit's return (the old
        machinery: distri.route.return, the depot's DEV, the settlement);
        «Rotura» and the rest travel as credit notes in the same payload."""
        order = self._packed()  # 10 × 1.000 + 5 × 500
        route = self._route([order], on_road=True)
        stop = route.stop_ids.sudo()
        l1, l2 = self._line(order, self.p1), self._line(order, self.p2)
        ret = {"uuid": _uuid(), "line_id": l2.id, "qty": 2, "reason": "Vencido"}
        res = self._visit_with(route, [self._nc("rotura", l1, qty=1, note="lata rota")],
                               returns_answer="yes", returns=[ret], cash=10500)
        self.assertEqual(res["status"], "ok", res)
        self.assertEqual((stop.returns_amount, stop.driver_credit_amount), (1000, 1000))
        self.assertEqual(stop.return_ids.order_line_id, l2)
        self.assertEqual(stop.expected_balance, 10500)
        self.assertFalse(self._short(stop))
        # only credit notes: «Sí» on the phone, «none» returns on the wire
        other = self._packed()
        route2 = self._route([other], on_road=True)
        res = self._visit_with(route2, [self._nc("precio", amount=500, note="cobró de más")],
                               returns_answer="none", cash=12000)
        self.assertEqual(res["status"], "ok", res)
        stop2 = route2.stop_ids.sudo()
        self.assertEqual((stop2.returns_answer, stop2.driver_credit_amount), ("none", 500))
        self.assertFalse(self._short(stop2))

    def test_not_delivered_drops_drafts(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        visit_uuid = _uuid()
        self._visit_with(route, [self._nc("otro", amount=100, note="x")], visit_uuid=visit_uuid,
                         cash=12400)
        self.assertTrue(self.Credit.search([("route_id", "=", route.id)]))
        payload = self._visit(route.stop_ids, outcome="not_delivered", reason="Cerrado")
        payload["visit_uuid"] = visit_uuid
        res = self._sync([self._event(route, "visit", payload,
                                      captured="2026-09-26T15:10:00.000Z")])
        self.assertEqual(res[0]["status"], "ok", res)
        self.assertFalse(self.Credit.search([("route_id", "=", route.id)]))

    def test_app_in_node(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/reparto_v129_79.js"), root],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertTrue(out["flagOffSame"], "flag off: no credit note anywhere")
        self.assertTrue(all(out["screen"].values()), out["screen"])
        self.assertEqual(out["due"], {"before": 1000, "rotura": 900, "devolucion": 700,
                                      "earlier": 500, "otro": 250})
        self.assertEqual(out["payload"], [
            {"kind": "rotura", "line_id": 1, "qty": 1, "amount": 100, "note": ""},
            {"kind": "devolucion", "line_id": 77, "qty": 1, "amount": 200, "note": "No lo pidió"},
            {"kind": "otro", "line_id": None, "qty": 0, "amount": 250, "note": "bonificación"}])
        # «Devolución» of this order: the old return path (depot DEV, settlement)
        self.assertEqual(out["returns"], {"answer": "yes", "items": [[1, 2, "Vencido"]]})
        self.assertTrue(out["uuids"])
        self.assertEqual(out["cash"], 250)
        self.assertEqual(out["refusals"], ["Elegí el motivo.", "Poné qué pasó (nota).",
                                           "No puede ser más que 1 × $ 100.",
                                           "Poné el motivo de la devolución."])
        self.assertEqual(out["reopen"], {"yes": True, "items": 4, "noClears": 0, "kindOpens": True})
        self.assertEqual(out["onlyCredits"], {"answer": "none", "returns": 0,
                                              "credits": ["precio"], "cash": 900})

@tagged(*TAGS)
class TestV12979Rendicion(NcRepartidorCommon, HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "1")

    def _csrf(self, html):
        match = re.search(r'name="csrf_token" value="([^"]+)"', html)
        self.assertTrue(match, html[:300])
        return match.group(1)

    def test_confirm_and_reject_on_the_settlement_screen(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        l1 = self._line(order, self.p1)
        self._visit_with(route, [self._nc("rotura", l1, qty=1, note="lata rota"),
                                 self._nc("precio", amount=200, note="cobró de más")],
                         cash=11300)
        rotura, precio = self.Credit.search([("route_id", "=", route.id)], order="id")
        self.authenticate(self.jefa.login, self.jefa.login)
        url = "/rendiciones/ruta/%s" % route.id
        html = self.url_open(url).text
        self.assertIn("Notas de crédito del repartidor", html)
        self.assertIn("A confirmar", html)
        self.assertIn("Rotura", html)
        self.assertIn("lata rota", html)
        token = self._csrf(html)
        # without confirmar=1 nothing happens
        res = self.url_open("%s/nota/%s/confirmar" % (url, rotura.id),
                            data={"csrf_token": token}, allow_redirects=False)
        self.assertEqual(rotura.state, "draft")
        res = self.url_open("%s/nota/%s/confirmar" % (url, rotura.id),
                            data={"csrf_token": token, "confirmar": "1"}, allow_redirects=False)
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertEqual(rotura.state, "confirmed")
        res = self.url_open("%s/nota/%s/rechazar" % (url, precio.id),
                            data={"csrf_token": token, "motivo": ""}, allow_redirects=False)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(precio.state, "draft")
        res = self.url_open("%s/nota/%s/rechazar" % (url, precio.id),
                            data={"csrf_token": token, "motivo": "No corresponde"},
                            allow_redirects=False)
        self.assertEqual(res.status_code, 303)
        self.assertEqual(precio.state, "rejected")
        html = self.url_open(url).text
        self.assertIn(rotura.credit_note_id.name, html)
        self.assertIn("Rechazada", html)

    def test_driver_cannot_decide(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        self._visit_with(route, [self._nc("otro", amount=100, note="x")], cash=12400)
        credit = self.Credit.search([("route_id", "=", route.id)])
        self.authenticate(self.driver.login, self.driver.login)
        res = self.url_open("/rendiciones/ruta/%s/nota/%s/confirmar" % (route.id, credit.id),
                            data={"confirmar": "1"}, allow_redirects=False)
        self.assertNotEqual(res.status_code, 200)
        self.assertEqual(credit.state, "draft")


@tagged(*TAGS)
class TestV12979NuevaVentaCorta(NcRepartidorCommon):
    """Owner (30/11/2026): «Nueva venta» is too long. The customer step no
    longer shows «Repetir un pedido anterior» (phone and PC) nor «Quién pide
    y ubicación (opcional)» (phone). Hidden in the UI only: the fields stay
    empty and the sale saves with the same defaults as before."""

    def _template(self, xmlid):
        from lxml import etree
        return etree.fromstring(self.env.ref(xmlid).arch_db.encode())

    def test_customer_step_hides_repeat_and_who_orders(self):
        root = self._template("distri_pedido.nueva_venta_page")
        box = root.xpath("//*[@id='nv-anteriores-box']")
        mas = root.xpath("//*[@id='nv-mas']")
        self.assertTrue(box and mas, "the ids the script uses stay in the page")
        self.assertEqual(box[0].get("hidden"), "hidden")
        self.assertEqual(mas[0].get("hidden"), "hidden")
        self.assertFalse(root.xpath("//*[@id='nv-mas']//*[@required]"), "nothing required inside")

    def test_scripts_keep_the_repeat_hidden(self):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            raise SkipTest("node is not installed")
        root = get_module_path("distri_pedido")
        res = subprocess.run([node, os.path.join(root, "tests/data/venta_v129_35.js"), root],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertTrue(out["nv"]["anterioresHidden"], "a customer with earlier orders")
        # the sale still goes (the WhatsApp answered), the hidden fields empty
        self.assertTrue(out["nv"]["draftClearedAfterSale"])
        with open(os.path.join(root, "static/src/nueva_venta/planilla.js")) as f:
            planilla = f.read()
        body = planilla.split("function pintarAnteriores(lista) {", 1)[1].split("\n  }\n", 1)[0]
        self.assertIn("box.hidden = true;", body, "PC: «Repetir:» never shown")
