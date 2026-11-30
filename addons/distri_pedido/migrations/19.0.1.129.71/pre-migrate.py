"""19.0.1.129.71 (owner): sale_order_line.distri_origen_precio
(models/origen_precio.py) is created empty before the module loads, so Odoo
does not compute the stored field for the whole history (no heavy
migration). Lines of before keep NULL: resolved best-effort on read
(sale.order.line._distri_origen), never written. Idempotent.
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute("ALTER TABLE sale_order_line ADD COLUMN IF NOT EXISTS distri_origen_precio varchar")
