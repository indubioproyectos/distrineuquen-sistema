"""venta-flexible S1a (19.0.1.129.61): the flag, the editing group and the
real date of a «Ya entregado» sale (openspec/changes/venta-flexible:
sale-single-writer R1, sale-backdating R1, R2, R4,
voucher-numbering-and-wording R1). Synthetic data only.

The flag name is written here on purpose: it is the public name of the
specs, not something the tests should follow if the code renames it.
"""
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytz

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.distri_pedido.models.nueva_venta import AR_TZ, MEDIODIA
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_vf_s0_core import VfS0Common

FLAG = "distri_pedido.venta_flexible"
GRUPO = "distri_pedido.grupo_venta_edicion_total"
MOTIVO = "Ya entregado: lo llevó el cliente"


class VfS1aCommon(VfS0Common):

    def setUp(self):
        super().setUp()
        self.hoy = today_ar()

    def _flag(self, value="1"):
        self.env["ir.config_parameter"].sudo().set_param(FLAG, value)

    def _quotation(self):
        """A quotation of 12.500, as «Nueva venta» leaves it for its exits."""
        return self.env["sale.order"].create({
            "partner_id": self.cliente.id, "pricelist_id": self.pricelist.id,
            "order_line": [Command.create({
                "product_id": product.id, "product_uom_qty": qty, "price_unit": price,
                "tax_ids": [Command.clear()]})
                for product, qty, price in ((self.p1, 10, 1000.0), (self.p2, 5, 500.0))]})

    def _entregado(self, dia):
        order = self._quotation()
        self.assertIs(order._distri_nueva_venta_ya_entregado(dia and str(dia), MOTIVO), True)
        self.assertEqual(order.invoice_ids.state, "posted")
        self.assertEqual(order.picking_ids.state, "done")
        return order

    def _history_last(self, year):
        """The last number of the Odoo Online history for that year's series
        (a production clone has it; an empty database gives 0)."""
        self.env.cr.execute(
            "SELECT comprobante FROM distri_cuenta_movimiento WHERE comprobante LIKE %s",
            ["0001/%s/%%" % year])
        return max([int(name.rsplit("/", 1)[1]) for (name,) in self.env.cr.fetchall()
                    if name.rsplit("/", 1)[1].isdigit()] or [0])

    def _history(self, year, number, **vals):
        return self.env["distri.cuenta.movimiento"].create(dict({
            "partner_id": self.cliente.id, "fecha": date(year, 6, 1), "tipo": "factura",
            "comprobante": "0001/%s/%05d" % (year, number), "debe": 100.0}, **vals))

    def _noon(self, dia):
        return AR_TZ.localize(datetime.combine(dia, MEDIODIA)).astimezone(
            pytz.utc).replace(tzinfo=None)

    def _stock_dates(self, order):
        """Every date of the remito and of its stock movements."""
        picking = order.picking_ids
        self.assertEqual(len(picking.move_ids), 2)
        self.assertEqual(len(picking.move_line_ids), 2)
        return set(picking.mapped("date_done") + picking.move_ids.mapped("date")
                   + picking.move_line_ids.mapped("date"))

    def _refused(self, order, dia, error):
        """The exit is refused and, once its caller rolls back (the screen
        runs it inside a savepoint), nothing of the sale exists."""
        on_hand = self._on_hand(self.p1)
        with self.assertRaisesRegex(UserError, error), self.env.cr.savepoint():
            order._distri_nueva_venta_ya_entregado(dia and str(dia), MOTIVO)
        self.assertEqual(self._on_hand(self.p1), on_hand, "no stock moved")
        self.assertEqual(order.state, "draft")
        self.assertEqual(len(order.order_line), 2, "the quotation itself is there")
        self.assertEqual(len(order.invoice_ids), 0, "no voucher")
        self.assertEqual(len(order.picking_ids), 0, "no remito")
        self.assertEqual(order.distri_entregado_fuera, False)


