#!/usr/bin/env bash
# Read only: scripts/llm_eval/semantic_export_prod.py in a one-off app container (approval file, ONE read-only transaction).
# Run as gjgjs: sg docker -c 'bash /tmp/semantic_export.sh'
#
# Bundle (built on the PC, uploaded to /tmp/semantic_bundle.tgz with `gcloud compute scp`):
#   q.py                      scripts/llm_eval/semantic_export_prod.py
#   candidate_dossier_prod.py its read-only store helper
#   code/food_trends          the evaluated tree's package (imported before the deployed one)
# The output holds production candidate names: keep it in /srv/mzfoodtraker/audit and the PC's git-ignored data/eval only.
set -euo pipefail
cd /srv/mzfoodtraker/repo
OUT=/srv/mzfoodtraker/audit/semantic-export-$(date -u +%Y%m%dT%H%M%SZ); mkdir -p "$OUT"; chmod 750 "$OUT"
git log --oneline -1 | tee "$OUT/head.txt"
TMP="$(mktemp -d)"; chmod 777 "$TMP"; trap 'rm -rf "$TMP"' EXIT
tar -xzf /tmp/semantic_bundle.tgz -C "$TMP"; chmod -R a+rX "$TMP"; chmod 777 "$TMP"
start=$(date +%s)
deploy/vm/mz run --rm --no-deps -T -v "$TMP:/io" app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json > /dev/null
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json nice -n 10 python -B /io/q.py /io/out.json' \
  2>&1 | grep -v -E '^ *(Container|Network|Volume)' || true
echo "seconds $(( $(date +%s) - start ))"
cp "$TMP/out.json" "$OUT/semantic_export.json"; chmod 640 "$OUT/semantic_export.json"
gzip -c "$OUT/semantic_export.json" > /tmp/semantic_export.json.gz; chmod 644 /tmp/semantic_export.json.gz
ls -la "$OUT" /tmp/semantic_export.json.gz
