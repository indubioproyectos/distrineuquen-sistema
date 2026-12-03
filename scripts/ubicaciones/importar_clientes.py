"""19.0.1.129.105: loads the customer location map (clientes.json of
02/12/2026, mapa-clientes-2026-12-02) into «Ubicaciones» (distri.ubicacion).

Runs inside `odoo shell` (stdin), so it uses the module's own importer,
`distri.ubicacion._distri_import_rows`: idempotent (a row equal to its
location is skipped), a location confirmed in the system (visit, driver,
office, a point typed on the contact) is never replaced. Only id, lat, lng,
confianza and fuente are read: no names, addresses or notes go into the
database.

  practice (the only database it was meant for, owner 03/12/2026):
    docker compose --project-directory /srv/odoo-lab/practica \\
      -f /srv/odoo-lab/practica/compose.yaml run --rm --no-deps -T \\
      -e UBICACIONES_JSON=/tmp/clientes.json -v <file>:/tmp/clientes.json:ro \\
      odoo odoo shell -d distri_practica --db_host=db --db_port=5432 \\
      --no-http --log-level=warn < scripts/ubicaciones/importar_clientes.py

  UBICACIONES_DRY=1 counts without writing.
Prints one line: UBICACIONES {"created": n, "updated": n, "same": n, ...}
"""
import json
import os

PATH = os.environ.get("UBICACIONES_JSON", "/tmp/clientes.json")
DRY = os.environ.get("UBICACIONES_DRY") == "1"
KEYS = ("id", "lat", "lng", "confianza", "fuente")

with open(PATH, encoding="utf-8") as fh:
    data = json.load(fh)
rows = [{k: row.get(k) for k in KEYS} for row in data if isinstance(row, dict)]
admin = env.ref("base.user_admin")  # noqa: F821 (odoo shell)
counts = env["distri.ubicacion"].with_user(admin)._distri_import_rows(rows, user=admin)  # noqa: F821
counts["rows"] = len(rows)
counts["dry_run"] = DRY
if DRY:
    env.cr.rollback()  # noqa: F821
else:
    env.cr.commit()  # noqa: F821
print("UBICACIONES " + json.dumps(counts, sort_keys=True))
