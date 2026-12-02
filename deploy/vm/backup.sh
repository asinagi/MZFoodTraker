#!/usr/bin/env bash
# VM-DEPLOY-1: consistent backup of everything the service keeps, into MZ_BACKUP_DIR (default /srv/mzfoodtraker/backup):
#   mz_app_<stamp>.dmp        Data Pump export of MZ_APP at one SCN (read consistent, the service keeps running)
#   integrity_<stamp>.json    row counts and column fingerprints of every table AS OF THE SAME SCN as the dump, so a
#                             restore of the dump must equal it exactly even while collection keeps writing
#   app-data_<stamp>.tgz      the app volume (식품안전나라 records, approval/registry files, daily ledgers)
#   SHA256SUMS-<stamp>        checksums of the files above
# Keeps the newest MZ_BACKUP_KEEP sets (default 7). Download with scp (docs/deploy/GCP.md).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
MZ="$HERE/mz"
BACKUP_DIR="${MZ_BACKUP_DIR:-/srv/mzfoodtraker/backup}"
KEEP="${MZ_BACKUP_KEEP:-7}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

sql() {  # sqlplus as SYSDBA inside the PDB; rows only
  "$MZ" exec -T -e ORACLE_PDB_SID=FREEPDB1 oracle sqlplus -s / as sysdba
}
printf "create or replace directory MZ_BACKUP as '/backup';\n" | sql >/dev/null
# One SCN for the export and for the integrity snapshot (which reads every table AS OF it).
SCN="$(printf 'set heading off feedback off pagesize 0\nselect current_scn from v$database;\n' | sql | tr -d '[:space:]')"
case "$SCN" in ''|*[!0-9]*) echo "backup: could not read the current SCN"; exit 2;; esac
"$MZ" exec -T -e ORACLE_PDB_SID=FREEPDB1 oracle bash -c \
  "expdp \\\"/ as sysdba\\\" schemas=MZ_APP directory=MZ_BACKUP dumpfile=mz_app_$STAMP.dmp logfile=mz_app_$STAMP.exp.log flashback_scn=$SCN" \
  | grep -E 'ORA-|error|completed' || true
"$MZ" run --rm --no-deps -T -v "$REPO/scripts/ops:/app/scripts/ops:ro" -v "$BACKUP_DIR:/backup" app sh -c "
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json \
    python -B scripts/ops/integrity_snapshot.py --env-file /dev/null --as-of-scn $SCN --output /backup/integrity_$STAMP.json
  tar -C /data -czf /backup/app-data_$STAMP.tgz ."
cd "$BACKUP_DIR"
# One checksum file per set: nothing shared to append to (a root-owned SHA256SUMS once stopped the whole run here).
sha256sum "mz_app_$STAMP.dmp" "integrity_$STAMP.json" "app-data_$STAMP.tgz" > "SHA256SUMS-$STAMP"
ls -1t mz_app_*T*Z.dmp 2>/dev/null | tail -n +"$((KEEP + 1))" | while read -r old; do
  s="${old#mz_app_}"; s="${s%.dmp}"
  rm -f "mz_app_$s.dmp" "mz_app_$s.exp.log" "integrity_$s.json" "app-data_$s.tgz" "SHA256SUMS-$s"
done
echo "backup: $BACKUP_DIR (stamp $STAMP, scn $SCN)"
ls -la "$BACKUP_DIR" | tail -n 12