@tagged("post_install", "-at_install", "distri_vf_s1a")
class TestVfS1aFlag(VfS1aCommon):
    """Task 1.1: flag and permission (SSW R1.1-R1.3)."""

    def test_flag_defaults_off(self):
        from odoo.addons.distri_pedido.models.venta_flexible import (
            PARAM_VENTA_FLEXIBLE, venta_flexible_on)
        self.assertEqual(PARAM_VENTA_FLEXIBLE, FLAG)
        self._flag(False)  # no parameter at all, as a database that never had it
        self.assertIs(venta_flexible_on(self.env), False)
        for value, expected in (("1", True), ("0", False), ("true", True), ("", False)):
            self._flag(value)
            self.assertIs(venta_flexible_on(self.env), expected, value)

    def test_only_members_of_the_editing_group_pass(self):
        from odoo.addons.distri_pedido.models.venta_flexible import puede_editar_ventas
        grupo = self.env.ref(GRUPO)
        editor = new_test_user(
            self.env, login="editor_vf_s1a", name="Editor VF S1a",
            groups="base.group_user,distri_pedido.grupo_administracion," + GRUPO)
        sistemas = new_test_user(
            self.env, login="sistemas_vf_s1a", name="Sistemas VF S1a",
            groups="base.group_user,base.group_system,distri_pedido.grupo_gerencia")
        self.assertIs(puede_editar_ventas(editor), False, "flag OFF: nobody")
        self._flag()
        self.assertIs(puede_editar_ventas(editor), True)
        # gerencia, administración, cashier, Settings and the superuser's own
        # user: none of them is the editing group
        for user in (sistemas, self.manager, self.cajera, self.env.ref("base.user_root")):
            self.assertNotIn(grupo, user.all_group_ids, user.login)
            self.assertIs(puede_editar_ventas(user), False, user.login)
        # no group implies it, so no role hands it out
        self.assertEqual(self.env["res.groups"].search([("implied_ids", "in", grupo.ids)]).ids, [])
        self.assertEqual(self.env["res.groups"].search(
            [("all_implied_ids", "in", grupo.ids)]), grupo, "only itself")
        # explicit membership is what grants it
        sistemas.group_ids = [Command.link(grupo.id)]
        self.assertIs(puede_editar_ventas(sistemas), True)
        self._flag("0")
        self.assertIs(puede_editar_ventas(sistemas), False)


