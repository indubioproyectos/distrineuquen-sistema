"""19.0.1.129.85 (owner, 30/11): «Editar venta» changes where the sale is
delivered (S00595). The writer key `entrega`: the customer itself or one of
its addresses; the order takes the commercial partner as its customer, the
remito and the voucher take the address in place (same number, no reset, no
stock move) and the balance does not move. Synthetic data only.
"""
import re

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.models.pedido_link import ROUTE_REFRESH_HINT
from odoo.addons.distri_pedido.tests.test_vf_su import VfSuCommon
from odoo.addons.distri_pedido.tests.test_vf_su2 import VfSu2Case

TAGS = ("post_install", "-at_install", "distri_v129_85")


class EntregaCommon(VfSuCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env["res.partner"]
        cls.otro = Partner.create({"name": "Kiosco Otro VF", "company_type": "company",
                                   "street": "Sarmiento 5", "city": "Neuquén"})
        cls.otro_local = Partner.create({
            "name": "Local del otro VF", "parent_id": cls.otro.id, "type": "delivery",
            "street": "Sarmiento 7", "city": "Neuquén"})

    def _direcciones(self):
        """The customer's addresses, made after its orders: an order made
        later would take the first delivery address by default (core)."""
        Partner = self.env["res.partner"]
        self.sucursal = Partner.create({
            "name": "Sucursal Centro VF", "parent_id": self.cliente.id, "type": "delivery",
            "street": "Roca 100", "city": "Neuquén"})
        self.plottier = Partner.create({
            "name": "Depósito Plottier VF", "parent_id": self.cliente.id, "type": "other",
            "street": "Ruta 22 km 1230", "city": "Plottier"})
        self.vieja = Partner.create({
            "name": "Local cerrado VF", "parent_id": self.cliente.id, "type": "delivery",
            "street": "Belgrano 9", "city": "Neuquén", "active": False})

    def _huella(self, order):
        return order.sudo()._distri_editar_plan({})["huella"]

    def _entregar(self, order, partner, user=None, huella=None):
        return order.with_user(user or self.editor).distri_editar_venta(
            {"entrega": partner.id}, huella=self._huella(order) if huella is None else huella)

    def _money(self, order):
        """Voucher, its receivable and the customer's balance."""
        self.env.invalidate_all()
        voucher = order.invoice_ids
        receivable = voucher.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable")
        return (voucher.id, voucher.name, voucher.state, voucher.amount_total,
                voucher.amount_residual, voucher.partner_id, receivable.partner_id,
                receivable.mapped("balance"), self.cliente.credit)

    def _moves(self):
        return self.env["stock.move"].search_count([])

    def _ultimo(self, record):
        return record.message_ids.sorted("id")[-1:].body or ""


@tagged(*TAGS)
class TestEntregaEscritor(EntregaCommon):

    def test_the_address_changes_on_order_remito_and_voucher_in_place(self):
        order = self._packed()
        self._direcciones()
        money, moves, picking = self._money(order), self._moves(), order.picking_ids
        on_hand = [self._on_hand(p) for p in (self.p1, self.p2)]
        self.assertEqual((order.partner_shipping_id, picking.partner_id),
                         (self.cliente, self.cliente))
        res = self._entregar(order, self.sucursal)
        self.assertEqual(res, {"ok": True, "cambios": 1})
        self.env.invalidate_all()
        self.assertEqual((order.partner_id, order.partner_shipping_id, order.partner_invoice_id),
                         (self.cliente, self.sucursal, self.cliente))
        self.assertEqual((picking.state, picking.partner_id), ("done", self.sucursal))
        self.assertEqual(set(picking.move_ids.mapped("partner_id")), {self.sucursal})
        self.assertEqual(order.invoice_ids.partner_shipping_id, self.sucursal)
        self.assertEqual(self._money(order), money, "same voucher, number, state and balance")
        self.assertEqual(self._moves(), moves, "no stock move")
        self.assertEqual([self._on_hand(p) for p in (self.p1, self.p2)], on_hand)
        self.assertEqual(order.picking_ids, picking, "no second remito")
        linea = ("Entrega en: Almacen VF S0 · Mitre 1900 · Neuquén → Sucursal Centro VF · "
                 "Roca 100 · Neuquén")
        for record in (order, order.invoice_ids, self.cliente):
            self.assertIn(linea, self._ultimo(record), record)
        # back to the customer itself
        self.assertEqual(self._entregar(order, self.cliente)["cambios"], 1)
        self.assertEqual((order.partner_shipping_id, picking.partner_id),
                         (self.cliente, self.cliente))
        self.assertEqual(self._money(order), money)
        # the same point again changes nothing
        self.assertEqual(self._entregar(order, self.cliente), {"ok": True, "cambios": 0})

    def test_a_contact_as_customer_is_repaired_s00595(self):
        """S00595: the sale ended with the delivery contact as its customer."""
        order = self._packed()
        self._direcciones()
        self._flag("0")
        order.write({"partner_id": self.sucursal.id})
        self._flag()
        self.assertEqual((order.partner_id, order.partner_shipping_id),
                         (self.sucursal, self.sucursal))
        money = self._money(order)
        self.assertEqual(money[5], self.cliente, "the voucher is the customer's")
        wizard = self._open(order)
        self.assertEqual((wizard.partner_id, wizard.entrega_id), (self.cliente, self.sucursal))
        # nothing else changed on the screen: the customer is put right
        self.assertEqual(self._entregar(order, self.sucursal)["cambios"], 1)
        self.env.invalidate_all()
        self.assertEqual((order.partner_id, order.partner_shipping_id, order.partner_invoice_id),
                         (self.cliente, self.sucursal, self.cliente))
        self.assertEqual(self._money(order), money)
        self.assertNotIn("Entrega en:", self._ultimo(order), "the address itself did not change")

    def test_refusals_change_nothing(self):
        order = self._packed()
        self._direcciones()
        before = self._state(order)
        for partner, error in ((self.otro_local, "otro cliente"), (self.otro, "otro cliente"),
                               (self.vieja, "no es un punto de entrega")):
            with self.assertRaisesRegex(UserError, error):
                self._entregar(order, partner)
        with self.assertRaisesRegex(UserError, "no existe"):
            order.with_user(self.editor).distri_editar_venta({"entrega": 999999999})
        with self.assertRaisesRegex(UserError, "El cliente de una venta no se cambia"):
            order.with_user(self.editor).distri_editar_venta({"partner_id": self.otro.id})
        # the cashier is not an editor
        with self.assertRaisesRegex(UserError, "Solo quienes están en"):
            self._entregar(order, self.sucursal, user=self.cajera)
        self.assertEqual(self._state(order), before)
        self.assertEqual(order.partner_shipping_id, self.cliente)
        # a screen opened before the address changed is old
        viejo = self._huella(order)
        self._entregar(order, self.sucursal)
        self.assertNotEqual(self._huella(order), viejo, "the fingerprint has the address")
        with self.assertRaisesRegex(UserError, "cambió mientras la editabas"):
            self._entregar(order, self.plottier, huella=viejo)
        self.assertEqual(order.partner_shipping_id, self.sucursal)

    def test_on_the_drivers_phone_the_route_is_refreshed_and_the_zone_only_told(self):
        order, other = self._packed(), self._packed()
        self._direcciones()
        route = self._route(order)
        stop = order.distri_stop_ids
        self.assertTrue(order._distri_on_driver_phone())
        self.assertEqual(order.distri_zona_id.name, "Neuquén")
        res = self._entregar(order, self.plottier)
        self.assertIn(ROUTE_REFRESH_HINT, res["avisos"])
        self.assertTrue(any("zona Neuquén a Plottier" in aviso for aviso in res["avisos"]))
        self.env.invalidate_all()
        self.assertEqual((stop.route_id, stop.state, stop.shipping_partner_id),
                         (route, "pending", self.plottier), "the stop stays on its route")
        self.assertIn(ROUTE_REFRESH_HINT, self._ultimo(order))
        # not on a phone, same zone: nothing to tell
        self.assertNotIn("avisos", self._entregar(other, self.sucursal))

    def test_the_guard_leaves_the_address_to_the_writer(self):
        order, quote = self._packed(), self._quotation()
        self._direcciones()
        for vals in ({"partner_shipping_id": self.sucursal.id},
                     {"partner_id": self.sucursal.id}, {"partner_id": self.otro.id}):
            with self.assertRaisesRegex(UserError, "Editar venta"):
                order.sudo().write(vals)
        self.assertEqual((order.partner_id, order.partner_shipping_id),
                         (self.cliente, self.cliente))
        # the same values pass; an order with no voucher is not touched
        order.sudo().write({"partner_id": self.cliente.id,
                            "partner_shipping_id": self.cliente.id})
        quote.write({"partner_shipping_id": self.sucursal.id})
        quote.action_confirm()
        quote.write({"partner_shipping_id": self.cliente.id})
        self.assertEqual(quote.partner_shipping_id, self.cliente)
        # the writer passes
        self._entregar(order, self.sucursal)
        self.assertEqual(order.partner_shipping_id, self.sucursal)
        # flag OFF: as before 129.85
        self._flag("0")
        order.sudo().write({"partner_shipping_id": self.cliente.id})
        self.assertEqual(order.partner_shipping_id, self.cliente)

    def test_the_backend_screen_offers_the_customers_addresses(self):
        order = self._packed()
        self._direcciones()
        self.assertEqual(order._distri_entrega_opciones(),
                         self.cliente | self.plottier | self.sucursal)
        wizard = self._open(order)
        self.assertEqual(wizard.entrega_id, self.cliente)
        wizard.entrega_id = self.plottier
        wizard.action_confirmar()
        self.assertEqual(order.partner_shipping_id, self.plottier)
        self.assertEqual(order.invoice_ids.partner_shipping_id, self.plottier)


@tagged(*TAGS)
class TestEntregaKit(EntregaCommon, VfSu2Case):

    def test_the_kit_screen_changes_the_address(self):
        order, payment, _caja = self._counter()
        self._direcciones()
        money = self._money(order)
        self._login(self.duena)
        html = self._get(self._url(order))
        select = re.search(r'<select id="fi-entrega".*?</select>', html, re.S).group(0)
        valores = re.findall(r'<option value="(\d+)"', select)
        self.assertEqual(valores, [str(p.id) for p in order._distri_entrega_opciones()])
        self.assertRegex(select, r'<option value="%s" selected="selected">' % self.cliente.id)
        self.assertIn("Sucursal Centro VF · Roca 100 · Neuquén", select)
        self.assertNotIn("Local del otro", select)
        data = self._fields(html)
        # another customer's address: refused on the screen
        res = self._post(order, data, entrega=str(self.otro_local.id))
        self.assertEqual(res.status_code, 400)
        self.assertIn("otro cliente", res.text)
        self.assertEqual(order.partner_shipping_id, self.cliente)
        # one of hers
        res = self._post(order, data, entrega=str(self.sucursal.id))
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertEqual((order.partner_shipping_id, order.picking_ids.partner_id,
                          order.invoice_ids.partner_shipping_id), (self.sucursal,) * 3)
        self.assertEqual(self._money(order), money)
        self.assertEqual(payment.amount, 12500)
        html = self._get(self._url(order))
        self.assertRegex(html, r'<option value="%s" selected="selected">' % self.sucursal.id)
