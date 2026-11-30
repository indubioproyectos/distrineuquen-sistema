"""19.0.1.129.69 (owner, price lists v2), idempotent (a second run changes
nothing): models/listas_distri.py _migrar_listas_v2.

1. Lists: «May farmacia y varios» -> «May general», «Lista 2 + May farmacia»
   / «Lista 3» / «Lista 4» -> «Sarandí Lista 2/3/4» (same records, every
   language), «May cigarrillos» created, the chain Sarandí N -> May
   cigarrillos -> May general -> General («Cigarrillos a presupuestar» leaves
   the chain), and the six combination lists «Sarandí N» / «Sarandí N + May
   general» built from rules «based on» the base lists.
2. The former Lista 2/3/4 rules of products that are not Tabacalera Sarandí
   cigarettes move to «May cigarrillos» at the same price (Lista 3's when
   Lista 3 and 4 disagree; logged).
3. Lista 2/3/4 customers -> «Sarandí N + May general»; May general and General
   customers keep their list.

No invoice, payment, entry or order is written here.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for linea in env["distri.listas"]._migrar_listas_v2():
        _logger.info("19.0.1.129.69: %s", linea)
