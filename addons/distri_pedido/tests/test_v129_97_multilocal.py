"""19.0.1.129.97 (owner, 01/12): customers with several shops.

- One account per customer: the statement, `_distri_account_balance`, the
  bulk balances of «Contactos» and the debtor list count the items of the
  customer's shops (models/cuenta_local.py); a customer without shops reads
  the same items as before.
- «Nueva venta» › «Entregar en»: the customer itself by default, or one of
  his shops; it is the order's delivery address (label, route sheet).
- «Contactos»: a customer with more than one shop keeps them untouched.
- The relink of the flattened Online shops (models/relink_locales.py) writes
  nothing on a dry run.

Synthetic data only.
"""
import json
import re

from odoo import Command
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import (AccountTestInvoicingCommon,
                                              AccountTestInvoicingHttpCommon)
from odoo.addons.distri_pedido.controllers.contactos import Contactos
from odoo.addons.distri_pedido.controllers.kit import PARAM_UI_V2
from odoo.addons.distri_pedido.controllers.main import LISTA_GENERAL
from odoo.addons.distri_pedido.models.deudores import debtor_balances, direct_customers
from odoo.addons.distri_pedido.models.factura_directa import DIRECTA_INTERNA
from odoo.addons.distri_pedido.models.hoja_ruta import _address
from odoo.addons.distri_pedido.models.nueva_venta import PARAM_NUEVA_VENTA
from odoo.addons.distri_pedido.models.relink_locales import relink_locales
from odoo.addons.distri_pedido.models.remito import numerar_remitos
from odoo.addons.distri_pedido.tests.common_pedido import PedidoAbiertoMixin
from odoo.addons.distri_pedido.tests.test_reparto import RepartoMixin

TAGS = ("post_install", "-at_install", "distri_v129_97")
FETCH = {"X-Distri-Fetch": "1"}
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
ENVIO_RE = re.compile(r'name="envio" value="([^"]+)"')


class MultilocalCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env["res.partner"]
        cls.ivo = Partner.create({"name": "IVO V97", "company_type": "company",
                                  "customer_rank": 1, "ref": "ODOO-990143"})
        # a shop flattened by the import: a customer of its own, then linked
        cls.oasis = Partner.create({"name": "OASIS V97", "customer_rank": 1,
                                    "street": "Brown 1090", "ref": "ODOO-990467"})
        cls.solo = Partner.create({"name": "SOLO V97", "company_type": "company",
                                   "customer_rank": 1})
        Mov = cls.env["distri.cuenta.movimiento"].sudo()
        Mov.create([
            dict(partner_id=cls.ivo.id, fecha="2026-01-10", comprobante="0001/2026/997001",
                 concepto="Factura Online", tipo="factura", debe=1000.0, origen_id=997001),
            dict(partner_id=cls.oasis.id, fecha="2026-01-11", comprobante="0001/2026/997002",
                 concepto="Factura Online local", tipo="factura", debe=300.0, origen_id=997002),
            dict(partner_id=cls.solo.id, fecha="2026-01-12", comprobante="0001/2026/997003",
                 concepto="Factura Online", tipo="factura", debe=50.0, origen_id=997003),
        ])
        cls.inv_ivo = cls._invoice(cls.ivo, 500.0)
        cls.inv_oasis = cls._invoice(cls.oasis, 208.0)
        cls.inv_solo = cls._invoice(cls.solo, 70.0)

    @classmethod
    def _invoice(cls, partner, amount):
        invoice = cls.init_invoice("out_invoice", partner=partner, invoice_date="2026-11-20",
                                   amounts=[amount], taxes=cls.env["account.tax"])
        # a test invoice, not a «factura directa» of a user (models/factura_directa.py)
        invoice.with_context(**{DIRECTA_INTERNA: True}).action_post()
        return invoice

    def _link(self):
        self.oasis.write({"parent_id": self.ivo.id, "type": "delivery", "is_company": False})
        self.env.flush_all()


