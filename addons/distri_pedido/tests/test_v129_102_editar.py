"""19.0.1.129.102 («Nueva venta» redesign, phase 2).

- «Editar» before the voucher (models/editar_previa.py): a quotation and a
  confirmed order nobody packed; administración and gerencia everything, a
  seller his own order and never a price, nobody while it is being packed;
  every change in the order's chatter, «before → after», undeletable.
- A paid sale edited down (models/devolucion_diferencia.py): «Devolver $ X
  en efectivo» (a caja outflow «Devolución a cliente» in the user's open
  caja, the customer's balance back to zero) or «Dejar a favor del cliente»;
  never silently.
- The caja warning's button reads «Entregar» on a sale already paid, and a
  repeated «Cobrar» on a delivered sale says what happened.
Synthetic data only."""
import re

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.distri_pedido.models.caja_contabilidad import PARAM_JOURNAL
from odoo.addons.distri_pedido.models.deposito import EN_ARMADO
from odoo.addons.distri_pedido.models.devolucion_diferencia import (
    SIN_CAJA, SIN_DIFERENCIA, SOLO_CAJERO)
from odoo.addons.distri_pedido.models.editar_previa import AJENO, CAMBIO, SOLO_ADMIN_PRECIOS

from .test_v129_101_nueva_venta_barra import FORM_TOKEN_RE, V129101Case


class V129102EditarCase(V129101Case):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # an editor who also keeps a caja (Denis, Gonzalo and Ale in production)
        cls.editor_cajero = new_test_user(
            cls.env, login="editorcaja_v102", name="Editora Cajera V102",
            groups="base.group_user,distri_pedido.grupo_administracion,"
                   "distri_pedido.grupo_venta_edicion_total,distri_pedido.grupo_cajero",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])
        cls.product_c = cls.env["product.product"].create({
            "name": "Producto C V102", "lst_price": 500.0, "type": "consu", "sale_ok": True,
            "taxes_id": [Command.clear()]})

    def _linea(self, order, product):
        return order.sudo().order_line.filtered(lambda l: l.product_id == product)

    def _editar(self, order, user, lineas, **kw):
        return order.with_user(user).distri_editar_previa({"lineas": lineas}, **kw)

    def _post_editar(self, order, filas, **extra):
        """The edit form as the browser posts it: one value per row."""
        page = self.url_open("/pedidos/%s/editar" % order.id)
        self.assertEqual(page.status_code, 200, page.text[:300])
        data = [("csrf_token", FORM_TOKEN_RE.search(page.text).group(1)),
                ("huella", re.search(r'name="huella" value="([^"]*)"', page.text).group(1))]
        for fila in filas:
            data += [("line_id", str(fila.get("line_id") or "")),
                     ("product_id", str(fila.get("product_id") or "")),
                     ("cantidad", str(fila["cantidad"])), ("precio", str(fila["precio"]))]
        data += list(extra.items())
        res = self.url_open("/pedidos/%s/editar" % order.id, data=data, allow_redirects=False)
        self.env.invalidate_all()
        return res


