"""19.0.1.129.109: older sales are reachable again.

- «Mis ventas» (models/mis_ventas.py): the periods «Mes pasado» (the whole
  previous calendar month, Argentine time) and «Todo» (no date limit); a
  search (`q`) ignores the period, still within the status, the seller
  scoping and LIMIT; the totals are those of what is listed (19.0.1.129.132:
  of every order found, also past LIMIT).
- The customer sheet (/clientes/<id>, controllers/fichas.py): «Ver todas sus
  ventas» (?todas=1) lists more than the last RECENT_ORDERS orders.
- «Pedidos para revisar» (models/revisar.py): an order still not confirmed
  stays in the queue whatever its date (a Saturday one is there on Monday);
  confirmed or cancelled old ones do not come back; the /tablero badge
  counts the same orders as the «Por confirmar» tab.
"""
import re
from datetime import datetime, timedelta

from odoo import Command
from odoo.tests import HttpCase, TransactionCase, freeze_time, new_test_user, tagged

from odoo.addons.distri_pedido.controllers.fichas import RECENT_ORDERS
from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.controllers.revisar import antiguedad
from odoo.addons.distri_pedido.controllers.tablero import pendientes_domain, sin_cliente_domain
from odoo.addons.distri_pedido.models import mis_ventas

from .common_pedido import ensure_company_chart
from .test_v129_18_mis_ventas import NOW, MisVentasDatos


@tagged("post_install", "-at_install", "distri_v129_109")
class TestMisVentasFechas(MisVentasDatos, TransactionCase):

    def test_mes_pasado_is_the_whole_previous_month(self):
        start, end = mis_ventas.rango_periodo("mes_pasado", NOW)
        # 01/10/2026 00:00 to 31/10/2026 23:59:59 in Argentina (UTC-3)
        self.assertEqual(start, datetime(2026, 10, 1, 3, 0))
        self.assertEqual(end, datetime(2026, 11, 1, 2, 59, 59))
        # January: December of the year before
        start, end = mis_ventas.rango_periodo("mes_pasado", datetime(2027, 1, 10, 15, 0))
        self.assertEqual((start, end), (datetime(2026, 12, 1, 3, 0), datetime(2027, 1, 1, 2, 59, 59)))
        data = self.buscar(self.vendedor, periodo="mes_pasado")
        self.assertEqual(data["periodo"], "mes_pasado")
        self.assertEqual(self.names(data), {self.viejo.name})
        self.assertEqual(data["totales"]["importe"], "$ 200")

    def test_todo_has_no_date_limit(self):
        self.assertEqual(mis_ventas.rango_periodo("todo", NOW), (None, None))
        data = self.buscar(self.vendedor, periodo="todo")
        self.assertEqual(self.names(data), {self.hoy.name, self.lunes.name, self.del_mes.name,
                                            self.viejo.name, self.cancelado.name})
        self.assertEqual(data["totales"]["n"], 4, "the cancelled one is not counted")
        self.assertEqual(data["totales"]["importe"], "$ 2.000")
        self.assertFalse(data["todas_fechas"], "no search: the tab «Todo» stays lit")
        # the existing periods and the default are unchanged
        self.assertEqual(mis_ventas.DEFAULT_PERIODO, "semana")
        self.assertEqual([p for p, _label in mis_ventas.PERIODOS],
                         ["hoy", "semana", "mes", "mes_pasado", "todo"])

    def test_search_finds_an_order_older_than_the_period(self):
        data = self.buscar(self.vendedor, periodo="hoy", q=self.viejo.name)
        self.assertEqual(self.names(data), {self.viejo.name})
        self.assertTrue(data["todas_fechas"])
        self.assertEqual(data["periodo"], "hoy", "kept, to go back to it")
        self.assertEqual(data["totales"]["importe"], "$ 200", "totals of what is listed")
        by_customer = self.buscar(self.vendedor, periodo="semana", q="las lilas")
        self.assertEqual(self.names(by_customer),
                         {self.hoy.name, self.del_mes.name, self.viejo.name})
        # the status still applies
        self.assertFalse(self.buscar(self.vendedor, periodo="hoy", q=self.viejo.name,
                                     estado="cancelados")["rows"])
        # the card carries what the search of the server matches
        row = by_customer["rows"][0]
        self.assertIn("las lilas", row["buscar"])

    def test_search_keeps_the_seller_scoping(self):
        viejo_ajeno = self._order(self.otro, self.kiosco, datetime(2026, 9, 2, 13, 0), 800.0)
        for q in (viejo_ajeno.name, "el faro", self.ajeno.name):
            names = self.names(self.buscar(self.vendedor, periodo="hoy", q=q))
            self.assertFalse({viejo_ajeno.name, self.ajeno.name} & names, q)
            # asking for the other seller changes nothing for a seller
            forced = self.buscar(self.vendedor, periodo="todo", q=q, vendedor=self.otro.id)
            self.assertFalse({viejo_ajeno.name, self.ajeno.name} & self.names(forced), q)
        self.assertEqual(self.names(self.buscar(self.otro, periodo="hoy", q=viejo_ajeno.name)),
                         {viejo_ajeno.name})
        # gerencia: every seller, or the picked one only
        self.assertIn(viejo_ajeno.name,
                      self.names(self.buscar(self.gerente, periodo="hoy", q=viejo_ajeno.name)))
        self.assertFalse(self.buscar(self.gerente, periodo="hoy", q=viejo_ajeno.name,
                                     vendedor=self.vendedor.id)["rows"])

    def test_search_still_honours_the_limit(self):
        self.patch(mis_ventas, "LIMIT", 2)
        data = self.buscar(self.vendedor, periodo="hoy", q="MV18")
        self.assertEqual(len(data["rows"]), 2)
        self.assertTrue(data["full"])


