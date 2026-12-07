#!/bin/bash
# FS-ORACLE-1 (mz-16), read only: fs16_size.py in a one-off app container (production approval written inside it, as
# public_data.sh does), then host disk, memory and container usage. Usage: fs16_size.sh <audit dir>
set -uo pipefail
cd /srv/mzfoodtraker/repo
AUD="${1:?audit dir}"
sg docker -c "deploy/vm/mz run --rm --no-deps -T app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json >/dev/null
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json exec python -B -'" \
  < /tmp/fs16_size.py 2>&1 | grep -v -E '^ *(Container|Network|Volume) ' > "$AUD/fs-size.json"
cat "$AUD/fs-size.json"
{ echo "--- disk"; df -h /; echo "--- memory"; free -m;
  echo "--- containers"; sg docker -c "docker stats --no-stream --format '{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}'";
  echo "--- uptime"; uptime; } | tee "$AUD/host.txt"
