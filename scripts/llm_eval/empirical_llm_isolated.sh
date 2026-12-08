#!/usr/bin/env bash
# Isolated LLM evaluation (scripts/llm_eval/empirical_llm_isolated.py): a one-off app container, the deployed code, a temporary
# SQLite trend store inside the container. No database connection is opened; the only external call is the configured LLM
# provider (purpose EVALUATION, <= 5 requests a minute). Output kept under /srv/mzfoodtraker/audit/.
# Run as gjgjs: sg docker -c 'bash /tmp/llm_eval.sh'
#
# Bundle (built on the PC, uploaded to /tmp/llmeval.tgz):
#   run.py       scripts/llm_eval/empirical_llm_isolated.py
#   cases.json   `python empirical_llm_isolated.py cases ...` output (git-ignored data/eval/final/llm; never committed)
# The output holds LLM answers on label names: keep it in /srv/mzfoodtraker/audit and the PC's git-ignored data/eval only.
set -euo pipefail
cd /srv/mzfoodtraker/repo
OUT=/srv/mzfoodtraker/audit/llm-eval-$(date -u +%Y%m%dT%H%M%SZ); mkdir -p "$OUT"; chmod 750 "$OUT"
git log --oneline -1 | tee "$OUT/head.txt"
TMP="$(mktemp -d)"; chmod 777 "$TMP"; trap 'rm -rf "$TMP"' EXIT
tar -xzf /tmp/llmeval.tgz -C "$TMP"; chmod -R a+rX "$TMP"; chmod 777 "$TMP"
start=$(date +%s)
deploy/vm/mz run --rm --no-deps -T -v "$TMP:/io" -e EVAL_LLM_MAX_RPM=5 -e EVAL_LLM_MAX_CALLS=60 app sh -c \
  'PYTHONPATH="$PWD" python -B /io/run.py /io/cases.json /io/out.json' 2>&1 | grep -v -E '^ *(Container|Network|Volume)' || true
echo "seconds $(( $(date +%s) - start ))"
cp "$TMP/out.json" "$OUT/llm_eval.json"; chmod 640 "$OUT/llm_eval.json"
cp "$OUT/llm_eval.json" /tmp/llm_eval.json; chmod 644 /tmp/llm_eval.json
grep -c '"valid": true' /tmp/llm_eval.json || true
ls -la "$OUT"
