# 19.0.1.129.96: «Aplicar a cuenta», the one-time cleanup. Every customer's
# eligible loose credit goes to his open REAL invoices (oldest first), with
# the rule of models/aplicar_a_cuenta.py (owner, 30/11/2026): never an
# «Ajuste de cuentas» (AJC), never the credit of the Odoo Online history, and
# only what his Online debt and open AJC debits leave over. Reconciliation only: the script
# asserts that `_distri_account_balance()` of every customer is the same
# before and after.
#
# DRY-RUN by default: it applies, checks and ROLLS BACK. COMMIT=1 keeps it.
# Needs distri_pedido 19.0.1.129.96 installed in the database.
#
#   docker run --rm -i --network odoo-lab_default -e COMMIT=0 \
#     -v <addons>:/mnt/extra-addons:ro -v /srv/odoo-lab/oca-addons:/mnt/oca-addons:ro \
#     distri-odoo:19-ocr odoo shell --db_host db --db_user odoo --db_password odoo \
#     -d <db> --addons-path=/mnt/extra-addons,/mnt/oca-addons --no-http --log-level=warn \
#     < scripts/correcciones/aplicar_a_cuenta.py
import os
from collections import Counter

COMMIT = os.environ.get("COMMIT", "").strip().lower() in ("1", "true", "yes", "si", "sí")
ORIGEN = "corrección 129.96"

env = env(user=1)  # noqa: F821 (odoo shell)
assert "distri.a.cuenta" in env, "distri_pedido 19.0.1.129.96 is not installed here"
ACuenta = env["distri.a.cuenta"].sudo()


def money(amount):
    return "$ {:,.2f}".format(amount).replace(",", "X").replace(".", ",").replace("X", ".")


print("aplicar_a_cuenta: %s on %s" % ("COMMIT" if COMMIT else "DRY-RUN", env.cr.dbname))
CATEGORIES = (("factura del sistema anterior", "Online: /cobro of an Online invoice"),
              ("ya está en el sistema anterior", "Online: same payment as an Online row"),
              ("nombra la factura", "Online: memo names an invoice not in Odoo"),
              ("ajuste de cuenta", "AJC credit note"),
              ("todavía no tiene comprobante", "money of a sale without its voucher"),
              ("no es un cobro", "other entry"))


def category(why):
    return next((label for text, label in CATEGORIES if text in why), why)


candidates = ACuenta._candidatos().filtered(lambda p: p.commercial_partner_id == p)
all_plans = [ACuenta._plan(partner) for partner in candidates]
plans = [plan for plan in all_plans if plan["pairs"]]
print("customers with loose credit and an open invoice: %d; with something to apply: %d"
      % (len(candidates), len(plans)))
excluded, excluded_amount = Counter(), Counter()
for plan in all_plans:
    for line, why in plan["excluded"]:
        excluded[category(why)] += 1
        excluded_amount[category(why)] += -line.amount_residual
summary = []
for plan in plans:
    partner = plan["partner"]
    before = partner._distri_account_balance()
    print("\n== %s (id %d) · balance %s · loose credit %s · Online net %s · open AJC %s · "
          "cap %s · eligible %s" % (
              partner.name, partner.id, money(before), money(plan["loose"]),
              money(plan["online"]), money(plan["ajc"]), money(plan["cap"]),
              money(plan["eligible"])))
    for credit, debit, amount in plan["pairs"]:
        payment = credit.move_id.origin_payment_id
        print("   %s %-22s (%s) -> %s %-18s : %s" % (
            credit.date, credit.move_id.name, (payment.memo or credit.move_id.ref or "")[:40],
            debit.date, debit.move_id.name, money(amount)))
    applied = ACuenta._aplicar(plan, origen=ORIGEN)
    env.flush_all()
    env.invalidate_all()
    after = partner._distri_account_balance()
    assert abs(after - before) < 0.005, (partner.name, before, after)
    assert abs(applied - plan["applied"]) < 0.005, (partner.name, applied, plan["applied"])
    print("   applied %s · balance after %s (unchanged)" % (money(applied), money(after)))
    summary.append((applied, partner.name, partner.id, len(plan["pairs"])))

# nothing eligible is left behind
left = ACuenta._pendientes()
assert not left, [p["partner"].name for p in left]

total = sum(row[0] for row in summary)
print("\n==== SUMMARY (%s)" % ("COMMIT" if COMMIT else "DRY-RUN, rolled back"))
print("customers: %d · applied: %s · reconciliations: %d" % (
    len(summary), money(total), sum(row[3] for row in summary)))
print("top 10:")
for applied, name, pid, n in sorted(summary, reverse=True)[:10]:
    print("   %s  %s (id %d, %d)" % (money(applied).rjust(18), name, pid, n))
print("loose credit of the %d candidates never applied (why: lines, amount):" % len(candidates))
for key, n in excluded.most_common():
    print("   %-40s %5d  %s" % (key, n, money(excluded_amount[key])))
if COMMIT:
    env.cr.commit()
    print("COMMITTED")
else:
    env.cr.rollback()
    print("NOT COMMITTED (dry run)")
