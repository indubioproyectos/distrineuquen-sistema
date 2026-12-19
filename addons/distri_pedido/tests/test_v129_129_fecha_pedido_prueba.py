"""19.0.1.129.129: TestRevisarSinVentana.test_saturday_order_is_still_there_on_monday
failed now and then (19/12: the confirmed «Saturday» order listed on Monday).

The test dates its orders with a raw UPDATE after action_confirm(), which
writes date_order = now through the ORM. When that write was still pending
in the cache, invalidate_recordset() flushed it over the UPDATE and the
order came back dated with the real clock. Whether it was pending depended
on what the confirmation happened to flush. The helper now flushes first.

This pins it with the worst case: a confirmation that leaves the write
pending on purpose."""
from datetime import datetime
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from .test_v129_109_filtros_fecha import RevisarDatos


@tagged("post_install", "-at_install", "distri_v129_129", "distri_v129_129_fecha_pedido_prueba")
class TestV129129FechaPedidoPrueba(RevisarDatos, TransactionCase):

    def test_a_pending_confirmation_date_never_overrides_the_test_date(self):
        SaleOrder = type(self.env["sale.order"])
        original = SaleOrder.action_confirm

        def confirm_leaving_the_date_pending(orders):
            result = original(orders)
            orders.write({"date_order": fields.Datetime.now()})  # not flushed
            return result

        when = datetime(2026, 12, 5, 13, 0)
        with patch.object(SaleOrder, "action_confirm", confirm_leaving_the_date_pending):
            order = self._order(when, confirm=True)
        self.env.flush_all()
        order.invalidate_recordset()
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.date_order, when)
        self.assertFalse(self._listed(order), "a confirmed Saturday order is not today's")
