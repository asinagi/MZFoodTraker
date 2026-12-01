#!/usr/bin/env bash
# VM-DEPLOY-1: prove that this server's MZ_APP holds the same data as a source integrity snapshot (read only).
#   deploy/vm/verify.sh /srv/mzfoodtraker/backup/integrity-source-<stamp>.json
# Equal must be: rows and column fingerprints of every table, every object and its status, the account's privileges.
# Run it after the import, and again after a restart or a re-creation of the containers (before new collection runs).
# The source snapshot is mounted read-only (never copied over an older one); the imported snapshot is written next to the
# backups as integrity-imported-<UTC time>.json.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
MZ="$HERE/mz"
SOURCE_SNAPSHOT="$(readlink -f "${1:?source integrity snapshot (json)}")"
BACKUP_DIR="${MZ_BACKUP_DIR:-/srv/mzfoodtraker/backup}"
[ -r "$SOURCE_SNAPSHOT" ] || { echo "verify: cannot read $SOURCE_SNAPSHOT"; exit 2; }
OUT="integrity-imported-$(date -u +%Y%m%dT%H%M%SZ).json"
"$MZ" run --rm --no-deps -T -v "$REPO/scripts/ops:/app/scripts/ops:ro" -v "$BACKUP_DIR:/backup" -v "$SOURCE_SNAPSHOT:/tmp/source.json:ro" \
  -e MZ_VERIFY_OUT="/backup/$OUT" app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json \
    python -B scripts/ops/integrity_snapshot.py --env-file /dev/null --output "$MZ_VERIFY_OUT" >/dev/null
  python -B deploy/vm/verify_import.py /tmp/source.json "$MZ_VERIFY_OUT"'
