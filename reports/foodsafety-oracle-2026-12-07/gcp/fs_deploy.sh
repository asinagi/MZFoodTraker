#!/bin/bash
# FS-ORACLE-1 deploy, phase 1: admin status (read only), backup, update.sh (auto rollback), status after, read-only checks.
# Phase 2 (fs_load.sh) migrates and loads the fs_* tables; nothing here touches 식품안전나라.
set -uo pipefail
cd /srv/mzfoodtraker/repo
STAMP=$(date -u +%Y%m%dT%H%M%SZ); AUD=/srv/mzfoodtraker/audit/fs-oracle-$STAMP; mkdir -p "$AUD"
echo "audit dir: $AUD"
status() {
  sg docker -c "deploy/vm/mz exec -T app python -c \"
import json, urllib.request
d = json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/api/execution/status', headers={'Host': '127.0.0.1:8000'}), timeout=60))
d.pop('items', None)
print(json.dumps(d, ensure_ascii=False, indent=1))
\"" > "$1"
}
status "$AUD/status-before.json"; echo "before: $(wc -c < "$AUD/status-before.json") bytes"
python3 -c "
import json,sys; a=json.load(open(sys.argv[1]))['automatic']
print(json.dumps({k: a.get(k) for k in ('configured','running','paused','last_tick_at')}, ensure_ascii=False))
print(json.dumps(a.get('last_supply'), ensure_ascii=False)[:600])" "$AUD/status-before.json"
sg docker -c "deploy/vm/mz exec -T app sh -c 'cat /data/run/foodsafety-daily.json; echo; ls -la /data/foodsafety /data/foodsafety/by_food; grep -o -H \"record_version\\\": *[0-9]*\" /data/foodsafety/by_food/*.json'" > "$AUD/foodsafety-before.txt" 2>&1
cat "$AUD/foodsafety-before.txt"
echo "--- backup"
sg docker -c "deploy/vm/backup.sh" > "$AUD/backup.txt" 2>&1; echo "backup exit=$?"; tail -n 16 "$AUD/backup.txt"
echo "--- update"
echo "checkout before: $(git log --oneline -1) dirty=$(git status --short | wc -l)"
sg docker -c "deploy/vm/update.sh" 2>&1 | grep -E '^update:' | tee "$AUD/update.txt"
echo "checkout after: $(git log --oneline -1) dirty=$(git status --short | wc -l)"
sleep 20
status "$AUD/status-after.json"
python3 -c "
import json,sys; d=json.load(open(sys.argv[1])); a=d['automatic']
print(json.dumps({k: a.get(k) for k in ('configured','running','paused','last_tick_at')}, ensure_ascii=False))
print(json.dumps({s['source_id']: [s['last_success_at'], s['block']] for s in d['sources']}, ensure_ascii=False))" "$AUD/status-after.json"
sg docker -c "deploy/vm/mz ps --format '{{.Service}} {{.Status}}'"
sg docker -c "deploy/vm/mz logs --since 3m app" 2>&1 | grep -E 'collection_mode|Traceback|Error' | tail -5
echo "--- public-data before the migration (expect 503 public_data_not_ready)"
sg docker -c "deploy/vm/mz exec -T app python -c \"
import urllib.request, urllib.error
for p in ('/api/v1/public-data/status', '/api/v1/foods?limit=1'):
    try:
        r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8020' + p, headers={'Host': '127.0.0.1:8020'}), timeout=30); print(p, r.status)
    except urllib.error.HTTPError as e:
        print(p, e.code, e.read()[:200])
\"" 2>&1 | tail -3
sg docker -c "deploy/vm/public_data.sh --status" > "$AUD/pd-status-0.json" 2>&1; echo "pd status exit=$?"; head -c 400 "$AUD/pd-status-0.json"; echo
echo "done: $AUD"
