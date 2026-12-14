#!/usr/bin/env bash
# Bring the practice environment to the code production now runs.
#   ./actualizar.sh <commit>      e.g. ./actualizar.sh 28253f7
#   ./actualizar.sh               the commit matching distri_pedido's installed version
# Call it right after production is upgraded (after scripts/actualizar-modulo.sh).
# Steps: export `git archive <commit> addons` into snapshots/<commit> (never
# reads the working tree of /srv/odoo-lab/addons), restore the clean golden
# copy, `-u distri_pedido,distri_tema,distri_practica` on it, sanitize again
# (a new version may add crons/params), verify, turn the feature flags on
# (flags.sql), save it as the new golden, then load today's practice data.
# Never downgrades: a commit with an older distri_pedido than the golden's is
# refused before anything is touched. On any failure the old golden stays, and
# once the practice DB was dropped it is restored (reiniciar.sh) and Odoo
# brought back up; notify() (comun.sh) leaves the notice in syslog,
# ALERTA.txt and Healthchecks.
set -euo pipefail
source /srv/odoo-lab/practica/comun.sh
umask 077
mkdir -p "$P/logs" "$WORK"
LOGFILE=$P/logs/actualizar-$(date +%F).log
exec > >(tee -a "$LOGFILE") 2>&1
exec 9>"$WORK/reiniciar.lock"
flock -w 1800 9 || { notify "actualizar.sh: otro reinicio/actualización tiene el candado hace 30 min; no se hizo nada"; die "another reset/update is running"; }

if [[ $# -ge 1 ]]; then
  COMMIT=$(git -C "$LAB" rev-parse --verify "$1^{commit}") || die "unknown commit $1"
else
  VERSION=$(prod_installed_version)
  COMMIT=$(commit_for_version "$VERSION") || die "no commit with distri_pedido $VERSION"
fi
[[ -s "$GOLDEN/distri_practica.dump" ]] || die "no golden copy yet: run reiniciar.sh --renovar-golden"
VERSION_NEW=$(git -C "$LAB" show "$COMMIT:addons/distri_pedido/__manifest__.py" | rg -o '"version": "([^"]+)"' -r '$1')
[[ -n "$VERSION_NEW" ]] || die "no distri_pedido version in $COMMIT"
log "== actualizar a $COMMIT (distri_pedido $VERSION_NEW) =="
# never downgrade (C5): `-u` with older code on a newer database breaks it
VERSION_GOLDEN=$(golden_field distri_pedido)
if [[ -n "$VERSION_GOLDEN" ]] && version_gt "$VERSION_GOLDEN" "$VERSION_NEW"; then
  die "refusing: the golden runs distri_pedido $VERSION_GOLDEN and $COMMIT has $VERSION_NEW (a downgrade)." \
    "To go back to production's version on purpose: PRACTICA_PERMITIR_BAJAR=1 $P/reiniciar.sh --renovar-golden"
fi
PREV=$(snapshot_current)

# C7 (14/12/2026): RECOVER is set once the practice DB is about to be dropped;
# a failure after that restores the previous golden with today's data
# (reiniciar.sh, which also starts Odoo) instead of leaving Odoo stopped.
RECOVER=""
on_exit() {
  local rc=$? r what
  set +e
  rm -f "$GOLDEN"/*.tmp
  # OK: the new golden is written; the final reiniciar.sh notifies on its own
  [[ $rc -eq 0 || -n "${OK:-}" ]] && return 0
  what="actualizar.sh a ${COMMIT:0:7} (distri_pedido ${VERSION_NEW:-?}) FALLÓ (código $rc)"
  if [[ -n "${PREV:-}" ]]; then
    log "FAILED: back to snapshot $PREV"
    ln -sfn "snapshots/$PREV/addons" "$P/addons-prod"
  fi
  if [[ -n "$RECOVER" ]]; then
    log "FAILED with the practice DB already dropped: restoring the previous golden copy"
    flock -u 9
    PRACTICA_NO_LOG=1 "$P/reiniciar.sh"; r=$?
    if [[ $r -eq 0 ]]; then
      notify "$what; práctica volvió a la copia golden anterior (distri_pedido $(golden_field distri_pedido)); ver $LOGFILE"
    else
      notify "$what y la vuelta a la golden anterior también falló; ver $LOGFILE"
    fi
  else
    notify "$what antes de tocar la base de práctica (sigue como estaba); ver $LOGFILE"
  fi
  exit "$rc"
}
trap on_exit EXIT

snapshot_use "$COMMIT"
db_up
RECOVER=1
odoo_stop
db_recreate
db_restore "$GOLDEN/distri_practica.dump"
filestore_restore "$GOLDEN/filestore.tar"
log "update modules"
odoo_run -d "$DB" -u distri_pedido,distri_tema,distri_practica --stop-after-init --no-http --log-level=warn
pg -d "$DB" -v codigo="$(tr -dc 'a-zA-Z0-9' < "$P/.codigo")" -v base_url="https://$HOST_HDR" < "$P/sanitizar.sql" >/dev/null
"$P/verificar.sh" || die "verification FAILED: golden NOT replaced"
log "feature flags (flags.sql)"
pg -d "$DB" < "$P/flags.sql"

log "write golden"
docker exec odoo-practica-db pg_dump -U odoo -Fc "$DB" > "$GOLDEN/distri_practica.dump.tmp"
filestore_dump "$GOLDEN/filestore.tar.tmp"
mv "$GOLDEN/distri_practica.dump.tmp" "$GOLDEN/distri_practica.dump"
mv "$GOLDEN/filestore.tar.tmp" "$GOLDEN/filestore.tar"
printf 'fecha: %s\ncommit: %s\ndistri_pedido: %s\n' "$(date -Is)" "$COMMIT" "$VERSION_NEW" > "$GOLDEN/golden.txt"
OK=1
flock -u 9
PRACTICA_NO_LOG=1 "$P/reiniciar.sh"
log "== listo =="
