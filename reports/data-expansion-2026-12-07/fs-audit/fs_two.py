"""Read-only: why two 피자설기 products are in Oracle but not in the 12-06 cache (link and product facts only)."""
import argparse, json, os, sys
from pathlib import Path
ROOT = Path('/app') if Path('/app/food_trends').is_dir() else Path.cwd()
sys.path.insert(0, str(ROOT))
ap = argparse.ArgumentParser(); ap.add_argument('--output', required=True); args = ap.parse_args()
from food_trends.runtime_storage import select
repo = select('oracle-production', dict(os.environ))
try:
    with repo.db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        rows = cur.rows("SELECT l.report_no, l.matched_name, l.match_kind, l.match_version, TO_CHAR(l.first_linked_at,'YYYY-MM-DD HH24:MI') linked, "
                        "p.product_name, p.reported_on, p.last_updated_on, p.origin, p.first_seen_at, "
                        "(SELECT COUNT(*) FROM fs_source_rows s WHERE s.report_no=p.report_no AND s.service='LEGACY') legacy_rows "
                        "FROM fs_food_links l JOIN fs_products p ON p.report_no=l.report_no WHERE l.report_no IN ('20130622115160','2020032408661')")
finally:
    repo.db.close()
Path(args.output).write_text(json.dumps(rows, ensure_ascii=False, default=str), encoding='utf-8')
print(json.dumps(rows, ensure_ascii=True, default=str))