@tagged("post_install", "-at_install", "distri_v129_109")
class TestMisVentasFechasPagina(MisVentasDatos, HttpCase):

    def test_page_tabs_and_search_hint(self):
        self.authenticate(self.vendedor.login, self.vendedor.login)
        res = self.url_open("/mis-ventas?periodo=todo")
        self.assertEqual(res.status_code, 200)
        self.assertIn(self.viejo.name, res.text)
        self.assertIn("Mes pasado", res.text)
        self.assertRegex(res.text, r'class="mv-tab on"[^>]*>Todo<')
        self.assertNotIn("data-mv-todas", res.text)
        res = self.url_open("/mis-ventas?periodo=hoy&q=%s" % self.viejo.name)
        self.assertIn(self.viejo.name, res.text)
        self.assertIn("en todas las fechas", res.text)
        self.assertIn("data-mv-todas", res.text)
        # a period tab ends the search; none is lit while searching
        tab = re.search(r'href="(/mis-ventas\?periodo=mes_pasado[^"]*)"', res.text).group(1)
        self.assertNotIn("q=", tab)
        self.assertNotIn('mv-tab on', res.text.split('aria-label="Estado"')[0])
        # never another seller's order
        res = self.url_open("/mis-ventas?periodo=hoy&q=%s" % self.ajeno.name)
        self.assertNotIn('id="mv-%s"' % self.ajeno.id, res.text)
        self.assertIn('id="mv-%s"' % self.viejo.id,
                      self.url_open("/mis-ventas?periodo=hoy&q=%s" % self.viejo.name).text)


@tagged("post_install", "-at_install", "distri_v129_109")
class TestFichaClienteTodas(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_company_chart(cls.env)
        company = cls.env.company
        cls.admin = new_test_user(
            cls.env, login="admin_f109", name="Admin F109",
            groups="base.group_user,distri_pedido.grupo_administracion",
            company_id=company.id, company_ids=[Command.set(company.ids)])
        cls.partner = cls.env["res.partner"].create({"name": "CLIENTE F109", "customer_rank": 1})
        product = cls.env["product.product"].create({"name": "Yerba F109", "type": "consu",
                                                     "list_price": 10.0})
        cls.orders = cls.env["sale.order"]
        for i in range(RECENT_ORDERS + 2):
            order = cls.env["sale.order"].create({
                "partner_id": cls.partner.id,
                "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 1,
                                               "price_unit": 10.0})]})
            order.write({"date_order": datetime(2026, 1, 1) + timedelta(days=i)})
            cls.orders |= order
        cls.env["ir.config_parameter"].sudo().set_param(PARAM_UI_V2, "1")

    def test_ver_todas_sus_ventas(self):
        self.authenticate(self.admin.login, self.admin.login)
        oldest = self.orders[0]
        path = "/clientes/%s" % self.partner.id
        res = self.url_open(path, allow_redirects=False)
        self.assertEqual(res.status_code, 200)
        self.assertNotIn(">%s<" % oldest.name, res.text)
        self.assertIn("Ver todas sus ventas (%s)" % len(self.orders), res.text)
        self.assertIn('href="%s?todas=1"' % path, res.text)
        res = self.url_open(path + "?todas=1", allow_redirects=False)
        self.assertEqual(res.status_code, 200)
        self.assertIn(">%s<" % oldest.name, res.text)
        self.assertIn("Todas sus ventas (%s)" % len(self.orders), res.text)
        self.assertNotIn("data-fi-pedidos-todas", res.text)
        self.assertIn("Ver solo las últimas", res.text)


