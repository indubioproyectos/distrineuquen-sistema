"""19.0.1.129.127: «Detalle» of a history row (distri.cuenta.movimiento).

From 01/04/2026 the AgilPedido order was typed into the note lines of the
Online invoices. scripts/online/cargar-detalle-facturas.sh copies those
notes, as text, to the history row of each invoice; the Cuentas app shows
them under «Historia del sistema anterior» only when there are some.
Synthetic data; Online ids far above the real ones."""
import os

from odoo import Command
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.distri_pedido.models.cuenta import detalle_de_notas
from odoo.addons.distri_pedido.tests.common_pedido import ensure_company_chart

BIG = 960_000_000.0
NOTE = "- 3 x Kiel común 20 ($ 36,300.00)\n- 2 x Red Point Común 20 ($ 30,800.00)"


@tagged("post_install", "-at_install", "distri_cuentas_app")
class TestV129127DetalleHistoria(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_company_chart(cls.env)
        company = cls.env.company
        cls.admin_u = new_test_user(
            cls.env, login="detalle_admin", name="Detalle Admin",
            groups="base.group_user,distri_pedido.grupo_administracion",
            company_id=company.id, company_ids=[Command.set(company.ids)])
        cls.partner = cls.env["res.partner"].create({
            "name": "DETALLE PRUEBA", "customer_rank": 1, "ref": "ODOO-991271"})
        Mov = cls.env["distri.cuenta.movimiento"].sudo()

        def row(origin, number, **extra):
            return Mov.create(dict(
                partner_id=cls.partner.id, fecha="2026-04-01", comprobante=number,
                concepto=number, tipo="factura", debe=BIG + origin, haber=0.0,
                origen_id=origin, **extra))

        cls.with_note = row(9912701, "0001/2026/91271", detalle=NOTE)
        cls.without = row(9912702, "0001/2026/91272")
        cls.free = row(9912703, "0001/2026/91273")
        cls.filled = row(9912704, "0001/2026/91274", detalle="Cargado antes")
        cls.twin_a = row(9912705, "0001/2026/91275")
        cls.twin_b = row(9912706, "0001/2026/91275")
        cls.renamed = row(9912707, "0001/2026/91277 corregida")

    def _app(self):
        return self.env["distri.account.app"].with_user(self.admin_u)

    # ------------------------------------------------------------ field

    def test_field_is_readonly_text_not_copied(self):
        field = self.env["distri.cuenta.movimiento"]._fields["detalle"]
        self.assertEqual(field.type, "text")
        self.assertEqual(field.string, "Detalle")
        self.assertTrue(field.readonly)
        self.assertFalse(field.copy)
        self.assertFalse(self.with_note.copy().detalle)

    # ------------------------------------------------------------ Cuentas app

    def test_app_line_carries_the_detalle_only_when_set(self):
        detail = self._app().app_line(self.partner.id, "online:9912701")
        self.assertEqual(detail["online"]["detalle"], NOTE, "kept as typed, line breaks included")
        self.assertEqual(self._app().app_line(self.partner.id, "online:9912702")["online"]["detalle"], "")

    def test_line_endpoint_returns_the_detalle(self):
        self.authenticate(self.admin_u.login, self.admin_u.login)
        res = self.url_open("/cuentas/api/line?id=%d&key=online:9912701" % self.partner.id)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["data"]["online"]["detalle"], NOTE)

    def test_app_draws_the_detalle_only_when_there_is_one(self):
        root = os.path.join(get_module_path("distri_pedido"), "static", "src", "cuentas")
        with open(os.path.join(root, "cuentas_app.js"), encoding="utf-8") as handle:
            js = handle.read()
        block = js[js.index("Historia del sistema anterior"):js.index("if (L.route_return)")]
        self.assertIn("L.online.detalle ?", block, "no «Detalle» block for an empty one")
        self.assertIn("h(L.online.detalle)", block, "escaped, never raw HTML")
        with open(os.path.join(root, "cuentas_app.css"), encoding="utf-8") as handle:
            css = handle.read()
        rule = css[css.index(".detalle{"):]
        self.assertIn("white-space:pre-line", rule[:rule.index("}")])

    # ------------------------------------------------------------ loader

    def test_notes_become_one_text(self):
        self.assertEqual(detalle_de_notas(["  - 1 x A\n- 2 x B ", "", None, "CAMBIOS"]),
                         "- 1 x A\n- 2 x B / CAMBIOS")
        self.assertEqual(detalle_de_notas(["Términos y condiciones: https://x", "  "]), "")
        self.assertEqual(detalle_de_notas(["Hola", "Hola"]), "Hola", "a repeated note once")

    def _items(self):
        return [
            {"move": "0001/2026/91273", "lines": [9912703], "notes": ["- 1 x A", "CAMBIOS"]},
            {"move": "0001/2026/91274", "lines": [9912704], "notes": ["otra cosa"]},
            {"move": "0001/2026/91275", "lines": [9912705, 9912706], "notes": ["x"]},
            {"move": "0001/2026/91276", "lines": [9912799], "notes": ["x"]},
            {"move": "0001/2026/91277", "lines": [9912707], "notes": ["x"]},
            {"move": "0001/2026/91278", "lines": [9912703], "notes": ["x"]},
            {"move": "0001/2026/91279", "lines": [], "notes": ["  "]},
        ]

    def test_loader_matches_by_online_line_and_number(self):
        Mov = self.env["distri.cuenta.movimiento"]
        dry = Mov._distri_load_detalle(self._items())
        self.assertEqual((dry["candidates"], dry["matched"], dry["to_fill"], dry["already_filled"],
                          dry["empty_notes"]), (7, 2, 1, 1, 1))
        self.assertEqual(sorted(dry["skipped"]), [
            ("0001/2026/91275", "2 filas"),
            ("0001/2026/91276", "sin fila en la historia"),
            ("0001/2026/91277", "sin fila en la historia"),
            ("0001/2026/91278", "sin fila en la historia"),
        ])
        self.assertFalse(self.free.detalle, "a dry run writes nothing")

        done = Mov._distri_load_detalle(self._items(), apply=True)
        self.assertEqual(done["to_fill"], 1)
        self.assertEqual(self.free.detalle, "- 1 x A / CAMBIOS")
        self.assertEqual(self.filled.detalle, "Cargado antes", "never overwritten")
        self.assertFalse(self.twin_a.detalle or self.twin_b.detalle or self.renamed.detalle)

        again = Mov._distri_load_detalle(self._items(), apply=True)
        self.assertEqual((again["matched"], again["to_fill"], again["already_filled"]), (2, 0, 2))

    def test_loader_reaches_archived_rows(self):
        self.free.active = False
        Mov = self.env["distri.cuenta.movimiento"]
        done = Mov._distri_load_detalle(self._items()[:1], apply=True)
        self.assertEqual(done["to_fill"], 1)
        self.assertEqual(self.free.detalle, "- 1 x A / CAMBIOS")
