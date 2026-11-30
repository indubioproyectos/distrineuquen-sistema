"""19.0.1.129.86 (owner, 30/11): «Editar venta» changes the customer of a
sale (writer key `cliente`). Same voucher and number; the money applied to
it goes where it belongs: another sale's payment back to the old customer,
the sale's own open-box payment moved, the driver's «a rendir» cash made
again, settled money by a «Traspaso entre clientes» entry. Synthetic data
only.
"""
import uuid
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.models.pedido_link import ROUTE_REFRESH_HINT
from odoo.addons.distri_pedido.models.venta_flexible_cliente import EN_RUTA, TRASPASO_CODIGO
from odoo.addons.distri_pedido.tests.test_vf_s4c import VfS4cCommon

TAGS = ("post_install", "-at_install", "distri_v129_86")


class ClienteCommon(VfS4cCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env["res.partner"]
        cls.lista = cls.env["product.pricelist"].create({
            "name": "Mayorista VF 86", "company_id": cls.env.company.id,
            "currency_id": cls.env.company.currency_id.id,
            "item_ids": [Command.create({"applied_on": "0_product_variant",
                                         "product_id": cls.p3.id, "compute_price": "fixed",
                                         "fixed_price": 150.0})]})
        cls.nuevo = Partner.create({
            "name": "Kiosco Nuevo VF", "company_type": "company", "street": "Alem 40",
            "city": "Neuquén", "user_id": cls.cajera.id,
            "property_product_pricelist": cls.lista.id})

    def _huella(self, order):
        return order.sudo()._distri_editar_plan({})["huella"]

    def _cambiar(self, order, partner=None, **cambios):
        return order.with_user(self.editor).distri_editar_venta(
            dict(cambios, cliente=(partner or self.nuevo).id), huella=self._huella(order))

    def _saldos(self):
        self.env.invalidate_all()
        return self.cliente.credit, self.nuevo.credit

    def _dice(self, record, texto):
        return any(texto in (m.body or "") for m in record.message_ids)


@tagged(*TAGS)
class TestClienteVenta(ClienteCommon):

    def test_the_sale_goes_to_the_new_customer_with_its_number(self):
        order = self._packed()
        voucher, picking = order.invoice_ids, order.picking_ids
        order._distri_link_token_ensure()
        order._distri_generate_receipt_code()
        token, code, seller = order.distri_link_token, order.distri_receipt_code, order.user_id
        team, terms, vseller = order.team_id, voucher.invoice_payment_term_id, \
            voucher.invoice_user_id
        number = voucher.name
        precios = order.order_line.mapped("price_unit")
        self.assertEqual(self._saldos(), (12500, 0))
        res = self._cambiar(order)
        self.assertEqual(res, {"ok": True, "cambios": 1})
        self.env.invalidate_all()
        self.assertEqual((order.partner_id, order.partner_invoice_id, order.partner_shipping_id),
                         (self.nuevo,) * 3)
        self.assertEqual((voucher.id, voucher.state, voucher.amount_total, voucher.partner_id),
                         (order.invoice_ids.id, "posted", 12500, self.nuevo))
        self.assertRegex(voucher.name, r"^0001/")
        self.assertEqual(voucher.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable").partner_id, self.nuevo)
        self.assertEqual(self._saldos(), (0, 12500))
        self.assertEqual((order.user_id, order.team_id, voucher.invoice_user_id,
                          voucher.invoice_payment_term_id), (seller, team, vseller, terms),
                         "the seller is the original")
        self.assertEqual((order.distri_link_token, order.distri_receipt_code), (token, code))
        self.assertEqual(picking.partner_id, self.nuevo)
        # the list follows, the prices stay; a product added later takes the list
        self.assertEqual(order.pricelist_id, self.lista)
        self.assertEqual(order.order_line.mapped("price_unit"), precios)
        self.assertEqual(voucher.name, number)
        order.with_user(self.editor).distri_editar_venta(
            {"lineas": [{"product_id": self.p3.id, "cantidad": 2}]})
        self.assertEqual(self._line(order, self.p3).price_unit, 150.0)
        self.assertEqual((voucher.name, self._saldos()), (number, (0, 12800)))
        # the diff on both customers
        linea = "Cliente: Almacen VF S0 → Kiosco Nuevo VF"
        for record in (order, voucher, self.cliente, self.nuevo):
            self.assertTrue(self._dice(record, linea), record)
        # a screen opened before is old
        with self.assertRaisesRegex(UserError, "cambió mientras la editabas"):
            order.with_user(self.editor).distri_editar_venta(
                {"cliente": self.cliente.id}, huella="0" * 20)

    def test_refusals_change_nothing(self):
        order = self._packed()
        Partner = self.env["res.partner"]
        generico = Partner.create({"name": "Pedidos web VF 86", "distri_generic_partner": True})
        archivado = Partner.create({"name": "Cerrado VF 86", "active": False})
        contacto = Partner.create({"name": "Encargado VF 86", "parent_id": self.cliente.id})
        before = self._state(order)
        for partner, error in ((self.cliente, "ya es de"), (contacto, "ya es de"),
                               (generico, "genérico"), (archivado, "archivado")):
            with self.assertRaisesRegex(UserError, error):
                self._cambiar(order, partner)
        with self.assertRaisesRegex(UserError, "no existe"):
            order.with_user(self.editor).distri_editar_venta({"cliente": 999999999})
        with self.assertRaisesRegex(UserError, "Lo cobrado no se cambia junto"):
            self._cambiar(order, cobrado=5000)
        with self.assertRaisesRegex(UserError, "Solo quienes están en"):
            order.with_user(self.cajera).distri_editar_venta({"cliente": self.nuevo.id})
        # another customer's address goes with that customer only
        local = Partner.create({"name": "Local VF 86", "parent_id": self.cliente.id,
                                "type": "delivery"})
        with self.assertRaisesRegex(UserError, "otro cliente"):
            self._cambiar(order, entrega=local.id)
        self.assertEqual(self._state(order), before)
        self.assertEqual(self._saldos(), (12500, 0))

    def test_a_posting_failure_rolls_everything_back(self):
        order, payment, _caja = self._counter()
        # the tracking of the payment's application is written now, not later
        self.env.flush_all()
        self.env.cr.precommit.run()
        before = self._state(order)
        Move = type(self.env["account.move"])
        with patch.object(Move, "action_post", side_effect=UserError("ARCA no responde")), \
                self.assertRaisesRegex(UserError, "ARCA no responde"):
            self._cambiar(order)
        self.assertEqual(self._state(order), before)
        self.assertEqual((order.partner_id, order.invoice_ids.partner_id, payment.partner_id),
                         (self.cliente,) * 3)
        self.assertEqual(self._saldos(), (0, 0))

    def test_a_route_on_the_road_is_told_before_and_after(self):
        order = self._packed()
        route = self._route([order], on_road=True)
        aviso = EN_RUTA % route.driver_id.name
        previa = order.with_user(self.editor).distri_editar_cliente_previa(self.nuevo.id)
        self.assertEqual(previa["motivos"], [])
        self.assertIn(aviso, previa["avisos"])
        self.assertIn("avisale al repartidor que actualice la ruta", aviso)
        res = self._cambiar(order)
        self.assertIn(aviso, res["avisos"])
        self.assertIn(ROUTE_REFRESH_HINT, res["avisos"])
        self.env.invalidate_all()
        stop = route.stop_ids
        self.assertEqual((stop.route_id, stop.state, stop.partner_id),
                         (route, "pending", self.nuevo), "the stop stays and shows the customer")
        self.assertTrue(self._dice(order, aviso))
        self.assertEqual(order.with_user(self.editor).distri_editar_cliente_previa(
            self.nuevo.id)["motivos"][0][:13], "La venta ya e")

    def test_a_sale_with_a_return_is_refused(self):
        order = self._packed()
        l1 = self._line(order, self.p1)
        route = self._visited(order, cash=10500, returns_answer="yes", returns=[
            {"uuid": str(uuid.uuid4()), "line_id": l1.id, "qty": 2, "reason": "Vencido"}])
        route.return_ids.action_received()
        before = self._state(order)
        with self.assertRaisesRegex(UserError, "devolución o una nota de crédito"):
            self._cambiar(order)
        self.assertEqual(self._state(order), before)


@tagged(*TAGS)
class TestClientePlata(ClienteCommon):

    def test_the_open_box_payment_of_the_sale_moves_with_it(self):
        order, payment, _caja = self._counter()
        cash, name, voucher = self._cash(order, payment), payment.name, order.invoice_ids
        res = self._cambiar(order)
        self.env.invalidate_all()
        self.assertEqual((payment.name, payment.state in ("in_process", "paid"),
                          payment.partner_id), (name, True, self.nuevo))
        self.assertEqual(self._movement(payment).partner_id, self.nuevo)
        self.assertEqual(self._cash(order, payment), cash, "box and visit totals stay")
        self.assertEqual(voucher.amount_residual, 0)
        self.assertEqual(self._applied(order), [(payment.move_id.name, 12500)])
        self.assertEqual(self._saldos(), (0, 0))
        self.assertTrue(any(name in aviso and "pasó a Kiosco Nuevo VF" in aviso
                            for aviso in res["avisos"]))

    def test_another_sales_payment_goes_back_to_the_old_customer(self):
        older, order = self._packed(), self._packed()
        pago = self._pago(20000)
        # 129.87 (owner): only a payment of another sale goes back
        pago.distri_sale_order_id = older
        pago._distri_aplicar(self.cliente)
        self.assertEqual(self._owed(older, order), [0, 5000])
        res = self._cambiar(order)
        self.assertEqual(self._owed(older, order), [0, 12500])
        self.assertEqual(self._saldos(), (-7500, 12500), "the old customer keeps his credit")
        self.assertEqual(pago.partner_id, self.cliente)
        self.assertTrue(any("queda en la cuenta de Almacen VF S0" in a for a in res["avisos"]))

    def test_the_drivers_cash_is_made_again_for_the_new_customer(self):
        order = self._packed()
        route = self._visited(order, cash=12500)
        viejo = order._distri_editar_pagos()
        self.assertEqual(viejo.distri_driver_cash_state, "a_rendir")
        self._cambiar(order)
        self.env.invalidate_all()
        nuevo = route.stop_ids._distri_driver_cash_payment()
        self.assertEqual(viejo.state, "canceled")
        self.assertEqual((nuevo.partner_id, nuevo.amount, nuevo.distri_driver_cash_state),
                         (self.nuevo, 12500, "a_rendir"))
        self.assertEqual((order.invoice_ids.amount_residual, self._saldos()), (0, (0, 0)))
        self.assertEqual(route.stop_ids.partner_id, self.nuevo)
        self._settle(route, 12500)
        self.assertEqual(nuevo.distri_driver_cash_state, "verificado")

    def test_settled_money_moves_by_a_traspaso_entry(self):
        order, payment = self._paid()
        box = order.distri_stop_ids.route_id.sudo()
        totals = (box.state, box.cash_collected, box.cash_expected, box.payment_ids)
        entry = (payment.partner_id, payment.amount, payment.move_id.name,
                 payment.move_id.state)
        res = self._cambiar(order)
        self.env.invalidate_all()
        self.assertEqual((payment.partner_id, payment.amount, payment.move_id.name,
                          payment.move_id.state), entry, "the settled payment is not touched")
        self.assertEqual((box.state, box.cash_collected, box.cash_expected, box.payment_ids),
                         totals)
        traspaso = self.env["account.move"].sudo().search(
            [("journal_id.code", "=", TRASPASO_CODIGO), ("ref", "ilike", order.name)])
        self.assertEqual((len(traspaso), traspaso.state, traspaso.journal_id.type,
                          traspaso.amount_total), (1, "posted", "general", 12500))
        self.assertEqual(order.invoice_ids.amount_residual, 0)
        self.assertEqual(self._applied(order), [(traspaso.name, 12500)])
        self.assertEqual(self._saldos(), (0, 0))
        self.assertTrue(any("traspaso entre clientes" in a for a in res["avisos"]))
        # and back: the money that moved goes back with it
        self._cambiar(order, self.cliente)
        self.assertEqual((order.invoice_ids.amount_residual, self._saldos()), (0, (0, 0)))
        self.assertEqual(self.env["account.move"].sudo().search_count(
            [("journal_id.code", "=", TRASPASO_CODIGO), ("ref", "ilike", order.name)]), 2)
