"""19.0.1.129.90 (owner), idempotent: models/acceso_web.py
_distri_migrar_usuarios_web.

Every active top-level customer with the hidden list (production expects 33)
gets a portal user with the login «distrineuquen-<n>» (n: the number of its
Odoo Online code «ODOO-<n>», or its partner id). An ACTIVE existing portal
user keeps its login and password (owner, 30/11: e.g. «marroni»); an inactive
one is renamed, keeping its password and state; new ones get
a random password that is never shown nor logged. A login taken by another
user is skipped and logged.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    res = env["res.partner"]._distri_migrar_usuarios_web()
    _logger.info("19.0.1.129.90: %s acceso(s) web creado(s), %s renombrado(s), %s salteado(s)",
                 len(res["creados"]), len(res["renombrados"]), len(res["salteados"]))
    for socio in res["creados"]:
        _logger.info("19.0.1.129.90: creado %s para «%s» (id %s)",
                     socio.distri_usuario_id.login, socio.name, socio.id)
    for socio, anterior in res["renombrados"]:
        _logger.info("19.0.1.129.90: renombrado %s -> %s para «%s» (id %s)", anterior,
                     socio.distri_usuario_id.login, socio.name, socio.id)
    for socio, login in res.get("conservados", []):
        _logger.info("19.0.1.129.90: conservado %s (activo) para «%s» (id %s)",
                     login, socio.name, socio.id)
    for socio in res["inactivos"]:
        _logger.warning("19.0.1.129.90: el acceso web de «%s» (id %s) sigue desactivado",
                        socio.name, socio.id)
    for socio, motivo in res["salteados"]:
        _logger.warning("19.0.1.129.90: salteado «%s» (id %s): %s", socio.name, socio.id, motivo)
