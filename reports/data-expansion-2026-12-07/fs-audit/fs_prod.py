"""Read-only: distribution of the raw I1250 PRODUCTION (생산종료여부) values and fs_products.production_ended (mz-dx audit)."""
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
        q = cur.rows
        out = {'raw_i1250_production': q("SELECT NVL(JSON_VALUE(payload_json, '$.PRODUCTION'), '(null)') v, COUNT(*) n FROM fs_source_rows "
                                         "WHERE service='I1250' GROUP BY JSON_VALUE(payload_json, '$.PRODUCTION') ORDER BY 2 DESC"),
               'products_production_ended': q("SELECT NVL(production_ended, '(null)') v, COUNT(*) n FROM fs_products GROUP BY production_ended"),
               'i1250_keys_sample': q("SELECT payload_json FROM fs_source_rows WHERE service='I1250' AND ROWNUM=1")}
        k = out['i1250_keys_sample'][0]['payload_json']
        k = k.read() if hasattr(k, 'read') else k
        out['i1250_keys_sample'] = sorted((json.loads(k) if isinstance(k, (str, bytes)) else k).keys())
finally:
    repo.db.close()
Path(args.output).write_text(json.dumps(out, ensure_ascii=False, default=str), encoding='utf-8')
print(json.dumps(out, ensure_ascii=True, default=str))
