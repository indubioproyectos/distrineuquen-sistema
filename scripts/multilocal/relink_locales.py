# 19.0.1.129.97: links the Odoo Online shops (child contacts of type
# «delivery») flattened by the import back under their customer, so the shop's
# invoices and debt are the customer's account (models/cuenta_local.py).
# The logic is distri_pedido/models/relink_locales.py; this file holds the
# Online mapping and runs it in `odoo shell`.
#
# DRY RUN by default: reads only and prints, per row, the shop, its customer,
# the shop's own balance and every field core's commercial sync would
# overwrite. CONFIRMO=1 writes the rows without a conflict and commits.
# Run through scripts/multilocal/relink-locales.sh.
import os

from odoo.addons.distri_pedido.models.relink_locales import duplicate_groups, relink_locales

CONFIRM = os.environ.get("CONFIRMO", "") == "1"

# Odoo Online, read with the read-only guard on 01/12/2026: every child
# contact of a customer, (online child id, online parent id, online type).
# Only «delivery» rows are linked; the others are listed and left as they are.
ONLINE_CHILDREN = (
    (467, 143, "delivery"),   # OASIS                -> IVO LAURENTI
    (468, 143, "delivery"),   # MERCANTILES          -> IVO LAURENTI
    (622, 143, "delivery"),   # MACEDONIA            -> IVO LAURENTI
    (653, 194, "delivery"),   # 12 DE SEPTIEMBRE     -> MOUZO MANUEL ALEJANDRO
    (654, 194, "delivery"),   # LEGUIZAMON           -> MOUZO MANUEL ALEJANDRO
    (741, 740, "delivery"),   # 1 DE ENERO           -> PAINEN BELEN
    (742, 740, "delivery"),   # LAGO MUSTER          -> PAINEN BELEN
    (469, 145, "delivery"),   # SAN MARTIN 1022      -> PUNTO DE VENTA - REYES MARRONI
    (470, 145, "delivery"),   # MORITAN 1157         -> PUNTO DE VENTA - REYES MARRONI
    (595, 145, "delivery"),   # REP ITALIA           -> PUNTO DE VENTA - REYES MARRONI
    (586, 231, "delivery"),   # CABELLERA DEL FRIO   -> RODRIGUEZ PATRICIA ALEJANDRA
    (587, 231, "delivery"),   # MERCANTILES          -> RODRIGUEZ PATRICIA ALEJANDRA
    (545, 83, "delivery"),    # NEUQUEN              -> SORIA MONTAÑO ARIEL
    (546, 83, "delivery"),    # X - Centenario       -> SORIA MONTAÑO ARIEL
    (679, 170, "delivery"),   # MERCADO MILI 2       -> URIBE SEGUEL HUGO
    (680, 170, "delivery"),   # DESPENSA MILI        -> URIBE SEGUEL HUGO
    (664, 507, "delivery"),   # LIBERTADOR 300       -> X - MIRTHA LILIANA PALIJCZUCK
    (661, 539, "invoice"),    # NEUQUEN              -> ANA MAMANI QUISPE
    (662, 539, "invoice"),    # CENTENARIO           -> ANA MAMANI QUISPE
    (588, 509, "contact"),    # ROMAN                -> ANDRES MAYORISTA
    (589, 509, "contact"),    # ANDRES MAYO          -> ANDRES MAYORISTA
    (564, 126, "contact"),    # RASCOVICH ANGELES    -> CASTILLO SOLIS RENE ORLANDO
    (687, 686, "contact"),    # DIAZ DANIEL          -> DIAZ DANIEL
    (560, 157, "contact"),    # ERIC OLAVE           -> ERIC OLAVE
    (825, 824, "contact"),    # ROMAN JOSE LUIS      -> ROMAN JOSE LUIS - MAYORISTA
)

env = env(user=1)  # noqa: F821 (odoo shell)
Partner = env["res.partner"].sudo()
customers = Partner.search([("parent_id", "=", False), ("customer_rank", ">", 0)])
total_before = sum(Partner._distri_account_balances(customers.ids).values())

relink_locales(env, ONLINE_CHILDREN, confirm=CONFIRM)

print("\nPosibles duplicados (mismo nombre o teléfono), para revisar a mano; no se tocan:")
for reason, partners in duplicate_groups(env):
    print("  %s: %s" % (reason, " | ".join("%s %s (%s)" % (p.id, p.name, p.ref or "-")
                                           for p in partners)))

customers = Partner.search([("parent_id", "=", False), ("customer_rank", ">", 0)])
total_after = sum(Partner._distri_account_balances(customers.ids).values())
print("\nsuma de saldos de los clientes (sin locales): %.2f -> %.2f%s" % (
    total_before, total_after, "" if abs(total_before - total_after) < 0.005 else "  <-- DISTINTO"))
if CONFIRM:
    env.cr.commit()
    print("COMMITTED")
else:
    env.cr.rollback()
    print("NOT COMMITTED (dry run)")
