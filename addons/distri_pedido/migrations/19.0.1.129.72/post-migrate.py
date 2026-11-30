"""19.0.1.129.72 (owner), idempotent: models/listas_distri.py
_migrar_especial_tilde.

«Precio especial» becomes a checkbox of the customer, combinable with
anything: the seven combination lists with Especial are created and filled
(rules «based on» the base lists, next layer Especial). The customers of
«Especial» keep their list, which now reads General + Precio especial;
nobody else changes and no price changes. No invoice, payment, entry or
order is written here.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for linea in env["distri.listas"]._migrar_especial_tilde():
        _logger.info("19.0.1.129.72: %s", linea)
