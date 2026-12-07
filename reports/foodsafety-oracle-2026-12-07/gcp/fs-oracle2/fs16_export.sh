#!/bin/bash
# FS-ORACLE-2 (mz-16), read only: fs16_export.py in a one-off app container (production approval written inside it, as
# public_data.sh does). Usage: fs16_export.sh <audit dir>   (runs as the deploy user; no sudo)
set -uo pipefail
cd /srv/mzfoodtraker/repo
AUD="${1:?audit dir}"
mkdir -p "$AUD"
sg docker -c "deploy/vm/mz run --rm --no-deps -T app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json >/dev/null
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json exec python -B -'" \
  < /tmp/fs16_export.py 2> "$AUD/fs-export.err" > "$AUD/fs-export.json"
echo "exit=$? bytes=$(wc -c < "$AUD/fs-export.json")"
grep -v -E '^ *(Container|Network|Volume) ' "$AUD/fs-export.err" | tail -5
gzip -kf "$AUD/fs-export.json"
git log --oneline -1
