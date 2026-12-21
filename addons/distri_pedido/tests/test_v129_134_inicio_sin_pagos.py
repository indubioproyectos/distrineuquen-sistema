"""19.0.1.129.134: the Inicio (/tablero) no longer shows «Pagos sin aplicar».

Counting it ran `distri.a.cuenta._pendientes()` (a plan per candidate
customer, ~1300 queries) on most Inicio loads of administración. The list
itself stays at /tablero/pagos-sin-aplicar. Synthetic data only.
"""
from unittest.mock import patch

from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.addons.distri_pedido.models.aplicar_a_cuenta import DistriACuenta
from odoo.tests import new_test_user, tagged


@tagged("post_install", "-at_install", "distri_v129_134")
class TestV129134InicioSinPagos(AccountTestInvoicingHttpCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = new_test_user(
            cls.env, login="admin_v134", name="Admin 134",
            groups="base.group_user,distri_pedido.grupo_administracion",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])

    def test_inicio_never_computes_the_pending_credits(self):
        self.authenticate(self.admin.login, self.admin.login)
        with patch.object(DistriACuenta, "_pendientes",
                          side_effect=AssertionError("the Inicio must not plan credits")):
            res = self.url_open("/tablero")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("Pagos sin aplicar", res.text)
        self.assertNotIn("pagos-sin-aplicar", res.text)

    def test_the_list_is_still_reachable(self):
        self.authenticate(self.admin.login, self.admin.login)
        res = self.url_open("/tablero/pagos-sin-aplicar")
        self.assertEqual(res.status_code, 200)
