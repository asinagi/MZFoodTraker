"""DATA-EXPANSION-1: read-only audit of how much analysis the data we ALREADY hold can support (one JSON out).

Runs where data_audit.py runs (inside the app image, with the production environment), or against any MZ_APP copy:

    python -B deploy/vm/utilization_audit.py --output utilization_audit.json [--data-dir /data]

Database work is one SET TRANSACTION READ ONLY transaction, SELECT only. Files are only read.
What is NOT output: captions, YouTube titles/descriptions/channels, RSS news text, or any credential. Output is limited to
counts, timestamps, field names, approved food names, hashtags (as data_audit.py already does for discovery) and, for
식품안전나라 (public data), manufacturer names, food types and ingredient names.
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

ROOT = next((p for p in (*Path(__file__).resolve().parents, Path.cwd()) if (p / 'food_trends').is_dir()), Path.cwd())
KST = timezone(timedelta(hours=9))
TOP = 20


def parse(v):
    v = v.read() if hasattr(v, 'read') else v
    return v if isinstance(v, (dict, list)) or v is None else json.loads(v)


def utc(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace('Z', '+00:00'))
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


def instagram(cur, now):
    foods = {r['food_id']: r['canonical_name'] for r in cur.rows("SELECT food_id, canonical_name FROM food_entities WHERE status='ACTIVE'")}
    aliases = defaultdict(set)
    for r in cur.rows("SELECT food_id, normalized_form FROM food_aliases WHERE status='ACTIVE'"):
        aliases[r['food_id']].add(r['normalized_form'].casefold())
    links = cur.rows("SELECT m.food_id, m.item_key, m.status FROM food_mentions m WHERE m.source_code='instagram_graph'")
    by_item = defaultdict(set)
    status = Counter()
    for r in links:
        by_item[r['item_key']].add(r['food_id'])
        status[(r['food_id'], r['status'])] += 1
    items = {}
    for r in cur.rows("SELECT s.item_key, s.published_at, s.availability, c.content_json, c.field_purged_at, c.field_expires_at "
                      "FROM source_items s LEFT JOIN source_contents c ON c.payload_ref = s.payload_ref "
                      "WHERE s.source_code='instagram_graph'"):
        items[r['item_key']] = r
    keys, key_presence = Counter(), Counter()
    per_food = {}
    for fid, name in foods.items():
        per_food[fid] = {'food': name, 'linked_posts': 0, 'link_status': {}, 'media_type': Counter(), 'hour_kst': Counter(),
                         'weekday_kst': Counter(), 'day_kst': Counter(), 'with_tags': 0, 'co_tags': Counter(),
                         'first_published': None, 'last_published': None}
    for fid in foods:
        per_food[fid]['link_status'] = {s: n for (f, s), n in status.items() if f == fid}
    pair = Counter()
    for item_key, fids in by_item.items():
        r = items.get(item_key)
        if r is None:
            continue
        content = parse(r['content_json']) if r['content_json'] is not None else {}
        for k in content:
            key_presence[k] += 1
        pub = utc(r['published_at'] or content.get('published_at'))
        tags = content.get('caption_tags') if r['field_purged_at'] is None else None
        for a, b in combinations(sorted(fids), 2):
            pair[(foods.get(a, a), foods.get(b, b))] += 1
        for fid in fids:
            if fid not in per_food:
                continue
            p = per_food[fid]
            p['linked_posts'] += 1
            p['media_type'][content.get('media_type') or '(none)'] += 1
            if pub:
                local = pub.astimezone(KST)
                p['hour_kst'][local.hour] += 1
                p['weekday_kst'][local.strftime('%a')] += 1
                p['day_kst'][local.date().isoformat()] += 1
                p['first_published'] = min(filter(None, [p['first_published'], local.date().isoformat()]))
                p['last_published'] = max(filter(None, [p['last_published'], local.date().isoformat()]))
            if isinstance(tags, list):
                p['with_tags'] += 1
                own = aliases.get(fid, set()) | {foods[fid].casefold()}
                p['co_tags'].update(t for t in set(tags) if t.casefold() not in own)
    out = []
    for fid, p in per_food.items():
        days = sorted(p['day_kst'])
        out.append({'food_id': fid, 'food': p['food'], 'linked_posts': p['linked_posts'], 'link_status': p['link_status'],
                    'media_type': dict(p['media_type'].most_common()),
                    'hour_kst': {str(h): p['hour_kst'].get(h, 0) for h in range(24)},
                    'weekday_kst': {d: p['weekday_kst'].get(d, 0) for d in ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')},
                    'published_days': len(days), 'first_published': p['first_published'], 'last_published': p['last_published'],
                    'posts_with_caption_tags': p['with_tags'], 'distinct_co_tags': len(p['co_tags']),
                    'top_co_tags': [{'tag': t, 'posts': n} for t, n in p['co_tags'].most_common(TOP)],
                    'posts_by_published_month': dict(sorted(Counter(d[:7] for d in p['day_kst'].elements()).items()))})
    total = len(items)
    purged = sum(1 for r in items.values() if r['field_purged_at'] is not None)
    return {'stored_posts': total, 'caption_purged_posts': purged, 'linked_posts': len(by_item),
            'content_keys': dict(key_presence.most_common()),
            'food_pairs_sharing_posts': [{'foods': list(k), 'posts': n} for k, n in pair.most_common()],
            'foods': sorted(out, key=lambda x: -x['linked_posts'])}


def youtube(cur):
    keys, n, months = Counter(), 0, Counter()
    for r in cur.rows("SELECT s.published_at, c.content_json FROM source_items s LEFT JOIN source_contents c ON c.payload_ref = s.payload_ref "
                      "WHERE s.source_code='youtube'"):
        n += 1
        content = parse(r['content_json']) if r['content_json'] is not None else {}
        keys.update(k for k, v in content.items() if v not in (None, ''))
        pub = utc(r['published_at'])
        if pub:
            months[pub.astimezone(KST).strftime('%Y-%m')] += 1
    return {'stored_videos': n, 'content_keys_with_value': dict(keys.most_common()), 'videos_by_published_month': dict(sorted(months.items()))}


def rss(cur):
    keys, n = Counter(), 0
    for r in cur.rows("SELECT c.content_json FROM source_items s LEFT JOIN source_contents c ON c.payload_ref = s.payload_ref "
                      "WHERE s.source_code='google_trends_rss'"):
        n += 1
        content = parse(r['content_json']) if r['content_json'] is not None else {}
        keys.update(k for k, v in content.items() if v not in (None, '', []))
    runs = cur.rows("SELECT COUNT(*) n, MIN(started_at) first_at, MAX(started_at) last_at FROM rss_runs WHERE success=1")[0]
    return {'stored_items': n, 'content_keys_with_value': dict(keys.most_common()), 'successful_runs': runs['n'],
            'first_run': str(runs['first_at']), 'last_run': str(runs['last_at'])}


def observations(cur):
    out = []
    for r in cur.rows("SELECT f.canonical_name food, o.metric_code, o.coverage, o.status, COUNT(*) n, "
                      "COUNT(DISTINCT TRUNC(CAST(o.observed_at AT TIME ZONE 'Asia/Seoul' AS DATE))) days, MIN(o.observed_at) first_at, MAX(o.observed_at) last_at "
                      "FROM metric_observations o JOIN food_entities f ON f.food_id = o.food_id "
                      "GROUP BY f.canonical_name, o.metric_code, o.coverage, o.status ORDER BY 1, 2, 3, 4"):
        out.append({k.lower(): (str(v) if isinstance(v, datetime) else v) for k, v in dict(r).items()})
    return out


def candidates(cur):
    return [{k.lower(): v for k, v in dict(r).items()} for r in
            cur.rows("SELECT source_code, status, COUNT(*) n FROM food_candidates GROUP BY source_code, status ORDER BY 1, 2")]


def foodsafety_files(data_dir):
    sys.path.insert(0, str(ROOT))
    from food_trends.foodsafety import canonical_ingredient, split_ingredients
    base = Path(data_dir) / 'foodsafety'
    out = []
    for f in sorted(base.glob('*.json')):
        try:
            report = json.loads(f.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            out.append({'file': f.name, 'unreadable': True})
            continue
        products = report.get('products') or []
        if not products:
            continue
        product_keys = Counter(k for p in products for k, v in p.items() if v not in (None, ''))
        makers = Counter(p.get('maker') or '(미기재)' for p in products)
        types = Counter(p.get('food_type') or '(미기재)' for p in products)
        months = Counter((p.get('permitted_on') or '')[:6] for p in products if p.get('permitted_on'))
        cumulative, run = [], 0
        for m in sorted(months):
            run += months[m]
            cumulative.append({'month': f'{m[:4]}-{m[4:6]}', 'new': months[m], 'cumulative': run})
        ingredient_sets = []
        for p in products:
            if p.get('raw_materials'):
                ingredient_sets.append({n for n in (canonical_ingredient(x) for x in split_ingredients(p['raw_materials'])) if n})
        freq = Counter(i for s in ingredient_sets for i in s)
        top = [i for i, _ in freq.most_common(30)]
        pairs = Counter()
        for s in ingredient_sets:
            pairs.update(combinations(sorted(x for x in s if x in top), 2))
        type_by_year = defaultdict(Counter)
        for p in products:
            if p.get('permitted_on'):
                type_by_year[p['permitted_on'][:4]][p.get('food_type') or '(미기재)'] += 1
        n = len(products)
        out.append({'file': f.name, 'food': report.get('food'), 'aliases_searched': report.get('aliases_searched'),
                    'fetched_at': report.get('fetched_at'), 'products': n, 'product_fields_with_value': dict(product_keys),
                    'match': dict(Counter(p.get('match') for p in products)),
                    'distinct_makers': len(makers), 'top_makers': [{'maker': k, 'products': v} for k, v in makers.most_common(10)],
                    'top3_maker_share': round(sum(v for _, v in makers.most_common(3)) / n, 3),
                    'hhi_makers': round(sum((v / n) ** 2 for v in makers.values()), 4),
                    'food_types': [{'food_type': k, 'products': v} for k, v in types.most_common()],
                    'monthly_cumulative': cumulative, 'first_month': cumulative[0]['month'] if cumulative else None,
                    'with_raw_materials': len(ingredient_sets), 'distinct_ingredients': len(freq),
                    'top_ingredients': [{'ingredient': k, 'products': v} for k, v in freq.most_common(TOP)],
                    'top_ingredient_pairs': [{'pair': list(k), 'products': v} for k, v in pairs.most_common(TOP)],
                    'food_type_by_year': {y: dict(c.most_common(5)) for y, c in sorted(type_by_year.items())}})
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', required=True)
    parser.add_argument('--data-dir', default='/data')
    parser.add_argument('--env-file', help='KEY=VALUE file for the connection (default: the process environment)')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from food_trends.runtime_storage import select
    env = dict(os.environ)
    if args.env_file:
        sys.path.insert(0, str(ROOT / 'scripts' / 'ops'))
        from integrity_snapshot import load_env
        env = load_env(args.env_file)
    repo = select('oracle-production', env)
    now = datetime.now(timezone.utc)
    result = {'generated_at': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'read_only': True, 'errors': {}}
    try:
        with repo.db.transaction() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            for name, fn in (('instagram', lambda: instagram(cur, now)), ('youtube', lambda: youtube(cur)), ('rss', lambda: rss(cur)),
                             ('observations', lambda: observations(cur)), ('candidates', lambda: candidates(cur))):
                try:
                    result[name] = fn()
                except Exception as exc:  # report and keep auditing the rest
                    result['errors'][name] = repr(exc)[:500]
    finally:
        repo.db.close()
    try:
        result['foodsafety'] = foodsafety_files(args.data_dir)
    except Exception as exc:
        result['errors']['foodsafety'] = repr(exc)[:500]
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'generated_at': result['generated_at'], 'errors': result['errors']}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
