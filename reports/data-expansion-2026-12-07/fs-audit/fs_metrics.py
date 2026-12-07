"""Read-only recomputation of each food's 식품안전나라 market metrics from the Oracle fs_* tables (mz-dx audit).

Run in a one-off app container (stdin): python -B - --output /out/fs_metrics.json < fs_metrics.py
One SET TRANSACTION READ ONLY transaction, SELECT only. Output: counts, shares, maker/type/ingredient labels (public registry fields).
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

ROOT = Path('/app') if Path('/app/food_trends').is_dir() else Path.cwd()
sys.path.insert(0, str(ROOT))


def text(v):
    return v.read() if hasattr(v, 'read') else v


def ranked(c):
    return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))


def share(n, total):
    return round(n / total, 3) if total else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--output', required=True)
    args = ap.parse_args()
    from food_trends.runtime_storage import select
    from food_trends import foodsafety, public_supply
    repo = select('oracle-production', dict(os.environ))
    try:
        with repo.db.transaction() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            q = cur.rows
            stamp = q("SELECT TO_CHAR(SYSTIMESTAMP AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') t FROM dual")[0]['t']
            foods = {r['food_id']: r['canonical_name'] for r in q("SELECT food_id, canonical_name FROM food_entities WHERE status='ACTIVE'")}
            rows = q("SELECT l.food_id, l.match_kind, p.report_no, p.maker_id, p.maker_name, t.type_name, p.production_ended, "
                     "p.reported_on, p.reported_month, p.raw_materials_text FROM fs_food_links l JOIN fs_products p ON p.report_no=l.report_no "
                     "LEFT JOIN fs_food_types t ON t.food_type_id=p.food_type_id WHERE l.status='ACTIVE'")
            ing = q("SELECT pi.report_no, i.rule_group, i.kind FROM fs_product_ingredients pi JOIN fs_ingredients i ON i.ingredient_id=pi.ingredient_id "
                    "WHERE pi.report_no IN (SELECT report_no FROM fs_food_links WHERE status='ACTIVE')")
            records = {r['food_id']: text(r['record_json']) for r in q("SELECT food_id, record_json FROM fs_food_sync")}
            rows = [dict(r, raw_materials_text=text(r['raw_materials_text'])) for r in rows]   # read LOBs while connected
    finally:
        repo.db.close()
    groups = defaultdict(set)
    for r in ing:
        if r['kind'] == 'INGREDIENT' and r['rule_group']:
            groups[r['report_no']].add(r['rule_group'])
    by_food = defaultdict(list)
    for r in rows:
        by_food[r['food_id']].append(r)
    out = {'read_only': True, 'generated_at': stamp, 'foods': {}}
    for fid, items in by_food.items():
        related = [r for r in items if r['match_kind'] in ('core', 'derived')]
        core = [r for r in related if r['match_kind'] == 'core']
        n = len(related)
        makers = Counter((r['maker_name'] or '').strip() or '(업소명 미기재)' for r in related)
        maker_ids = Counter(r['maker_id'] for r in related if r['maker_id'])
        names_per_id = defaultdict(set)
        ids_per_name = defaultdict(set)
        for r in related:
            if r['maker_id']:
                names_per_id[r['maker_id']].add((r['maker_name'] or '').strip())
                ids_per_name[(r['maker_name'] or '').strip()].add(r['maker_id'])
        types = Counter((r['type_name'] or '').strip() or '(유형 미기재)' for r in related)
        production = Counter({'Y': 'ended', 'N': 'active'}.get(r['production_ended'], 'unknown') for r in related)
        # same parsing as the record (public_supply.market_summary) applied to the Oracle raw-material text
        sets, first = [], Counter()
        for r in core:
            if not r['raw_materials_text']:
                continue
            names = [x for x in (foodsafety.canonical_ingredient(s) for s in foodsafety.split_ingredients(r['raw_materials_text'])) if x]
            sets.append(set(names))
            if names:
                first[names[0]] += 1
        freq = Counter(i for s in sets for i in s)
        pool = {i for i, _ in ranked(freq)[:public_supply.PAIR_POOL]}
        pairs = Counter()
        for s in sets:
            pairs.update(combinations(sorted(s & pool), 2))
        # structured ingredient table (fs_product_ingredients rule_group), core products with at least one group
        gsets = [groups[r['report_no']] for r in core if groups.get(r['report_no'])]
        gpairs = Counter()
        for s in gsets:
            gpairs.update(combinations(sorted(s), 2))
        # monthly (core, by reported_month), as the analysis endpoint defines it
        month_core = Counter(r['reported_month'] for r in core if r['reported_month'])
        month_makers = defaultdict(set)
        first_month = {}
        for r in core:
            if r['reported_month'] and r['maker_id']:
                month_makers[r['reported_month']].add(r['maker_id'])
                first_month[r['maker_id']] = min(first_month.get(r['maker_id'], '9999-99'), r['reported_month'])
        new = Counter(first_month.values())
        cum, cum_products, monthly = 0, 0, []
        for m in sorted(month_core):
            cum += new.get(m, 0)
            cum_products += month_core[m]
            monthly.append([m, month_core[m], len(month_makers[m]), new.get(m, 0), cum, cum_products])
        month_related = Counter(r['reported_month'] for r in related if r['reported_month'])
        days = sorted(r['reported_on'] for r in related if r['reported_on'])
        rec = records.get(fid)
        rec = json.loads(rec) if isinstance(rec, (str, bytes)) else rec
        out['foods'][fid] = {
            'name': foods.get(fid), 'links': dict(Counter(r['match_kind'] for r in items)), 'related': n, 'core': len(core),
            'makers': {'distinct_by_name': len(makers), 'distinct_by_license': len(maker_ids),
                       'top': [[m, c, share(c, n)] for m, c in ranked(makers)[:5]],
                       'top3_share': share(sum(c for _, c in ranked(makers)[:3]), n),
                       'hhi': round(sum((c / n) ** 2 for c in makers.values()), 4) if n else None,
                       'hhi_by_license': round(sum((c / n) ** 2 for c in maker_ids.values()), 4) if n else None,
                       'license_with_several_names': sum(1 for v in names_per_id.values() if len(v) > 1),
                       'name_with_several_licenses': sum(1 for v in ids_per_name.values() if len(v) > 1),
                       'missing_maker': sum(1 for r in related if not r['maker_id'])},
            'types': [[t, c, share(c, n)] for t, c in ranked(types)],
            'production': dict(production),
            'ingredients': {'products_with_text': len(sets), 'pairs': [[a, b, c, share(c, len(sets))] for (a, b), c in ranked(pairs)[:15]],
                            'main': [[i, c, share(c, len(sets))] for i, c in ranked(first)[:10]],
                            'grouped_products': len(gsets), 'group_pairs': [[a, b, c, share(c, len(gsets))] for (a, b), c in ranked(gpairs)[:10]]},
            'monthly_core': {'months': len(monthly), 'with_month': sum(month_core.values()), 'without_month': len(core) - sum(month_core.values()),
                             'last': monthly[-3:], 'first': monthly[:2], 'makers_total': len(first_month)},
            'monthly_related': {'months': len(month_related), 'products': sum(month_related.values())},
            'first_reported_on': days[0] if days else None, 'latest_reported_on': days[-1] if days else None,
            'record': {'version': rec.get('record_version'), 'counts': rec.get('counts'),
                       'makers': (rec.get('market') or {}).get('makers'), 'production': (rec.get('market') or {}).get('production'),
                       'types': (rec.get('market') or {}).get('food_types'), 'pairs': (rec.get('market') or {}).get('ingredient_pairs'),
                       'truncated': (rec.get('market') or {}).get('truncated')} if rec else None,
        }
    Path(args.output).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({fid: {'n': v['related'], 'hhi': v['makers']['hhi'], 'rec_hhi': (v['record'] or {}).get('makers', {}).get('hhi') if v['record'] else None}
                      for fid, v in out['foods'].items()}))


if __name__ == '__main__':
    main()
