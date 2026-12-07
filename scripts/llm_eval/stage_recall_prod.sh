#!/usr/bin/env bash
# Read only: run scripts/llm_eval/stage_recall_prod.py on the production VM in a one-off app container (the audit_gcp.sh
# pattern: approval file, ONE `SET TRANSACTION READ ONLY` transaction, SELECT only). The evaluated branch's food_trends
# package is mounted at /io/code and imported first, so neither the deployed tree nor the database changes.
#
# Bundle (built on the PC, uploaded to /tmp/discovery_eval_bundle.tgz with `gcloud compute scp`):
#   code/food_trends/      this branch's package (no __pycache__)
#   q.py                   scripts/llm_eval/stage_recall_prod.py
#   lexicon/               the public lexicon files (data.go.kr file data; see food_trends/lexicon_loader.py)
#   targets.json           optional stage-recall targets from the git-ignored data/eval/discovery_targets.json
# Run as the VM user with docker group rights:  sg docker -c 'bash /tmp/stage_recall_prod.sh'
# The JSON holds candidate names: keep it in /srv/mzfoodtraker/audit and the PC's git-ignored data/eval only.
set -euo pipefail
cd /srv/mzfoodtraker/repo
OUT=/srv/mzfoodtraker/audit/discovery-eval-$(date -u +%Y%m%dT%H%M%SZ); mkdir -p "$OUT"
git log --oneline -1 | tee "$OUT/head.txt"
TMP="$(mktemp -d)"; chmod 777 "$TMP"; trap 'rm -rf "$TMP"' EXIT
tar -xzf /tmp/discovery_eval_bundle.tgz -C "$TMP"; chmod -R a+rX "$TMP"; chmod 777 "$TMP"
deploy/vm/mz run --rm --no-deps -T -v "$TMP:/io" app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json python -B /io/q.py /io/out.json' \
  2>&1 | grep -v -E '^ *(Container|Network|Volume)' || true
cp "$TMP/out.json" "$OUT/discovery_eval.json"; chmod 640 "$OUT/discovery_eval.json"
ls -la "$OUT"
cp "$OUT/discovery_eval.json" /tmp/discovery_eval.json
