#!/bin/bash
# mz-dx: read-only 식품안전나라 file-vs-Oracle comparison in a one-off app container (SET TRANSACTION READ ONLY, SELECT only).
set -uo pipefail
cd /srv/mzfoodtraker/repo
STAMP=$(date -u +%Y%m%dT%H%M%SZ); OUT=/srv/mzfoodtraker/audit/dx-fs-compare-$STAMP
mkdir -p "$OUT"; TMP=$(mktemp -d); chmod 777 "$TMP"
echo "checkout: $(git log --oneline -1)"
sg docker -c "deploy/vm/mz run --rm --no-deps -T -v $TMP:/out app sh -c 'python -B deploy/app/supervisor.py --approval-file /tmp/approval.json && ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json python -B - --output /out/fs_compare.json --data-dir /data'" < "$HOME/fs_compare.py" 2>&1 | grep -v -E '^ *(Container|Network|Volume)'
cp "$TMP/fs_compare.json" "$OUT/" && rm -rf "$TMP"
echo "out: $OUT/fs_compare.json $(wc -c < "$OUT/fs_compare.json") bytes"
