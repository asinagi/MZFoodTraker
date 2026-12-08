#!/usr/bin/env bash
# Read only: scripts/llm_eval/trend_memory_profile_prod.py in a one-off app container (approval file, ONE read-only transaction).
# Run as gjgjs: sg docker -c 'bash /tmp/memprof_prod.sh'
#
# Bundle (built on the PC, uploaded to /tmp/memprof_bundle.tgz with `gcloud compute scp`):
#   q.py        scripts/llm_eval/trend_memory_profile_prod.py (imports the deployed food_trends in /app)
#   (no cases)
# The output holds counts and sizes only (no names).
set -euo pipefail
cd /srv/mzfoodtraker/repo
OUT=/srv/mzfoodtraker/audit/trend-memprof-$(date -u +%Y%m%dT%H%M%SZ); mkdir -p "$OUT"; chmod 750 "$OUT"
git log --oneline -1 | tee "$OUT/head.txt"
TMP="$(mktemp -d)"; chmod 777 "$TMP"; trap 'rm -rf "$TMP"' EXIT
tar -xzf /tmp/memprof_bundle.tgz -C "$TMP"; chmod -R a+rX "$TMP"; chmod 777 "$TMP"
start=$(date +%s)
deploy/vm/mz run --rm --no-deps -T -v "$TMP:/io" app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json > /dev/null
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json nice -n 10 python -B /io/q.py /io/out.json' \
  2>&1 | grep -v -E '^ *(Container|Network|Volume)' || true
echo "seconds $(( $(date +%s) - start ))"
cp "$TMP/out.json" "$OUT/memprof.json"; chmod 640 "$OUT/memprof.json"
gzip -c "$OUT/memprof.json" > /tmp/memprof.json.gz; chmod 644 /tmp/memprof.json.gz
ls -la "$OUT" /tmp/memprof.json.gz
