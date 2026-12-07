#!/bin/bash
# FS-ORACLE-2 (mz-16), read only: evidence of the automatic 식품안전나라 run of the new KST day. Admin status (last_supply,
# last_maintenance), the shared ledger, public_data.sh --status and --verify-records (Oracle records vs the by_food copies),
# the by_food files, the full fs_* export (diffed off the server against the morning export) and the app log lines of the
# window. No write, no provider call. Usage: fs16_autorun.sh <audit dir> <log since, e.g. 2026-12-07T14:50:00Z>
set -uo pipefail
cd /srv/mzfoodtraker/repo
AUD="${1:?audit dir}"; SINCE="${2:?since}"; mkdir -p "$AUD"
echo "whoami=$(whoami) now=$(date -u +%FT%TZ) head=$(git log --oneline -1)"
sg docker -c "deploy/vm/mz exec -T app python -c \"
import json, urllib.request
d = json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/api/execution/status', headers={'Host': '127.0.0.1:8000'}), timeout=60))
d.pop('items', None)
print(json.dumps(d, ensure_ascii=False, indent=1, default=str))
\"" > "$AUD/admin-status.json"
python3 -c "
import json,sys; a=json.load(open(sys.argv[1]))['automatic']; s=a.get('last_supply') or {}
print(json.dumps({'running': a.get('running'), 'paused': a.get('paused'), 'last_tick_at': a.get('last_tick_at'),
  'last_maintenance_at': (a.get('last_maintenance') or {}).get('at'),
  'supply': {k: s.get(k) for k in ('day','status','run_id','requests','failed','skipped_for_budget','interrupted_runs_closed','mirrored','new_food_runs')},
  'foods': [{k: f.get(k) for k in ('food_id','mode','since','requests','rows','error')} for f in s.get('foods') or []]}, ensure_ascii=False, indent=1))" "$AUD/admin-status.json"
echo "--- ledger"; sg docker -c "deploy/vm/mz exec -T app sh -c 'cat /data/run/foodsafety-daily.json'"; echo
sg docker -c "deploy/vm/public_data.sh --status" > "$AUD/pd-status.json" 2>&1; echo "status exit=$?"
sg docker -c "deploy/vm/public_data.sh --verify-records /data/foodsafety/by_food" > "$AUD/pd-verify.json" 2>&1; echo "verify exit=$?"; head -c 1500 "$AUD/pd-verify.json"; echo
echo "--- by_food"; sg docker -c "deploy/vm/mz exec -T app python -c \"
import glob, json, os, datetime
for p in sorted(glob.glob('/data/foodsafety/by_food/*.json')):
    d = json.load(open(p, encoding='utf-8'))
    print(os.path.basename(p), datetime.datetime.utcfromtimestamp(os.path.getmtime(p)).isoformat() + 'Z', d.get('fetched_at'), d.get('record_version'), (d.get('counts') or {}).get('products'))
\"" | tee "$AUD/by_food.txt"
bash /tmp/fs16_export.sh "$AUD"
echo "--- app log since $SINCE (supply / foodsafety / errors)"
sg docker -c "docker logs --since $SINCE mzfoodtraker-app-1" 2>&1 | grep -i -E 'foodsafety|supply|public.data|traceback|error' | grep -v -i 'naver' | tail -400 > "$AUD/app-log.txt"; tail -60 "$AUD/app-log.txt"
echo "done: $AUD"
