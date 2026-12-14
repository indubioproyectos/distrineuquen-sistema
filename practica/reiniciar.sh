#!/usr/bin/env bash
# Nightly reset of the practice environment (practica.distrineuquen.com).
#
#   ./reiniciar.sh                    restore distri_practica from the clean «golden»
#                                     copy, load today's practice data (sembrar.py)
#   ./reiniciar.sh --renovar-golden   first rebuild the golden copy from production:
#                                     pg_dump distri_lab + filestore (read only, under
#                                     the production maintenance lock), sanitize
#                                     (sanitizar.sql), install distri_practica,
#                                     verify (verificar.sh), feature flags
#                                     (flags.sql), dump golden; then reset
#   ./reiniciar.sh --solo-golden      like --renovar-golden without the final reset
#
# golden/: distri_practica.dump + filestore.tar + golden.txt (sanitized, before
# the daily data). Production containers are never restarted or written.
# Logs: logs/reiniciar-YYYY-MM-DD.log (30 days). Lock: work/reiniciar.lock.
# Never downgrades: when the golden runs a newer distri_pedido than production,
# the renewal uses the golden's code with -u (see renovar_golden).
# On failure: the previous golden is restored and Odoo brought back up, and
# notify() (comun.sh) leaves the notice in syslog, ALERTA.txt and Healthchecks.
set -euo pipefail
source /srv/odoo-lab/practica/comun.sh
MODE=${1:-}
case "$MODE" in ""|--renovar-golden|--solo-golden) ;; *) die "usage: $0 [--renovar-golden|--solo-golden]";; esac

umask 077
mkdir -p "$P/logs" "$WORK" "$GOLDEN"
LOGFILE=$P/logs/reiniciar-$(date +%F).log
if [[ -z "${PRACTICA_NO_LOG:-}" ]]; then
  exec > >(tee -a "$LOGFILE") 2>&1
fi
find "$P/logs" -name 'reiniciar-*.log' -mtime +30 -delete 2>/dev/null || true

exec 9>"$WORK/reiniciar.lock"
flock -w 1800 9 || { notify "reiniciar.sh ${MODE:-diario}: otro reinicio/actualización tiene el candado hace 30 min; no se hizo nada"; die "another reset/update is running"; }
log "== reiniciar ${MODE:-diario} =="

