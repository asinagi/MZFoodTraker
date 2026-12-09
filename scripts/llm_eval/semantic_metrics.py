"""Local evaluation of the semantic refinement round (reports/trend-upgrade/SEMANTIC_LABEL_GUIDE.md).

Reads the read-only production export (semantic_export_prod.py) and the frozen labels, both under the git-ignored
data/eval/semantic/, rebuilds what DiscoveryEngine would compute for every name at the export time and scores:
  simple-v1     the stored parts['simple'] of the export (what production had)
  A             the rule-only semantic refinement (food_trends.semantic_refine, now semantic-rules-v2) on the same relevance
  B             the LLM refinement records (--llm FILE, from semantic_llm_eval), when given

Rule and prompt design read DEV only (the default). --split HOLDOUT is the single final evaluation.

    python scripts/llm_eval/semantic_metrics.py [--split DEV|HOLDOUT] [--errors] [--json OUT]
"""
import argparse
import gzip
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from food_trends import semantic_refine as sr  # noqa: E402
from food_trends import simple_trend  # noqa: E402

DATA = ROOT / 'data' / 'eval' / 'semantic'


def _at(v):
    return datetime.fromisoformat(str(v).replace('Z', '+00:00')) if v else None


def load(export_path=None):
    path = Path(export_path) if export_path else sorted(DATA.glob('export_*.json.gz'))[-1]
    with gzip.open(path, 'rt', encoding='utf-8') as fh:
        d = json.load(fh)
    labels = json.loads((DATA / 'labels.json').read_text(encoding='utf-8'))
    return d, labels


def gt_keyword_cues(d):
    """{keyword doc id: cues} from the trending query's own news titles (the engine reads the same stored RSS items)."""
    out = {}
    for g in d['gt_items']:
        out[g['kw_doc_id']] = sr.keyword_cues(g['keyword'], g.get('news') or [])
    return out


def build(d, extractor=None):
    """(index, names, rows by term, now) as DiscoveryEngine would build them."""
    now = _at(d['generated_at'])
    index = sr.DocIndex()
    kw = gt_keyword_cues(d)
    rows = defaultdict(list)
    for e in d['evidence']:
        row = {'term_id': e['term_id'], 'source_code': e['source'], 'evidence_kind': e['kind'], 'doc_id': e['doc_id'],
               'signal_key': e['signal_key'], 'cluster_id': e['cluster_id'], 'observed_at': _at(e['observed_at']),
               'context': e['ctx'] or {}, 'promo': bool(e['promo'])}
        doc = d['docs'].get(e['doc_id']) if e['doc_id'] else None
        if e['doc_id'] in kw:
            index.add(row, cues=kw[e['doc_id']])
        else:
            index.add(row, title=(doc or {}).get('title'))
        if e['kind'] != 'PRODUCT_REPORT':
            rows[e['term_id']].append(sr.agg_row(row))
    forms = {tid: t['normalized_form'] for tid, t in d['terms'].items()}
    classes = {tid: t['term_class'] for tid, t in d['terms'].items()}
    names = sr.Names(forms, classes, d['view']['lexicon'])
    return index, names, rows, now


def refine_all(d, index, names, rows, now, extractor, term_ids):
    out = {}
    food_names = d['view']['names']
    groups = sr.entity_groups({t: r for t, r in rows.items() if r}, names)
    for tid in term_ids:
        t = d['terms'][tid]
        stored = t.get('stored') or {}
        simple = stored.get('simple') or {}
        if not simple or simple.get('error'):
            continue
        relevance = {'relevant': simple.get('relevant'), 'type': simple.get('type'), 'reason': simple.get('reason')}
        verdict = {'term_class': t['term_class'], 'food_confidence': t['food_confidence'], 'generic': stored.get('generic')}
        norm = t['normalized_form']
        rare = bool(extractor and len(norm) <= 4 and extractor.rare_word(t['surface_form']))
        approved = food_names.get(t.get('food_id') or t.get('alias_of_food_id') or '')
        g = groups.get(tid)
        rec = sr.refine({'term_id': tid, 'normalized_form': norm, 'surface_form': t['surface_form']}, verdict, relevance,
                        rows.get(tid, []), index, names, now, lexicon_category=stored.get('lexicon'), rare=rare, approved_name=approved,
                        members={m: rows[m] for m in g['members'] if m != tid and m in rows} if g and g['rep'] == tid else None, entity=g)
        rec.pop('_own', None)
        rec.pop('_own_independent', None)
        out[tid] = rec
    return out


# ---------------------------------------------------------------- decisions of each method

