#!/usr/bin/env bash
# OPS-METRICS-1: one daily metrics file, /srv/mzfoodtraker/metrics/metrics_<KST date>.json, read only:
#   days            per Korean day, from the database (deploy/vm/daily_metrics.py inside the app image)
#   db_snapshot     rows and segment bytes of every table, tracking targets, foods (at the time of the run)
#   files_snapshot  today's daily ledgers (NAVER on-demand, 식품안전나라, NAVER search: date + count only), last retention run
#   host            disk, memory, load, container CPU/memory, docker volume sizes
# cron: 55 14 * * *  (23:55 KST, just before the daily ledgers start a new day). Safe to run any time.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MZ="$HERE/mz"
OUT_DIR="${MZ_METRICS_DIR:-/srv/mzfoodtraker/metrics}"
DAY="$(TZ=Asia/Seoul date +%Y-%m-%d)"
mkdir -p "$OUT_DIR"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
chmod 777 "$TMP"
"$MZ" run --rm --no-deps -T -v "$TMP:/out" app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json \
    python -B deploy/vm/daily_metrics.py --data-dir /data --output /out/db.json' 2>&1 | grep -v -E '^ *(Container|Network|Volume)' || true
[ -s "$TMP/db.json" ] || { echo "metrics: the database part failed"; exit 1; }
df -B1 --output=size,used,avail / | tail -1 > "$TMP/df"
free -b | awk '/^Mem:/{print $2, $3, $7}' > "$TMP/mem"
cut -d' ' -f1-3 /proc/loadavg > "$TMP/load"
docker stats --no-stream --format '{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}' > "$TMP/stats" 2>/dev/null || true
docker system df -v --format '{{json .Volumes}}' > "$TMP/volumes" 2>/dev/null || true
python3 - "$TMP" "$OUT_DIR/metrics_$DAY.json" <<'EOF'
import json, sys
from pathlib import Path
tmp, out = Path(sys.argv[1]), Path(sys.argv[2])
data = json.loads((tmp / 'db.json').read_text(encoding='utf-8'))
size, used, avail = map(int, (tmp / 'df').read_text().split())
total, mused, mavail = map(int, (tmp / 'mem').read_text().split())
containers = {}
for line in (tmp / 'stats').read_text().splitlines():
    name, cpu, mem = line.split('|')
    containers[name] = {'cpu_percent': float(cpu.rstrip('%') or 0), 'memory': mem.split(' / ')[0]}
volumes = {}
try:
    raw = (tmp / 'volumes').read_text().strip()
    for v in (json.loads(raw) if raw else []):
        if v.get('Name', '').startswith('mzfoodtraker_'):
            volumes[v['Name']] = v.get('Size')
except ValueError:
    pass
data['host'] = {'disk_bytes': {'size': size, 'used': used, 'available': avail}, 'memory_bytes': {'total': total, 'used': mused, 'available': mavail},
                'load_average': (tmp / 'load').read_text().split(), 'containers': containers, 'volumes': volumes}
out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
print('metrics:', out, '| days', len(data['days']), '| rows', data['db_snapshot']['rows_total'], '| disk used %.1f GB' % (used / 1e9))
EOF
