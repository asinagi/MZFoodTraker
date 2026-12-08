"""Offline metrics of the simplification round (2026-12-08, request §7-§8) from the read-only replay export
(simple_eval_prod.py) and the labels of the previous round (data/eval/final/labels_final.json), plus pooled food labels of
the methods' top items (data/eval/final/pool_labels_simple.json, see --pool-todo).

Nothing here was tuned: simple-v1's thresholds were fixed from existing settings before the replay ran (simple_trend.py).
The labels were made in the previous round; DEV (37) had been seen in earlier rounds, HOLDOUT (113) was new last round.
Both are reported apart; AUDIT names (system outputs of the old methods) are used for food precision only.

Usage:
  python scripts/llm_eval/simple_metrics.py --export data/eval/final/simple_eval_<ts>.json.gz --labels data/eval/final/labels_final.json \
      --pool data/eval/final/pool_labels_simple.json --out data/eval/final/simple_results.json [--pool-todo todo.json]
"""
import argparse
import gzip
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]

from food_trends.term_extract import flat  # noqa: E402

METHODS = ('A_public', 'A_early', 'A_track', 'B', 'C', 'D', 'E', 'F', 'OBSERVE')
LISTED = ('A_public', 'A_early', 'B', 'C', 'D', 'E', 'F')     # methods that produce a ranked list at a time point
FOOD_ENTITIES = ('DISH', 'FOOD_PRODUCT', 'INGREDIENT', 'FOOD', 'BRAND_FOOD', 'STORE')


def load(path):
    opener = gzip.open if str(path).endswith('.gz') else open
    with opener(path, 'rt', encoding='utf-8') as fh:
        return json.load(fh)


def ts(v):
    return datetime.fromisoformat(str(v)) if v else None


def hours(a, b):
    return round((ts(a) - ts(b)).total_seconds() / 3600, 1) if a and b else None


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 1) if xs else None


