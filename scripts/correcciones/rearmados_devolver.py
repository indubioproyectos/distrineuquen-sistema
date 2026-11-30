# 19.0.1.129.96: the remitos of 10 old «Rearmar» orders went back to stock
# only on paper. Those orders were cancelled by «Rearmar» before the 129.49
# hotfix, which returns the old remito too: their remito stayed done, so the
# goods were taken out of stock twice (once by the old remito, once by the
# new order's). 633 units in all. Owner (Ale, 30/11/2026): return all of them,
# S00427's 20 included, with the module's own path: Odoo's return of what is
# still out (sale.order._distri_anular_devoluciones) validated at once
# (sale.order._distri_anular_remito), the DEV-… «Devoluciones de clientes»
# type. No SQL.
#
# Guards, per order: it is cancelled, its only validated delivery is the
# expected remito, still done, and nothing of it came back yet. An order
# already returned is skipped (the script can run twice).
#
# DRY-RUN by default: it checks the guards and prints what would come back,
# creating nothing (a return rolled back would still burn its DEV-… number).
# COMMIT=1 creates and validates the returns.
#
#   docker run --rm -i --network odoo-lab_default -e COMMIT=0 \
#     -v <addons>:/mnt/extra-addons:ro -v /srv/odoo-lab/oca-addons:/mnt/oca-addons:ro \
#     distri-odoo:19-ocr odoo shell --db_host db --db_user odoo --db_password odoo \
#     -d <db> --addons-path=/mnt/extra-addons,/mnt/oca-addons --no-http --log-level=warn \
#     < scripts/correcciones/rearmados_devolver.py
import os

from markupsafe import Markup

COMMIT = os.environ.get("COMMIT", "").strip().lower() in ("1", "true", "yes", "si", "sí")
# order -> its old remito, and the units still out (investigation of 30/11/2026)
REMITOS = {
    "S00272": ("R-00133", 13), "S00291": ("R-00185", 9), "S00320": ("R-00216", 148),
    "S00329": ("R-00224", 5), "S00391": ("R-00284", 150), "S00409": ("R-00315", 26),
    "S00413": ("R-00296", 174), "S00422": ("R-00307", 73), "S00427": ("R-00302", 20),
    "S00472": ("R-00357", 15),
}
EXPECTED_UNITS = 633
assert sum(units for _r, units in REMITOS.values()) == EXPECTED_UNITS

env = env(user=1)  # noqa: F821 (odoo shell)
SO = env["sale.order"].sudo()
print("rearmados_devolver: %s on %s" % ("COMMIT" if COMMIT else "DRY-RUN", env.cr.dbname))

done, skipped, units_total = [], [], 0.0
for name, (remito_name, units) in REMITOS.items():
    order = SO.search([("name", "=", name)])
    assert len(order) == 1, (name, order.ids)
    assert order.state == "cancel", (name, order.state)
    outgoing = order.picking_ids.filtered(
        lambda p: p.picking_type_code == "outgoing" and p.state == "done")
    assert outgoing.mapped("name") == [remito_name], (name, outgoing.mapped("name"))
    plan = order._distri_anular_devoluciones()
    if not plan:
        skipped.append(name)
        print("SKIP %s: %s already back in stock" % (name, remito_name))
        continue
    assert len(plan) == 1 and plan[0][0] == outgoing, (name, plan)
    picking, moves = plan[0]
    # nothing came back yet: the whole remito is still out
    assert not picking.move_ids.returned_move_ids.filtered(lambda m: m.state != "cancel"), name
    out = sum(qty for _move, qty in moves)
    assert abs(out - units) < 0.001, (name, out, units)
    if not COMMIT:
        units_total += out
        done.append((name, picking.name, "", out))
        print("%s %s: would return %g units, %d products" % (name, picking.name, out, len(moves)))
        continue
    ret = order._distri_anular_remito(
        picking, moves, origen="Devolución de %s · corrección rearmado %s" % (picking.name, name))
    assert ret.state == "done", (name, ret.state)
    back = sum(ret.move_ids.mapped("quantity"))
    assert abs(back - units) < 0.001, (name, back, units)
    assert not order._distri_anular_devoluciones(), (name, "something still out")
    order.message_post(body=Markup(
        "<b>Corrección rearmado</b> (19.0.1.129.96): lo del remito %s volvió al stock con %s "
        "(%g unidades). El pedido se había cancelado con «Rearmar» antes de la 129.49 y su "
        "remito había quedado entregado. Pidió Ale (30/11/2026).") % (
        picking.name, ret._get_html_link(), back))
    units_total += back
    done.append((name, picking.name, ret.name, back))
    print("%s %s -> %s: %g units, %d products" % (name, picking.name, ret.name, back,
                                                  len(ret.move_ids)))

print("\n==== SUMMARY (%s)" % ("COMMIT" if COMMIT else "DRY-RUN, nothing created"))
print("returns: %d · units: %g · skipped (already back): %s" % (
    len(done), units_total, ", ".join(skipped) or "none"))
if not skipped:
    assert abs(units_total - EXPECTED_UNITS) < 0.001, units_total
env.flush_all()
if COMMIT:
    env.cr.commit()
    print("COMMITTED")
else:
    env.cr.rollback()
    print("NOT COMMITTED (dry run)")
