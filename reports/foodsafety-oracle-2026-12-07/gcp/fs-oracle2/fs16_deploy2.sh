#!/bin/bash
# FS-ORACLE-2 deploy (run as the deploy user, never root): admin status before (a restart wipes it), update.sh to the given
# main SHA, ownership check, status after, then public_data.sh --rebuild (ingredient labels v2, match kinds, records; no
# provider call) and --status. Usage: fs16_deploy2.sh <audit dir> <sha>
set -uo pipefail
cd /srv/mzfoodtraker/repo
AUD="${1:?audit dir}"; SHA="${2:?sha}"; mkdir -p "$AUD"
H=$((10#$(date -u +%H%M)))
if [ "$H" -ge 1440 ] && [ "$H" -le 1600 ]; then echo "inside 14:40-16:00 UTC (the new KST day's automatic run); deploy later"; exit 3; fi
status() {
  sg docker -c "deploy/vm/mz exec -T app python -c \"
import json, urllib.request
d = json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/api/execution/status', headers={'Host': '127.0.0.1:8000'}), timeout=60))
d.pop('items', None)
print(json.dumps(d, ensure_ascii=False, indent=1))
\"" > "$1"
}
echo "whoami=$(whoami)"
status "$AUD/status-before-deploy.json"; echo "status before: $(wc -c < "$AUD/status-before-deploy.json") bytes"
echo "checkout before: $(git log --oneline -1) dirty=$(git status --short | wc -l)"
sg docker -c "deploy/vm/update.sh $SHA" 2>&1 | grep -E '^update:' | tee "$AUD/update.txt"
echo "checkout after: $(git log --oneline -1) dirty=$(git status --short | wc -l) root-owned=$(find . -user root 2>/dev/null | wc -l)"
sleep 20
status "$AUD/status-after-deploy.json"
python3 -c "
import json,sys; a=json.load(open(sys.argv[1]))['automatic']; s=a.get('last_supply') or {}
print(json.dumps({**{k: a.get(k) for k in ('configured','running','paused','last_tick_at')}, 'supply': {k: s.get(k) for k in ('day','status','requests')}}, ensure_ascii=False))" "$AUD/status-after-deploy.json"
sg docker -c "deploy/vm/mz ps --format '{{.Service}} {{.Status}}'"
sg docker -c "deploy/vm/public_data.sh --rebuild" > "$AUD/pd-rebuild.json" 2>&1; echo "rebuild exit=$?"; head -c 3000 "$AUD/pd-rebuild.json"; echo
sg docker -c "deploy/vm/public_data.sh --status" > "$AUD/pd-status.json" 2>&1; echo "status exit=$?"; head -c 1500 "$AUD/pd-status.json"; echo
sg docker -c "deploy/vm/mz exec -T app sh -c 'cat /data/run/foodsafety-daily.json'"; echo
echo "--- error answers on the internal app port (no 500)"
sg docker -c "deploy/vm/mz exec -T app python -c \"
import urllib.request, urllib.error
for p in ('/api/v1/public-data/products/1234', '/api/v1/public-data/products?match=nope', '/api/v1/public-data/products?limit=0', '/api/v1/public-data/foods/FOOD_x/analysis', '/api/v1/public-data/status'):
    try:
        r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8020' + p, headers={'Host': '127.0.0.1:8020'}), timeout=30); print(p, r.status)
    except urllib.error.HTTPError as e:
        print(p, e.code, e.read()[:70])
\"" | tee "$AUD/error-answers.txt"
bash /tmp/fs16_export.sh "$AUD"
echo "done: $AUD"
