"""19.0.1.129.121, idempotent: «Pagada con saldo a favor»
(models/saldo_a_favor.py). The reconciliations «Aplicar a cuenta» made
before the flag existed are flagged from the chatter line «Saldo a favor
aplicado» it left on each invoice."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["account.move"]._distri_marcar_saldo_a_favor()
