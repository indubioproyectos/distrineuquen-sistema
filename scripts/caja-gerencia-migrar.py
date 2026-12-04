# «Caja gerencia» (distri_pedido 19.0.1.129.111): one-off move of the
# manager's cash that predates the version into the Caja gerencia.
#
# Runs inside `odoo shell` (the body is piped in), AFTER the module upgrade
# (it needs the group, the journal and the code of models/caja_gerencia.py):
#
#   docker compose ... run --rm -T -e COMMIT=0 odoo odoo shell -d <db> \
#       --db_host=db --no-http < scripts/caja-gerencia-migrar.py
#
# DRY-RUN by default: it does everything inside the transaction, prints it
# and rolls back. COMMIT=1 keeps it (only when every check passed).
# GERENCIA_LOGIN (default «gonzalo») picks the user.
#
# What it moves (models/caja_gerencia.py `_sync_user(all_dates=True)`, the
# same code as the hooks, without the PARAM_GERENCIA_SINCE bound):
# - his cash payments still open in «Recibos pendientes»: the ones in his
#   own open «Caja depósito» boxes and his cash registered on the invoice
#   (the 19.0.1.118.0 rule) that no daily caja counts. One CGER statement
#   line each, reconciled with that open line.
# - his open depot boxes of past days whose cash all entered: closed
#   (counted = expected).
#
# Checks (any failure: nothing is committed):
# - no customer balance changes (res.partner._distri_account_balances on
#   every customer, before and after);
# - «Recibos pendientes» decreases by exactly the migrated amount and Caja
#   gerencia increases by the same;
# - idempotent: a second pass right after finds nothing to move.
import os

DO_COMMIT = os.environ.get("COMMIT") == "1"
LOGIN = os.environ.get("GERENCIA_LOGIN") or "gonzalo"

from odoo.addons.distri_pedido.models.caja_contabilidad import open_outstanding_lines  # noqa: E402
from odoo.addons.distri_pedido.models.caja_gerencia import (  # noqa: E402
    gerencia_journal, is_gerencia_final)
from odoo.addons.distri_pedido.models.reparto import _money  # noqa: E402


def account_balance(accounts, company):
    if not accounts:
        return 0.0
    env["account.move.line"].flush_model()
    groups = env["account.move.line"].sudo()._read_group(
        [("account_id", "in", accounts.ids), ("company_id", "=", company.id),
         ("parent_state", "=", "posted")], aggregates=["balance:sum"])
    return (groups[0][0] or 0.0) if groups else 0.0


def customer_balances():
    Partner = env["res.partner"].sudo()
    ids = Partner.with_context(active_test=False).search(
        ["|", ("customer_rank", ">", 0), ("parent_id", "=", False)]).ids
    return Partner._distri_account_balances(ids)


print("== Caja gerencia: migración (%s) · base %s ==" % (
    "COMMIT" if DO_COMMIT else "DRY-RUN", env.cr.dbname))
user = env["res.users"].sudo().with_context(active_test=False).search(
    [("login", "=", LOGIN)], limit=1)
assert user, "no existe el usuario %s" % LOGIN
company = user.company_id
assert is_gerencia_final(user, company), (
    "%s no está en «Caja gerencia: efectivo final»: actualizá el módulo primero" % LOGIN)
Gerencia = env["distri.caja.gerencia"].sudo()
journal = gerencia_journal(env, company)
cash_account = journal.default_account_id

payments, boxes = Gerencia._pending(user, company, None)
outstanding = env["account.account"]
for payment in payments:
    outstanding |= open_outstanding_lines(payment).account_id
print("Usuario: %s (id %s) · empresa %s · diario %s, cuenta %s %s" % (
    user.name, user.id, company.name, journal.code, cash_account.code, cash_account.name))
print("Pagos pendientes en «Recibos pendientes»: %s" % len(payments))
for payment in payments:
    lines = open_outstanding_lines(payment)
    box = boxes.filtered(lambda b, p=payment: p in b.payment_ids)
    print("  pago %s %s · %s · %s · %s · %s · pendiente %s · %s" % (
        payment.id, payment.name, payment.date, payment.journal_id.code, payment.state,
        payment.partner_id.name, _money(sum(lines.mapped("amount_residual"))),
        "caja depósito %s (%s)" % (box.name, box.id) if box else "cobro en la factura"))
print("Cajas depósito abiertas: %s" % len(boxes))
for box in boxes:
    print("  caja %s %s · %s · esperado %s · %s pagos · devoluciones pendientes %s" % (
        box.id, box.name, box.date, _money(box.cash_expected), len(box.payment_ids),
        len(box.return_ids.filtered(lambda r: r.settlement_state == "pending"))))

balances_before = customer_balances()
pending_before = account_balance(outstanding, company)
gerencia_before = account_balance(cash_account, company)

payments, lines, closed = Gerencia._sync_user(user, company, all_dates=True)
env.flush_all()
moved = sum(lines.mapped("amount"))
print("Asientos de la Caja gerencia: %s · total %s" % (len(lines), _money(moved)))
for line in lines:
    print("  %s · %s · %s" % (line.move_id.name, _money(line.amount), line.payment_ref))
print("Cajas depósito cerradas: %s" % ", ".join("%s (%s)" % (b.name, b.id) for b in closed))
left = boxes.filtered(lambda b: b.state != "settled")
if left:
    print("Cajas depósito que siguen abiertas: %s" % ", ".join(
        "%s (%s)" % (b.name, b.id) for b in left))

balances_after = customer_balances()
pending_after = account_balance(outstanding, company)
gerencia_after = account_balance(cash_account, company)
changed = {pid: (balances_before.get(pid, 0.0), balances_after.get(pid, 0.0))
           for pid in set(balances_before) | set(balances_after)
           if abs(balances_before.get(pid, 0.0) - balances_after.get(pid, 0.0)) > 0.004}
print("Saldos de clientes revisados: %s · cambiados: %s" % (len(balances_before), len(changed)))
print("Recibos pendientes: %s -> %s (baja %s)" % (
    _money(pending_before), _money(pending_after), _money(pending_before - pending_after)))
print("Caja gerencia: %s -> %s (sube %s)" % (
    _money(gerencia_before), _money(gerencia_after), _money(gerencia_after - gerencia_before)))

again, _boxes = Gerencia._pending(user, company, None)
checks = {
    "sin cambios de saldo de clientes": not changed,
    "Recibos pendientes baja exactamente lo migrado":
        abs((pending_before - pending_after) - moved) < 0.005,
    "Caja gerencia sube exactamente lo migrado": abs((gerencia_after - gerencia_before) - moved) < 0.005,
    "idempotente (segunda pasada sin nada)": not again,
}
for name, ok in checks.items():
    print("  [%s] %s" % ("OK" if ok else "FALLA", name))
if changed:
    for pid, (b, a) in sorted(changed.items())[:20]:
        print("  cliente %s: %s -> %s" % (pid, _money(b), _money(a)))
if DO_COMMIT and all(checks.values()):
    env.cr.commit()
    print("COMMITTED")
else:
    env.cr.rollback()
    print("NOT COMMITTED%s" % ("" if all(checks.values()) else " (hay controles que fallaron)"))