@tagged(*TAGS)
class TestCuentaUnica(MultilocalCommon):

    def test_a_shops_own_invoice_is_its_customers_debt(self):
        ivo_alone = self.ivo._distri_account_balance()
        oasis_alone = self.oasis._distri_account_balance()
        self.assertAlmostEqual(ivo_alone, 1000.0 + self.inv_ivo.amount_total)
        self.assertAlmostEqual(oasis_alone, 300.0 + self.inv_oasis.amount_total)
        self.assertIn(self.oasis, direct_customers(self.env))
        self._link()
        total = ivo_alone + oasis_alone
        Partner = self.env["res.partner"]
        self.assertAlmostEqual(self.ivo._distri_account_balance(), total)
        self.assertAlmostEqual(self.oasis._distri_account_balance(), total,
                               "the shop answers with its customer's account")
        self.assertAlmostEqual(Partner._distri_account_balances([self.ivo.id])[self.ivo.id],
                               total)
        self.assertAlmostEqual(debtor_balances(self.env, self.ivo)[self.ivo.id]["balance"], total)
        # the debtor list: the customer, not the shop
        customers = direct_customers(self.env)
        self.assertIn(self.ivo, customers)
        self.assertNotIn(self.oasis, customers)
        # the statement tells the shop's rows apart
        rows = self.ivo._distri_statement_rows()
        self.assertAlmostEqual(sum(r["debit"] - r["credit"] for r in rows), total)
        local = [r for r in rows if "Local: OASIS V97" in r["concept"]]
        self.assertEqual(len(local), 2, "its invoice and its Online row")
        self.assertFalse([r for r in rows if r["res_id"] == self.inv_ivo.id
                          and "Local:" in r["concept"]])

    def test_a_customer_without_shops_is_unchanged(self):
        expected = 50.0 + self.inv_solo.amount_total
        Partner = self.env["res.partner"]
        before = (self.solo._distri_account_balance(),
                  Partner._distri_account_balances([self.solo.id])[self.solo.id],
                  debtor_balances(self.env, self.solo)[self.solo.id]["balance"],
                  [(r["concept"], r["debit"], r["credit"]) for r in self.solo._distri_statement_rows()])
        self._link()
        after = (self.solo._distri_account_balance(),
                 Partner._distri_account_balances([self.solo.id])[self.solo.id],
                 debtor_balances(self.env, self.solo)[self.solo.id]["balance"],
                 [(r["concept"], r["debit"], r["credit"]) for r in self.solo._distri_statement_rows()])
        self.assertEqual(before, after)
        for value in after[:3]:
            self.assertAlmostEqual(value, expected)
        self.assertFalse([c for c, _d, _c in after[3] if "Local:" in (c or "")])
        # asked together with another customer, each keeps its own
        both = Partner._distri_account_balances([self.solo.id, self.ivo.id])
        self.assertAlmostEqual(both[self.solo.id], expected)

    def test_relink_dry_run_writes_nothing_and_confirm_links(self):
        rows = [(990467, 990143, "delivery"), (990999, 990143, "delivery"),
                (990468, 990143, "contact")]
        log = []
        snapshot = (self.oasis.parent_id, self.oasis.type, len(self.oasis.message_ids),
                    len(self.ivo.message_ids), self.ivo._distri_account_balance())
        planned = relink_locales(self.env, rows, confirm=False, log=log.append)
        self.env.invalidate_all()
        self.assertEqual((self.oasis.parent_id, self.oasis.type, len(self.oasis.message_ids),
                          len(self.ivo.message_ids), self.ivo._distri_account_balance()),
                         snapshot, "a dry run writes nothing")
        self.assertFalse(planned[0]["skip"])
        self.assertIn("no está", " ".join(planned[1]["skip"]))
        self.assertIn("contact", " ".join(planned[2]["skip"]))
        self.assertTrue(any("vincularía" in line and "OASIS V97" in line for line in log))
        # a different price list is a conflict: skipped, never forced
        lista = self.env["product.pricelist"].create({"name": "Lista V97"})
        self.oasis.property_product_pricelist = lista
        planned = relink_locales(self.env, rows[:1], confirm=True, log=log.append)
        self.assertIn("otra lista de precios", " ".join(planned[0]["skip"]))
        self.assertFalse(self.oasis.parent_id)
        self.oasis.property_product_pricelist = self.ivo.property_product_pricelist
        expected = self.ivo._distri_account_balance() + self.oasis._distri_account_balance()
        relink_locales(self.env, rows[:1], confirm=True, log=log.append)
        self.assertEqual((self.oasis.parent_id, self.oasis.type), (self.ivo, "delivery"))
        self.assertAlmostEqual(self.ivo._distri_account_balance(), expected)
        # a second run finds it done
        planned = relink_locales(self.env, rows[:1], confirm=True, log=log.append)
        self.assertTrue(planned[0]["linked"])

    def test_owner_approved_price_list_links_the_shop(self):
        self.oasis.property_product_pricelist = self.env["product.pricelist"].create(
            {"name": "Lista V97 b"})
        planned = relink_locales(self.env, [(990467, 990143, "delivery")], confirm=True,
                                 log=lambda _x: None, pricelist_ok=[self.ivo.id])
        self.assertFalse(planned[0]["skip"])
        self.assertIn("aprobado por el dueño", " ".join(planned[0]["notes"]))
        self.assertEqual((self.oasis.parent_id, self.oasis.type), (self.ivo, "delivery"))

    def test_same_person_duplicate_is_linked_archived_and_still_counts(self):
        Partner = self.env["res.partner"]
        dup = Partner.create({"name": "SOLO V97 BIS", "company_type": "company",
                              "customer_rank": 1, "vat": "20183049454",
                              "street": "Otra 1", "distri_whatsapp": "+5492995350450",
                              "phone": "2994001122"})
        self.solo.write({"street": "Mitre 1", "phone": "2990000000"})
        self.env["distri.cuenta.movimiento"].sudo().create(dict(
            partner_id=dup.id, fecha="2026-02-01", comprobante="0001/2026/997009",
            concepto="Factura Online dup", tipo="factura", debe=40.0, origen_id=997009))
        inv_dup = self._invoice(dup, 33.0)
        expected = self.solo._distri_account_balance() + dup._distri_account_balance()
        owner = [(dup.id, self.solo.id, "other", True)]
        log = []
        relink_locales(self.env, [], confirm=False, log=log.append, owner_rows=owner)
        self.env.invalidate_all()
        self.assertEqual((dup.parent_id, dup.active), (Partner, True), "dry run")
        self.assertTrue(any("vincularía y archivar" in line for line in log))
        planned = relink_locales(self.env, [], confirm=True, log=log.append, owner_rows=owner)
        self.assertIn("CUIT propio", " ".join(planned[0]["notes"]))
        self.assertIn("conflicto", " ".join(planned[0]["notes"]), "his phone stays")
        self.assertTrue(any("pasa al cliente" in line for line in log))
        self.assertEqual((self.solo.distri_whatsapp, self.solo.phone, self.solo.street),
                         ("+5492995350450", "2990000000", "Mitre 1"),
                         "only what the kept customer lacked")
        self.env.invalidate_all()
        self.assertEqual((dup.parent_id, dup.type, dup.active), (self.solo, "other", False))
        self.assertEqual(inv_dup.state, "posted", "nothing posted is rewritten")
        self.assertAlmostEqual(self.solo._distri_account_balance(), expected)
        self.assertAlmostEqual(
            Partner._distri_account_balances([self.solo.id])[self.solo.id], expected)
        self.assertAlmostEqual(
            debtor_balances(self.env, self.solo)[self.solo.id]["balance"], expected)
        concepts = [r["concept"] for r in self.solo._distri_statement_rows()]
        self.assertEqual(len([c for c in concepts if "Local: SOLO V97 BIS" in c]), 2)
        self.assertNotIn(dup, direct_customers(self.env))
        self.assertIn("20183049454", " ".join(dup.message_ids.mapped("body")))

    def test_the_deny_list_is_never_linked(self):
        log = []
        owner = [(self.oasis.id, self.solo.id, "delivery", False),
                 (self.solo.id, self.ivo.id, "other", True)]
        planned = relink_locales(self.env, [(990467, 990143, "delivery")], confirm=True,
                                 log=log.append, owner_rows=owner, deny=[self.solo.id])
        self.assertIn("no tocar", " ".join(planned[1]["skip"]))
        self.assertIn("no tocar", " ".join(planned[2]["skip"]))
        self.assertFalse(planned[0]["skip"], "the rest still runs")
        self.env.invalidate_all()
        self.assertEqual((self.solo.parent_id, self.solo.active), (self.env["res.partner"], True))
        self.assertEqual(self.oasis.parent_id, self.ivo)


