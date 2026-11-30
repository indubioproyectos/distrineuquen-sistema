"""19.0.1.129.70 (owner), idempotent: models/listas_distri.py _migrar_especial.

1. The lists «Especial» (based on General) and «Especial + May general».
2. The «Bulto para Especial» / «Unidades del bulto» mapping of the unit
   products, seeded by exact active name (SEMILLA_ESPECIAL), never over a
   mapping already set, and their derived Especial prices.

No customer is moved to Especial (the owner assigns them). No invoice,
payment, entry or order is written here.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for linea in env["distri.listas"]._migrar_especial():
        _logger.info("19.0.1.129.70: %s", linea)