def simple_decision(simple):
    """simple-v1 has no specificity: a relevant name is kept as it is (KEEP), the rule's unknown is UNCERTAIN."""
    tier = simple.get('tier')
    if tier == 'APPROVED':
        return 'MERGE'
    if tier == 'EXCLUDED':
        return 'EXCLUDE'
    if tier == 'UNKNOWN':
        return 'UNCERTAIN'
    return 'KEEP'


def simple_list(d, ss):
    """simple-v1 public new_candidates: tier RANK with a score, food stores out (public_entry)."""
    out = []
    for tid, t in d['terms'].items():
        simple = (t.get('stored') or {}).get('simple') or {}
        if simple_trend.public_entry({'simple': simple}, s=d['settings']):
            out.append((simple['score'], tid))
    return [tid for _, tid in sorted(out, reverse=True)]


def semantic_on(s):
    """Production settings with the semantic list switched on (what method A's list would be)."""
    s = dict(s or {})
    s['simple'] = dict(s.get('simple') or {}, semantic=True, semantic_public=True)
    return s


def a_list(d, recs, variant):
    """The candidate list of method A. variant:
       'A_rank'      simple-v1's RANK names whose semantic decision lets them on a list (KEEP, or GENERIC with interest)
       'A_core'      the same, but RANK read from the name's own (CORE) mentions: n7 core >= 3 and momentum > 50
       'A_new'       new discovery (request §7): KEEP, >= 3 own mentions in 7 days, momentum known (any value)"""
    out = []
    for tid, rec in recs.items():
        simple = (d['terms'][tid].get('stored') or {}).get('simple') or {}
        if not sr.list_ok(rec) or simple.get('score') is None or simple.get('type') == 'STORE':
            continue
        core7 = (rec.get('context_relevance') or {}).get('own_7d', 0)
        if variant == 'A_rank' and simple.get('tier') == 'RANK':
            out.append((simple['score'], tid))
        elif variant == 'A_core' and simple.get('tier') in ('RANK', 'OBSERVE') and core7 >= 3 and (simple.get('momentum') or 0) > 50:
            out.append((simple['score'], tid))
        elif variant == 'A_new' and simple_trend.public_entry({'simple': simple, 'semantic': rec}, s=semantic_on(d['settings'])):
            out.append((simple['score'], tid))
    return [tid for _, tid in sorted(out, reverse=True)]


# ---------------------------------------------------------------- metrics

def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    return p, r


def metrics(items, decide, entity=None, merge_target=None):
    """Guide §5 metrics over labelled items. decide(item) -> decision; entity(item) -> entity type."""
    m = {}
    gold = {i['term_id']: i for i in items}
    dec = {tid: decide(i) for tid, i in gold.items()}
    for label in ('EXCLUDE', 'KEEP'):
        tp = sum(1 for t, i in gold.items() if i['decision'] == label and dec[t] == label)
        fp = sum(1 for t, i in gold.items() if i['decision'] != label and dec[t] == label)
        fn = sum(1 for t, i in gold.items() if i['decision'] == label and dec[t] != label)
        m[label.lower() + '_precision'], m[label.lower() + '_recall'] = prf(tp, fp, fn)
    # MERGE into a KEEP name counted as retained (the 모찌 -> 찹쌀떡 labelling note)
    keep_like = [t for t, i in gold.items() if i['decision'] == 'KEEP']
    m['keep_retained_incl_merge'] = (sum(1 for t in keep_like if dec[t] in ('KEEP', 'MERGE')) / len(keep_like)) if keep_like else None
    gen = [t for t, i in gold.items() if i['decision'] == 'GENERIC']
    m['generic_removal'] = (sum(1 for t in gen if dec[t] != 'KEEP') / len(gen)) if gen else None
    par = [t for t, i in gold.items() if i['decision'] == 'GENERIC' and i.get('parent')]
    m['component_dedup'] = (sum(1 for t in par if dec[t] != 'KEEP') / len(par)) if par else None
    m['component_n'] = len(par)
    if entity:
        bp = [t for t, i in gold.items() if i.get('entity_type') in ('BRAND', 'FOOD_PRODUCT')]
        m['brand_product_type'] = (sum(1 for t in bp if entity(gold[t]) == gold[t]['entity_type']) / len(bp)) if bp else None
        m['brand_product_n'] = len(bp)
    if merge_target:
        mg = [t for t, i in gold.items() if i['decision'] == 'MERGE']
        m['merge_recall'] = (sum(1 for t in mg if dec[t] == 'MERGE' and merge_target(gold[t]) == gold[t].get('merge_target')) / len(mg)) if mg else None
        made = [t for t in gold if dec[t] == 'MERGE' and gold[t]['decision'] != 'MERGE' and (d_t := merge_target(gold[t]))]
        m['merges_made_not_gold'] = len(made)
    m['confusion'] = Counter('%s->%s' % (i['decision'], dec[t]) for t, i in gold.items())
    return m


