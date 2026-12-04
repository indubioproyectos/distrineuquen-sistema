#!/usr/bin/env bash
# Upgrades distri_pedido in production (distri_lab), the documented way: stop
# Odoo, run the upgrade in a one-off container, start Odoo again. Production
# runs a frozen export of one commit (scripts/prod-snapshot.sh), never the
# working tree /srv/odoo-lab/addons.
#
#   scripts/actualizar-modulo.sh [opciones] [módulo] [commit]   defaults: distri_pedido, main
#   scripts/actualizar-modulo.sh [opciones] --rollback <snapshot>
#
#   --dry-run                  print every step and check the gates, change nothing
#                              (no lock, no backup, no export, no stop/start)
#   --sin-pruebas "<motivo>"   EMERGENCY ONLY: deploy without the test stamp.
#                              Loud warning, written to logs/despliegues.log.
#
# Upgrade: exports `git archive <commit> addons` to prod/snapshots/<short>,
# stops Odoo, points prod/addons-current at it, runs `-u <módulo>` in a one-off
# container on THAT snapshot, starts Odoo (docker resolves the symlink at start,
# so it comes up on the new snapshot). With the default commit it refuses when
# addons/ has uncommitted changes. If the -u fails, the symlink goes back to the
# previous snapshot before Odoo starts. Keeps the last PROD_KEEP=10 snapshots
# (always the previous one) and prints the rollback command.
#
# Rollback: stops Odoo, points addons-current at an existing snapshot, runs
# -u distri_pedido on it and starts Odoo. Migrations do not run backwards: if
# the upgrade transformed data, restore the pre-upgrade backup instead.
#
# 19.0.1.129.108 (finding H-31), the safety gates, in this order:
#   1. tests (upgrade only): the code must carry a passing stamp of
#      scripts/probar-commit.sh <commit> (run/pruebas/<tree of addons>.ok:
#      the whole suite on a throwaway copy, never production). Without it
#      the deploy is refused, unless --sin-pruebas "<motivo>".
#   2. backup: scripts/respaldo-antes.sh deploy-<version>-<snapshot>
#      (rollback: rollback-<snapshot>) while holding the lock, before Odoo
#      stops or the code switches; if it fails nothing else happens. Note:
#      respaldo-antes.sh keeps manual backups 7 days (KEEP_DAYS) only.
#   3. health: after Odoo starts, /web/login must answer 200 on
#      127.0.0.1:8069 within HEALTH_TIMEOUT (180 s) and distri_lab must show
#      the version of the snapshot. If not, it does NOT roll back by itself
#      (a slow start is not a broken one): it prints the rollback command
#      and the backup to restore, and exits with status 2.
# Every run is appended to logs/despliegues.log.
#
# Holds the maintenance lock (run/mantenimiento.lock), the same one the
# automatic backup and its restore test use: they never run during an
# upgrade.
set -euo pipefail
LAB=/srv/odoo-lab
source "$LAB/scripts/prod-snapshot.sh"
die() { echo "ERROR: $*" >&2; exit 1; }
HEALTH_URL=${HEALTH_URL:-http://127.0.0.1:8069/web/login}
HEALTH_TIMEOUT=${HEALTH_TIMEOUT:-180}
STAMPS=$LAB/run/pruebas
DEPLOY_LOG=$LAB/logs/despliegues.log
cd "$LAB"

MODE=upgrade DRY='' SIN_PRUEBAS='' NEW='' VERSION='' POS=()
while [[ $# -gt 0 ]]; do
  case $1 in
    --dry-run) DRY=1; shift ;;
    --sin-pruebas)
      SIN_PRUEBAS=${2:-}
      [[ -n "${SIN_PRUEBAS// /}" && "$SIN_PRUEBAS" != -* ]] ||
        die "--sin-pruebas needs the reason, e.g. --sin-pruebas \"caja caída, hotfix de una línea\""
      shift 2 ;;
    --rollback) MODE=rollback NEW=${2:?usage: actualizar-modulo.sh --rollback <snapshot>}; shift 2 ;;
    -h|--help) sed -n '2,46p' "$0"; exit 0 ;;
    -*) die "unknown option $1" ;;
    *) POS+=("$1"); shift ;;
  esac
done

# run CMD...: executes it, or only prints it with --dry-run
run() {
  if [[ -n "$DRY" ]]; then printf 'DRY-RUN:'; printf ' %q' "$@"; printf '\n'; else "$@"; fi
}
log_deploy() {
  [[ -n "$DRY" ]] && return 0
  mkdir -p "$(dirname "$DEPLOY_LOG")"
  printf '%s\t%s\t%s\t%s\n' "$(date -Is)" "${SUDO_USER:-${USER:-?}}" "$MODE" "$*" >> "$DEPLOY_LOG"
}

