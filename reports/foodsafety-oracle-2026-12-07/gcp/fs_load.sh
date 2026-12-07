#!/bin/bash
# FS-ORACLE-1 deploy, phase 2: create the fs_* tables, import the earlier cache files (no API call), one FULL sync counted in
# the shared daily ledger, compare the Oracle records with the by_food files, one planned (INCREMENTAL) re-run, status.
# Usage: fs_load.sh <audit dir of phase 1>
set -uo pipefail
cd /srv/mzfoodtraker/repo
AUD="${1:?audit dir}"; mkdir -p "$AUD"
H=$((10#$(date -u +%H%M)))
if [ "$H" -ge 1450 ] && [ "$H" -le 1510 ]; then echo "too close to 15:00 UTC (daily metrics / day change); run later"; exit 3; fi
ledger() { sg docker -c "deploy/vm/mz exec -T app sh -c 'cat /data/run/foodsafety-daily.json; echo; stat -c \"%U:%G %a\" /data/run/foodsafety-daily.json'"; }
run() {
  local name=$1; shift
  sg docker -c "deploy/vm/public_data.sh $*" > "$AUD/pd-$name.json" 2>&1; local code=$?
  echo "=== $name exit=$code"; head -c "${HEAD_BYTES:-1200}" "$AUD/pd-$name.json"; echo
  return $code
}
echo "automatic loop's supply step today (must be done before a manual sync, so the two never overlap):"
sg docker -c "deploy/vm/mz exec -T app python -c \"
import json, urllib.request
d = json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/api/execution/status', headers={'Host': '127.0.0.1:8000'}), timeout=60))
a = d['automatic']; s = a.get('last_supply') or {}
print(json.dumps({'running': a.get('running'), 'last_tick_at': a.get('last_tick_at'), 'supply_day': s.get('day'), 'supply_requests': s.get('requests')}))
\""
echo "ledger before: $(ledger | tr '\n' ' ')"
run migrate --migrate || exit 1
HEAD_BYTES=2500 run import --import-legacy /data/foodsafety || exit 1
# The imported records must equal the files the app served until now (the migration loses nothing).
HEAD_BYTES=4000 run verify-1 --verify-records /data/foodsafety/by_food
run status-1 --status
HEAD_BYTES=3000 run sync --sync --full --max-requests 30
echo "ledger after: $(ledger | tr '\n' ' ')"
# After the FULL search the records differ where the old cache was short (약과 1,000 of 1,205) or stale; listed, not fixed.
HEAD_BYTES=4000 run verify-2 --verify-records /data/foodsafety/by_food
# Re-run in the planned mode (INCREMENTAL: CHNG_DT since the day before the FULL's success): about 10 requests,
# expected to add and change nothing (idempotent re-run on the real provider).
HEAD_BYTES=3000 run sync-2 --sync --max-requests 12
echo "ledger after re-run: $(ledger | tr '\n' ' ')"
HEAD_BYTES=3000 run status-2 --status
echo "done: $AUD"
