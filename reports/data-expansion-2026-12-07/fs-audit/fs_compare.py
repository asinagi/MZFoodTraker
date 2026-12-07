"""Read-only comparison of the 식품안전나라 file caches / by_food records with the Oracle fs_* tables (after mz-16's sync).

Run in a one-off app container (stdin), like deploy/vm/audit_gcp.sh:
  python -B - --output /out/fs_compare.json < fs_compare.py
One SET TRANSACTION READ ONLY transaction, SELECT only; files are only read. Output: counts, report numbers (public product
registration numbers), food names and IDs. No credential, no provider text beyond what the counts need.
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path('/app') if Path('/app/food_trends').is_dir() else Path.cwd()
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--output', required=True)
    ap.add_argument('--data-dir', default='/data')
    args = ap.parse_args()
    from food_trends.runtime_storage import select
    repo = select('oracle-production', dict(os.environ))
    out = {'read_only': True}
    try:
        with repo.db.transaction() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            q = cur.rows
            out['generated_at'] = q("SELECT TO_CHAR(SYSTIMESTAMP AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') t FROM dual")[0]['t']
            foods = {r['food_id']: r['canonical_name'] for r in q("SELECT food_id, canonical_name FROM food_entities WHERE status='ACTIVE'")}
            links = q("SELECT food_id, report_no, match_kind, match_version, status, matched_name FROM fs_food_links")
            products = {r['report_no']: r for r in q("SELECT report_no, maker_id, license_no, food_type_id, origin, source_status, "
                                                      "has_i1250, has_c002, reported_month, production_ended FROM fs_products")}
            out['tables'] = {t: q('SELECT COUNT(*) n FROM ' + t)[0]['n'] for t in (
                'fs_products', 'fs_food_links', 'fs_source_rows', 'fs_source_row_history', 'fs_makers', 'fs_food_types', 'fs_ingredients',
                'fs_product_ingredients', 'fs_food_sync', 'fs_collection_runs')}
            out['orphans'] = {
                'links_without_product': q("SELECT COUNT(*) n FROM fs_food_links l WHERE NOT EXISTS (SELECT 1 FROM fs_products p WHERE p.report_no=l.report_no)")[0]['n'],
                'links_without_food': q("SELECT COUNT(*) n FROM fs_food_links l WHERE NOT EXISTS (SELECT 1 FROM food_entities f WHERE f.food_id=l.food_id)")[0]['n'],
                'product_maker_missing': q("SELECT COUNT(*) n FROM fs_products p WHERE p.maker_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM fs_makers m WHERE m.maker_id=p.maker_id)")[0]['n'],
                'product_maker_key_mismatch': q("SELECT COUNT(*) n FROM fs_products p WHERE p.maker_id IS NOT NULL AND p.license_no IS NOT NULL AND p.maker_id <> 'LCNS_' || p.license_no")[0]['n'],
                'product_type_missing': q("SELECT COUNT(*) n FROM fs_products p WHERE p.food_type_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM fs_food_types t WHERE t.food_type_id=p.food_type_id)")[0]['n'],
                'ingredient_missing': q("SELECT COUNT(*) n FROM fs_product_ingredients x WHERE NOT EXISTS (SELECT 1 FROM fs_ingredients i WHERE i.ingredient_id=x.ingredient_id)")[0]['n'],
                'ingredient_product_missing': q("SELECT COUNT(*) n FROM fs_product_ingredients x WHERE NOT EXISTS (SELECT 1 FROM fs_products p WHERE p.report_no=x.report_no)")[0]['n'],
                'source_rows_without_product': q("SELECT COUNT(*) n FROM fs_source_rows s WHERE NOT EXISTS (SELECT 1 FROM fs_products p WHERE p.report_no=s.report_no)")[0]['n'],
                'products_with_no_null_maker': q("SELECT COUNT(*) n FROM fs_products WHERE maker_id IS NULL")[0]['n'],
            }
            out['source_rows'] = q("SELECT service, origin, COUNT(*) n FROM fs_source_rows GROUP BY service, origin ORDER BY 1, 2")
            out['products_by_origin'] = q("SELECT origin, source_status, COUNT(*) n FROM fs_products GROUP BY origin, source_status ORDER BY 1, 2")
            sync = {r['food_id']: r for r in q("SELECT food_id, canonical_name, searched_names_json, last_mode, last_success_at, "
                                               "last_full_success_at, record_version, record_computed_at FROM fs_food_sync")}
    finally:
        repo.db.close()
    active = defaultdict(dict)
    revoked = Counter()
    for l in links:
        if l['status'] == 'ACTIVE':
            active[l['food_id']][l['report_no']] = l['match_kind']
        else:
            revoked[l['food_id']] += 1
    distinct_active = set().union(*[set(v) for v in active.values()]) if active else set()
    out['double_counting'] = {'sum_of_per_food_active': sum(len(v) for v in active.values()), 'distinct_active_products': len(distinct_active),
                              'products_on_two_or_more_foods': sum(1 for n in Counter(r for v in active.values() for r in v).values() if n > 1),
                              'fs_products': out['tables']['fs_products']}
    data = Path(args.data_dir) / 'foodsafety'
    caches = []
    for path in sorted(data.glob('*.json')):
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and isinstance(doc.get('products'), list) and doc.get('food'):
            caches.append((path.name, doc))
    per_food = {}
    for food_id, name in sorted(foods.items(), key=lambda kv: kv[1]):
        searched = sync.get(food_id, {}).get('searched_names_json')
        searched = json.loads(searched) if isinstance(searched, str) else (searched or [name])
        mine = [(n, d) for n, d in caches if d['food'] == name]
        exact = [(n, d) for n, d in mine if sorted(d.get('aliases_searched') or [name]) == sorted(searched)]
        chosen = max(exact or mine, key=lambda nd: nd[1].get('fetched_at') or '', default=(None, None))
        file_set = {p['report_no']: p.get('match') for p in (chosen[1] or {}).get('products', []) if p.get('report_no')}
        ora = active.get(food_id, {})
        only_file, only_ora = sorted(set(file_set) - set(ora)), sorted(set(ora) - set(file_set))
        both = set(file_set) & set(ora)
        shifts = Counter('%s->%s' % (file_set[r], ora[r]) for r in both if file_set[r] != ora[r])
        rec_path = data / 'by_food' / (food_id + '.json')
        rec = json.loads(rec_path.read_text(encoding='utf-8')) if rec_path.is_file() else None
        per_food[name] = {
            'food_id': food_id, 'searched_names': searched, 'cache_file': chosen[0], 'cache_fetched_at': (chosen[1] or {}).get('fetched_at'),
            'cache_products': len(file_set), 'cache_total_in_source': (chosen[1] or {}).get('source_totals'),
            'oracle_active': len(ora), 'oracle_revoked': revoked.get(food_id, 0), 'in_both': len(both),
            'only_in_cache': len(only_file), 'only_in_oracle': len(only_ora),
            'only_in_cache_sample': only_file[:5], 'only_in_oracle_sample': only_ora[:5],
            'match_kind_oracle': dict(Counter(ora.values())), 'match_kind_cache': dict(Counter(file_set.values())),
            'match_shifts': dict(shifts),
            'oracle_products_missing_row': sum(1 for r in ora if r not in products),
            'sync': {k: (str(v) if v is not None else None) for k, v in sync.get(food_id, {}).items() if k not in ('food_id', 'searched_names_json')},
            'record_file': None if rec is None else {'record_version': rec.get('record_version'), 'counts': rec.get('counts'),
                                                     'fetched_at': rec.get('fetched_at'), 'market': rec.get('market') is not None},
        }
    out['per_food'] = per_food
    Path(args.output).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'tables': out['tables'], 'orphans': out['orphans'], 'double_counting': out['double_counting'],
                      'per_food': {k: {x: v[x] for x in ('cache_products', 'oracle_active', 'only_in_cache', 'only_in_oracle', 'match_shifts')}
                                   for k, v in per_food.items()}}, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
