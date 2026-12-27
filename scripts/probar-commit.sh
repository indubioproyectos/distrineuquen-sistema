#!/usr/bin/env bash
# Runs the distri_pedido tests of ONE commit in a throwaway world and, when
# they pass, writes the stamp that scripts/actualizar-modulo.sh requires
# before it deploys that code to production (19.0.1.129.108, finding H-31).
#
#   scripts/probar-commit.sh <commit>                     the whole suite
#   scripts/probar-commit.sh <commit> --tags '<tags>'     only some tests
#                                                         (no deploy stamp)
#   scripts/probar-commit.sh <commit> --dry-run           print the steps
#
# Nothing here touches production: no odoo-lab-* container, no distri_lab,
# no production filestore (volume odoo-lab_odoo-data). It starts its own
# Postgres on its own internal docker network, restores into it the
# sanitized golden copy of the practice environment
# (practica/golden/distri_practica.dump and its filestore; PRUEBAS_DUMP and
# PRUEBAS_FILESTORE override them, PRUEBAS_FILESTORE= skips it), runs
# `-u distri_pedido --test-tags ...` on `git archive <commit> addons` in a
# one-off Odoo container with a throwaway data volume, and removes all of it
# at the end (network, containers, volumes, the exported code), also on
# failure or Ctrl+C.
#
# The stamp is keyed by the tree of addons/ in that commit, so the same code
# under another commit (a fast-forward merge, a rebase that does not change
# addons/) keeps it:
#   run/pruebas/<addons-tree>.ok       whole suite passed (actualizar-modulo.sh
#                                      accepts only this one)
#   run/pruebas/<addons-tree>.parcial  a --tags run passed (informative)
#   run/pruebas/<commit>-<fecha>.log   the full log of every run
#
# Default exclusions (PRUEBAS_EXCLUIR): the two tests that hang on
# wkhtmltopdf in a container without a display server (known, pre-existing):
#   TestRepartoGps.test_report_is_for_administracion_and_gerencia_only
#   TestLogoEmpresa.test_report_header_prints_the_logo
# PRUEBAS_TIMEOUT (default 4h) stops a hung run; it counts as failed.
set -euo pipefail
LAB=/srv/odoo-lab
STAMPS=$LAB/run/pruebas
IMAGE=${IMAGE:-distri-odoo:19-ocr}
PG_IMAGE=${PG_IMAGE:-postgres:16}
DUMP=${PRUEBAS_DUMP:-$LAB/practica/golden/distri_practica.dump}
FILESTORE=${PRUEBAS_FILESTORE-$LAB/practica/golden/filestore.tar}
TIMEOUT=${PRUEBAS_TIMEOUT:-4h}
EXCLUIR=${PRUEBAS_EXCLUIR--/distri_pedido:TestRepartoGps.test_report_is_for_administracion_and_gerencia_only,-/distri_pedido:TestLogoEmpresa.test_report_header_prints_the_logo}
die() { echo "ERROR: $*" >&2; exit 1; }

COMMIT_ARG='' TAGS='' DRY=''
while [[ $# -gt 0 ]]; do
  case $1 in
    --tags) TAGS=${2:?--tags needs a value}; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,36p' "$0"; exit 0 ;;
    -*) die "unknown option $1" ;;
    *) [[ -z "$COMMIT_ARG" ]] || die "one commit only"; COMMIT_ARG=$1; shift ;;
  esac
done
[[ -n "$COMMIT_ARG" ]] || die "usage: probar-commit.sh <commit> [--tags '<tags>'] [--dry-run]"
FULL=$(git -C "$LAB" rev-parse --verify "$COMMIT_ARG^{commit}") || die "unknown commit $COMMIT_ARG"
SHORT=${FULL:0:9}
TREE=$(git -C "$LAB" rev-parse --verify "$FULL:addons") || die "commit $SHORT has no addons/"
VERSION=$(git -C "$LAB" show "$FULL:addons/distri_pedido/__manifest__.py" | rg -o '"version": "([^"]+)"' -r '$1') ||
  die "commit $SHORT has no distri_pedido manifest"
