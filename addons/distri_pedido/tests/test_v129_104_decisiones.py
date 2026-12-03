"""19.0.1.129.104 (three owner decisions of 03/12/2026 on 129.102).

- A «Presupuesto» of «Nueva venta» (`distri_presupuesto_nv`) is not in
  Armado (list, chips, the order's screen, the tablero badge) until it is
  confirmed; an order «A armar» and a quotation of /pedido are as before.
- «Devolver $ X en efectivo» only out of today's open caja: a caja of
  another day left open is refused with what to do, «Dejar a favor del
  cliente» stays.
- The caja total «Gastos y proveedores» reads «Salidas de caja».
Synthetic data only."""
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.distri_pedido.controllers import tablero
from odoo.addons.distri_pedido.models.devolucion_diferencia import CAJA_DE_OTRO_DIA, SIN_CAJA
from odoo.addons.distri_pedido.models.reparto_cliente import today_ar

from . import test_v129_102_editar as t102
from .test_v129_102_borradores import V129102Case


class _DiferenciaBase(t102.TestV129102Diferencia):
    """The 129.102 fixtures (a paid sale edited down) without its tests."""


for _name in [n for n in dir(t102.TestV129102Diferencia)
              if n.startswith("test_") and callable(getattr(t102.TestV129102Diferencia, n))]:
    setattr(_DiferenciaBase, _name, None)


@tagged("post_install", "-at_install", "distri_v129_104")
class TestV129104PresupuestoFueraDeArmado(V129102Case):

    def _badge(self):
        return (tablero._badge_armado(self.env) or {}).get("n", 0)

    def _armado(self):
        """The /armado page as the packer sees it."""
        self._login(self.armador)
        page = self.url_open("/armado")
        self.assertEqual(page.status_code, 200, page.text[:300])
        return page.text

    def _en_armado(self, order):
        return 'href="/armado/pedido/%s"' % order.id in self._armado()

    def test_a_presupuesto_waits_out_of_armado_until_confirmed(self):
        self._login(self.vendedor)
        antes = self._badge()
        presupuesto = self._order_of(self._post("presupuesto"))[0]
        o = presupuesto.sudo()
        self.assertEqual((o.state, o.distri_presupuesto_nv, o.distri_borrador),
                         ("draft", True, False))
        self.assertTrue(o.distri_original, "the same /pedido order as before")
        self.assertFalse(o._distri_armable())
        self.assertFalse(o._distri_para_armar())
        self.assertEqual(self._badge(), antes, "not in the tablero badge")
        self.assertFalse(self._en_armado(presupuesto))
        self.assertEqual(self.url_open("/armado/pedido/%s" % presupuesto.id).status_code, 404)
        self.assertEqual(o.with_user(self.armador).sudo().distri_tomar(),
                         "Este pedido no se puede armar.")
        self.assertEqual(o.distri_armado, "pendiente")
        # the other queues keep it («Pedidos para revisar»)
        self.assertTrue(o.distri_revisar_en_lista)
        # confirmed: an order like any other
        o.with_user(self.admin).action_confirm()
        self.env.invalidate_all()
        self.assertEqual(o.state, "sale")
        self.assertTrue(o._distri_para_armar())
        self.assertEqual(self._badge(), antes + 1)
        self.assertTrue(self._en_armado(presupuesto))
        self.assertEqual(self.url_open("/armado/pedido/%s" % presupuesto.id).status_code, 200)
        self.assertEqual(o.with_user(self.armador).sudo().distri_tomar(), "")

    def test_a_presupuesto_typed_on_a_draft_too(self):
        self._login(self.vendedor)
        antes = self._badge()
        draft = self._draft()
        order = self._order_of(self._exit("presupuesto", draft))[0]
        self.assertEqual(order, draft)
        o = order.sudo()
        self.assertEqual((o.state, o.distri_presupuesto_nv, o.distri_borrador),
                         ("draft", True, False))
        self.assertFalse(o._distri_armable())
        self.assertEqual(self._badge(), antes)
        self.assertFalse(self._en_armado(order))

    def test_what_was_in_armado_stays_in_armado(self):
        self._login(self.vendedor)
        antes = self._badge()
        # «A armar»: confirmed at once
        orden = self._order_of(self._post("armar"))[0]
        self.assertEqual((orden.sudo().state, orden.sudo().distri_presupuesto_nv),
                         ("sale", False))
        self.assertTrue(orden.sudo()._distri_para_armar())
        # a draft that leaves through «A armar»
        draft = self._draft()
        de_borrador = self._order_of(self._exit("armar", draft))[0]
        self.assertTrue(de_borrador.sudo()._distri_para_armar())
        # «Tomar un pedido» of /pedido not approved yet (decision 7), unchanged
        pedido = self._old_pedido().sudo()
        self.assertEqual((pedido.state, pedido.distri_presupuesto_nv), ("draft", False))
        self.assertTrue(pedido._distri_para_armar())
        self.assertEqual(self._badge(), antes + 3)
        page = self._armado()
        for order in (orden, de_borrador, pedido):
            self.assertIn('href="/armado/pedido/%s"' % order.id, page, order.name)


