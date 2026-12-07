#!/bin/bash
# FS-ORACLE-2 (mz-16), read only: fs16_trendpts.py in a one-off app container. Usage: fs16_trendpts.sh <audit dir>
set -uo pipefail
cd /srv/mzfoodtraker/repo
AUD="${1:?audit dir}"; mkdir -p "$AUD"
sg docker -c "deploy/vm/mz run --rm --no-deps -T app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json >/dev/null
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json exec python -B -'" \
  < /tmp/fs16_trendpts.py 2>&1 | grep -v -E '^ *(Container|Network|Volume) ' > "$AUD/trend-series.json"
cat "$AUD/trend-series.json"