PARCIAL=${TAGS:+1}
TAGS=${TAGS:-/distri_pedido}
[[ -n "$EXCLUIR" ]] && TAGS="$TAGS,$EXCLUIR"
[[ -s "$DUMP" ]] || die "no dump to test on: $DUMP"
[[ -z "$FILESTORE" || -s "$FILESTORE" ]] || die "no filestore tar: $FILESTORE"

ID=probar-$SHORT-$$
NOW=$(TZ=America/Argentina/Buenos_Aires date +%F-%H%M%S)
LOG=$STAMPS/$SHORT-$NOW.log
echo "Probar $SHORT (distri_pedido $VERSION, addons $TREE)"
echo "  etiquetas: $TAGS"
echo "  base: $DUMP${FILESTORE:+ + $FILESTORE}"
if [[ -n "$DRY" ]]; then
  cat <<EOF
DRY-RUN, nothing is executed. The steps would be:
  1. git archive $SHORT addons -> a temporary folder under $STAMPS
  2. docker network create --internal $ID-net
  3. docker run -d $PG_IMAGE as $ID-db on that network (anonymous volume)
  4. createdb probar; pg_restore $DUMP into it
  5. a new docker volume $ID-data${FILESTORE:+, the filestore tar extracted into it}
  6. timeout $TIMEOUT docker run $IMAGE odoo -d probar -u distri_pedido --test-tags '$TAGS'
       --stop-after-init (log: $LOG)
  7. remove the containers, the network, the volume and the folder
  8. passed: write $STAMPS/$TREE.$([[ -n "$PARCIAL" ]] && echo parcial || echo ok)
EOF
  exit 0
fi

