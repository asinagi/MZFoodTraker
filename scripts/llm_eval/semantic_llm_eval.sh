#!/usr/bin/env bash
# Method B of the semantic refinement round (scripts/llm_eval/semantic_llm_eval.py run): a one-off app container, the evaluated
# code from the bundle, a temporary SQLite store inside the container. No database connection is opened; the only external
# call is the configured LLM provider (purpose EVALUATION, <= 5 requests a minute, <= EVAL_LLM_MAX_CALLS requests).
# Run as gjgjs: sg docker -c 'bash /tmp/semantic_llm.sh'
#
# Bundle (built on the PC, uploaded to /tmp/semantic_llm.tgz):
#   run.py          scripts/llm_eval/semantic_llm_eval.py
#   cases.json      `python semantic_llm_eval.py cases DEV|HOLDOUT cases.json` (git-ignored data/eval/semantic/llm; never committed)
#   code/food_trends the evaluated tree's package (imported before the deployed one)
# The output holds LLM answers on label names: keep it in /srv/mzfoodtraker/audit and the PC's git-ignored data/eval only.
set -euo pipefail
cd /srv/mzfoodtraker/repo
OUT=/srv/mzfoodtraker/audit/semantic-llm-$(date -u +%Y%m%dT%H%M%SZ); mkdir -p "$OUT"; chmod 750 "$OUT"
git log --oneline -1 | tee "$OUT/head.txt"
TMP="$(mktemp -d)"; chmod 777 "$TMP"; trap 'rm -rf "$TMP"' EXIT
tar -xzf /tmp/semantic_llm.tgz -C "$TMP"; chmod -R a+rX "$TMP"; chmod 777 "$TMP"
start=$(date +%s)
deploy/vm/mz run --rm --no-deps -T -v "$TMP:/io" -e EVAL_LLM_MAX_RPM=5 -e EVAL_LLM_MAX_CALLS=40 app sh -c \
  'PYTHONPATH="/io/code:$PWD" python -B /io/run.py run /io/cases.json /io/out.json' 2>&1 | grep -v -E '^ *(Container|Network|Volume)' || true
echo "seconds $(( $(date +%s) - start ))"
cp "$TMP/out.json" "$OUT/semantic_llm.json"; chmod 640 "$OUT/semantic_llm.json"
cp "$OUT/semantic_llm.json" /tmp/semantic_llm.json; chmod 644 /tmp/semantic_llm.json
grep -c '"valid": true' /tmp/semantic_llm.json || true
ls -la "$OUT"