@tagged("post_install", "-at_install", "distri_v129_102")
class TestV129102EditarPrevia(V129102EditarCase):

    def test_permissions_by_role_state_and_price(self):
        propio = self._orden()                       # the seller's own order
        ajeno = self._orden(self.admin)              # his customer, somebody else's order
        a = self._linea(propio, self.product_a)
        # the seller: his own order, quantities only
        self.assertEqual(propio.with_user(self.vendedor)._distri_previa_motivos(), [])
        self._editar(propio, self.vendedor, [{"line_id": a.id, "cantidad": 12}])
        self.assertEqual(a.product_uom_qty, 12)
        with self.assertRaises(UserError) as error:
            self._editar(propio, self.vendedor, [{"line_id": a.id, "cantidad": 12, "precio": 90}])
        self.assertEqual(error.exception.args[0], SOLO_ADMIN_PRECIOS)
        self.assertEqual(a.price_unit, 100)
        # a product he adds comes at the list's price, whatever he posts
        self._editar(propio, self.vendedor, [{"product_id": self.product_c.id, "cantidad": 2,
                                              "precio": 1}])
        nueva = self._linea(propio, self.product_c)
        self.assertEqual(nueva.product_uom_qty, 2)
        self.assertNotEqual(nueva.price_unit, 1)
        self.assertFalse(nueva.distri_precio_manual)
        # never somebody else's
        self.assertEqual(ajeno.with_user(self.vendedor)._distri_previa_motivos(), [AJENO])
        with self.assertRaises(UserError):
            self._editar(ajeno, self.vendedor,
                         [{"line_id": self._linea(ajeno, self.product_a).id, "cantidad": 1}])
        self.assertEqual(propio.with_user(self.otro_vendedor)._distri_previa_motivos(), [AJENO])
        # a packer or a cashier never
        for user in (self.armador, self.cajero):
            self.assertTrue(propio.with_user(user)._distri_previa_sin_rol(), user.login)
        # administración and gerencia: any order, prices too
        for user, precio in ((self.admin, 90), (self.gerente, 85)):
            self._editar(ajeno, user, [{"line_id": self._linea(ajeno, self.product_a).id,
                                        "cantidad": 3, "precio": precio}])
            linea = self._linea(ajeno, self.product_a)
            self.assertEqual((linea.product_uom_qty, linea.price_unit,
                              linea.distri_precio_manual), (3, precio, True), user.login)
        # a quotation too
        draft = self._presupuesto()
        self._editar(draft, self.vendedor,
                     [{"line_id": self._linea(draft, self.product_a).id, "cantidad": 4}])
        self.assertEqual(self._linea(draft, self.product_a).product_uom_qty, 4)
        self.assertEqual(draft.state, "draft")
        # once the packer takes it: nobody, with the reason of the header
        tomada = self._en_armado()
        motivo = EN_ARMADO % tomada.sudo().distri_armador_id.name
        for user in (self.vendedor, self.admin, self.gerente, self.editor):
            self.assertEqual(tomada.with_user(user)._distri_previa_motivos(), [motivo],
                             user.login)
            with self.assertRaises(UserError) as error:
                self._editar(tomada, user, [{"line_id": self._linea(tomada, self.product_a).id,
                                             "cantidad": 1}])
            self.assertEqual(error.exception.args[0], motivo)
        self.assertEqual(self._linea(tomada, self.product_a).product_uom_qty, 10)
        # «Dejar para más tarde» gives it back
        self.assertEqual(tomada.with_user(self.armador).sudo().distri_dejar_para_mas_tarde(), "")
        self.assertEqual(tomada.with_user(self.admin)._distri_previa_motivos(), [])
        # with its voucher it is the other writer's
        armada = self._armada()
        self.assertFalse(armada._distri_previa_aplica())
        with self.assertRaises(UserError):
            self._editar(armada, self.admin, [{"line_id": self._linea(armada, self.product_a).id,
                                               "cantidad": 1}])

    def test_confirmed_order_lines_remito_and_audit(self):
        orden = self._orden()
        a, b = self._linea(orden, self.product_a), self._linea(orden, self.product_b)
        picking = orden.sudo().picking_ids
        self.assertEqual(len(picking), 1)
        huella = orden._distri_previa_huella()
        total = orden.amount_total
        res = orden.with_user(self.admin).distri_editar_previa({"lineas": [
            {"line_id": a.id, "cantidad": 7, "precio": 110},
            {"line_id": b.id, "cantidad": 0},
            {"product_id": self.product_c.id, "cantidad": 2, "precio": 55},
        ]}, motivo="Lo pidió por teléfono", huella=huella)
        self.assertEqual(res, {"ok": True, "cambios": 3})
        c = self._linea(orden, self.product_c)
        self.assertEqual((a.product_uom_qty, a.price_unit), (7, 110))
        self.assertTrue(b.exists(), "a confirmed line is never unlinked")
        self.assertEqual(b.product_uom_qty, 0)
        self.assertEqual((c.product_uom_qty, c.price_unit, c.distri_precio_manual), (2, 55, True))
        self.assertEqual((orden.state, orden.distri_armado), ("sale", "pendiente"),
                         "it stays confirmed, in the packer's queue")
        self.assertTrue(orden.sudo()._distri_para_armar())
        # the pending remito follows the order
        demanda = {}
        for move in orden.sudo().picking_ids.filtered(lambda p: p.state != "cancel").move_ids:
            if move.state != "cancel":
                demanda[move.product_id] = demanda.get(move.product_id, 0) + move.product_uom_qty
        self.assertEqual(demanda.get(self.product_a), 7)
        self.assertEqual(demanda.get(self.product_c), 2)
        self.assertFalse(demanda.get(self.product_b))
        # one message: who, when, before → after; nobody changes or deletes it
        nota = orden.sudo().message_ids.filtered("distri_venta_editada")
        self.assertEqual(len(nota), 1)
        body = nota.body
        self.assertIn("Pedido %s editado" % orden.name, body)
        self.assertIn("por %s el " % self.admin.name, body)
        self.assertRegex(body, r"\d\d/\d\d/\d{4} \d\d:\d\d")
        self.assertIn("%s: 10 × $ 100 → 7 × $ 110" % self.product_a.display_name, body)
        self.assertIn("%s: 5 × $ 40 → se sacó" % self.product_b.display_name, body)
        self.assertIn("%s: no estaba → 2 × $ 55" % self.product_c.display_name, body)
        self.assertIn("Total: ", body)
        self.assertIn(" → ", body.split("Total: ")[1])
        self.assertIn("Motivo: Lo pidió por teléfono", body)
        self.assertNotEqual(orden.amount_total, total)
        with self.assertRaises(UserError):
            nota.with_user(self.admin).write({"body": "nada"})
        with self.assertRaises(UserError):
            nota.with_user(self.admin).unlink()
        # a screen that shows the sale as it was is told so
        with self.assertRaises(UserError) as error:
            orden.with_user(self.admin).distri_editar_previa(
                {"lineas": [{"line_id": a.id, "cantidad": 1}]}, huella=huella)
        self.assertEqual(error.exception.args[0], CAMBIO)
        self.assertEqual(a.product_uom_qty, 7)
        # never left without products
        with self.assertRaises(UserError):
            orden.with_user(self.admin).distri_editar_previa({"lineas": [
                {"line_id": a.id, "cantidad": 0}, {"line_id": c.id, "cantidad": 0}]})
        self.assertEqual(a.product_uom_qty, 7)
        # nothing changed: no message
        self.assertEqual(orden.with_user(self.admin).distri_editar_previa(
            {"lineas": [{"line_id": a.id, "cantidad": 7, "precio": 110}]}),
            {"ok": True, "cambios": 0})
        self.assertEqual(len(orden.sudo().message_ids.filtered("distri_venta_editada")), 1)
        # the packer packs what the order says now, and the voucher follows
        self.assertEqual(orden.distri_tomar(), "")
        self.assertEqual(orden.distri_terminar(1), "")
        self.assertEqual(orden.sudo().invoice_ids.amount_untaxed, 7 * 110 + 2 * 55)

    def test_quotation_lines_and_point_of_sale(self):
        draft = self._presupuesto()
        local = self.env["res.partner"].create({
            "name": "Sucursal V102", "parent_id": self.partner.id, "type": "delivery",
            "street": "Sucursal 1", "city": "Plottier"})
        b = self._linea(draft, self.product_b)
        draft.with_user(self.vendedor).distri_editar_previa(
            {"lineas": [{"line_id": b.id, "cantidad": 0}], "entrega": local.id})
        self.assertFalse(b.exists(), "a quotation's line at 0 is removed")
        self.assertEqual(draft.partner_shipping_id, local)
        body = draft.sudo().message_ids.filtered("distri_venta_editada").body
        self.assertIn("se sacó", body)
        self.assertIn("Entrega en: ", body)
        self.assertIn("Sucursal V102", body)
        ajeno = self.env["res.partner"].create({"name": "Otro V102"})
        with self.assertRaises(UserError):
            draft.with_user(self.vendedor).distri_editar_previa({"entrega": ajeno.id})

    def test_the_screen_for_a_seller_and_for_administracion(self):
        orden = self._orden()
        a, b = self._linea(orden, self.product_a), self._linea(orden, self.product_b)
        self._login(self.vendedor)
        page = self.url_open("/pedidos/%s/editar" % orden.id)
        self.assertEqual(page.status_code, 200, page.text[:300])
        text = page.text
        for piece in ('id="fi-editar"', 'id="fi-filas"', 'id="fi-agregar"', 'id="fi-total"',
                      'id="fi-q"', 'id="fi-encontrados"', 'id="fi-sigue"', 'id="fi-saldo"',
                      'data-fi-previa=""', 'data-sin-precios="1"', "Guardar",
                      "Los precios los cambia administración"):
            self.assertIn(piece, text)
        for piece in ('id="fi-fecha"', 'id="fi-cobrado"', 'id="fi-cliente-q"'):
            self.assertNotIn(piece, text, "before the voucher: no day, no «Cobrado»")
        self.assertRegex(text, r'name="precio"[^>]*readonly="readonly"')
        res = self._post_editar(orden, [
            {"line_id": a.id, "cantidad": 8, "precio": 100},
            {"line_id": b.id, "cantidad": 5, "precio": 40}], motivo="menos")
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertIn("/pedidos/%s?hecho=editada" % orden.id, res.headers["Location"])
        self.assertEqual(a.product_uom_qty, 8)
        # a price posted by a seller: refused, what he typed stays on the screen
        res = self._post_editar(orden, [{"line_id": a.id, "cantidad": 6, "precio": 1}])
        self.assertEqual(res.status_code, 400)
        self.assertIn(SOLO_ADMIN_PRECIOS, res.text)
        self.assertEqual((a.product_uom_qty, a.price_unit), (8, 100))
        # «Agregar producto»: goods in their unit of sale
        found = self.url_open("/pedidos/%s/editar/productos?q=Producto C V102" % orden.id).json()
        self.assertEqual([p["id"] for p in found["productos"]], [self.product_c.id])
        # an order of his customer that is not his own: 403; one he cannot
        # even read does not exist for him
        ajeno = self._orden(self.admin)
        self.assertEqual(self.url_open("/pedidos/%s/editar" % ajeno.id).status_code, 404)
        ajeno.sudo().user_id = False
        self.assertEqual(self.url_open("/pedidos/%s" % ajeno.id).status_code, 200)
        self.assertEqual(self.url_open("/pedidos/%s/editar" % ajeno.id).status_code, 403)
        self.assertEqual(self.url_open(
            "/pedidos/%s/editar/productos?q=Producto" % ajeno.id).status_code, 403)
        # administración: prices open
        self._login(self.admin)
        text = self.url_open("/pedidos/%s/editar" % ajeno.id).text
        self.assertNotIn('data-sin-precios', text)
        self.assertNotRegex(text, r'name="precio"[^>]*readonly')
        a2 = self._linea(ajeno, self.product_a)
        res = self._post_editar(ajeno, [{"line_id": a2.id, "cantidad": 2, "precio": 77}])
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertEqual((a2.product_uom_qty, a2.price_unit), (2, 77))
        # being packed: the screen says why and changes nothing
        tomada = self._en_armado()
        page = self.url_open("/pedidos/%s/editar" % tomada.id)
        self.assertEqual(page.status_code, 200)
        self.assertIn("No se puede editar ahora", page.text)
        self.assertIn("Lo está armando", page.text)
        self.assertNotIn('id="fi-editar"', page.text)
        # the editor of a sale with its voucher is the one of 129.68, untouched
        armada = self._armada()
        self._login(self.editor)
        text = self.url_open("/pedidos/%s/editar" % armada.id).text
        for piece in ('id="fi-fecha"', 'id="fi-cliente-q"', "Confirmar", "Cobrado"):
            self.assertIn(piece, text)
        self._login(self.vendedor)
        self.assertEqual(self.url_open("/pedidos/%s/editar" % armada.id).status_code, 403)


