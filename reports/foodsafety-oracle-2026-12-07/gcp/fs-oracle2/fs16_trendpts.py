"""FS-ORACLE-2 (mz-16), read only: which search-interest series the trend pipeline stored (tr_query_batches / tr_series_points)
and whether the five approved foods have one, to judge comparability with the monthly 품목제조보고 counts."""
import json
from food_trends.public_data import _open


def plain(v):
    return v.read() if hasattr(v, 'read') else v


store, close = _open('oracle-production', None)
out = {}
try:
    with store.db.transaction() as tx:
        tx.execute('SET TRANSACTION READ ONLY')
        out['batches'] = [{k: plain(v) for k, v in r.items()} for r in tx.rows(
            """SELECT provider, provider_version, resolution, timeframe, search_type, status, count(*) AS n,
                      min(fetched_at) AS first_fetch, max(fetched_at) AS last_fetch FROM tr_query_batches
               GROUP BY provider, provider_version, resolution, timeframe, search_type, status ORDER BY n DESC""")]
        names = [r['canonical_name'] for r in tx.rows("SELECT canonical_name FROM food_entities WHERE status='ACTIVE'")]
        names += [r['surface_form'] for r in tx.rows("SELECT surface_form FROM food_aliases WHERE status='ACTIVE'")]
        out['food_keywords'] = {}
        for name in sorted(set(names)):
            rows = tx.rows("""SELECT b.provider, b.resolution, count(*) AS points, min(p.point_key) AS first_point, max(p.point_key) AS last_point,
                                     count(DISTINCT b.batch_id) AS batches
                              FROM tr_series_points p JOIN tr_query_batches b ON b.batch_id=p.batch_id
                              WHERE p.keyword=:b_k GROUP BY b.provider, b.resolution""", {'b_k': name})
            out['food_keywords'][name] = [{k: plain(v) for k, v in r.items()} for r in rows]
        out['points_total'] = int(tx.scalar('SELECT count(*) FROM tr_series_points'))
finally:
    close()
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