def label_food(lab):
    """True / False / None from a label row: a food brand or store counts as food-related (request §2)."""
    if lab is None:
        return None
    if lab.get('is_food') is True:
        return True
    if lab.get('entity') == 'BRAND' and lab.get('type') in ('PROMO_BRAND',) and lab.get('food_brand'):
        return True
    return False if lab.get('is_food') is False else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--export', required=True)
    ap.add_argument('--labels', required=True)
    ap.add_argument('--pool')
    ap.add_argument('--pool-todo')
    ap.add_argument('--out', required=True)
    ap.add_argument('--summary', help='policy-safe summary for git: numbers, external label names and the request case names only')
    ap.add_argument('--cases', default='머랭롤,과일 찹쌀떡,삼계탕라면,볶음너구리,요아정,두쫀쿠,김밥,라면',
                    help='the case names the request lists (request §7), shown with their outcome')
    args = ap.parse_args(argv)
    ex = load(args.export)
    labels = json.load(open(args.labels, encoding='utf-8'))
    pool = json.load(open(args.pool, encoding='utf-8')) if args.pool and Path(args.pool).exists() else {}
    terms = ex['terms']
    now = ex['generated_at']
    last = ex['points'][-1]
    found = sorted({m for p in ex['points'] for m in p['top']})
    global METHODS, LISTED
    found = sorted(set(found) | {'A_public', 'A_early'})
    LISTED = tuple(m for m in found if not m.startswith('OBSERVE'))
    METHODS = tuple(found) + ('A_track',)

    # ------------------------------------------------------------ labels by term
    lab_by_term, lab_by_norm = {}, {}
    for lab in labels:
        for k in {flat(x) for x in [lab['name'], lab['canonical']] + list(lab['variants'] or []) if x}:
            lab_by_norm.setdefault(k, lab)
        for tid in (ex['names'].get(lab['name']) or {}).get('terms', []):
            lab_by_term.setdefault(tid, lab)

    def food_of(tid):
        """(food-related?, source) for precision: the label, else the pooled label of the norm."""
        lab = lab_by_term.get(tid) or lab_by_norm.get((terms.get(tid) or {}).get('norm'))
        if lab is not None:
            return label_food(lab), 'labels'
        p = pool.get((terms.get(tid) or {}).get('norm'))
        if p is not None:
            return bool(p['food']), 'pool'
        return None, 'none'

    # ------------------------------------------------------------ the positives: external trend YES, not an approved food now
    def approved_now(tids):
        return any(((terms.get(t) or {}).get('now') or {}).get('simple', {}).get('type') == 'APPROVED_FOOD'
                   or (terms.get(t) or {}).get('state') in ('AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING', 'MERGED') for t in tids)

    groups = {'DEV': [], 'HOLDOUT': []}
    for lab in labels:
        if lab['trending'] == 'YES' and lab['split'] in groups:
            tids = (ex['names'].get(lab['name']) or {}).get('terms', [])
            groups[lab['split']].append({'name': lab['name'], 'terms': tids, 'approved': approved_now(tids), 'type': lab['type']})

    def detected(tids, method, at=None):
        """first time point the method listed one of the terms (at: only up to that time)."""
        got = [terms[t]['first'].get(method) for t in tids if t in terms and terms[t]['first'].get(method)]
        got = [g for g in got if at is None or g <= at]
        return min(got) if got else None

    recall = {}
    for g, items in groups.items():
        pos = [x for x in items if not x['approved']]
        collected = [x for x in pos if any(((terms.get(t) or {}).get('first_collected')) for t in x['terms'])]
        rec = {'positives': len(pos), 'approved_excluded': sum(1 for x in items if x['approved']), 'with_evidence': len(collected)}
        for m in METHODS:
            ever = [x for x in pos if detected(x['terms'], m)]
            rec[m] = {'ever': len(ever), 'ever_of_collected': '%d/%d' % (len(ever), len(collected))}
        rec['names'] = {x['name']: {m: detected(x['terms'], m) for m in METHODS} for x in pos}
        recall[g] = rec

    # ------------------------------------------------------------ precision, P@10 and non-food rate on the lists at T = now
    prec = {}
    todo = set()
    for m in LISTED:
        top = [tid for tid, _ in last['top'].get(m, [])]
        foods = [food_of(t) for t in top]
        judged = [f for f, src in foods if f is not None]
        trend = [lab_by_term.get(t) or lab_by_norm.get((terms.get(t) or {}).get('norm')) for t in top]
        trend = [x for x in trend if x is not None and x['split'] in ('DEV', 'HOLDOUT')]
        prec[m] = {'listed': len(top), 'n_total_now': last['counts'].get('n_' + m, 0),
                   'food_judged': len(judged), 'food_precision': round(sum(judged) / len(judged), 3) if judged else None,
                   'non_food_rate': round(1 - sum(judged) / len(judged), 3) if judged else None,
                   'p10_food': round(sum(1 for f, _ in foods[:10] if f) / max(1, sum(1 for f, _ in foods[:10] if f is not None)), 3)
                   if any(f is not None for f, _ in foods[:10]) else None,
                   'p10_food_judged': sum(1 for f, _ in foods[:10] if f is not None),
                   'trend_labelled': len(trend), 'trend_yes': sum(1 for x in trend if x['trending'] == 'YES'),
                   'trend_precision_labelled': round(sum(1 for x in trend if x['trending'] == 'YES') / len(trend), 3) if trend else None,
                   'label_source': dict(Counter(src for _, src in foods))}
        todo.update(t for t, (f, src) in zip(top, foods) if f is None)
    # the same over every time point (food precision of the union of each method's lists)
    union = defaultdict(set)
    for p in ex['points']:
        for m in LISTED:
            union[m].update(tid for tid, _ in p['top'].get(m, []))
    for m in LISTED:
        foods = [food_of(t)[0] for t in union[m]]
        judged = [f for f in foods if f is not None]
        prec[m]['replay_union'] = len(union[m])
        prec[m]['replay_food_precision'] = round(sum(judged) / len(judged), 3) if judged else None
        prec[m]['replay_food_judged'] = len(judged)
        todo.update(t for t in union[m] if food_of(t)[0] is None)

    # ------------------------------------------------------------ latency: first detection after the first collected mention
    latency = {}
    for g, items in groups.items():
        for m in METHODS:
            lat = []
            for x in items:
                if x['approved']:
                    continue
                d = detected(x['terms'], m)
                c = min((terms[t]['first_collected'] for t in x['terms'] if t in terms and terms[t]['first_collected']), default=None)
                if d and c:
                    lat.append(max(0.0, hours(d, c)))
            latency.setdefault(g, {})[m] = {'n': len(lat), 'median_hours': med(lat)}

    # ------------------------------------------------------------ counts, churn, LLM, resources
    per_point = {m: [p['counts'].get('n_' + m, 0) for p in ex['points']] for m in found}
    distinct = {m: len({t for t, v in terms.items() if v['first'].get(m)}) for m in METHODS}
    tiers_now = {k[5:]: v for k, v in last['counts'].items() if k.startswith('tier_')}
    rank_growth = (last['counts'].get('rank_with_long_growth'), last['counts'].get('rank_foodish'))
    simple_s = sum(p['simple_seconds'] for p in ex['points'])
    legacy_s = sum(p['legacy_seconds'] for p in ex['points'])
    out = {'generated_at': now, 'export_meta': ex['meta'], 'recall': recall, 'precision_now': prec, 'latency': latency,
           'list_sizes': {m: {'now': v[-1], 'median': med(v), 'max': max(v) if v else None} for m, v in per_point.items()},
           'distinct_over_replay': distinct, 'tiers_now': tiers_now,
           'rank_with_long_growth_now': {'with_growth': rank_growth[0], 'foodish_rank': rank_growth[1]},
           'seconds': {'simple_total': round(simple_s, 1), 'legacy_total': round(legacy_s, 1),
                       'simple_now': last['simple_seconds'], 'legacy_now': last['legacy_seconds'], 'points': len(ex['points'])},
           'actual_lists': {k: len(v['items']) for k, v in ex['actual_lists'].items()}}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    if args.summary:
        write_summary(args, ex, out, labels)
    if args.pool_todo:
        names = sorted({terms[t]['surface'] for t in todo if t in terms and terms[t]['norm'] not in pool})
        random.Random(7).shuffle(names)   # no method order: labelled blind to which list a name came from
        Path(args.pool_todo).write_text(json.dumps(names, ensure_ascii=False, indent=0), encoding='utf-8')
        print('pool todo', len(names))
    print(json.dumps({'recall': {g: {m: r[m]['ever_of_collected'] for m in METHODS} for g, r in recall.items()},
                      'precision': {m: (v['food_precision'], v['food_judged'], v['listed'], v['p10_food']) for m, v in prec.items()},
                      'sizes_now': {m: v[-1] for m, v in per_point.items()}, 'tiers_now': tiers_now}, ensure_ascii=False))


