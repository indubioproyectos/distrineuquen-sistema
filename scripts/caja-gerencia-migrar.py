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
# Step 2 (owner, 04/12: the «se retira» of every closing before 129.111
# went to the manager): `_historical_closings` finds, by origin, each closed
# caja whose closing statement line «Se retira al cerrar la caja» (linked to
# no movement, amount = -withdrawn) debited «Cta particular socio»; `_receive_historical`
# books ONE CGER statement line per closing, dated the closing day (Caja
# gerencia against Cta particular socio) and marks the caja received by the
# manager at its closing moment («recepción histórica, migración 129.111»).
#
# Step 3 (owner, 04/12): the «Retiro del dueño» outflows given to the
# manager were his cash too. `_historical_withdrawals` finds them by the
# movement's recipient (its partner, or the «A quién» text naming his login
# or first name), not by the entry's label; `_receive_historical_withdrawal`
# books one CGER line dated the outflow's day against Cta particular socio
# and keeps it on the movement. Every other movement of that account (other
# withdrawals, manual entries such as the opening adjustment) stays and is
# listed.
#
# Checks (any failure: nothing is committed):
# - no customer balance changes (res.partner._distri_account_balances on
#   every customer, before and after);
# - «Recibos pendientes» decreases by exactly the migrated amount, Cta
#   particular socio by exactly the reclassified closings, and Caja gerencia
#   increases by both;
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

from odoo.addons.distri_pedido.models.caja_contabilidad import caja_account  # noqa: E402

retiro = caja_account(env, company, "retiro")
historical = Gerencia._historical_closings(company)
hist_lines = env["account.move.line"].concat(*[line for _c, line in historical])
print("Cierres de caja con «se retira» en %s %s: %s · total %s" % (
    retiro.code, retiro.name, len(historical), _money(sum(hist_lines.mapped("debit")))))
for caja, line in historical:
    print("  caja %s · %s · %s · %s · asiento del cierre %s -> CGER %s, Debe %s %s / Haber %s %s" % (
        caja.id, caja.date, caja.user_id.name, _money(line.debit), line.move_id.name,
        caja.date, cash_account.code, _money(line.debit), retiro.code, _money(line.debit)))
withdrawals = Gerencia._historical_withdrawals(user, company)
wd_lines = env["account.move.line"].concat(*[line for _m, line in withdrawals])
print("«Retiro del dueño» a %s en %s: %s · total %s" % (
    user.name, retiro.code, len(withdrawals), _money(sum(wd_lines.mapped("debit")))))
for move, line in withdrawals:
    print("  movimiento %s · %s · caja de %s · a «%s» · %s · asiento %s -> CGER %s, Debe %s %s / "
          "Haber %s %s" % (move.id, line.date, move.caja_id.user_id.name, move.who or "",
                           _money(line.debit), line.move_id.name, line.date, cash_account.code,
                           _money(line.debit), retiro.code, _money(line.debit)))
done_moves = env["account.bank.statement.line"].sudo().search([
    ("journal_id", "=", journal.id)]).move_id
others = env["account.move.line"].sudo().search([
    ("account_id", "=", retiro.id), ("company_id", "=", company.id),
    ("parent_state", "=", "posted"), ("id", "not in", (hist_lines | wd_lines).ids),
    ("move_id", "not in", done_moves.ids)], order="date, id")
Movement = env["distri.caja.movimiento"].sudo()
print("Otros movimientos de %s (quedan como están): %s" % (retiro.code, len(others)))
for aml in others:
    st_line = aml.move_id.statement_line_id
    outflow = Movement.search([("statement_line_ids", "in", st_line.ids)], limit=1) \
        if st_line else Movement
    if outflow:
        kind = "salida de caja «%s» (%s)" % (dict(outflow._fields["kind"].selection).get(
            outflow.kind), outflow.caja_id.name)
    elif st_line:
        kind = "línea de extracto %s" % (st_line.payment_ref or "")
    else:
        kind = "asiento manual"
    print("  %s · %s · Debe %s · Haber %s · %s · %s" % (
        aml.date, aml.move_id.name, _money(aml.debit), _money(aml.credit), kind,
        aml.name or aml.move_id.ref or ""))

balances_before = customer_balances()
retiro_before = account_balance(retiro, company)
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

hist_cger = env["account.bank.statement.line"]
for caja, line in historical:
    hist_cger |= Gerencia._receive_historical(caja, line, user)
env.flush_all()
reclassified = sum(hist_cger.mapped("amount"))
wd_cger = env["account.bank.statement.line"]
for move, line in withdrawals:
    wd_cger |= Gerencia._receive_historical_withdrawal(move, line, user)
env.flush_all()
withdrawn_moved = sum(wd_cger.mapped("amount"))
print("Recepciones históricas: %s asientos · total %s" % (len(hist_cger), _money(reclassified)))
for cger in hist_cger:
    print("  %s · %s · %s · %s" % (cger.move_id.name, cger.date, _money(cger.amount),
                                   cger.payment_ref))

print("Retiros del dueño a gerencia: %s asientos · total %s" % (
    len(wd_cger), _money(withdrawn_moved)))
for cger in wd_cger:
    print("  %s · %s · %s · %s" % (cger.move_id.name, cger.date, _money(cger.amount),
                                   cger.payment_ref))

balances_after = customer_balances()
retiro_after = account_balance(retiro, company)
pending_after = account_balance(outstanding, company)
gerencia_after = account_balance(cash_account, company)
changed = {pid: (balances_before.get(pid, 0.0), balances_after.get(pid, 0.0))
           for pid in set(balances_before) | set(balances_after)
           if abs(balances_before.get(pid, 0.0) - balances_after.get(pid, 0.0)) > 0.004}
print("Saldos de clientes revisados: %s · cambiados: %s" % (len(balances_before), len(changed)))
print("Recibos pendientes: %s -> %s (baja %s)" % (
    _money(pending_before), _money(pending_after), _money(pending_before - pending_after)))
print("%s %s: %s -> %s (baja %s)" % (
    retiro.code, retiro.name, _money(retiro_before), _money(retiro_after),
    _money(retiro_before - retiro_after)))
print("Caja gerencia: %s -> %s (sube %s)" % (
    _money(gerencia_before), _money(gerencia_after), _money(gerencia_after - gerencia_before)))

again, _boxes = Gerencia._pending(user, company, None)
checks = {
    "sin cambios de saldo de clientes": not changed,
    "Recibos pendientes baja exactamente lo migrado":
        abs((pending_before - pending_after) - moved) < 0.005,
    "Cta particular socio baja exactamente lo reclasificado (cierres + retiros)":
        abs((retiro_before - retiro_after) - reclassified - withdrawn_moved) < 0.005,
    "Caja gerencia sube exactamente lo migrado + lo reclasificado":
        abs((gerencia_after - gerencia_before) - moved - reclassified - withdrawn_moved) < 0.005,
    "una recepción por cierre y por retiro":
        len(hist_cger) == len(historical) and len(wd_cger) == len(withdrawals),
    "idempotente (segunda pasada sin nada)":
        not again and not Gerencia._historical_closings(company)
        and not Gerencia._historical_withdrawals(user, company),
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
