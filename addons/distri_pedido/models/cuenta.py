import re

from odoo import api, fields, models


def clave_documento(numero, debe, haber):
    """Identidad de un documento para no contarlo dos veces.

    Un documento puede estar en la historia importada y tambien vivo en Odoo
    (por ejemplo, una factura abierta que se migro para cobrarla): ahi cuenta
    una sola vez y gana el de Odoo. Se compara el numero normalizado MAS el
    importe al debe y al haber: los numeros de Odoo (PBNK1/2026/00001, ...)
    se repiten con los de Odoo Online en otros documentos, y un numero igual
    con otro importe es otro documento que no se puede descartar.
    Sin numero no hay clave: nunca se descarta.
    """
    normal = re.sub(r"[^0-9a-z]", "", (numero or "").lower())
    if not normal:
        return None
    return (normal, round(debe or 0.0, 2), round(haber or 0.0, 2))


# the default terms of an Odoo invoice, never an order detail
BOILERPLATE = re.compile(r"^\s*t[ée]rminos y condiciones", re.IGNORECASE)


def detalle_de_notas(notes):
    """19.0.1.129.127: the note lines of an Online invoice as one text, as
    typed: empty ones, the «Términos y condiciones» default and repeats
    dropped, the rest joined with « / » in their order."""
    kept = []
    for note in notes:
        text = (note or "").strip()
        if text and not BOILERPLATE.match(text) and text not in kept:
            kept.append(text)
    return " / ".join(kept)


class CuentaMovimiento(models.Model):
    _name = "distri.cuenta.movimiento"
    _description = "Movimiento de cuenta corriente"
    _order = "fecha desc, id desc"
    _rec_name = "comprobante"

    partner_id = fields.Many2one(
        "res.partner", string="Cliente", required=True,
        index=True, ondelete="cascade",
    )
    fecha = fields.Date(string="Fecha", required=True, index=True)
    comprobante = fields.Char(string="Comprobante")
    concepto = fields.Char(string="Concepto")
    tipo = fields.Selection(
        [("factura", "Factura"), ("pago", "Pago"), ("nota", "Nota de crédito"), ("otro", "Otro")],
        string="Tipo", default="otro", index=True,
    )
    debe = fields.Monetary(string="Debe", currency_field="currency_id")
    haber = fields.Monetary(string="Haber", currency_field="currency_id")
    currency_id = fields.Many2one(
        "res.currency", string="Moneda",
        default=lambda self: self.env.company.currency_id,
    )
    origen_id = fields.Integer(string="Id en el sistema anterior", index=True)
    # 19.0.1.129.127: from 01/04/2026 the AgilPedido order was typed into the
    # note lines of the Online invoice. Kept as text, an internal note of the
    # history row; never parsed into products.
    detalle = fields.Text(
        string="Detalle", readonly=True, copy=False,
        help="Notas de la factura en el sistema anterior (el detalle del pedido), tal cual.")

    @api.model
    def _distri_load_detalle(self, items, apply=False):
        """Writes the Online invoice notes on their history rows
        (scripts/online/cargar-detalle-facturas.sh). Each item: `move` (the
        Online number), `lines` (the ids of its receivable lines, which are
        the `origen_id` of its history rows) and `notes` (the texts of its
        note lines in order). Only the row whose origen_id is one of those
        lines AND whose comprobante is that number; 0 or 2+ such rows is
        ambiguous and skipped. Never overwrites a filled `detalle`. Returns
        the counts and the skipped invoices; writes only with apply."""
        Mov = self.sudo().with_context(active_test=False)
        ids = {line for item in items for line in item.get("lines") or []}
        by_origin = {}
        for mov in Mov.search([("origen_id", "in", list(ids))]):
            by_origin.setdefault(mov.origen_id, Mov)
            by_origin[mov.origen_id] |= mov
        result = {"candidates": len(items), "matched": 0, "to_fill": 0, "already_filled": 0,
                  "empty_notes": 0, "skipped": []}
        for item in items:
            move = item.get("move") or ""
            text = detalle_de_notas(item.get("notes") or [])
            if not text:
                result["empty_notes"] += 1
                continue
            rows = Mov.browse()
            for line in item.get("lines") or []:
                rows |= by_origin.get(line, Mov.browse())
            rows = rows.filtered(lambda r: (r.comprobante or "") == move)
            if len(rows) != 1:
                result["skipped"].append(
                    (move, "sin fila en la historia" if not rows else "%d filas" % len(rows)))
                continue
            result["matched"] += 1
            if (rows.detalle or "").strip():
                result["already_filled"] += 1
                continue
            if apply:
                rows.write({"detalle": text})
            result["to_fill"] += 1
        return result


class ResPartnerCuenta(models.Model):
    _inherit = "res.partner"

    movimiento_ids = fields.One2many(
        "distri.cuenta.movimiento", "partner_id", string="Movimientos",
        groups="distri_pedido.grupo_vendedor,distri_pedido.grupo_administracion,"
               "distri_pedido.grupo_gerencia",
    )
    cantidad_movimientos = fields.Integer(
        string="Movimientos", compute="_compute_cantidad_movimientos",
        groups="distri_pedido.grupo_vendedor,distri_pedido.grupo_administracion,"
               "distri_pedido.grupo_gerencia",
    )

    @api.depends("movimiento_ids")
    def _compute_cantidad_movimientos(self):
        datos = self.env["distri.cuenta.movimiento"]._read_group(
            [("partner_id", "in", self.ids)], ["partner_id"], ["__count"],
        )
        cuenta = {p.id: n for p, n in datos}
        for socio in self:
            socio.cantidad_movimientos = cuenta.get(socio.id, 0)

    def action_ver_cuenta(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Cuenta corriente de %s" % self.name,
            "res_model": "distri.cuenta.movimiento",
            "view_mode": "list",
            "domain": [("partner_id", "=", self.id)],
            "context": {"search_default_partner_id": self.id},
        }
