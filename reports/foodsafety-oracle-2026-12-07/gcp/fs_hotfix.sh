#!/bin/bash
# FS-ORACLE-1 hotfix deploy (run as the deploy user, not root): admin status before (a restart wipes it), update.sh to
# origin/main, status after, the public-data error answers on the internal app port. Usage: fs_hotfix.sh <audit dir>
set -uo pipefail
cd /srv/mzfoodtraker/repo
AUD="${1:?audit dir}"
status() {
  sg docker -c "deploy/vm/mz exec -T app python -c \"
import json, urllib.request
d = json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/api/execution/status', headers={'Host': '127.0.0.1:8000'}), timeout=60))
d.pop('items', None)
print(json.dumps(d, ensure_ascii=False, indent=1))
\"" > "$1"
}
status "$AUD/status-before-hotfix.json"; echo "status before: $(wc -c < "$AUD/status-before-hotfix.json") bytes"
echo "checkout before: $(git log --oneline -1) dirty=$(git status --short | wc -l)"
sg docker -c "deploy/vm/update.sh" 2>&1 | grep -E '^update:' | tee "$AUD/update-hotfix.txt"
echo "checkout after: $(git log --oneline -1) dirty=$(git status --short | wc -l) root-owned=$(find . -user root 2>/dev/null | wc -l)"
sleep 20
status "$AUD/status-after-hotfix.json"
python3 -c "
import json,sys; a=json.load(open(sys.argv[1]))['automatic']
print(json.dumps({k: a.get(k) for k in ('configured','running','paused','last_tick_at')}, ensure_ascii=False))" "$AUD/status-after-hotfix.json"
sg docker -c "deploy/vm/mz ps --format '{{.Service}} {{.Status}}'"
sg docker -c "deploy/vm/mz exec -T app python -c \"
import urllib.request, urllib.error
for p in ('/api/v1/public-data/products/1234', '/api/v1/public-data/products?match=core', '/api/v1/public-data/status'):
    try:
        r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8020' + p, headers={'Host': '127.0.0.1:8020'}), timeout=30); print(p, r.status)
    except urllib.error.HTTPError as e:
        print(p, e.code, e.read()[:60])
\""
echo "done: $AUD"