def b_records(path):
    """{term_id: LLM record or None (invalid)} of a semantic_llm_eval run, and its call summary."""
    out = json.loads(Path(path).read_text(encoding='utf-8'))
    recs = {r['term_id']: (r.get('record') if r.get('valid') else None) for r in out['results'].values()}
    calls = out.get('calls') or []
    summary = {'requests': len(calls), 'names_sent': len(recs), 'valid': sum(1 for v in recs.values() if v),
               'statuses': dict(Counter(c.get('status') for c in calls)), 'models': dict(Counter(c.get('model') for c in calls)),
               'prompt_tokens': sum(c.get('prompt_tokens') or 0 for c in calls), 'completion_tokens': sum(c.get('completion_tokens') or 0 for c in calls),
               'latency_ms_median': sorted(c.get('latency_ms') or 0 for c in calls)[len(calls) // 2] if calls else None,
               'errors': dict(Counter(e for r in out['results'].values() for e in (r.get('errors') or [])))}
    return recs, summary


def b_list(d, recs_a, recs_b, hybrid):
    """B's candidate list: the LLM's KEEP (hybrid: A's decision where the LLM had nothing to judge), >= 3 independent mentions
    in 7 days (the LLM judges a name, not each document: the name's own count is simple-v1's), a known momentum."""
    out = []
    for tid, t in d['terms'].items():
        simple = (t.get('stored') or {}).get('simple') or {}
        b = recs_b.get(tid)
        dec = b['decision'] if b else ((recs_a.get(tid) or {}).get('decision') if hybrid and tid not in recs_b else None)
        if dec == 'KEEP' and (simple.get('mentions_7d') or 0) >= 3 and simple.get('score') is not None and simple.get('type') != 'STORE'                 and simple.get('type') != 'APPROVED_FOOD':
            out.append((simple['score'], tid))
    return [tid for _, tid in sorted(out, reverse=True)]


def list_metrics(lst, gold, k=10):
    lab = [gold[t]['decision'] for t in lst if t in gold]
    top = [gold[t]['decision'] for t in lst[:k] if t in gold]
    return {'size': len(lst), 'labelled': len(lab), 'keep_precision': (lab.count('KEEP') / len(lab)) if lab else None,
            'p_at_10': (top.count('KEEP') / len(top)) if top else None, 'top_labelled': len(top),
            'decisions': Counter(lab)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--split', default='DEV', choices=('DEV', 'HOLDOUT'))
    ap.add_argument('--errors', action='store_true')
    ap.add_argument('--json')
    ap.add_argument('--no-kiwi', action='store_true')
    ap.add_argument('--llm', nargs='*', default=[], help='semantic_llm_eval outputs (method B; names of the split are read)')
    ap.add_argument('--cases', help='comma-separated request case names: old and new outcome of each (any split)')
    args = ap.parse_args(argv)
    d, labels = load()
    items = [i for i in labels['items'] if i['split'] == args.split]
    extractor = None
    if not args.no_kiwi:
        from food_trends.term_extract import Extractor
        extractor = Extractor([], use_kiwi=True)
    index, names, rows, now = build(d, extractor)
    recs = refine_all(d, index, names, rows, now, extractor, list(d['terms']))
    gold = {i['term_id']: i for i in items}
    sim = {tid: (d['terms'][tid].get('stored') or {}).get('simple') or {} for tid in gold}
    res = {'split': args.split, 'n': len(items)}
    res['simple-v1'] = metrics(items, lambda i: simple_decision(sim[i['term_id']]),
                               entity=lambda i: {'DISH': 'FOOD', 'GENERIC_DISH': 'FOOD'}.get(sim[i['term_id']].get('type'), sim[i['term_id']].get('type')))
    res['A'] = metrics(items, lambda i: (recs.get(i['term_id']) or {}).get('decision'),
                       entity=lambda i: (recs.get(i['term_id']) or {}).get('entity_type'),
                       merge_target=lambda i: (recs.get(i['term_id']) or {}).get('canonical_name'))
    lists = {'simple-v1': simple_list(d, d['settings'])}
    for v in ('A_rank', 'A_core', 'A_new'):
        lists[v] = a_list(d, recs, v)
    recs_b = {}
    if args.llm:
        calls = []
        for path in args.llm:
            got, summary = b_records(path)
            recs_b.update(got)
            calls.append(summary)
        res['B_calls'] = calls
        sent = {tid for tid in recs_b}
        res['B_coverage'] = {'labelled': len(items), 'sent': sum(1 for i in items if i['term_id'] in sent),
                             'valid': sum(1 for i in items if recs_b.get(i['term_id']))}

        def b_dec(i, hybrid):
            tid = i['term_id']
            if tid in recs_b:
                return (recs_b[tid] or {}).get('decision') or 'UNCERTAIN'      # an invalid answer decides nothing
            return (recs.get(tid) or {}).get('decision') if hybrid else 'UNCERTAIN'   # not sendable (Instagram only)

        def b_rec(i, hybrid):
            tid = i['term_id']
            return (recs_b.get(tid) or {}) if tid in recs_b else ((recs.get(tid) or {}) if hybrid else {})
        res['B_pure'] = metrics(items, lambda i: b_dec(i, False), entity=lambda i: b_rec(i, False).get('entity_type'),
                                merge_target=lambda i: b_rec(i, False).get('canonical_name'))
        res['B_hybrid'] = metrics(items, lambda i: b_dec(i, True), entity=lambda i: b_rec(i, True).get('entity_type'),
                                  merge_target=lambda i: b_rec(i, True).get('canonical_name'))
        sent_items = [i for i in items if i['term_id'] in sent]
        res['A_on_sent'] = metrics(sent_items, lambda i: (recs.get(i['term_id']) or {}).get('decision'))
        res['B_on_sent'] = metrics(sent_items, lambda i: b_dec(i, False))
        lists['B_pure'] = b_list(d, recs, recs_b, False)
        lists['B_hybrid'] = b_list(d, recs, recs_b, True)
    res['lists'] = {k: list_metrics(v, gold) for k, v in lists.items()}
    if args.cases:
        by_norm = {t['normalized_form']: tid for tid, t in d['terms'].items()}
        listed = {k: set(v) for k, v in lists.items()}
        allgold = {i['term_id']: i for i in labels['items']}
        res['cases'] = {}
        for name in args.cases.split(','):
            tid = by_norm.get(''.join(name.split()))
            if tid is None:
                res['cases'][name] = 'no term'
                continue
            simple = (d['terms'][tid].get('stored') or {}).get('simple') or {}
            rec = recs.get(tid) or {}
            b = recs_b.get(tid) if tid in recs_b else 'not sent'
            res['cases'][name] = {
                'gold': (allgold.get(tid) or {}).get('decision'), 'split': (allgold.get(tid) or {}).get('split'),
                'simple': '%s/%s n7=%s M=%s on_list=%s' % (simple.get('tier'), simple.get('type'), simple.get('mentions_7d'), simple.get('momentum'),
                                                         tid in listed['simple-v1']),
                'A': '%s %s %s %s parent=%s brand=%s canonical=%s own7=%s on_list=%s' % (
                    rec.get('decision'), rec.get('reason'), rec.get('entity_type'), rec.get('specificity'), rec.get('parent_entity'),
                    rec.get('related_brand'), rec.get('canonical_name'), (rec.get('context_relevance') or {}).get('own_7d'), tid in listed['A_new']),
                'B': b if isinstance(b, str) or b is None else '%s %s %s parent=%s brand=%s canonical=%s' % (
                    b.get('decision'), b.get('entity_type'), b.get('specificity'), b.get('parent_entity'), b.get('related_brand'), b.get('canonical_name'))}
    for k, v in res.items():
        if isinstance(v, dict):
            print('==', k)
            for kk, vv in v.items():
                if isinstance(vv, float):
                    vv = round(vv, 3)
                print('  ', kk, dict(vv) if isinstance(vv, Counter) else vv)
    if args.errors:
        print('== A errors')
        for i in sorted(items, key=lambda i: (i['decision'], i['norm'])):
            rec = recs.get(i['term_id']) or {}
            if rec.get('decision') != i['decision']:
                cr = rec.get('context_relevance') or {}
                print('  gold=%-8s A=%-9s %-14s %-24s spec=%s parent=%s brand=%s ctx=%s' % (
                    i['decision'], rec.get('decision'), i['norm'], rec.get('reason'), rec.get('specificity'), rec.get('parent_entity'),
                    rec.get('related_brand'), {k: cr.get(k) for k in ('core', 'component', 'brand_context', 'unrelated', 'own_7d', 'context_known', 'food_context')}))
        for k in lists:
            print('== list', k)
            for tid in lists[k][:30]:
                i = gold.get(tid)
                print('   %-14s %-8s %s' % (d['terms'][tid]['normalized_form'] if i else '(other split)', i['decision'] if i else '', (recs.get(tid) or {}).get('decision')))
    if args.json:
        Path(args.json).write_text(json.dumps(res, ensure_ascii=False, default=lambda o: dict(o) if isinstance(o, Counter) else str(o), indent=1),
                                   encoding='utf-8')


if __name__ == '__main__':
    main()
