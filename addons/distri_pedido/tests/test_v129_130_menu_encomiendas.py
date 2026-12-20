"""19.0.1.129.130: Reparto › Encomiendas groups the parcel screens
(«Despachadas», «Guías», «Transportistas»). The moved menus keep their xml
ids and their groups; «Transportistas» stays a Sistemas-only menu. The
Inicio tile «Encomiendas» opens «Guías» (administración and gerencia)."""
from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.distri_pedido.controllers import tablero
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


@tagged("post_install", "-at_install", "distri_encomiendas", "distri_v129_130")
class TestV129130TileEncomiendas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = {"company_id": cls.env.company.id,
                   "company_ids": [Command.set(cls.env.company.ids)]}

        def user(login, groups):
            return new_test_user(cls.env, login=login, name=login.replace("_", " ").title(),
                                 groups="base.group_user," + groups, **company)

        cls.admin = user("admin_v130", "distri_pedido.grupo_administracion")
        cls.gerente = user("gerente_v130", "distri_pedido.grupo_gerencia")
        cls.seller = user("vendedor_v130", "distri_pedido.grupo_vendedor")
        cls.driver = user("chofer_v130", "distri_pedido.grupo_reparto")

    def _keys(self, user):
        return [t["key"] for t in tablero.staff_tiles(self.env(user=user))]

    def test_tile_for_administracion_and_gerencia_only(self):
        guides = self.env.ref("distri_pedido.menu_reparto_parcel_guides")
        for user in (self.admin, self.gerente):
            tiles = tablero.staff_tiles(self.env(user=user))
            [tile] = [t for t in tiles if t["key"] == "encomiendas"]
            self.assertEqual((tile["title"], tile["subtitle"], tile["glyph"]),
                             ("Encomiendas", "Guías despachadas y envío por WhatsApp", "box"))
            self.assertEqual(tile["menu_id"], guides.id)
            # 19.0.1.129.131: the tile opens /encomiendas (the menu stays its own)
            self.assertEqual(tile["url"], "/encomiendas")
        for user in (self.seller, self.driver):
            self.assertNotIn("encomiendas", self._keys(user), user.login)

    def test_order_group_and_no_second_reparto_app(self):
        keys = self._keys(self.admin)
        self.assertEqual(tablero.DEFAULT_TILE_ORDER.index("encomiendas"),
                         tablero.DEFAULT_TILE_ORDER.index("despacho") + 1)
        if "despacho" in keys:
            self.assertEqual(keys.index("encomiendas"), keys.index("despacho") + 1)
        reparto = dict(tablero.TILE_GROUPS)["Reparto"]
        self.assertEqual(reparto.index("encomiendas"), reparto.index("despacho") + 1)
        groups = {g["label"]: [t["key"] for t in g["tiles"]]
                  for g in tablero.grouped_tiles(tablero.staff_tiles(self.env(user=self.admin)))}
        self.assertIn("encomiendas", groups["Reparto"])
        # its root is the «Reparto» app, already a tile's: not listed again
        env = self.env(user=self.admin)
        tiles = tablero.staff_tiles(env)
        root = self.env.ref("distri_pedido.menu_reparto_root")
        taken = tablero.tile_roots(env, tiles)
        self.assertIn(root.id, taken)
        self.assertNotIn(root.name, [a["title"] for a in tablero.other_apps(env, taken)])

    def test_saved_order_without_the_new_key(self):
        tiles = tablero.staff_tiles(self.env(user=self.admin))
        saved = ",".join(k for k in ("capacitacion", "armado", "despacho") if k in
                         [t["key"] for t in tiles])
        ordered = tablero.apply_user_order(tiles, saved)
        self.assertEqual(sorted(t["key"] for t in ordered), sorted(t["key"] for t in tiles),
                         "nothing lost, nothing doubled")
        keys = [t["key"] for t in ordered]
        self.assertEqual(keys[:len(saved.split(","))], saved.split(","))
        self.assertIn("encomiendas", keys[len(saved.split(",")):])
