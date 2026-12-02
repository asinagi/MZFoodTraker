#!/usr/bin/env bash
# FINAL-AUDIT-1: read-only operating facts of the server into /srv/mzfoodtraker/audit/<UTC stamp>/ (no secret is written):
#   services.txt    containers, images, restart counts, processes inside the app container, listening ports, boot time
#   oracle.txt      log mode, volumes and sizes, NOARCHIVELOG, schema rows (from the newest metrics file)
#   status.json     the admin execution status: per-source job counts, last success, block, budget; automatic loop state
#   db.json         deploy/vm/audit_db.py: tracking targets (last success / next due), jobs and calls, blocks, review queue,
#                   discovery analysis as of now (submits nothing), Instagram token expiry (one debug_token request)
#   data_audit.json deploy/vm/data_audit.py: collection, cleaning, linking, discovery and review counts (field names only)
#   backups.txt    backup sets with their checksums verified, crontab, metrics files
#   app.log         the last supervisor and collector log lines (request paths only, no query values)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MZ="$HERE/mz"
OUT="${MZ_AUDIT_DIR:-/srv/mzfoodtraker/audit}/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT"
{
  echo "boot: $(uptime -s)  now: $(date -u +%FT%TZ)  load: $(cut -d' ' -f1-3 /proc/loadavg)"
  "$MZ" ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
  docker inspect -f '{{.Name}} restarts={{.RestartCount}} started={{.State.StartedAt}} image={{.Config.Image}}' $("$MZ" ps -q)
  echo "== processes in the app container"
  "$MZ" exec -T app python -c "
import os
for p in sorted(os.listdir('/proc'), key=lambda x: int(x) if x.isdigit() else 0):
    if p.isdigit():
        try:
            cmd = open('/proc/%s/cmdline' % p, 'rb').read().replace(b'\0', b' ').decode()[:110]
            if cmd: print(p, cmd)
        except OSError: pass"
  echo "== listening sockets on the host"
  ss -tln | awk 'NR==1 || /LISTEN/'
  free -m | head -2; df -h / | tail -1
} > "$OUT/services.txt" 2>&1
{
  printf 'set heading off feedback off\nselect log_mode, force_logging from v$database;\nselect name, open_mode from v$pdbs;\n' \
    | "$MZ" exec -T -e ORACLE_PDB_SID=FREEPDB1 oracle sqlplus -s / as sysdba
  docker system df -v --format '{{json .Volumes}}' | python3 -c 'import json,sys; [print(v["Name"], v["Size"]) for v in json.load(sys.stdin) if v["Name"].startswith("mzfoodtraker_")]'
  grep -h MZ_ORACLE_VOLUME /etc/mzfoodtraker/compose.env || echo "MZ_ORACLE_VOLUME not set (rehearsal volume)"
} > "$OUT/oracle.txt" 2>&1
"$MZ" exec -T app python -c "
import json, urllib.request
d = json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/api/execution/status', headers={'Host': '127.0.0.1:8000'}), timeout=60))
d.pop('items', None)
print(json.dumps(d, ensure_ascii=False, indent=1))" > "$OUT/status.json"
TMP="$(mktemp -d)"; chmod 777 "$TMP"; trap 'rm -rf "$TMP"' EXIT
"$MZ" run --rm --no-deps -T -v "$TMP:/out" app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json \
    python -B deploy/vm/audit_db.py --check-instagram-token --output /out/db.json
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json \
    python -B deploy/vm/data_audit.py --output /out/data_audit.json --data-dir /data --retention-log /data/logs/retention.jsonl' \
  2>&1 | grep -v -E '^ *(Container|Network|Volume)' || true
cp "$TMP/db.json" "$OUT/db.json"
cp "$TMP/data_audit.json" "$OUT/data_audit.json"
{
  cd /srv/mzfoodtraker/backup
  for s in $(ls -1 SHA256SUMS-* 2>/dev/null); do echo "== $s"; sha256sum -c "$s"; done
  ls -la /srv/mzfoodtraker/backup | grep -E 'dmp|json|tgz'
  echo "== crontab"; crontab -l
  echo "== metrics"; ls -la /srv/mzfoodtraker/metrics
  echo "== backup cron log (last lines)"; tail -3 /srv/mzfoodtraker/backup/cron.log 2>/dev/null || true
} > "$OUT/backups.txt" 2>&1
"$MZ" logs --since 24h app 2>&1 | grep -E 'supervisor|Traceback|Error|error' | tail -40 > "$OUT/app.log" || true
chmod -R a+rX "$OUT"
echo "audit: $OUT"; ls -la "$OUT"
