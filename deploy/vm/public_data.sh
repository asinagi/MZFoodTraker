#!/usr/bin/env bash
# FS-ORACLE-1: one food_trends.public_data command on the production schema, in a one-off app container (the production
# approval is written inside it, as backup.sh does). The service keeps running. Examples:
#   deploy/vm/public_data.sh --status
#   deploy/vm/public_data.sh --migrate
#   deploy/vm/public_data.sh --import-legacy /data/foodsafety          # the earlier cache files, no API call
#   deploy/vm/public_data.sh --sync --full --max-requests 30           # counted in the app's daily ledger
#   deploy/vm/public_data.sh --rebuild                                 # ingredient labels, match kinds and records from stored rows
#   deploy/vm/public_data.sh --verify-records /data/foodsafety/by_food
# Prints the command's JSON (no secret). Run --sync outside 15:00 UTC ± 10 min (the collector's KST-day refresh).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MZ="$HERE/mz"
args=("$@")
case " $* " in
  *" --sync "*) case " $* " in *" --ledger "*) ;; *) args+=(--ledger /data/run/foodsafety-daily.json);; esac;;
esac
"$MZ" run --rm --no-deps -T app sh -c '
  set -e
  python -B deploy/app/supervisor.py --approval-file /tmp/approval.json >/dev/null
  ORACLE_ENVIRONMENT=production ORACLE_ALLOW_PRODUCTION=true ORACLE_PRODUCTION_APPROVAL=/tmp/approval.json \
    exec python -B -m food_trends.public_data --store oracle-production "$@"' sh "${args[@]}" 2>&1 \
  | grep -v -E '^ *(Container|Network|Volume) '
