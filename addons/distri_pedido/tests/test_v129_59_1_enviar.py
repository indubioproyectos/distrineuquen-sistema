"""19.0.1.129.59.1 (#6): «Nueva venta»'s last page sends the order by WhatsApp
again, as /pedido did before 19.0.1.129.35.

- «Enviar a la empresa» (wa.me to the company's number with the order's
  text) while the order is still to be sent; a tap posts to
  /pedido/<token>/enviado-empresa and the step goes away;
- «Enviar al cliente» on every sale that is not cancelled, also the counter
  and «Ya entregado» ones (they never had distri_wa_state == "staff").
Phone page (/nueva-venta/hecho/<id>) and PC summary
(/nueva-venta/planilla/venta/<id>). Synthetic data only."""
import re

from odoo.tests import tagged

from odoo.addons.distri_pedido.models.reparto_cliente import today_ar
from odoo.addons.distri_pedido.tests.test_v129_53_planilla import PlanillaCase


@tagged("post_install", "-at_install", "distri_v129_59_1")
class TestV129591Enviar(PlanillaCase):

    def _ya_entregado(self):
        return self._order_of(self._crear("entregado", fecha=str(today_ar()),
                                          motivo="Ya entregado: lo llevó el dueño"))

    def test_phone_done_page_offers_both_sends(self):
        self._flags()
        self._login(self.admin)
        order = self._ya_entregado()
        self.assertNotEqual(order.distri_wa_state, "staff")
        page = self.url_open("/nueva-venta/hecho/%s" % order.id).text
        self.assertIn("Enviar al cliente por WhatsApp", page)
        self.assertIn("Enviar a la empresa", page)
        self.assertTrue(order.access_token)
        enviado = "/pedido/%s/enviado-empresa" % order.access_token
        self.assertIn('data-enviado-url="%s"' % enviado, page)
        self.assertRegex(page, r'href="https://wa\.me/\d+\?text=')
        # the tap marks it sent and the step goes away
        res = self.url_open(enviado, data={"x": "1"})
        self.assertEqual(res.status_code, 200, res.text)
        self.env.invalidate_all()
        self.assertTrue(order.distri_enviado_empresa)
        page = self.url_open("/nueva-venta/hecho/%s" % order.id).text
        self.assertNotIn("data-enviado-url", page)
        self.assertIn("Enviar al cliente por WhatsApp", page)

    def test_pc_summary_offers_both_sends(self):
        self._flags()
        self._login(self.admin)
        order = self._ya_entregado()
        v = self._venta(order)
        self.assertTrue(v["enviar"].startswith("https://wa.me/"), v["enviar"])
        self.assertTrue(v["enviar_empresa"].startswith("https://wa.me/"), v["enviar_empresa"])
        self.assertEqual(v["enviado_url"], "/pedido/%s/enviado-empresa" % order.access_token)
        order.sudo()._distri_mark_sent_to_company()
        v = self._venta(order)
        self.assertFalse(v["enviar_empresa"])
        self.assertTrue(v["enviar"])

    def test_customer_without_whatsapp_still_gets_the_link(self):
        """No number: the seller's WhatsApp opens to pick the chat."""
        self._flags()
        self._login(self.admin)
        self.cliente.sudo().write({"distri_whatsapp": False, "phone": False})
        order = self._ya_entregado()
        v = self._venta(order)
        self.assertTrue(re.match(r"https://wa\.me/\d*\?text=", v["enviar"]), v["enviar"])

    def test_cancelled_sale_offers_nothing(self):
        self._flags()
        self._login(self.admin)
        order = self._order_of(self._crear("presupuesto"))
        order.sudo()._action_cancel()
        v = self._venta(order)
        self.assertFalse(v["enviar"])
        self.assertFalse(v["enviar_empresa"])
        page = self.url_open("/nueva-venta/hecho/%s" % order.id).text
        self.assertNotIn("Enviar al cliente por WhatsApp", page)
        self.assertNotIn("data-enviado-url", page)
