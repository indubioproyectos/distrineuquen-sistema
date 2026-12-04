"""19.0.1.129.111 (owner), idempotent: «Caja gerencia» (models/caja_gerencia.py).

- The user «gonzalo» (the manager, if he exists; archived too) joins
  «Caja gerencia: efectivo final»; nobody else is added.
- distri_pedido.caja_gerencia_desde = today (Argentina) when unset: from
  today on the hooks bring his cash into Caja gerencia; what is older (his
  pending cash payments and open depot boxes) is moved once, on purpose, by
  scripts/caja-gerencia-migrar.py (dry-run first).
- The «Caja gerencia» journal and the transit account of every company with a
  «gerencia final» user are created now, so the ledger and the menus show
  them from the start.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    from odoo.addons.distri_pedido.models.caja_gerencia import (
        GRUPO_CAJA_GERENCIA, PARAM_GERENCIA_SINCE, gerencia_journal, gerencia_transit_account,
        gerencia_users)
    from odoo.addons.distri_pedido.models.reparto_cliente import today_ar

    env = api.Environment(cr, SUPERUSER_ID, {})
    group = env.ref(GRUPO_CAJA_GERENCIA)
    # archived too (the practice copy archives the real staff)
    Users = env["res.users"].with_context(active_test=False)
    manager = Users.search([("login", "=", "gonzalo"), ("share", "=", False)], limit=1)
    if manager and manager not in group.with_context(active_test=False).user_ids:
        group.user_ids = [(4, manager.id)]
        _logger.info("19.0.1.129.111: %s (id %s) en «Caja gerencia: efectivo final»",
                     manager.login, manager.id)
    elif not manager:
        _logger.warning("19.0.1.129.111: no hay usuario «gonzalo»: nadie en Caja gerencia")
    Param = env["ir.config_parameter"].sudo()
    if not Param.get_param(PARAM_GERENCIA_SINCE):
        Param.set_param(PARAM_GERENCIA_SINCE, today_ar().isoformat())
    for company in env["res.company"].search([]):
        if gerencia_users(env, company):
            journal = gerencia_journal(env, company)
            transit = gerencia_transit_account(env, company)
            _logger.info("19.0.1.129.111: %s: diario %s (cuenta %s), tránsito %s",
                         company.name, journal.code, journal.default_account_id.code,
                         transit.code)
