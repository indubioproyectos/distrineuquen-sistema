"""19.0.1.129.130: Reparto › Encomiendas groups the parcel screens
(«Despachadas», «Guías», «Transportistas»). The moved menus keep their xml
ids and their groups; «Transportistas» stays a Sistemas-only menu."""
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.models.menus_sistemas import SISTEMAS_ONLY_MENUS


@tagged("post_install", "-at_install", "distri_encomiendas", "distri_v129_130")
class TestV129130MenuEncomiendas(TransactionCase):

    def test_submenu_under_reparto_with_its_children(self):
        root = self.env.ref("distri_pedido.menu_reparto_root")
        sub = self.env.ref("distri_pedido.menu_reparto_encomiendas")
        self.assertEqual(sub.parent_id, root)
        self.assertEqual(sub.name, "Encomiendas")
        self.assertFalse(sub.action)
        children = sub.child_id.sorted("sequence")
        self.assertEqual(children.mapped("name"), ["Despachadas", "Guías", "Transportistas"])
        self.assertEqual(children, self.env.ref("distri_pedido.menu_reparto_parcels")
                         | self.env.ref("distri_pedido.menu_reparto_parcel_guides")
                         | self.env.ref("distri_pedido.menu_reparto_carriers"))
        self.assertEqual(children[0].action, self.env.ref("distri_pedido.action_parcel"))
        self.assertEqual(children[1].action,
                         self.env.ref("distri_pedido.action_parcel_guide_send"))
        self.assertEqual(children[2].action, self.env.ref("distri_pedido.action_carrier"))

    def test_groups_kept_and_general_expenses_stay_at_reparto(self):
        self.assertEqual(self.env.ref("distri_pedido.menu_reparto_parcel_guides").group_ids,
                         self.env.ref("distri_pedido.grupo_administracion"))
        self.assertFalse(self.env.ref("distri_pedido.menu_reparto_parcels").group_ids)
        self.assertIn("distri_pedido.menu_reparto_carriers", SISTEMAS_ONLY_MENUS)
        self.assertEqual(self.env.ref("distri_pedido.menu_reparto_expenses").parent_id,
                         self.env.ref("distri_pedido.menu_reparto_root"))
