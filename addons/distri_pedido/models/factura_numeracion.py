"""La numeración de facturas sigue la serie de Odoo Online.

Online factura en 0001/AAAA/NNNNN y el lab continúa esa serie (SWAP.md,
"Numeración"). Odoo arma el número mirando la última factura del diario: sin
ninguna, empezaría en 0001/2026/00001. El parámetro
distri_pedido.factura_ultimo_numero_online guarda el último número de Online y
es un piso: la próxima factura o nota de crédito del diario de ventas nunca
sale por debajo de ese número + 1. El día que el lab reemplace a Online se
pone ahí el último número de Online.

19.0.1.129.61: the parameter covers the series of its own year only. A
voucher dated in another year takes the next number after the last one that
year's series has in the Online history (0001/2025/04521 -> 0001/2025/04522).
"""
from odoo import models

PARAMETRO = "distri_pedido.factura_ultimo_numero_online"


class AccountMoveNumeracion(models.Model):
    _inherit = "account.move"

    def _get_next_sequence_format(self):
        formato, valores = super()._get_next_sequence_format()
        if self.journal_id.type != "sale" or self.move_type not in ("out_invoice", "out_refund"):
            return formato, valores
        serie = formato.format(**dict(valores, seq=0))
        ultimo = (self.env["ir.config_parameter"].sudo().get_param(PARAMETRO) or "").strip()
        misma_serie = False
        if ultimo:
            formato_online, valores_online = self._get_sequence_format_param(ultimo)
            piso = valores_online.get("seq", 0)
            # solo si es la misma serie (mismo prefijo y mismo año): 0001/2026/00000
            misma_serie = formato_online.format(**dict(valores_online, seq=0)) == serie
        if not misma_serie:
            # 19.0.1.129.61 (venta-flexible): a voucher dated in another year
            # (a «Ya entregado» sale of 2025). The parameter only names the
            # series of its own year; the floor of any other one is the last
            # number that series has in the Odoo Online history
            piso = self._distri_ultimo_numero_historico(formato, valores)
        if valores.get("seq", 0) < piso:
            valores["seq"] = piso
        return formato, valores

    def _distri_ultimo_numero_historico(self, formato, valores):
        """The highest number the Odoo Online history (distri.cuenta.movimiento,
        archived rows too) holds in the series of `formato` and `valores`."""
        inicio, fin = formato.format(**dict(valores, seq=0)), valores.get("suffix") or ""
        prefijo = inicio[:len(inicio) - len(fin) - valores.get("seq_length", 0)]
        if not prefijo:
            return 0
        self.env.cr.execute(
            "SELECT comprobante FROM distri_cuenta_movimiento WHERE left(comprobante, %s) = %s",
            [len(prefijo), prefijo])
        numeros = (nombre[len(prefijo):len(nombre) - len(fin)] for (nombre,) in self.env.cr.fetchall())
        return max((int(n) for n in numeros if n.isdigit()), default=0)
