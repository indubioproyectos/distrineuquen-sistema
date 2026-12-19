# Writes the notes of the Online invoices (the AgilPedido order typed into
# them from 04/2026) on their history rows as `detalle` (odoo shell body, run
# by scripts/online/cargar-detalle-facturas.sh, which defines PAYLOAD before
# this text). Matching and writing: distri.cuenta.movimiento._distri_load_detalle
# (models/cuenta.py). Commits only with DO_COMMIT=1.
import json
import os

DO_COMMIT = os.environ.get('DO_COMMIT') == '1'
result = env['distri.cuenta.movimiento'].sudo()._distri_load_detalle(PAYLOAD, apply=DO_COMMIT)
skipped = result.pop('skipped')
result['skipped'] = len(skipped)
print("RESULT", json.dumps(result, ensure_ascii=False))
for move, reason in skipped:
    print("SKIPPED", move, "·", reason)
if DO_COMMIT:
    env.cr.commit()
    print("COMMITTED")
else:
    env.cr.rollback()
    print("NOT COMMITTED (dry run)")
