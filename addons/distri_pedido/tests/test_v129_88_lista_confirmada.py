"""19.0.1.129.88 (owner, 30/11): «Preasignada / Confirmada» on the customer's
price list in «Listas y accesos» (models/lista_confirmada.py).

- The migration marks every customer whose list is not plain General
  «preasignada» (idempotent), General ones stay empty.
- «Confirmar lista», «Aplicar», «Carga inicial» and «Habilitar revendedor» by
  the group confirm it (who, when, chatter); anybody else is refused or
  leaves it «preasignada»; plain General clears it.
- «Editar venta» changing the customer of a sale does not touch it.
- /listas: filter «Sin confirmar (N)» and a chip per row.
Synthetic data only."""
import re

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.models.listas_distri import GRUPO_LISTAS, SIN_CONFIRMAR
from odoo.addons.distri_pedido.tests.test_v129_86_editar_cliente import ClienteCommon

TAGS = ("post_install", "-at_install", "distri_v129_88")


@tagged(*TAGS)
class TestV12988ListaConfirmada(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.listas, _hecho = env["distri.listas"]._asegurar_estructura()
        cls.general = cls.listas["general"]
        currency = env.company.currency_id.id
        cls.revendedor = env["product.pricelist"].create({
            "name": "Revendedor Prueba188", "currency_id": currency, "distri_mayorista": True})

        def user(login, groups):
            return new_test_user(env, login=login, name=login.replace("_", " ").title(),
                                 groups="base.group_user," + groups)

        cls.gonzalo = user("gonzalo_188", "distri_pedido.grupo_gerencia," + GRUPO_LISTAS)
        cls.administracion = user("admin_188", "distri_pedido.grupo_administracion")
        Partner = env["res.partner"]

        def cliente(nombre, lista, oculta=False):
            return Partner.create({"name": nombre, "company_type": "company",
                                   "customer_rank": 1, "distri_lista_oculta": oculta,
                                   "property_product_pricelist": lista.id})

        cls.de_general = cliente("Kiosco General Prueba188", cls.general)
        cls.de_s3 = cliente("Distri S3 Prueba188", cls.listas["c_s3_1"], True)
        cls.de_otra = cliente("Revendedor Otra Prueba188", cls.revendedor, True)

    def _listas(self, user=None):
        return self.env["distri.listas"].with_user(user or self.gonzalo)

    def _dice(self, socio, texto):
        return any(texto in (m.body or "") for m in socio.message_ids)

    def _marca(self, socio):
        socio.invalidate_recordset()
        return (socio.distri_lista_estado, socio.distri_lista_confirmada_por_id,
                bool(socio.distri_lista_confirmada_el))

    def _token(self, url):
        html = self.url_open(url).text
        return html, re.search(r'name="csrf_token"[^>]*? value="([^"]+)"', html).group(1)

    # --------------------------------------------------------- migration

    def test_migration_marks_non_general_and_is_idempotent(self):
        self.assertEqual(self.de_s3.distri_lista_estado, "preasignada", "created by a script")
        (self.de_general | self.de_s3 | self.de_otra).write({"distri_lista_estado": False})
        marcados = self.env["distri.listas"]._migrar_lista_preasignada()
        self.assertIn(self.de_s3, marcados)
        self.assertIn(self.de_otra, marcados)
        self.assertNotIn(self.de_general, marcados)
        self.assertEqual(self._marca(self.de_general), (False, self.env["res.users"], False))
        self.assertEqual(self._marca(self.de_s3)[0], "preasignada")
        self.assertEqual(self._marca(self.de_otra)[0], "preasignada")
        self.assertFalse(self.env["distri.listas"]._migrar_lista_preasignada())
        # a confirmed one is never touched again
        self._listas()._confirmar_lista(self.de_s3)
        self.assertFalse(self.env["distri.listas"]._migrar_lista_preasignada())
        self.assertEqual(self._marca(self.de_s3)[0], "confirmada")

    # ------------------------------------------------------ confirmation

    def test_confirm_by_the_group_with_who_when_and_chatter(self):
        lista = self.de_s3.property_product_pricelist
        self.assertTrue(self._listas()._confirmar_lista(self.de_s3))
        self.assertEqual(self._marca(self.de_s3), ("confirmada", self.gonzalo, True))
        self.assertEqual(self.de_s3.property_product_pricelist, lista, "the list stays")
        self.assertTrue(self._dice(self.de_s3, "por Gonzalo 188"))
        self.assertIn("Lista confirmada", self.de_s3.message_ids[:1].body)
        self.assertFalse(self._listas()._confirmar_lista(self.de_s3), "already confirmed")

    def test_confirm_on_the_screen(self):
        self.authenticate("gonzalo_188", "gonzalo_188")
        url = "/listas/cliente/%s" % self.de_otra.id
        html, token = self._token(url)
        self.assertIn("Confirmar lista", html)
        self.assertIn("Lista preasignada", html)
        res = self.url_open(url + "/confirmar", data={"csrf_token": token})
        self.assertEqual(res.status_code, 200)
        self.assertIn("Listo: lista confirmada.", res.text)
        self.assertIn("Confirmada por Gonzalo 188 el", res.text)
        self.assertNotIn("Confirmar lista", res.text)
        self.assertEqual(self._marca(self.de_otra)[:2], ("confirmada", self.gonzalo))

    def test_others_are_refused_and_nothing_changes(self):
        with self.assertRaises(AccessError):
            self._listas(self.administracion)._confirmar_lista(self.de_s3)
        self.assertEqual(self._marca(self.de_s3), ("preasignada", self.env["res.users"], False))
        with self.assertRaisesRegex(UserError, "nada que confirmar"):
            self._listas()._confirmar_lista(self.de_general)
        self.assertFalse(self._marca(self.de_general)[0])
        self.authenticate("admin_188", "admin_188")
        html = self.url_open("/tablero").text
        token = re.search(r'name="csrf[-_]token"[^>]*? (?:value|content)="([^"]+)"', html).group(1)
        res = self.url_open("/listas/cliente/%s/confirmar" % self.de_s3.id,
                            data={"csrf_token": token})
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self._marca(self.de_s3)[0], "preasignada")

    # ------------------------------------------------------ list changes

    def test_applying_in_listas_confirms_and_general_clears(self):
        self.authenticate("gonzalo_188", "gonzalo_188")
        url = "/listas/cliente/%s" % self.de_general.id
        _html, token = self._token(url)
        res = self.url_open(url, data={"csrf_token": token, "categoria": "s4_1"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.de_general.property_product_pricelist, self.listas["c_s4_1"])
        self.assertEqual(self._marca(self.de_general), ("confirmada", self.gonzalo, True))
        cambio = self.de_general.message_ids.filtered(lambda m: "Lista cambiada" in (m.body or ""))
        self.assertEqual(len(cambio), 1, "one line: changed and confirmed")
        self.assertIn("Lista confirmada</b> por Gonzalo 188", cambio.body)
        # back to plain General: no mark
        self._listas()._aplicar_categoria(self.de_general, "ninguno_0")
        self.assertEqual(self._marca(self.de_general), (False, self.env["res.users"], False))

    def test_any_other_change_makes_it_preasignada(self):
        self._listas()._confirmar_lista(self.de_s3)
        # a script (superuser), or the contact form: not through /listas
        self.de_s3.write({"property_product_pricelist": self.listas["c_s2_1"].id})
        self.assertEqual(self._marca(self.de_s3), ("preasignada", self.env["res.users"], False))
        self.assertTrue(self._dice(self.de_s3, "a Sarandí 2 + May general por"))
        self.assertIn("(sin confirmar)", self.de_s3.message_ids[:1].body)
        # a write that changes nothing keeps the mark and posts nothing
        self._listas()._confirmar_lista(self.de_s3)
        n = len(self.de_s3.message_ids)
        self.de_s3.write({"distri_lista_oculta": True})
        self.assertEqual(self._marca(self.de_s3)[0], "confirmada")
        self.assertEqual(len(self.de_s3.message_ids), n)
        # to plain General by any path: cleared
        self.de_s3.write({"property_product_pricelist": self.general.id,
                          "distri_lista_oculta": False})
        self.assertFalse(self._marca(self.de_s3)[0])
        # applied by the superuser (a migration): preasignada, not confirmed
        self.env["distri.listas"]._aplicar_categoria(self.de_s3, "s3_0")
        self.assertEqual(self._marca(self.de_s3)[0], "preasignada")

    def test_csv_initial_load_confirms(self):
        contenido = "\n".join([
            "id;categoria;lista",
            "%s;Sarandí 3;" % self.de_general.id,
            "%s;Otra lista;%s" % (self.de_otra.id, self.revendedor.name),
        ]).encode()
        aplicadas, filas = self._listas()._aplicar_csv(contenido)
        self.assertEqual(aplicadas, 1)
        self.assertEqual(self._marca(self.de_general)[:2], ("confirmada", self.gonzalo))
        # the same list stated in the file: confirmed too
        self.assertEqual(self._marca(self.de_otra)[:2], ("confirmada", self.gonzalo))
        self.assertEqual(filas[1]["mensaje"], "Sin cambios: lista confirmada.")

    def test_enable_reseller(self):
        def habilitar(user, partner):
            action = partner.with_user(user).action_distri_enable_reseller()
            wizard = self.env[action["res_model"]].with_user(user).with_context(
                action["context"]).create({"pricelist_id": self.revendedor.id})
            wizard.action_confirm()

        habilitar(self.gonzalo, self.de_general)
        self.assertEqual(self._marca(self.de_general), ("confirmada", self.gonzalo, True))
        self.assertIn("habilitado", self.de_general.message_ids[:1].body)
        otro = self.env["res.partner"].create({"name": "Otro Revendedor Prueba188",
                                               "company_type": "company", "customer_rank": 1})
        habilitar(self.administracion, otro)
        self.assertEqual(self._marca(otro)[0], "preasignada", "not by the group")

    # ------------------------------------------------------------ screen

    def test_clientes_filter_and_chips(self):
        self._listas()._confirmar_lista(self.de_otra)
        filas, total = self._listas()._clientes_pagina("Prueba188", SIN_CONFIRMAR)
        self.assertEqual([f["socio"] for f in filas], [self.de_s3])
        self.assertEqual(total, 1)
        self.authenticate("gonzalo_188", "gonzalo_188")
        html = self.url_open("/listas?q=Prueba188").text
        self.assertRegex(html, r"Sin confirmar \(\d+\)")
        self.assertIn('class="dn-chip dn-chip--warn ls-estado">Preasignada', html)
        self.assertIn('class="dn-chip dn-chip--ok ls-estado">Confirmada', html)
        html = self.url_open("/listas?q=Prueba188&cat=sin_confirmar").text
        self.assertIn("Distri S3 Prueba188", html)
        self.assertNotIn("Revendedor Otra Prueba188", html)
        self.assertNotIn("Kiosco General Prueba188", html)
        # the other filters keep working
        html = self.url_open("/listas?q=Prueba188&cat=otra").text
        self.assertIn("Revendedor Otra Prueba188", html)
        self.assertNotIn("Distri S3 Prueba188", html)


@tagged(*TAGS)
class TestV12988EditarVenta(ClienteCommon):

    def test_changing_the_customer_of_a_sale_keeps_the_marks(self):
        self.nuevo.write({"distri_lista_estado": "confirmada",
                          "distri_lista_confirmada_por_id": self.editor.id})
        antes = {p: (p.distri_lista_estado, p.distri_lista_confirmada_por_id)
                 for p in (self.cliente, self.nuevo)}
        order = self._packed()
        self._cambiar(order)
        self.env.invalidate_all()
        self.assertEqual(order.partner_id, self.nuevo)
        for socio, marca in antes.items():
            self.assertEqual((socio.distri_lista_estado,
                              socio.distri_lista_confirmada_por_id), marca)
