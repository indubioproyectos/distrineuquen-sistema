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
# Only «delivery» rows are linked from this list; the owner's rows below cover
# the invoice / contact children he decided on.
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

# Owner decisions, 01/12/2026 (ids of this database).
# REYES MARRONI's three Online shops take its price list («May general»).
PRICELIST_OK = (402,)
# (child id, parent id, type, archive)
OWNER_ROWS = (
    # Online invoice addresses of ANA MAMANI QUISPE, kept active
    (354, 28, "invoice", False),   # NEUQUEN
    (92, 28, "invoice", False),    # CENTENARIO
    # Online contact children that are empty duplicates: linked and archived
    (135, 136, "other", True),     # DIAZ DANIEL
    (154, 153, "other", True),     # ERIC OLAVE
    # confirmed duplicates, the same person: linked and archived
    (883, 18, "other", True),      # ALEGRIA ERALDO -> ALEGRÍA ERALDO - MERCADO MATIAS
    (124, 136, "other", True),     # DANIEL -> DIAZ DANIEL
    (125, 136, "other", True),     # DANIEL -> DIAZ DANIEL
    (131, 144, "other", True),     # DENIS BARROS -> Denis Barros
    (145, 144, "other", True),     # Denis Emilio Barros -> Denis Barros
    (410, 409, "other", True),     # RASCOVICH ANGELES -> RASCOVICH ANGELA
    # confirmed duplicates at another address: an active shop
    (949, 16, "delivery", False),  # ALBARRAN GUILLERMO 2 (CONCORDIA Y VIOLETA PARRA)
    (427, 428, "delivery", False),  # RODRIGUEZ HUGO CEFERINO (HUILEN 1581)
)
# never linked nor used as a customer here (owner: different customers, or later)
DENY = (35, 437, 34, 997,  # ANDRES MAYORISTA, ROMAN, ANDRES MAYO, ROMAN JOSE LUIS
        87,                # CASTILLO SOLIS (later)
        432,               # RODRIGUEZ PATRICIA - Huevería (not 426)
        189, 24, 671)      # GAUDA SRL, ALVAREZ PATRICIA, patricia gauda

env = env(user=1)  # noqa: F821 (odoo shell)
Partner = env["res.partner"].sudo()
customers = Partner.search([("parent_id", "=", False), ("customer_rank", ">", 0)])
total_before = sum(Partner._distri_account_balances(customers.ids).values())

relink_locales(env, ONLINE_CHILDREN, confirm=CONFIRM, owner_rows=OWNER_ROWS, deny=DENY,
               pricelist_ok=PRICELIST_OK)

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