def write_summary(args, ex, out, labels):
    """Numbers only, plus names that are external labels (DEV / HOLDOUT, researched from public sources) or the request's
    own case names. No production candidate name, AUDIT name, pooled-label name or LLM output."""
    allowed = {lab['name'] for lab in labels if lab['split'] in ('DEV', 'HOLDOUT')} | set(args.cases.split(','))
    terms = ex['terms']
    cases = {}
    positives = [n for r in out['recall'].values() for n in r['names']]   # every DEV / HOLDOUT positive, then the asked cases
    for name in list(dict.fromkeys(args.cases.split(',') + positives)):
        rows = []
        for tid in (ex['names'].get(name) or {}).get('terms', []):
            t = terms.get(tid) or {}
            n = t.get('now') or {}
            sm, st, lg = n.get('simple') or {}, n.get('strict') or {}, n.get('legacy') or {}
            rows.append({'state': t.get('state'), 'rule_class': n.get('class'), 'rule_confidence': n.get('conf'), 'generic': n.get('generic'),
                         'strict_relevance': st.get('type') if st.get('relevant') is True else st.get('reason'),
                         'mentions_30d': sm.get('mentions_30d'), 'mentions_7d': sm.get('mentions_7d'), 'popularity': sm.get('popularity'),
                         'momentum': sm.get('momentum'), 'momentum_basis': sm.get('momentum_basis'), 'score': sm.get('score'),
                         'tier': sm.get('tier'),
                         'legacy_rule_ok': lg.get('rule_ok'), 'legacy_discovery_score': lg.get('discovery_score'), 'legacy_early': lg.get('early'),
                         'long_term_growth_known': lg.get('growth') is not None if lg else None,
                         'first': {m: v for m, v in (t.get('first') or {}).items() if not m.startswith('actual_')}})
        cases[name] = rows
    recall = {g: {k: v for k, v in r.items() if k != 'names'} for g, r in out['recall'].items()}
    names = {g: {n: f for n, f in r['names'].items() if n in allowed} for g, r in out['recall'].items()}
    prec = {m: {k: v[k] for k in ('n_total_now', 'listed', 'food_precision', 'non_food_rate', 'p10_food', 'replay_union', 'replay_food_precision',
                                   'trend_labelled', 'trend_yes', 'label_source')} for m, v in out['precision_now'].items()}
    summary = {'generated_at': out['generated_at'], 'policy': 'numbers, external label names (DEV/HOLDOUT) and the request case names only',
               'export': {k: ex['meta'][k] for k in ('terms_total', 'evidence_rows', 'total_seconds', 'simple_parts_bytes_mean', 'now_rows',
                                                     'llm_calls_by_day', 'settings_simple')},
               'replay': {'points': len(ex['points']), 'step_hours': ex['step_hours'], 'days': ex['days']},
               'recall': recall, 'first_detection': names, 'precision_now': prec, 'list_sizes': out['list_sizes'],
               'distinct_over_replay': out['distinct_over_replay'], 'tiers_now': out['tiers_now'],
               'rank_with_long_growth_now': out['rank_with_long_growth_now'], 'seconds': out['seconds'], 'cases': cases}
    text = json.dumps(summary, ensure_ascii=False, indent=1, default=str)
    leaked = sorted(t['surface'] for t in terms.values() if len(t['norm']) >= 2 and t['surface'] not in allowed
                    and any(t['surface'] == x for x in _strings(summary)))
    if leaked:
        raise SystemExit('summary would carry production names: %d' % len(leaked))
    Path(args.summary).write_text(text + chr(10), encoding='utf-8')
    print('summary', args.summary)


def _strings(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)
    elif isinstance(node, str):
        yield node


if __name__ == '__main__':
    main()
