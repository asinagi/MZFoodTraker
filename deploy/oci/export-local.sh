#!/usr/bin/env bash
# OCI-DEPLOY-1: Data Pump export of MZ_APP from this PC's Oracle container (WSL, podman). Reads only: a read-consistent
# schema export (flashback_time), copied to <repo>/data/deploy-oci/ and removed from the container afterwards.
# Pause the local automatic collection first (admin screen), so no row is written after the export.
#
#   wsl -d Ubuntu-24.04 -u root -- bash "/mnt/d/mz 제조기/deploy/oci/export-local.sh"
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${MZ_EXPORT_DIR:-$HERE/../../data/deploy-oci}"
CONTAINER="${MZ_ORACLE_CONTAINER:-mz-oracle-free}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT"
DIR="$(printf "set heading off feedback off pagesize 0\nselect directory_path from dba_directories where directory_name='DATA_PUMP_DIR';\n" \
  | podman exec -i -e ORACLE_PDB_SID=FREEPDB1 "$CONTAINER" sqlplus -s / as sysdba | tr -d '[:space:]')"
[ -n "$DIR" ] || { echo "export: DATA_PUMP_DIR not found"; exit 2; }
podman exec -e ORACLE_PDB_SID=FREEPDB1 "$CONTAINER" mkdir -p "$DIR"
podman exec -e ORACLE_PDB_SID=FREEPDB1 "$CONTAINER" bash -c \
  "expdp \\\"/ as sysdba\\\" schemas=MZ_APP directory=DATA_PUMP_DIR dumpfile=mz_app_$STAMP.dmp logfile=mz_app_$STAMP.exp.log flashback_time=systimestamp" \
  | grep -E 'ORA-|error|completed' || true
podman cp "$CONTAINER:$DIR/mz_app_$STAMP.dmp" "$OUT/"
podman cp "$CONTAINER:$DIR/mz_app_$STAMP.exp.log" "$OUT/"
podman exec "$CONTAINER" rm -f "$DIR/mz_app_$STAMP.dmp" "$DIR/mz_app_$STAMP.exp.log"
grep -c 'exported "MZ_APP"' "$OUT/mz_app_$STAMP.exp.log" | sed 's/^/export: tables /'
sha256sum "$OUT/mz_app_$STAMP.dmp"
echo "export: $OUT/mz_app_$STAMP.dmp"