@tagged("post_install", "-at_install", "distri_v129_102")
class TestV129102Diferencia(V129102EditarCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(
            PARAM_JOURNAL, self.company_data["default_journal_cash"].code)

    def _pagada_y_reducida(self):
        """Delivered at the depot and paid 1200 in cash; then edited down to
        700: 500 collected above the voucher."""
        order = self._entregada()
        linea = self._linea(order, self.product_a)
        order.with_user(self.editor).distri_editar_venta(
            {"lineas": [{"line_id": linea.id, "cantidad": 5}]})
        self.env.invalidate_all()
        self.assertEqual(order.sudo().invoice_ids.amount_total, 700)
        return order

    def _saldo(self):
        return round(self.partner.sudo()._distri_account_balance(), 2)

    def test_nothing_to_resolve_on_a_sale_that_owes_or_is_even(self):
        order = self._entregada()
        self.assertEqual(order._distri_diferencia_pendiente(), 0)
        with self.assertRaises(UserError) as error:
            order.with_user(self.editor).distri_resolver_diferencia("a_favor")
        self.assertEqual(error.exception.args[0], SIN_DIFERENCIA)
        self.assertEqual(self._orden()._distri_diferencia_pendiente(), 0)

    def test_left_in_favour_of_the_customer(self):
        antes = self._saldo()
        order = self._pagada_y_reducida()
        self.assertEqual(order._distri_diferencia_a_favor(), 500)
        self.assertEqual(order._distri_diferencia_pendiente(), 500)
        self.assertEqual(self._saldo(), antes - 500, "his credit until somebody decides")
        # the order screen offers both, to who may resolve it
        self._login(self.editor)
        page = self.url_open("/pedidos/%s" % order.id).text
        self.assertIn('data-fi-diferencia=""', page)
        self.assertIn('data-fi-dif="efectivo"', page)
        self.assertIn('data-fi-dif="a_favor"', page)
        self.assertIn("Devolver $ 500 en efectivo", page)
        self.assertIn("Dejar a favor del cliente", page)
        self._login(self.vendedor)
        self.assertNotIn("data-fi-diferencia", self.url_open("/pedidos/%s" % order.id).text)
        with self.assertRaises(AccessError):
            order.with_user(self.vendedor).distri_resolver_diferencia("a_favor")
        # «Dejar a favor del cliente»
        self._login(self.editor)
        res = self._press(order, "diferencia", modo="a_favor")
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertIn("hecho=a_favor", res.headers["Location"])
        self.assertEqual(order._distri_diferencia_pendiente(), 0, "decided: not offered again")
        self.assertEqual(order._distri_diferencia_a_favor(), 500)
        self.assertEqual(self._saldo(), antes - 500, "the credit stays in his account")
        self.assertFalse(self.env["distri.caja.movimiento"].sudo().search(
            [("order_id", "=", order.id)]))
        notas = " ".join(m.body or "" for m in order.sudo().message_ids)
        self.assertIn("queda a favor del cliente (lo decidió %s)" % self.editor.name, notas)
        self.assertNotIn("data-fi-diferencia", self.url_open("/pedidos/%s" % order.id).text)
        # edited down again: the new difference is offered
        linea = self._linea(order, self.product_a)
        order.with_user(self.editor).distri_editar_venta(
            {"lineas": [{"line_id": linea.id, "cantidad": 4}]})
        self.env.invalidate_all()
        self.assertEqual(order._distri_diferencia_pendiente(), 600)

    def test_cash_back_from_todays_open_caja(self):
        antes = self._saldo()
        order = self._pagada_y_reducida()
        cobro = order.sudo()._distri_editar_pagos()
        # an editor without the cajero role, then a cashier without an open caja
        with self.assertRaises(UserError) as error:
            order.with_user(self.editor).distri_resolver_diferencia("efectivo")
        self.assertEqual(error.exception.args[0], SOLO_CAJERO)
        with self.assertRaises(UserError) as error:
            order.with_user(self.editor_cajero).distri_resolver_diferencia("efectivo")
        self.assertEqual(error.exception.args[0], SIN_CAJA)
        Caja = self.env["distri.caja"].with_user(self.editor_cajero)
        caja = Caja.open_session("300")
        with self.assertRaises(UserError) as error:
            order.with_user(self.editor_cajero).distri_resolver_diferencia("efectivo")
        self.assertIn("No alcanza", error.exception.args[0])
        caja.sudo().opening_float = 2000
        self.assertEqual(order._distri_diferencia_pendiente(), 500, "nothing was written")
        # «Devolver $ 500 en efectivo»
        self._login(self.editor_cajero)
        res = self._press(order, "diferencia", modo="efectivo")
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertIn("hecho=devuelto", res.headers["Location"])
        movimiento = self.env["distri.caja.movimiento"].sudo().search(
            [("order_id", "=", order.id)])
        self.assertEqual(len(movimiento), 1)
        self.assertEqual((movimiento.kind, movimiento.amount, movimiento.caja_id,
                          movimiento.partner_id, movimiento.user_id),
                         ("devolucion", -500, caja.sudo(), self.partner, self.editor_cajero))
        self.assertIn("Devolución a cliente", movimiento.label)
        self.assertIn(order.name, movimiento.note)
        caja.invalidate_recordset()
        self.assertEqual((caja.expected, caja.total_salidas), (1500, -500))
        # a refund payment of the caja's journal, applied to his credit
        pago = movimiento.payment_id
        self.assertEqual((pago.payment_type, pago.partner_type, pago.amount, pago.journal_id),
                         ("outbound", "customer", 500, caja.journal_id))
        self.assertEqual(self._saldo(), antes, "he neither owes nor has credit")
        self.assertEqual(order._distri_diferencia_a_favor(), 0)
        self.assertEqual(order._distri_diferencia_pendiente(), 0)
        self.assertEqual(cobro.amount, 1200, "the original payment is not touched")
        self.assertEqual(order.sudo().invoice_ids.amount_residual, 0)
        for record in (order.sudo(), self.partner.sudo(), caja.sudo()):
            self.assertIn("Devolución a cliente", " ".join(m.body or "" for m in record.message_ids),
                          record._name)
        # a second tap does nothing
        res = self._press(order, "diferencia", modo="efectivo")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(len(self.env["distri.caja.movimiento"].sudo().search(
            [("order_id", "=", order.id)])), 1)
        # the caja shows it and closes with it
        page = self.url_open("/caja").text
        self.assertIn("Devolución a cliente", page)
        plan, _start = caja.sudo()._closing_plan()
        item = [p for p in plan if p.get("movement") == movimiento]
        self.assertEqual([p["amount"] for p in item], [-500])
        bill = self.env["distri.caja.denominacion"].search([("value", "=", 1000)], limit=1)
        caja.close_session({str(bill.id): "1"}, other="500", left="0")
        self.assertEqual((caja.state, caja.difference), ("closed", 0))
        self.assertTrue(movimiento.statement_line_ids)
        self.assertEqual(self._saldo(), antes)


@tagged("post_install", "-at_install", "distri_v129_102")
class TestV129102Caja(V129102EditarCase):

    def test_paid_and_waiting_reads_entregar(self):
        self.env["ir.config_parameter"].sudo().set_param(
            PARAM_JOURNAL, self.company_data["default_journal_cash"].code)
        debe = self._armada(pickup=False)
        cobrada = self._armada(pickup=False)
        for order in (debe, cobrada):
            order.sudo().date_order = order.date_order.replace(year=order.date_order.year - 1)
        invoice = cobrada.sudo().invoice_ids
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids).create(
            {"journal_id": self.company_data["default_journal_bank"].id})._create_payments()
        self.assertEqual(invoice.amount_residual, 0)
        filas = {r["name"]: r for r in self.env["sale.order"]._distri_pendientes_mostrador()}
        self.assertEqual((filas[cobrada.name]["kind"], filas[cobrada.name]["cobrada"]),
                         ("sin_entregar", True))
        self.assertIn("(ya cobrada)", filas[cobrada.name]["linea"])
        self.assertFalse(filas[debe.name]["cobrada"])
        self._login(self.admin_cajero)
        self.env["distri.caja"].with_user(self.admin_cajero).open_session("1000")
        page = self.url_open("/caja/cierre").text
        self.assertRegex(page, r'href="/deposito/entrega/%s"[^>]*>Entregar<' % cobrada.id)
        self.assertRegex(page, r'href="/deposito/entrega/%s"[^>]*>Cobrar<' % debe.id)

    def test_a_repeated_cobrar_says_what_happened(self):
        entregada = self._entregada()
        self.assertEqual(entregada._distri_counter_sale_bloqueo(),
                         "El pedido ya se entregó: no queda nada para armar ni entregar.")
        armada = self._armada()
        self.assertIn("ya está armado y facturado", armada._distri_counter_sale_bloqueo())
        self._login(self.admin)
        res = self._press(entregada, "cobrar")
        self.assertEqual(res.status_code, 400)
        self.assertIn("ya se entregó", res.text)
        self.assertNotIn("ya se tomó para armar", res.text)
