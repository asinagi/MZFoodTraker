# FS-ORACLE-2 evidence (2026-12-07/08)

Read-only outputs of the production checks for the second phase of the 식품안전나라 Oracle work (REPORT.md §19–§30).

- `deploy-*`: 5299ce0 deploy (10:43 UTC), `--rebuild`, error answers, admin status before/after.
- `export-diff-before-after-deploy.json`: fs_* export diff across the deploy.
- `autorun-*`: the first automatic run of KST 2026-12-08 (15:36 UTC): script output, admin status, `--status`, export diff, screen = Oracle check.
- `oracle-full-555e0de-summary.json`: full regression with MZ_TEST on the running backend.
- `trend-series.json`: the stored search-interest series (none).
- `fs16_*`, `verify_pd_prod.py`, `wait_autorun.py`, `fetch_examples.py`: the read-only scripts used.

The Instagram account ID in the admin status files (`account_scope`) is masked as `ig:REDACTED`. The full exports (about 10 MB each) stay on the server under /srv/mzfoodtraker/audit/.