@tagged("post_install", "-at_install", "distri_v129_104")
class TestV129104DevolucionCajaDeHoy(_DiferenciaBase):

    def _movimientos(self, order):
        return self.env["distri.caja.movimiento"].sudo().search([("order_id", "=", order.id)])

    def test_cash_back_never_from_a_caja_of_another_day(self):
        self.assertEqual(SIN_CAJA, "Abrí la caja de hoy para devolver en efectivo. También "
                                   "podés dejarlo a favor.")
        order = self._pagada_y_reducida()
        cajera = order.with_user(self.editor_cajero)
        with self.assertRaises(UserError) as error:
            cajera.distri_resolver_diferencia("efectivo")
        self.assertEqual(error.exception.args[0], SIN_CAJA)
        # yesterday's caja, with the money, left open
        caja = self.env["distri.caja"].with_user(self.editor_cajero).open_session("2000").sudo()
        ayer = today_ar() - timedelta(days=1)
        caja.date = ayer
        self.assertEqual(self.env["distri.caja"].current_for(self.editor_cajero), caja)
        with self.assertRaises(UserError) as error:
            cajera.distri_resolver_diferencia("efectivo")
        self.assertEqual(error.exception.args[0], CAJA_DE_OTRO_DIA % ayer.strftime("%d/%m"))
        # the screen says it and still offers both buttons
        self._login(self.editor_cajero)
        res = self._press(order, "diferencia", modo="efectivo")
        self.assertEqual(res.status_code, 400)
        self.assertIn("abrí la caja de hoy para devolver en efectivo", res.text)
        self.assertIn("También podés dejarlo a favor.", res.text)
        self.assertIn('data-fi-dif="efectivo"', res.text)
        self.assertIn('data-fi-dif="a_favor"', res.text)
        caja.invalidate_recordset()
        self.assertFalse(self._movimientos(order), "nothing left that caja")
        self.assertEqual((caja.expected, caja.total_salidas), (2000, 0))
        self.assertEqual(order._distri_diferencia_pendiente(), 500)
        # today's caja: as in 129.102
        caja.date = today_ar()
        res = self._press(order, "diferencia", modo="efectivo")
        self.assertEqual(res.status_code, 303, res.text[:300])
        movimiento = self._movimientos(order)
        self.assertEqual((movimiento.caja_id, movimiento.amount), (caja, -500))
        self.assertEqual(order._distri_diferencia_pendiente(), 0)

    def test_left_in_favour_with_a_caja_of_another_day(self):
        order = self._pagada_y_reducida()
        caja = self.env["distri.caja"].with_user(self.editor_cajero).open_session("2000").sudo()
        caja.date = today_ar() - timedelta(days=1)
        self._login(self.editor_cajero)
        res = self._press(order, "diferencia", modo="a_favor")
        self.assertEqual(res.status_code, 303, res.text[:300])
        self.assertIn("hecho=a_favor", res.headers["Location"])
        self.assertEqual(order._distri_diferencia_pendiente(), 0)
        self.assertFalse(self._movimientos(order))

    def test_the_total_reads_salidas_de_caja(self):
        Caja = self.env["distri.caja"]
        self.assertEqual(Caja._fields["total_salidas"].string, "Salidas de caja")
        Caja.with_user(self.editor_cajero).open_session("100")
        self._login(self.editor_cajero)
        page = self.url_open("/caja").text
        self.assertIn("Salidas de caja", page)
        self.assertNotIn("Gastos y proveedores", page)
