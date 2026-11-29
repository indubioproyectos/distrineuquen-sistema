"""19.0.1.129.59.1 (item 6, owner): the WhatsApp typed on a web order goes
to its customer when he has none.

When an order whose typed number (distri_wa_phone, else distri_telefono) is
assigned to a real customer, or confirmed for one, and that customer's
distri_whatsapp is empty, the number is copied normalized (ar_phone.
normalize_whatsapp) with the chatter line «WhatsApp cargado desde el pedido
SXXXXX». Never over an existing number, never a staff user's number and
never one another customer already has. Synthetic data only."""
from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged

TIPEADO = "299 155 012 345"          # as a customer types it
NORMALIZADO = "+5492995012345"


@tagged("post_install", "-at_install", "distri_v129_59_1")
class TestV129591WhatsappCliente(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.env["ir.config_parameter"].sudo().set_param(
            "distri_pedido.pedido_requiere_whatsapp", "0")
        cls.generico = env["res.partner"]._distri_generic_partner_for()
        cls.product = env["product.product"].create({
            "name": "Producto WA 1591", "type": "consu", "list_price": 10.0})
        cls.cliente = env["res.partner"].create({
            "name": "Kiosco WA 1591", "company_type": "company", "customer_rank": 1})
        cls.staff = new_test_user(env, login="staff_wa_1591", name="Staff WA 1591",
                                  groups="base.group_user,distri_pedido.grupo_vendedor")

    def _order(self, partner=None, telefono=TIPEADO, **extra):
        vals = {"partner_id": (partner or self.generico).id, "distri_telefono": telefono,
                "order_line": [Command.create({"product_id": self.product.id,
                                               "product_uom_qty": 1, "price_unit": 10})]}
        vals.update(extra)
        return self.env["sale.order"].create(vals)

    def _assign(self, order, partner=None):
        order.with_context(distri_asignar_cliente=True).write(
            {"partner_id": (partner or self.cliente).id})

    def _bodies(self, partner):
        return " ".join(str(m.body) for m in partner.message_ids)

    def test_assignment_copies_the_typed_number(self):
        order = self._order()
        self._assign(order)
        self.assertEqual(self.cliente.distri_whatsapp, NORMALIZADO)
        self.assertIn("WhatsApp cargado desde el pedido %s" % order.name,
                      self._bodies(self.cliente))

    def test_confirmation_for_a_customer_copies_it(self):
        order = self._order(partner=self.cliente)
        self.assertFalse(self.cliente.distri_whatsapp)
        order.action_confirm()
        self.assertEqual(self.cliente.distri_whatsapp, NORMALIZADO)

    def test_existing_number_is_never_overwritten(self):
        self.cliente.distri_whatsapp = "+5492994000000"
        order = self._order()
        self._assign(order)
        order.action_confirm()
        self.assertEqual(self.cliente.distri_whatsapp, "+5492994000000")
        self.assertNotIn("WhatsApp cargado desde el pedido", self._bodies(self.cliente))

    def test_staff_number_is_not_copied(self):
        self.staff.partner_id.phone = "2995012345"
        order = self._order()
        self._assign(order)
        self.assertFalse(self.cliente.distri_whatsapp)
        self.staff.partner_id.phone = False
        self.staff.sudo().distri_whatsapp_vendedor = "+54 9 299 501-2345"
        self._assign(self._order(), self.cliente)
        self.assertFalse(self.cliente.distri_whatsapp)

    def test_number_of_another_customer_is_not_copied(self):
        self.env["res.partner"].create({"name": "Otro WA 1591", "customer_rank": 1,
                                        "distri_whatsapp": NORMALIZADO})
        self._assign(self._order())
        self.assertFalse(self.cliente.distri_whatsapp)

    def test_unreadable_number_is_skipped(self):
        self._assign(self._order(telefono="12"))
        self.assertFalse(self.cliente.distri_whatsapp)

    def test_verified_number_wins_over_the_typed_one(self):
        order = self._order(distri_wa_phone="5492995099999")
        self._assign(order)
        self.assertEqual(self.cliente.distri_whatsapp, "+5492995099999")
