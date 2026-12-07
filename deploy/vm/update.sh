#!/usr/bin/env bash
# VM-DEPLOY-1: deploy a revision of main (default: the newest origin/main) and roll back by itself when the
# new app does not become healthy. Data lives in the volumes and is not touched. Manual rollback: update.sh <commit>.
set -euo pipefail
# The checkout below replaces this very file; run from a private copy so bash never reads a half-changed script.
if [ "${MZ_UPDATE_COPY:-}" != 1 ]; then
  copy="$(mktemp)"; cp "${BASH_SOURCE[0]}" "$copy"
  MZ_UPDATE_COPY=1 MZ_UPDATE_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" exec bash "$copy" "$@"
fi
HERE="${MZ_UPDATE_HERE}"
REPO="$(cd "$HERE/../.." && pwd)"
MZ="$HERE/mz"
cd "$REPO"
PREVIOUS="$(git rev-parse HEAD)"
git fetch -q origin
TARGET="${1:-origin/main}"
deploy() {
  git checkout -q --detach "$1"
  "$MZ" build app
  "$MZ" up -d
  # TREND-UPGRADE: the trend worker shares the app image; recreate it on the new build (absent in older revisions)
  "$MZ" up -d --no-deps --force-recreate trend 2>/dev/null || true
  for _ in $(seq 1 30); do
    if "$MZ" exec -T app python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=8).status == 200 else 1)" 2>/dev/null; then
      return 0
    fi
    sleep 10
  done
  return 1
}
echo "update: $PREVIOUS -> $(git rev-parse "$TARGET")"
if deploy "$TARGET"; then
  echo "update: healthy at $(git rev-parse --short HEAD). Roll back with: deploy/vm/update.sh $PREVIOUS"
else
  echo "update: NOT healthy, rolling back to $PREVIOUS"
  deploy "$PREVIOUS" && echo "update: rolled back" || { echo "update: rollback not healthy either, see: deploy/vm/mz logs app"; exit 1; }
  exit 1
fi