PROD_DUMP=$WORK/prod.dump
PROD_FS=$WORK/prod-filestore.tar
cleanup() { rm -f "$PROD_DUMP" "$PROD_FS" "$WORK"/keep.txt "$WORK"/members.txt "$WORK"/keep.ok "$GOLDEN"/*.tmp; }

# What a failure has to repair (C7, 14/12/2026). Before, the trap only removed
# temp files: a failed renewal left odoo-practica stopped with an unverified
# copy of production for hours, and nobody saw it (the cron drops the output).
#   ""      practice untouched yet (Odoo still serving): only the notice
#   golden  between stopping Odoo and writing the new golden: the old golden is
#           intact, restore it (reset_from_golden) and bring Odoo back up
#   start   while loading today's data on top of a golden: start Odoo anyway
#           (the golden without today's data beats a stopped practice)
RECOVER=""
on_exit() {
  local rc=$? r
  set +e
  cleanup
  [[ $rc -eq 0 ]] && return 0
  local what="reiniciar.sh ${MODE:-diario} FALLÓ (código $rc)" logref="ver $LOGFILE"
  [[ -z "${PRACTICA_NO_LOG:-}" ]] || logref="ver $P/logs/actualizar-$(date +%F).log"
  case "$RECOVER" in
    golden)
      RECOVER=""
      log "FAILED with the practice DB already dropped: restoring the previous golden copy"
      ( set -e; reset_from_golden ); r=$?
      if [[ $r -eq 0 ]]; then
        notify "$what; práctica volvió a la copia golden anterior (distri_pedido $(golden_field distri_pedido)); $logref"
      else
        notify "$what y NO se pudo restaurar la golden anterior: práctica puede estar detenida; $logref"
      fi ;;
    start)
      RECOVER=""
      log "FAILED loading today's data: starting odoo-practica anyway"
      ( set -e; dc up -d --force-recreate odoo >/dev/null; odoo_start ); r=$?
      if [[ $r -eq 0 ]]; then
        notify "$what; práctica quedó levantada SIN los datos de práctica del día; $logref"
      else
        notify "$what y odoo-practica no levantó: práctica está detenida; $logref"
      fi ;;
    *)
      notify "$what antes de tocar la base de práctica (sigue como estaba); $logref" ;;
  esac
  exit "$rc"
}
trap on_exit EXIT

renovar_golden() {
  local version commit target upgrade="" gversion gcommit
  version=$(prod_installed_version)
  [[ -n "$version" ]] || die "distri_pedido not installed in production?"
  # Never downgrade practice (C5, 14/12/2026). When the current golden runs a
  # newer distri_pedido than production (practice gets a version before
  # production does), rebuild from production's data with the GOLDEN's code
  # and `-u distri_pedido,distri_tema`: the same upgrade actualizar.sh runs,
  # so practice keeps its version and still gets fresh data. Chosen over
  # skipping the renewal: skipping keeps practice stale for as long as
  # production lags; the upgrade also rehearses production's next upgrade on
  # its own data, and if it fails the trap restores the previous golden
  # (RECOVER=golden) and sends the notice.
  gversion=$(golden_field distri_pedido)
  gcommit=$(golden_field commit)
  # PRACTICA_PERMITIR_BAJAR=1: a deliberate way back to production's version
  if [[ -z "${PRACTICA_PERMITIR_BAJAR:-}" && -n "$gversion" && -n "$gcommit" ]] \
      && version_gt "$gversion" "$version"; then
    commit=$gcommit target=$gversion upgrade=1
    log "WARN: production distri_pedido $version is OLDER than the golden's $gversion:" \
      "production data with the golden code $commit and -u (no downgrade)"
  else
    # commit_for_version only walks main: a version deployed from a branch
    # not merged yet is found through the golden when it is the same version
    if ! commit=$(commit_for_version "$version"); then
      [[ "$gversion" == "$version" && -n "$gcommit" ]] || die "no commit with distri_pedido $version"
      commit=$gcommit
    fi
    target=$version
    log "production distri_pedido $version -> commit $commit"
  fi
  snapshot_use "$commit"

  log "production dump (read only, maintenance lock)"
  exec 8>"$LAB/run/mantenimiento.lock"
  flock -w 3600 8 || die "production maintenance lock busy for 1h"
  docker exec odoo-lab-db-1 pg_dump -U odoo -Fc distri_lab > "$PROD_DUMP"
  docker run --rm --network none -v odoo-lab_odoo-data:/src:ro --entrypoint tar distri-odoo:19-ocr \
    cf - -C /src/filestore distri_lab > "$PROD_FS"
  flock -u 8; exec 8>&-
  log "dump $(du -h "$PROD_DUMP" | cut -f1), filestore $(du -h "$PROD_FS" | cut -f1)"

  db_up
  RECOVER=golden
  odoo_stop
  db_recreate
  log "restore into the practice Postgres"
  db_restore "$PROD_DUMP"
  rm -f "$PROD_DUMP"

  log "sanitize"
  pg -d "$DB" -v base_url="https://$HOST_HDR" \
    < "$P/sanitizar.sql"

  log "filestore: only the files still referenced"
  pg -d "$DB" -Atc "select distinct 'distri_lab/' || store_fname from ir_attachment where store_fname is not null" \
    | sort > "$WORK/keep.txt"
  tar tf "$PROD_FS" | sort > "$WORK/members.txt"
  comm -12 "$WORK/keep.txt" "$WORK/members.txt" > "$WORK/keep.ok"
  log "files: $(wc -l < "$WORK/keep.txt") referenced, $(wc -l < "$WORK/keep.ok") found"
  dc run --rm --no-deps -T --user root -v "$WORK:/work:ro" --entrypoint bash odoo -c '
    set -e; mkdir -p /var/lib/odoo/filestore; cd /var/lib/odoo/filestore
    rm -rf distri_practica .nuevo; mkdir .nuevo
    tar xf /work/prod-filestore.tar -C .nuevo --files-from /work/keep.ok
    mkdir -p .nuevo/distri_lab; mv .nuevo/distri_lab distri_practica; rm -rf .nuevo
    chown -R odoo:odoo /var/lib/odoo'
  rm -f "$PROD_FS" "$WORK/keep.ok"

  if [[ -n "$upgrade" ]]; then
    log "update modules: production data $version -> golden code $target"
    odoo_run -d "$DB" -u distri_pedido,distri_tema --stop-after-init --no-http --log-level=warn
  fi
  log "install distri_practica"
  odoo_run -d "$DB" -i distri_practica --stop-after-init --no-http --log-level=warn
  # a module update may have added crons/params: sanitize again (idempotent)
  pg -d "$DB" -v base_url="https://$HOST_HDR" \
    < "$P/sanitizar.sql" >/dev/null

  log "verify (no real customer data, no production secret)"
  "$P/verificar.sh" || die "verification FAILED: golden NOT replaced"
  log "feature flags (flags.sql)"
  pg -d "$DB" < "$P/flags.sql"

  write_golden "$commit" "$target"
  # the new golden is complete: from here a failure is only today's data
  RECOVER=""
}

write_golden() {  # $1 commit, $2 version
  log "write golden"
  docker exec odoo-practica-db pg_dump -U odoo -Fc "$DB" > "$GOLDEN/distri_practica.dump.tmp"
  filestore_dump "$GOLDEN/filestore.tar.tmp"
  mv "$GOLDEN/distri_practica.dump.tmp" "$GOLDEN/distri_practica.dump"
  mv "$GOLDEN/filestore.tar.tmp" "$GOLDEN/filestore.tar"
  printf 'fecha: %s\ncommit: %s\ndistri_pedido: %s\n' "$(date -Is)" "$1" "$2" > "$GOLDEN/golden.txt"
  log "golden: $(du -h "$GOLDEN/distri_practica.dump" | cut -f1) dump, $(du -h "$GOLDEN/filestore.tar" | cut -f1) filestore"
}

reset_from_golden() {
  [[ -s "$GOLDEN/distri_practica.dump" && -s "$GOLDEN/filestore.tar" ]] \
    || die "no golden copy yet: run $0 --renovar-golden"
  local commit
  commit=$(rg -o '^commit: (\S+)' -r '$1' "$GOLDEN/golden.txt")
  [[ "$(snapshot_current)" == "$commit" ]] || snapshot_use "$commit"
  db_up
  # a failure from here on starts Odoo anyway (on_exit); not "golden": this
  # IS the golden restore, a second identical attempt would fail the same way
  RECOVER=start
  odoo_stop
  db_recreate
  log "restore golden ($(rg '^fecha' "$GOLDEN/golden.txt"))"
  db_restore "$GOLDEN/distri_practica.dump"
  filestore_restore "$GOLDEN/filestore.tar"
  # ./addons may hold a newer distri_practica than the golden (a change of the
  # practice module between two golden renewals): upgrade it, or the golden's
  # old views (the landing) would come back every night
  local want have
  want=$(rg -o '"version": "([^"]+)"' -r '$1' "$P/addons/distri_practica/__manifest__.py")
  have=$(pg -d "$DB" -Atc "SELECT latest_version FROM ir_module_module WHERE name = 'distri_practica' AND state = 'installed'")
  if [[ -n "$want" && "$want" != "$have" ]]; then
    log "distri_practica ${have:-?} -> $want: upgrade"
    odoo_run -d "$DB" -u distri_practica --stop-after-init --no-http --log-level=warn
  fi
  log "practice data of today"
  odoo_run shell -d "$DB" --no-http --log-level=warn < "$P/sembrar.py" | rg '^(SEMBRADO|COMMITTED|WARN)' \
    || die "sembrar.py failed"
  # recreate the container when the addons snapshot changed
  dc up -d --force-recreate odoo >/dev/null
  odoo_start
  health_check
  RECOVER=""
}

if [[ "$MODE" == --renovar-golden || "$MODE" == --solo-golden ]]; then
  renovar_golden
fi
if [[ "$MODE" != --solo-golden ]]; then
  reset_from_golden
else
  RECOVER=start
  odoo_start
  RECOVER=""
fi
log "== listo =="