mkdir -p "$STAMPS" && chmod 700 "$LAB/run" "$STAMPS"
SRC=
cleanup() {
  # -v: the Postgres image declares an anonymous volume; without it every run
  # left one behind (188 volumes, 74 GB on 26/12/2026)
  docker rm -f -v "$ID-odoo" "$ID-db" >/dev/null 2>&1 || true
  docker network rm "$ID-net" >/dev/null 2>&1 || true
  docker volume rm "$ID-data" >/dev/null 2>&1 || true
  [[ -n "$SRC" ]] && rm -rf "$SRC"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

echo "1/6 exportar el código"
SRC=$(mktemp -d "$STAMPS/.src-XXXXXX")
( umask 022; git -C "$LAB" archive "$FULL" addons | tar -x --no-same-owner -C "$SRC" )
chmod -R a+rX "$SRC" && chmod a+x "$SRC"

echo "2/6 Postgres descartable ($ID-db)"
docker network create --internal "$ID-net" >/dev/null
docker run -d --rm --name "$ID-db" --network "$ID-net" -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo \
  -e POSTGRES_DB=postgres "$PG_IMAGE" >/dev/null
for _ in $(seq 1 60); do
  docker exec "$ID-db" pg_isready -U odoo -q 2>/dev/null && break
  sleep 1
done
docker exec "$ID-db" pg_isready -U odoo -q || die "the throwaway Postgres did not start"
# the image's entrypoint restarts the server once after init: wait for it
sleep 3
for _ in $(seq 1 30); do docker exec "$ID-db" psql -U odoo -d postgres -Atqc 'select 1' >/dev/null 2>&1 && break; sleep 1; done

echo "3/6 restaurar la base de prueba"
docker exec "$ID-db" createdb -U odoo probar
docker exec -i "$ID-db" pg_restore -U odoo --no-owner --no-privileges --exit-on-error -d probar < "$DUMP"
# the golden of práctica carries distri_practica installed (practica/actualizar.sh
# dumps it after -u distri_practica); its code is not in this world, so Odoo
# logs «inconsistent states» as an ERROR and no stamp is written: mark it
# uninstalled here (only in this throwaway copy)
docker exec "$ID-db" psql -U odoo -d probar -qc \
  "UPDATE ir_module_module SET state = 'uninstalled' WHERE name = 'distri_practica'"
# two parameters of the sanitized copy differ from production and change what
# the pages answer: the practice flag (/proyecto links to itself) and the
# «reset password» switch, blanked by the sanitizer's secrets rule because of
# its name. As in production, only in this throwaway copy
docker exec "$ID-db" psql -U odoo -d probar -v ON_ERROR_STOP=1 -qc \
  "DELETE FROM ir_config_parameter WHERE key = 'distri_practica.activo';
   UPDATE ir_config_parameter SET value = 'True' WHERE key = 'auth_signup.reset_password'"

echo "4/6 carpeta de datos descartable ($ID-data)"
docker volume create "$ID-data" >/dev/null
if [[ -n "$FILESTORE" ]]; then
  docker run --rm -i --network none --user root --entrypoint bash -v "$ID-data":/var/lib/odoo "$IMAGE" -c '
    set -e; mkdir -p /var/lib/odoo/filestore/.x; tar xf - -C /var/lib/odoo/filestore/.x
    top=$(ls /var/lib/odoo/filestore/.x); mv "/var/lib/odoo/filestore/.x/$top" /var/lib/odoo/filestore/probar
    rmdir /var/lib/odoo/filestore/.x; chown -R odoo:odoo /var/lib/odoo' < "$FILESTORE"
else
  docker run --rm --network none --user root --entrypoint chown -v "$ID-data":/var/lib/odoo "$IMAGE" -R odoo:odoo /var/lib/odoo
fi

echo "5/6 pruebas (hasta $TIMEOUT; log: $LOG)"
set +e
timeout --kill-after=60 "$TIMEOUT" docker run --rm --name "$ID-odoo" --network "$ID-net" \
  -v "$SRC/addons":/mnt/extra-addons:ro -v "$LAB/oca-addons":/mnt/oca-addons:ro -v "$ID-data":/var/lib/odoo \
  -e HOST="$ID-db" -e USER=odoo -e PASSWORD=odoo \
  "$IMAGE" odoo -d probar --db-filter '^probar$' --addons-path=/mnt/extra-addons,/mnt/oca-addons \
  -u distri_pedido --test-tags "$TAGS" --stop-after-init --http-port 8169 --workers 0 \
  --max-cron-threads 0 --log-level=test > "$LOG" 2>&1
RC=$?
set -e
chmod 600 "$LOG"

echo "6/6 resultado"
RESUMEN=$(rg -o '\d+ failed, \d+ error\(s\) of \d+ tests' "$LOG" | tail -1 || true)
FALLAS=$(rg -c ' (ERROR|CRITICAL) probar ' "$LOG" || true)
[[ "$RC" == 124 || "$RC" == 137 ]] && echo "  se cortó por tiempo ($TIMEOUT)"
echo "  salida: $RC · ${RESUMEN:-sin resumen} · líneas ERROR/CRITICAL: ${FALLAS:-0}"
if [[ "$RC" != 0 || "${FALLAS:-0}" != 0 ]] || { [[ -n "$RESUMEN" ]] && ! [[ "$RESUMEN" =~ ^0\ failed,\ 0\ error ]]; }; then
  rg -n -m 40 ' (ERROR|CRITICAL) probar |^FAIL:|^ERROR:' "$LOG" || true
  echo "FALLÓ: no se escribe el sello. Log completo: $LOG" >&2
  exit 1
fi
STAMP=$STAMPS/$TREE.$([[ -n "$PARCIAL" ]] && echo parcial || echo ok)
{
  echo "commit: $FULL"
  echo "addons: $TREE"
  echo "distri_pedido: $VERSION"
  echo "fecha: $(date -Is)"
  echo "etiquetas: $TAGS"
  echo "resultado: ${RESUMEN:-sin fallas}"
  echo "log: $LOG"
} > "$STAMP.tmp"
chmod 600 "$STAMP.tmp" && mv "$STAMP.tmp" "$STAMP"
echo "OK: $STAMP"
