"""19.0.1.129.90 (owner, 30/11): friendlier web-access logins.

- The login is «distrineuquen-<n>»: n from the Odoo Online code
  («ODOO-821» -> 821), else the partner id; «Crear acceso» uses it.
- The migration gives every active top-level customer with the hidden list a
  portal user: creates the missing ones, renames the existing ones (password
  and active/inactive kept), skips a login taken by another user, leaves
  General customers alone, and is idempotent.
- The user created is portal and only reads its own hidden list.
- The customer card links work for these customers.
Synthetic data only."""
import re

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.models.listas_distri import GRUPO_LISTAS

TAGS = ("post_install", "-at_install", "distri_v129_90")


@tagged(*TAGS)
class TestV12990UsuariosWeb(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.listas, _hecho = env["distri.listas"]._asegurar_estructura()
        cls.general = cls.listas["general"]
        cls.revendedor = env["product.pricelist"].create({
            "name": "Revendedor Prueba190", "currency_id": env.company.currency_id.id,
            "distri_mayorista": True})
        cls.gonzalo = new_test_user(env, login="gonzalo_190", name="Gonzalo 190",
                                    groups="base.group_user,distri_pedido.grupo_gerencia,"
                                    + GRUPO_LISTAS)
        cls.portal = env.ref("base.group_portal")
        Partner = env["res.partner"]

        def cliente(nombre, ref=False, lista=None, oculta=True, **extra):
            return Partner.create(dict({
                "name": nombre, "company_type": "company", "customer_rank": 1, "ref": ref,
                "distri_lista_oculta": oculta,
                "property_product_pricelist": (lista or cls.listas["c_s3_1"]).id}, **extra))

        cls.con_ref = cliente("Con Codigo Prueba190", "ODOO-9821")
        cls.sin_ref = cliente("Sin Codigo Prueba190", lista=cls.revendedor)
        cls.con_usuario = cliente("Marroni Prueba190", " odoo-9145 ")
        cls.inactivo = cliente("Inactivo Prueba190", "ODOO-9822")
        cls.general_ = cliente("General Prueba190", "ODOO-9900", cls.general, oculta=False)
        cls.ocupado = cliente("Ocupado Prueba190", "ODOO-9555")
        cls.archivado = cliente("Archivado Prueba190", "ODOO-9556", active=False)
        cls.contacto = Partner.create({"name": "Contacto Prueba190",
                                       "parent_id": cls.con_ref.id})

        def usuario(socio, login, clave, active=True):
            return env["res.users"].with_context(no_reset_password=True).create({
                "name": socio.name, "login": login, "password": clave, "partner_id": socio.id,
                "group_ids": [Command.set([cls.portal.id])], "active": active})

        cls.marroni = usuario(cls.con_usuario, "marroni9145", "vieja-clave-9145")
        cls.con_usuario.distri_usuario_id = cls.marroni
        # not linked through distri_usuario_id: found by its company
        cls.viejo_inactivo = usuario(cls.inactivo, "odoo-9822", "otra-clave-9822", False)
        cls.inactivo.active = True  # creating an inactive user archives its partner
        cls.otro = new_test_user(env, login="distrineuquen-9555", name="Otro Prueba190")

    def _migrar(self):
        return self.env["res.partner"]._distri_migrar_usuarios_web()

    # ------------------------------------------------------------- login

    def test_login_from_ref_or_id(self):
        self.assertEqual(self.con_ref._distri_login_web(), "distrineuquen-9821")
        self.assertEqual(self.con_usuario._distri_login_web(), "distrineuquen-9145")
        self.assertEqual(self.sin_ref._distri_login_web(), "distrineuquen-%s" % self.sin_ref.id)
        self.assertEqual(self.contacto._distri_login_web(), "distrineuquen-9821",
                         "a contact takes its company's")
        otro_codigo = self.env["res.partner"].create({"name": "Ref Rara Prueba190",
                                                      "ref": "ODOO-12-B"})
        self.assertEqual(otro_codigo._distri_login_web(), "distrineuquen-%s" % otro_codigo.id)

    # --------------------------------------------------------- migration

    def test_migration_creates_renames_skips_and_is_idempotent(self):
        res = self._migrar()
        creados = res["creados"]
        self.assertIn(self.con_ref, creados)
        self.assertIn(self.sin_ref, creados)
        for socio, login in ((self.con_ref, "distrineuquen-9821"),
                             (self.sin_ref, "distrineuquen-%s" % self.sin_ref.id)):
            usuario = socio.distri_usuario_id
            self.assertEqual(usuario.login, login)
            self.assertTrue(usuario.share and usuario.active and usuario.distri_debe_cambiar_clave)
            self.assertEqual(usuario.group_ids & self.portal, self.portal)
            self.assertFalse(usuario._is_internal())
            self.assertIn("Regenerar contraseña", socio.message_ids[:1].body)
        # 30/11 (owner): an ACTIVE existing user keeps its login and password;
        # only the inactive one is renamed (password and state kept)
        renombrados = dict(res["renombrados"])
        self.assertNotIn(self.con_usuario, renombrados)
        self.assertEqual(dict(res["conservados"])[self.con_usuario], "marroni9145")
        self.assertEqual(renombrados[self.inactivo], "odoo-9822")
        self.assertEqual(self.marroni.login, "marroni9145")
        self.assertTrue(self.marroni.active)
        self.assertEqual(self.con_usuario.distri_usuario_id, self.marroni)
        self.assertEqual(self.viejo_inactivo.login, "distrineuquen-9822")
        self.assertFalse(self.viejo_inactivo.active, "Gonzalo decides")
        self.assertEqual(self.inactivo.distri_usuario_id, self.viejo_inactivo)
        self.assertIn(self.inactivo, res["inactivos"])
        self.assertNotIn(self.con_usuario, creados | res["inactivos"])
        self.authenticate("marroni9145", "vieja-clave-9145")
        # a taken login: skipped, the other user untouched
        salteados = dict(res["salteados"])
        self.assertIn("distrineuquen-9555", salteados[self.ocupado])
        self.assertFalse(self.ocupado.distri_usuario_id)
        self.assertEqual(self.otro.login, "distrineuquen-9555")
        # General, archived and contacts get nothing
        for socio in (self.general_, self.archivado, self.contacto):
            self.assertFalse(socio.distri_usuario_id, socio.name)
            self.assertNotIn(socio, creados)
        self.assertFalse(self.env["res.users"].with_context(active_test=False).search(
            [("login", "in", ("distrineuquen-9900", "distrineuquen-9556"))]))
        # idempotent
        usuarios = {s: s.distri_usuario_id for s in (self.con_ref, self.sin_ref, self.inactivo)}
        otra = self._migrar()
        self.assertFalse(otra["creados"])
        self.assertFalse(otra["renombrados"])
        self.assertEqual(otra["inactivos"] & self.inactivo, self.inactivo)
        for socio, usuario in usuarios.items():
            self.assertEqual(socio.distri_usuario_id, usuario)

    def test_created_user_reads_only_its_own_hidden_list(self):
        self._migrar()
        usuario = self.con_ref.distri_usuario_id
        self.assertEqual(usuario.distri_lista_cliente_id, self.listas["c_s3_1"])
        listas = self.env["product.pricelist"].with_user(usuario).search([])
        self.assertIn(self.listas["c_s3_1"], listas)
        self.assertIn(self.general, listas)
        self.assertNotIn(self.revendedor, listas)
        self.assertNotIn(self.listas["c_s4_1"], listas)
        Item = self.env["product.pricelist.item"].with_user(usuario)
        self.assertFalse(Item.search([("pricelist_id", "=", self.revendedor.id)]))
        self.assertFalse(Item.search([("pricelist_id", "=", self.listas["c_s4_1"].id)]))
        # the other customer's user reads its own one, not this one
        otro = self.sin_ref.distri_usuario_id
        listas = self.env["product.pricelist"].with_user(otro).search([])
        self.assertIn(self.revendedor, listas)
        self.assertNotIn(self.listas["c_s3_1"], listas)

    # ------------------------------------------------------------ screen

    def _token(self, url):
        html = self.url_open(url).text
        return html, re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)

    def test_crear_acceso_uses_the_format_and_card_links_work(self):
        nuevo = self.env["res.partner"].create({
            "name": "Nuevo Prueba190", "company_type": "company", "customer_rank": 1,
            "ref": "ODOO-9777", "vat": "30-71234567-9", "distri_lista_oculta": True,
            "property_product_pricelist": self.listas["c_s3_1"].id})
        self.authenticate("gonzalo_190", "gonzalo_190")
        html, token = self._token("/listas/accesos")
        self.assertIn("Nuevo Prueba190", html)
        self.assertNotIn("sin CUIT", html)
        res = self.url_open("/listas/accesos/%s" % nuevo.id,
                            data={"accion": "crear", "csrf_token": token})
        self.assertEqual(res.status_code, 200)
        self.assertIn("distrineuquen-9777", res.text)
        self.assertEqual(nuevo.distri_usuario_id.login, "distrineuquen-9777")
        self.assertTrue(nuevo.distri_usuario_id.share)
        # a taken login fails loudly and creates nothing
        self.con_ref.distri_lista_oculta = True
        new_test_user(self.env, login="distrineuquen-9821", name="Duenio Prueba190")
        res = self.url_open("/listas/accesos/%s" % self.con_ref.id,
                            data={"accion": "crear", "csrf_token": token})
        self.assertIn("ya lo tiene «Duenio Prueba190»", res.text)
        self.assertFalse(self.con_ref.distri_usuario_id)
        # the customer's card and contact form, after the migration
        self._migrar()
        for socio in (self.sin_ref, self.con_usuario):
            self.assertIn('href="/clientes/%s"' % socio.id,
                          self.url_open("/listas/cliente/%s" % socio.id).text)
            for url in ("/clientes/%s" % socio.id, "/clientes/%s/editar" % socio.id):
                res = self.url_open(url)
                self.assertEqual(res.status_code, 200, url)
                self.assertIn(socio.name, res.text, url)
