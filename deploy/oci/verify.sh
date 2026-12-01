#!/usr/bin/env bash
# OCI-DEPLOY-1: prove that this server's MZ_APP holds the same data as a source integrity snapshot (read only).
#   deploy/oci/verify.sh /srv/mzfoodtraker/backup/integrity-source.json
# Equal must be: rows and column fingerprints of every table, every object and its status, the account's privileges.
# Run it after the import, and again after a restart or a re-creation of the containers (before new collection runs).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
MZ="$HERE/mz"
SOURCE_SNAPSHOT="${1:?source integrity snapshot (json)}"
BACKUP_DIR="${MZ_BACKUP_DIR:-/srv/mzfoodtraker/backup}"
[ "$(readlink -f "$SOURCE_SNAPSHOT")" = "$(readlink -f "$BACKUP_DIR/integrity-source.json")" ] || cp "$SOURCE_SNAPSHOT" "$BACKUP_DIR/integrity-source.json"
"$MZ" run --rm --no-deps -T -v "$REPO/scripts/ops:/app/scripts/ops:ro" -v "$BACKUP_DIR:/backup" app sh -c '
  set -e
  python -B deploy/railway/supervisor.py --approval-file /tmp/approval.json
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json     python -B scripts/ops/integrity_snapshot.py --env-file /dev/null --output /backup/integrity-imported.json >/dev/null
  python -B deploy/oci/verify_import.py /backup/integrity-source.json /backup/integrity-imported.json'