@tagged("post_install", "-at_install", "distri_vf_s1a")
class TestVfS1aFecha(VfS1aCommon):
    """Tasks 1.2-1.4: the sale date of «Ya entregado» (BKD R1, R2, R4)."""

    def test_past_date_dates_voucher_remito_and_stock_moves(self):
        """BKD S1."""
        self._flag()
        dia = self.hoy - timedelta(days=2)
        order = self._entregado(dia)
        voucher = order.invoice_ids
        self.assertEqual((voucher.invoice_date, voucher.date), (dia, dia))
        self.assertEqual(self._stock_dates(order), {self._noon(dia)})
        self.assertEqual(order.distri_entregado_fuera_fecha, dia)
        self.assertEqual(voucher.amount_total, 12500)
        self.assertEqual(self._on_hand(self.p1), 90)

    def test_no_date_is_today(self):
        """BKD S2."""
        self._flag()
        before = fields.Datetime.now()
        order = self._entregado(False)
        voucher = order.invoice_ids
        self.assertEqual((voucher.invoice_date, voucher.date), (self.hoy, self.hoy))
        self.assertEqual(order.distri_entregado_fuera_fecha, self.hoy)
        dates = self._stock_dates(order)
        self.assertGreaterEqual(min(dates), before, "the moment it was loaded, not noon")

    def test_future_date_is_refused_and_nothing_is_created(self):
        """BKD S4."""
        self._flag()
        self._refused(self._quotation(), self.hoy + timedelta(days=1), "posterior a hoy")

    def test_failure_on_one_document_creates_nothing(self):
        """BKD S6, R2.4: the remito, then the voucher, fails to take the date."""
        self._flag()
        dia = self.hoy - timedelta(days=2)
        Order = type(self.env["sale.order"])
        Move = type(self.env["account.move"])

        def falla(*_args, **_kwargs):
            raise UserError("no toma la fecha")

        order = self._quotation()
        with patch.object(Order, "_distri_fechar_remito", falla):
            self._refused(order, dia, "no toma la fecha")
        with patch.object(Move, "action_post", falla):
            self._refused(order, dia, "No salió la factura: no toma la fecha")
        # the same quotation, with nothing failing, is loaded whole
        order._distri_nueva_venta_ya_entregado(str(dia), MOTIVO)
        self.assertEqual(order.invoice_ids.invoice_date, dia)
        self.assertEqual(self._stock_dates(order), {self._noon(dia)})

    # ------------------------------------------------------------ 1.2a: numbering

    def test_flag_on_takes_the_next_number_as_flag_off(self):
        """VNW R1.1, S1."""
        year = self.hoy.year
        self._flag("0")
        self.assertEqual(self._packed().invoice_ids.name, "0001/%s/08469" % year)
        self._flag()
        self.assertEqual(self._packed().invoice_ids.name, "0001/%s/08470" % year)
        self.assertEqual(self._entregado(self.hoy).invoice_ids.name, "0001/%s/08471" % year)
        backdated = self._entregado(self.hoy - timedelta(days=2)).invoice_ids
        self.assertEqual(backdated.name, "0001/%s/08472" % year,
                         "the next number of its year, not in date order (BKD R2.3)")
        self._flag("0")
        self.assertEqual(self._packed().invoice_ids.name, "0001/%s/08473" % year)

    def test_sale_of_last_year_is_numbered_in_that_years_series(self):
        """BKD S5, R2.2; VNW S2."""
        self._flag()
        year = self.hoy.year
        dia = date(year - 1, 12, 29)
        self.assertEqual(self._packed().invoice_ids.name, "0001/%s/08469" % year)
        first = self._entregado(dia)
        voucher = first.invoice_ids
        last = self._history_last(year - 1)  # task 1.8: after the Online history
        self.assertEqual((voucher.name, voucher.invoice_date, voucher.date),
                         ("0001/%s/%05d" % (year - 1, last + 1), dia, dia))
        self.assertEqual(self._stock_dates(first), {self._noon(dia)})
        second = self._entregado(date(year - 1, 12, 30)).invoice_ids
        self.assertEqual(second.name, "0001/%s/%05d" % (year - 1, last + 2))
        self.assertEqual(self._packed().invoice_ids.name, "0001/%s/08470" % year,
                         "this year's series goes on where it was")
        names = self.env["account.move"].search(
            [("journal_id", "=", self.diario.id), ("name", "!=", "/")]).mapped("name")
        self.assertEqual(len(names), 4)
        self.assertEqual(len(set(names)), 4, "no duplicate name")

    def test_sale_of_a_past_year_starts_after_the_online_history(self):
        """Task 1.8 (verify W1): the Online history holds that year's series;
        a lab voucher of that year never takes one of its numbers."""
        self._flag()
        year = self.hoy.year
        last = self._history_last(year - 1) + 4521
        self._history(year - 1, last)
        self._history(year - 1, last - 7)
        self._history(year - 1, last + 30, tipo="pago", active=False)  # archived counts too
        self._history(year, 9100)  # this year's series follows its parameter, as before
        first = self._entregado(date(year - 1, 12, 29)).invoice_ids
        self.assertEqual(first.name, "0001/%s/%05d" % (year - 1, last + 31))
        second = self._entregado(date(year - 1, 12, 30)).invoice_ids
        self.assertEqual(second.name, "0001/%s/%05d" % (year - 1, last + 32))
        # the lab series is above the floor: a history row below it changes nothing
        self._history(year - 1, last + 31)
        third = self._entregado(date(year - 1, 12, 30)).invoice_ids
        self.assertEqual(third.name, "0001/%s/%05d" % (year - 1, last + 33))
        self.assertEqual(self._packed().invoice_ids.name, "0001/%s/08469" % year)
        self.assertEqual(self._entregado(self.hoy).invoice_ids.name, "0001/%s/08470" % year)

    def test_due_date_of_a_backdated_sale(self):
        """Task 1.9 (verify W2): with no payment term the voucher is due on
        the day of the sale; with one, the term counts from that day."""
        self._flag()
        dia = self.hoy - timedelta(days=10)
        self.assertFalse(self.cliente.property_payment_term_id)
        voucher = self._entregado(dia).invoice_ids
        self.assertFalse(voucher.invoice_payment_term_id)
        self.assertEqual((voucher.invoice_date, voucher.invoice_date_due), (dia, dia))
        self.assertEqual(voucher.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable").date_maturity, dia)
        today = self._entregado(False).invoice_ids
        self.assertEqual(today.invoice_date_due, self.hoy)
        self.cliente.property_payment_term_id = self.env["account.payment.term"].create({
            "name": "15 días VF", "line_ids": [Command.create({
                "value": "percent", "value_amount": 100.0, "nb_days": 15})]})
        with_term = self._entregado(dia).invoice_ids
        self.assertEqual(with_term.invoice_date_due, dia + timedelta(days=15))
        self._flag("0")
        off = self._entregado(dia)
        self.assertEqual(off.invoice_ids.invoice_date_due, self.hoy + timedelta(days=15))

    def test_plain_packing_ignores_a_forged_sale_date(self):
        """Verify suggestion 1: the day of the sale is no context key, so a
        caller of the packing cannot backdate a voucher."""
        self._flag()
        order = self.env["sale.order"].create({
            "partner_id": self.cliente.id, "pricelist_id": self.pricelist.id,
            "order_line": [Command.create({
                "product_id": self.p1.id, "product_uom_qty": 1, "price_unit": 1000.0,
                "tax_ids": [Command.clear()]})]})
        order.action_confirm()
        forged = order.with_context(
            distri_fecha_de_venta="2020-01-01", fecha="2020-01-01", fecha_de_venta="2020-01-01")
        self.assertEqual(forged.distri_tomar(), "")
        self.assertEqual(forged.distri_terminar(1), "")
        voucher = order.invoice_ids
        self.assertEqual((voucher.state, voucher.invoice_date, voucher.date),
                         ("posted", self.hoy, self.hoy))
        self.assertEqual(voucher.name[:10], "0001/%s/" % self.hoy.year)

    # ------------------------------------------------------------ 1.3: cash

    def test_cash_of_a_backdated_sale_is_dated_today_in_the_open_box(self):
        """BKD S8, R4.1."""
        self._flag()
        caja = self.env["distri.caja"].with_user(self.cajera).open_session("0").sudo()
        dia = self.hoy - timedelta(days=2)
        voucher = self._entregado(dia).invoice_ids
        collection = self.env["distri.cash.collection"].with_user(self.cajera).cash_register(
            self.cliente.id, 12500, invoice_id=voucher.id).sudo()
        payment, box = collection.payment_id, collection.route_id
        self.assertEqual((payment.date, payment.amount), (self.hoy, 12500))
        self.assertEqual((box.kind, box.driver_id, box.date), ("depot", self.cajera, self.hoy))
        self.assertEqual(voucher.invoice_date, dia, "the sale date does not move with the cash")
        self.assertIn(voucher.payment_state, ("paid", "in_payment"))
        caja._sync_own_collections()
        movement = caja.movement_ids.filtered(lambda m: m.payment_id == payment)
        self.assertEqual((movement.kind, movement.amount), ("cobro", 12500))

    # ------------------------------------------------------------ 1.4: flag OFF

    def test_flag_off_is_129_60(self):
        """BKD S3, R1.3: the voucher is of today, only the remito takes the
        day; a day is mandatory."""
        self._flag("0")
        dia = self.hoy - timedelta(days=2)
        order = self._entregado(dia)
        voucher = order.invoice_ids
        self.assertEqual((voucher.invoice_date, voucher.date), (self.hoy, self.hoy))
        self.assertEqual(self._stock_dates(order), {self._noon(dia)})
        self.assertEqual(order.distri_entregado_fuera_fecha, dia)
        last_year = self._entregado(date(self.hoy.year - 1, 12, 29)).invoice_ids
        self.assertEqual((last_year.invoice_date, last_year.name[:10]),
                         (self.hoy, "0001/%s/" % self.hoy.year))
        self._refused(self._quotation(), False, "Poné el día en que se entregó")