class RevisarDatos:

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_company_chart(cls.env)
        company = cls.env.company
        cls.admin = new_test_user(
            cls.env, login="admin_rv109", name="Admin RV109",
            groups="base.group_user,distri_pedido.grupo_administracion",
            company_id=company.id, company_ids=[Command.set(company.ids)])
        cls.partner = cls.env["res.partner"].create({"name": "ALMACEN RV109", "customer_rank": 1})
        cls.product = cls.env["product.product"].create({"name": "Yerba RV109", "type": "consu",
                                                         "list_price": 10.0})

    @classmethod
    def _order(cls, when, confirm=False, cancel=False):
        order = cls.env["sale.order"].create({
            "partner_id": cls.partner.id,
            "order_line": [Command.create({"product_id": cls.product.id, "product_uom_qty": 1,
                                           "price_unit": 10.0, "tax_ids": [Command.clear()]})]})
        if confirm:
            order.action_confirm()
        if cancel:
            order.action_cancel()
        # 19.0.1.129.129: confirming writes date_order = now in the ORM cache;
        # whether that write reached the database before the raw UPDATE
        # depended on what action_confirm happened to flush. When it had not,
        # invalidate_recordset() flushed it afterwards and the order came
        # back dated with the real clock (a confirmed «Saturday» order listed
        # as today's). Flush first, then date it, and check it stuck.
        order.flush_recordset()
        cls.env.cr.execute("UPDATE sale_order SET date_order = %s WHERE id = %s", (when, order.id))
        order.invalidate_recordset(["date_order"])
        assert order.date_order == when, "the test date must stick (%s)" % order.date_order
        return order

    def _listed(self, orders):
        return self.env["sale.order"].search([("distri_revisar_en_lista", "=", True),
                                              ("id", "in", orders.ids)])


@tagged("post_install", "-at_install", "distri_v129_109")
class TestRevisarSinVentana(RevisarDatos, TransactionCase):

    def test_saturday_order_is_still_there_on_monday(self):
        # Saturday 05/12/2026 10:00 and Friday 04/12 10:00 in Argentina (UTC-3)
        sabado = self._order(datetime(2026, 12, 5, 13, 0))
        sabado_confirmado = self._order(datetime(2026, 12, 5, 13, 0), confirm=True)
        viernes_cancelado = self._order(datetime(2026, 12, 4, 13, 0), cancel=True)
        mes_pasado = self._order(datetime(2026, 11, 2, 13, 0))
        todos = sabado | sabado_confirmado | viernes_cancelado | mes_pasado
        # Monday 07/12/2026 12:00 in Argentina: Saturday is before yesterday
        with freeze_time("2026-12-07 15:00:00"):
            self.assertEqual(self._listed(todos), sabado | mes_pasado)
            self.assertEqual(todos.filtered("distri_revisar_en_lista"), sabado | mes_pasado,
                             "the compute agrees with the search")
            self.assertEqual(antiguedad(sabado.date_order), "hace 2 días")
            self.assertEqual(antiguedad(datetime(2026, 12, 6, 13, 0)), "", "yesterday")
        # handled: confirming or cancelling takes it off the queue. Confirming
        # dates the order, so confirm on that Monday and look on Wednesday (on
        # the real clock the confirmed order counted as «today's»)
        with freeze_time("2026-12-07 15:00:00"):
            sabado.action_confirm()
            mes_pasado.action_cancel()
        with freeze_time("2026-12-09 15:00:00"):
            self.assertFalse(self._listed(todos))

    def test_badge_counts_what_the_tab_lists(self):
        viejo = self._order(datetime(2026, 10, 10, 13, 0))
        generico = self.env["res.partner"].search([("distri_generic_partner", "=", True)], limit=1)
        if generico:
            viejo.partner_id = generico
        self._order(datetime(2026, 10, 11, 13, 0), confirm=True)
        Order = self.env["sale.order"].sudo()
        listed = Order.search([("distri_revisar_en_lista", "=", True)])
        pendientes = listed.filtered(lambda o: o.distri_revisar_color in ("rojo", "amarillo"))
        self.assertIn(viejo, pendientes)
        self.assertEqual(Order.search_count(pendientes_domain(self.env)), len(pendientes))
        self.assertEqual(Order.search_count(sin_cliente_domain(self.env)),
                         len(pendientes.filtered(lambda o: o.distri_revisar_color == "rojo")))


@tagged("post_install", "-at_install", "distri_v129_109")
class TestRevisarSinVentanaPagina(RevisarDatos, HttpCase):

    def test_old_pending_order_on_the_page_with_its_age(self):
        viejo = self._order(datetime.now() - timedelta(days=5))
        confirmado = self._order(datetime.now() - timedelta(days=5), confirm=True)
        self.authenticate(self.admin.login, self.admin.login)
        res = self.url_open("/revisar")
        self.assertEqual(res.status_code, 200)
        self.assertIn(viejo.name, res.text)
        self.assertNotIn(confirmado.name, res.text)
        self.assertRegex(res.text, r'data-rv-antiguedad="">hace [45] días<')
        n = self.env["sale.order"].sudo().search_count(pendientes_domain(self.env))
        self.assertIn('data-count="pendientes">%s<' % n, res.text)
