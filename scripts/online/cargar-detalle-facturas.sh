#!/usr/bin/env bash
# 19.0.1.129.127: copies the note lines of the posted Online invoices and
# credit notes (from 04/2026 the AgilPedido order was typed there) to the
# history row of each one, field «Detalle» of distri.cuenta.movimiento, as
# plain text. Never parses products, never overwrites a filled «Detalle».
#
#   scripts/online/cargar-detalle-facturas.sh <base>             dry run: counts only
#   scripts/online/cargar-detalle-facturas.sh <base> --aplicar   writes
#
# There is no default database. distri_lab (production) also needs
# CONFIRMO=1 to write. Re-running is safe: already filled rows are counted
# and left alone.
#
# Reads Online from the backup database online_respaldo (same container,
# read-only transaction). The history row of an invoice is the one whose
# origen_id is the id of the invoice's receivable line in Online (that is how
# scripts/online/aplicar_online_body.py imported it) and whose comprobante is
# the invoice number; none or several such rows: skipped and listed.
# The code loaded is the one of lab.sh for that database (LAB_ADDONS=<dir>
# overrides it, for example a worktree under test). distri_practica lives in
# its own Postgres (compose project odoo-practica, /srv/odoo-lab/practica),
# which lab.sh cannot reach: it runs in a one-off container of that project,
# with the practice code. Its nightly reset restores the golden copy, so what
# is written there lasts until the next reset.
set -euo pipefail
DB=${1:-}
[[ -n "$DB" && "$DB" != -* ]] || { echo "usage: $0 <base> [--aplicar]" >&2; exit 1; }
COMMIT=0
case ${2:-} in
  --aplicar) COMMIT=1 ;;
  '') ;;
  *) echo "unknown option $2" >&2; exit 1 ;;
esac
if [[ "$DB" == distri_lab && "$COMMIT" == 1 && "${CONFIRMO:-0}" != 1 ]]; then
  echo "ERROR: --aplicar escribe en producción (distri_lab). Para escribir: CONFIRMO=1" >&2
  exit 1
fi
HERE=$(cd "$(dirname "$0")" && pwd)
SOURCE=${ONLINE_DB:-online_respaldo}

# one JSON array: number, receivable line ids and note texts of each posted
# customer invoice / credit note with at least one non-empty note line
read -r -d '' SQL <<'EOF' || true
select coalesce(json_agg(x order by x.move), '[]') from (
  select m.name as move,
         (select json_agg(r.id order by r.id) from account_move_line r
            join account_account a on a.id = r.account_id
           where r.move_id = m.id and a.account_type = 'asset_receivable') as lines,
         (select json_agg(n.name order by n.sequence, n.id) from account_move_line n
           where n.move_id = m.id and n.display_type = 'line_note') as notes
    from account_move m
   where m.move_type in ('out_invoice', 'out_refund') and m.state = 'posted'
     and exists (select 1 from account_move_line n where n.move_id = m.id
                  and n.display_type = 'line_note' and btrim(coalesce(n.name, '')) <> '')
) x
EOF
PAYLOAD=$(docker exec -e PGOPTIONS='-c default_transaction_read_only=on' odoo-lab-db-1 \
  psql -U odoo -d "$SOURCE" -v ON_ERROR_STOP=1 -AtX -c "$SQL" | base64 -w0)
[[ -n "$PAYLOAD" ]] || { echo "ERROR: nothing read from $SOURCE" >&2; exit 1; }

if [[ "$DB" == distri_practica ]]; then
  PRACTICA=/srv/odoo-lab/practica
  RUN=(docker compose --project-directory "$PRACTICA" -f "$PRACTICA/compose.yaml"
       run --rm --no-deps -T -e DO_COMMIT="$COMMIT" odoo
       odoo shell -d "$DB" --db_host=db --db_port=5432 --no-http --log-level=warn)
else
  RUN=(env NAME=distri-detalle-$$ DO_COMMIT="$COMMIT"
       "$HERE/../l10n_ar/lab.sh" odoo shell -d "$DB" --no-http --log-level=warn)
fi
"${RUN[@]}" \
  < <(echo "import base64, json; PAYLOAD = json.loads(base64.b64decode('$PAYLOAD'))"; \
      cat "$HERE/cargar_detalle_body.py") 2>&1 | rg '^(RESULT|SKIPPED|COMMITTED|NOT COMMITTED)|Traceback|Error'