if [[ "$MODE" == rollback ]]; then
  [[ ${#POS[@]} -eq 0 ]] || die "--rollback takes only the snapshot"
  [[ -f "$PROD_SNAPS/$NEW/COMMIT" ]] || die "no snapshot $NEW in $PROD_SNAPS"
  [[ -z "$SIN_PRUEBAS" ]] || die "--sin-pruebas is for an upgrade; a rollback needs no test stamp"
else
  [[ ${#POS[@]} -le 2 ]] || die "usage: actualizar-modulo.sh [opciones] [módulo] [commit]"
  MODULE=${POS[0]:-distri_pedido} COMMIT=${POS[1]:-}
  if [[ -z "$COMMIT" ]]; then
    [[ -z "$(git status --porcelain -- addons)" ]] ||
      die "uncommitted changes under addons/ (git status -- addons): commit them, or pass an explicit commit"
    COMMIT=main
  fi
  COMMIT=$(git rev-parse --verify "$COMMIT^{commit}") || die "unknown commit"
fi
[[ -n "$DRY" ]] && echo "== DRY-RUN: no se cambia nada =="

# ---- gate 1: the tests of exactly this code (upgrade only)
if [[ "$MODE" == upgrade ]]; then
  TREE=$(git rev-parse --verify "$COMMIT:addons") || die "commit ${COMMIT:0:9} has no addons/"
  VERSION=$(git show "$COMMIT:addons/distri_pedido/__manifest__.py" | rg -o '"version": "([^"]+)"' -r '$1')
  STAMP=$STAMPS/$TREE.ok
  if [[ -f "$STAMP" ]]; then
    echo "Pruebas: OK ($STAMP)"
    sed 's/^/  /' "$STAMP"
  elif [[ -n "$SIN_PRUEBAS" ]]; then
    cat >&2 <<EOF

############################################################################
##  ATENCIÓN: SE DESPLIEGA A PRODUCCIÓN SIN PRUEBAS (--sin-pruebas)
##  commit ${COMMIT:0:9} (distri_pedido $VERSION) no tiene el sello de
##  scripts/probar-commit.sh. Motivo: $SIN_PRUEBAS
##  Queda registrado en $DEPLOY_LOG.
##  Correr las pruebas apenas se pueda: scripts/probar-commit.sh ${COMMIT:0:9}
############################################################################

EOF
    [[ -n "$DRY" ]] || sleep 5
    log_deploy "SIN-PRUEBAS commit=$COMMIT version=$VERSION motivo=$SIN_PRUEBAS"
  else
    die "no passing tests for ${COMMIT:0:9} (distri_pedido $VERSION): run scripts/probar-commit.sh ${COMMIT:0:9} first (it writes $STAMP). Emergency only: --sin-pruebas \"<motivo>\""
  fi
fi

if [[ -z "$DRY" ]]; then
  mkdir -p "$LAB/run" && chmod 700 "$LAB/run"
  exec 9>"$LAB/run/mantenimiento.lock"
  echo "Esperando el candado de mantenimiento…"
  flock -w 3600 9
else
  echo "DRY-RUN: flock -w 3600 $LAB/run/mantenimiento.lock"
fi

# the container must already mount the symlink, or a restart would not switch code
MOUNT=$(docker inspect odoo-lab-odoo-1 \
  --format '{{range .Mounts}}{{if eq .Destination "/mnt/extra-addons"}}{{.Source}}{{end}}{{end}}')
[[ "$MOUNT" == "$PROD_CURRENT" ]] ||
  die "odoo-lab-odoo-1 mounts $MOUNT, not $PROD_CURRENT: recreate it first (docker compose up -d odoo)"

PREV=$(prod_snapshot_current)
if [[ "$MODE" == upgrade ]]; then
  if [[ -n "$DRY" ]]; then
    NEW=$(prod_short "$COMMIT")
    echo "DRY-RUN: prod_snapshot_export $COMMIT  (-> $PROD_SNAPS/$NEW)"
  else
    NEW=$(prod_snapshot_export "$COMMIT")
  fi
fi
if [[ -z "$DRY" ]]; then
  docker run --rm --network none --entrypoint test -v "$PROD_SNAPS/$NEW/addons":/mnt/extra-addons:ro \
    distri-odoo:19-ocr -r /mnt/extra-addons/distri_pedido/__manifest__.py ||
    die "snapshot $NEW not readable inside the Odoo image"
  NEW_VERSION=$(prod_snapshot_version "$NEW")
else
  NEW_VERSION=${VERSION:-$(prod_snapshot_version "$NEW")}
fi
echo "Código: ${PREV:-?} -> $NEW (distri_pedido $NEW_VERSION)"

# ---- gate 2: the database backup, before anything stops or switches
if [[ "$MODE" == upgrade ]]; then
  MOTIVO=deploy-${NEW_VERSION}-$NEW
else
  MOTIVO=rollback-$NEW
fi
# respaldo-antes.sh accepts a-z, 0-9 and dashes only
MOTIVO=${MOTIVO,,}
MOTIVO=${MOTIVO//[^a-z0-9-]/-}
echo "Respaldo de la base: scripts/respaldo-antes.sh $MOTIVO"
if [[ -n "$DRY" ]]; then
  run "$LAB/scripts/respaldo-antes.sh" "$MOTIVO"
  BACKUP="(dry-run)"
else
  OUT=$("$LAB/scripts/respaldo-antes.sh" "$MOTIVO") ||
    die "the backup failed: nothing was changed (Odoo still runs on ${PREV:-?})"
  echo "$OUT"
  BACKUP=$(sed -n 's/^respaldo: \([^ ]*\).*/\1/p' <<<"$OUT" | head -1)
  [[ -n "$BACKUP" && -s "$BACKUP/distri_lab.dump" ]] ||
    die "the backup left no dump: nothing was changed (Odoo still runs on ${PREV:-?})"
fi
log_deploy "inicio ${PREV:-?}->$NEW version=$NEW_VERSION respaldo=$BACKUP"

# shellcheck disable=SC2329  # called by the EXIT trap
on_exit() {
  if [[ -z "${OK:-}" && -n "$PREV" ]]; then
    prod_snapshot_switch "$PREV"
    echo "FALLÓ: el código vuelve a $PREV. Revisar ir_module_module (latest_version) antes de seguir." >&2
    echo "Respaldo de la base tomado antes: $BACKUP" >&2
    log_deploy "FALLÓ el -u: código vuelto a $PREV"
  fi
  docker compose start odoo
}
# stop first, then switch: Odoo never sees the symlink move while it runs
run docker compose stop odoo
[[ -z "$DRY" ]] && trap on_exit EXIT
run prod_snapshot_switch "$NEW"
# rollback runs -u too, so views, fields and data files match the code again
[[ "$MODE" == rollback ]] && MODULE=distri_pedido
LAB_ADDONS="$PROD_SNAPS/$NEW/addons" NAME=distri-actualizar-$$ run "$LAB/scripts/l10n_ar/lab.sh" \
  odoo -d distri_lab -u "$MODULE" --stop-after-init --no-http --log-level=warn
OK=1
if [[ -z "$DRY" ]]; then
  trap - EXIT
  docker compose start odoo || die "Odoo did not start (code: $NEW). Try: cd $LAB && docker compose start odoo"
else
  echo "DRY-RUN: docker compose start odoo"
fi
run prod_snapshot_prune "$PREV"
if [[ "$MODE" == upgrade ]]; then
  echo "Actualizado: $MODULE en el snapshot $NEW"
else
  echo "Código vuelto a $NEW (con -u $MODULE)"
fi
ROLLBACK_CMD=
[[ -n "$PREV" && "$PREV" != "$NEW" ]] && ROLLBACK_CMD="$LAB/scripts/actualizar-modulo.sh --rollback $PREV"
[[ -n "$ROLLBACK_CMD" ]] && echo "Volver atrás: $ROLLBACK_CMD"

# ---- gate 3: is production answering, on the new version?
if [[ -n "$DRY" ]]; then
  echo "DRY-RUN: esperar HTTP 200 en $HEALTH_URL (hasta ${HEALTH_TIMEOUT}s) y distri_pedido $NEW_VERSION instalado"
  echo "== DRY-RUN terminado: no se cambió nada =="
  exit 0
fi
echo "Control de salud: $HEALTH_URL (hasta ${HEALTH_TIMEOUT}s)…"
CODE='' DEADLINE=$((SECONDS + HEALTH_TIMEOUT))
while (( SECONDS < DEADLINE )); do
  CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$HEALTH_URL" || true)
  [[ "$CODE" == 200 ]] && break
  sleep 5
done
INSTALLED=$(docker exec odoo-lab-db-1 psql -U odoo -d distri_lab -Atc \
  "select latest_version from ir_module_module where name='distri_pedido' and state='installed'" 2>/dev/null || true)
if [[ "$CODE" != 200 || "$INSTALLED" != "$NEW_VERSION" ]]; then
  cat >&2 <<EOF

############################################################################
##  CONTROL DE SALUD FALLIDO
##  $HEALTH_URL -> ${CODE:-sin respuesta} (se esperaba 200)
##  distri_pedido instalado: ${INSTALLED:-?} (se esperaba $NEW_VERSION)
##
##  Qué hacer:
##   1. Mirar el log: docker logs --tail 200 odoo-lab-odoo-1
##   2. Si Odoo solo tardaba, volver a probar: curl -I $HEALTH_URL
##   3. Volver al código anterior:
##        ${ROLLBACK_CMD:-(no hay snapshot anterior)}
##   4. Si la actualización cambió datos (migraciones), restaurar además el
##      respaldo tomado antes: $BACKUP/distri_lab.dump
##      (pg_restore sobre distri_lab con Odoo detenido).
############################################################################
EOF
  log_deploy "SALUD-FALLIDA $NEW http=${CODE:-none} instalado=${INSTALLED:-?} esperado=$NEW_VERSION"
  exit 2
fi
echo "Salud: OK (HTTP 200, distri_pedido $INSTALLED)"
log_deploy "ok $NEW version=$INSTALLED respaldo=$BACKUP"
exit 0