@tagged(*TAGS)
class TestContactosLocales(MultilocalCommon):

    def test_two_shops_are_never_overwritten(self):
        Partner = self.env["res.partner"]
        uno = Partner.create({"name": "Local Uno V97", "parent_id": self.ivo.id,
                              "type": "delivery", "street": "Roca 1", "city": "Neuquén"})
        dos = Partner.create({"name": "Local Dos V97", "parent_id": self.ivo.id,
                              "type": "delivery", "street": "Roca 2", "city": "Neuquén"})
        self.assertFalse(Contactos()._guardar_entrega(self.ivo, ("Otra 9", "Plottier")))
        self.assertEqual([(p.street, p.city) for p in (uno, dos)],
                         [("Roca 1", "Neuquén"), ("Roca 2", "Neuquén")])
        self.assertEqual(Partner.search_count([("parent_id", "=", self.ivo.id)]), 2)
        # with a single shop it is still edited in place
        dos.active = False
        self.assertTrue(Contactos()._guardar_entrega(self.ivo, ("Otra 9", "Plottier")))
        self.assertEqual((uno.street, uno.city), ("Otra 9", "Plottier"))


@tagged(*TAGS)
class TestNuevaVentaEntregarEn(PedidoAbiertoMixin, RepartoMixin, AccountTestInvoicingHttpCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write({"group_ids": [
            Command.link(cls.env.ref("distri_pedido.grupo_administracion").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
        ]})
        cls._setup_reparto()
        cls.env["res.config.settings"].create({"group_product_pricelist": True}).execute()
        cls.env["website"].search([]).company_id = cls.env.company
        Pricelist = cls.env["product.pricelist"]
        if not Pricelist.search([("name", "=", LISTA_GENERAL)], limit=1):
            Pricelist.create({"name": LISTA_GENERAL, "company_id": False,
                              "currency_id": cls.env.company.currency_id.id})
        cls.admin = new_test_user(
            cls.env, login="admin_nv197", name="Admin Nv197",
            groups="base.group_user,distri_pedido.grupo_administracion",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])
        cls.p1 = cls.env["product.template"].create({
            "name": "Gaseosa NV197", "type": "consu", "list_price": 40000.0,
            "is_published": True, "sale_ok": True, "invoice_policy": "order",
            "taxes_id": [Command.clear()]})
        Partner = cls.env["res.partner"]
        cls.cliente = Partner.create({
            "name": "Almacen Locales NV197", "company_type": "company",
            "distri_whatsapp": "2995001197", "street": "Mitre 197", "city": "Neuquén"})
        # created after the customer: core's default would be the first one
        cls.local_a = Partner.create({"name": "Local A NV197", "parent_id": cls.cliente.id,
                                      "type": "delivery", "street": "Brown 1090",
                                      "city": "Neuquén"})
        cls.local_b = Partner.create({"name": "Local B NV197", "parent_id": cls.cliente.id,
                                      "type": "other", "street": "Brown 360",
                                      "city": "Neuquén"})
        cls.otro = Partner.create({"name": "Otro NV197", "company_type": "company"})
        cls.ajeno = Partner.create({"name": "Local ajeno NV197", "parent_id": cls.otro.id,
                                    "type": "delivery", "street": "Ajena 1"})
        numerar_remitos(cls.env)

    def setUp(self):
        super().setUp()
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param(PARAM_NUEVA_VENTA, "1")
        Param.set_param(PARAM_UI_V2, "1")
        self.authenticate(self.admin.login, self.admin.login)

    def _post(self, salida, **extra):
        page = self.url_open("/nueva-venta")
        self.assertEqual(page.status_code, 200, page.text[:300])
        data = {"csrf_token": CSRF_RE.search(page.text).group(1),
                "envio": ENVIO_RE.search(page.text).group(1),
                "cliente_id": str(self.cliente.id), "salida": salida,
                "renglones": json.dumps([{"id": self.p1.id, "cantidad": 2}]),
                "entrega": "domicilio", "telefono": "2995001197", "domicilio": ""}
        data.update(extra)
        res = self.url_open("/nueva-venta/crear", data=data, headers=FETCH,
                            allow_redirects=False)
        self.env.invalidate_all()
        return res

    def _order_of(self, res):
        self.assertEqual(res.status_code, 200, res.text[:500])
        order_id = int(re.search(r"/(\d+)", res.json()["url"]).group(1))
        return self.env["sale.order"].browse(order_id)

    def test_the_select_lists_the_customer_first_then_his_shops(self):
        data = self.url_open("/nueva-venta/catalogo?cliente_id=%s" % self.cliente.id).json()
        entregas = data["cliente"]["entregas"]
        self.assertEqual([e["id"] for e in entregas],
                         [self.cliente.id, self.local_a.id, self.local_b.id])
        self.assertIn("su domicilio", entregas[0]["nombre"])
        self.assertEqual(entregas[1]["domicilio"], "Brown 1090, Neuquén")
        page = self.url_open("/nueva-venta").text
        self.assertIn('name="entrega_id"', page)
        self.assertIn("Entregar en", page)
        # a customer without shops gets no select
        solo = self.env["res.partner"].create({"name": "Sin locales NV197",
                                               "company_type": "company"})
        data = self.url_open("/nueva-venta/catalogo?cliente_id=%s" % solo.id).json()
        self.assertEqual(data["cliente"]["entregas"], [])

    def test_default_is_the_customer_itself(self):
        """19.0.1.129.102 (owner): with two or more shops there is no silent
        default any more: the point of sale has to be chosen. The customer's
        own address is still one of the choices."""
        self.assertEqual(self.cliente.address_get(["delivery"])["delivery"], self.local_a.id,
                         "core would pick the first shop")
        before = self.env["sale.order"].search_count([])
        res = self._post("presupuesto")
        self.assertEqual(res.status_code, 400, res.text[:300])
        self.assertIn("Elegí el punto de venta", res.json()["error"])
        self.assertEqual(self.env["sale.order"].search_count([]), before)
        order = self._order_of(self._post("presupuesto", entrega_id=str(self.cliente.id)))
        self.assertEqual((order.partner_id, order.partner_shipping_id),
                         (self.cliente, self.cliente))
        self.assertEqual(_address(order), "Mitre 197, Neuquén")

    def test_a_chosen_shop_is_the_delivery_address(self):
        order = self._order_of(self._post("presupuesto", entrega_id=str(self.local_a.id)))
        self.assertEqual((order.partner_id, order.partner_shipping_id),
                         (self.cliente, self.local_a))
        self.assertEqual(order.distri_domicilio, "Brown 1090, Neuquén",
                         "an empty address is the shop's")
        self.assertEqual(_address(order), "Brown 1090, Neuquén")

    def test_counter_sale_at_a_shop_labels_and_voucher(self):
        order = self._order_of(self._post("mostrador", entrega_id=str(self.local_b.id)))
        self.assertEqual((order.partner_id, order.partner_shipping_id),
                         (self.cliente, self.local_b))
        self.assertEqual(order.picking_ids.partner_id, self.local_b)
        invoice = order.invoice_ids
        self.assertEqual((invoice.partner_id, invoice.partner_shipping_id),
                         (self.cliente, self.local_b))
        label = order._distri_packages()[:1]._label_values()
        self.assertEqual(label["street"], "Brown 360")

    def test_a_shop_of_another_customer_is_refused(self):
        before = self.env["sale.order"].search_count([])
        res = self._post("presupuesto", entrega_id=str(self.ajeno.id))
        self.assertEqual(res.status_code, 400, res.text[:300])
        self.assertIn("no es del cliente", res.json()["error"])
        self.assertEqual(self.env["sale.order"].search_count([]), before)
