"""19.0.1.129.88 (owner), idempotent: models/listas_distri.py
_migrar_lista_preasignada.

Every active customer of «Listas y accesos» whose list is not plain General
(a hidden list, any combination, «Otra lista») and has no mark yet becomes
«Preasignada»: the move to the new lists (129.69/129.72) gave it, nobody
confirmed it. Production expects 33. Only the mark is written: no list,
price, order, invoice or payment.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    socios = env["distri.listas"]._migrar_lista_preasignada()
    _logger.info("19.0.1.129.88: %s cliente(s) con la lista preasignada", len(socios))
    for socio in socios:
        _logger.info("19.0.1.129.88: preasignada «%s» (id %s)", socio.name, socio.id)
