"""Local evaluation of semantic-rules-v2 (reports/trend-upgrade/SEMANTIC_V2_PREREG.md).

Reads one read-only production export (semantic_export_prod.py, git-ignored data/eval/semantic_v2/) and recomputes, the
way DiscoveryEngine.run does, every name's public simple parts and semantic record under each configuration:
  L0   simple-v1 as deployed (no entity merge, no context filter, shared momentum smoothing)
  L1   L0 + simple.entity_merge + simple.context_filter
  L1m  L1 with each momentum candidate of R3
  L2   v2 new discovery (semantic_entry, simple.semantic_public)
  L3   candidate rising (candidate_value 'rising')
  L4   candidate popular, top 30 (candidate_value 'popular')
Relevance is the stored rule relevance of the export (the deployed rule at export time; a representative takes its
strongest member's). --replay also walks the last 7 days every 6 hours (evidence collected by then, reads by then) for the
merge latency of R1. Writes the lists, the groups, the label sheet (names shuffled, no list shown) and the per-name
features under data/eval/semantic_v2/.

    python scripts/llm_eval/semantic_v2_eval.py EXPORT.json.gz [--replay] [--sheet] [--labels LABELS.json]
"""
import argparse
import gzip
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(Path(__file__).resolve().parent))

from food_trends import semantic_refine as sr  # noqa: E402
from food_trends import simple_trend  # noqa: E402
from food_trends.discovery_engine import entity_merge, strongest  # noqa: E402
from food_trends.trend_scoring import momentum_events  # noqa: E402

OUT = ROOT / 'data' / 'eval' / 'semantic_v2'
OLD = ROOT / 'data' / 'eval' / 'semantic'
MOMENTUM = {'a1m3': (None, None), 'a2m3': (2.0, None), 'a1m5': (None, 5), 'a2m5': (2.0, 5)}
STEP_HOURS, REPLAY_DAYS, TOP_POPULAR = 6, 7, 30


def _at(v):
    return datetime.fromisoformat(str(v).replace('Z', '+00:00')) if v else None


def load(path):
    with gzip.open(path, 'rt', encoding='utf-8') as fh:
        return json.load(fh)


def coverage_of(d, until=None):
    cov = {}
    for src, runs in d['coverage'].items():
        if src == 'instagram_by_food':
            continue
        r = [(_at(a), g) for a, g in runs if until is None or _at(a) <= until]
        if r:
            cov[src] = r
    cov['instagram_by_food'] = {}
    for f, runs in d['coverage'].get('instagram_by_food', {}).items():
        r = [(_at(a), g) for a, g in runs if until is None or _at(a) <= until]
        if r:
            cov['instagram_by_food'][f] = r
    return cov


class Snapshot:
    """What the engine holds at time T: aggregates (events, found_by, srows), the document index and the names."""

    def __init__(self, d, at, kw):
        self.d, self.at = d, at
        self.index = sr.DocIndex()
        self.aggs = {}
        horizon = at - timedelta(days=31)
        for e in d['evidence']:
            # when the document reached the server (the evidence rows were all re-extracted on 12-07: their own collected_at
            # is not when the document was seen); an Instagram post has no document: its time
            doc = d['docs'].get(e['doc_id']) if e['doc_id'] else None
            obs = _at(e['observed_at'])
            seen = _at((doc or {}).get('collected_at')) or obs
            if seen > at or obs < horizon or obs > at:
                continue
            a = self.aggs.setdefault(e['term_id'], {'events': [], 'found_by': set(), 'srows': []})
            ctx = e['ctx'] or {}
            a['events'].append((e['source'], obs, e['cluster_id'] or e['signal_key'], bool(e['promo'])))
            if e['kind'] == 'PRODUCT_REPORT':
                continue
            row = {'term_id': e['term_id'], 'source_code': e['source'], 'evidence_kind': e['kind'], 'doc_id': e['doc_id'],
                   'signal_key': e['signal_key'], 'cluster_id': e['cluster_id'], 'observed_at': obs, 'context': ctx, 'promo': bool(e['promo'])}
            if e['doc_id'] in kw:
                self.index.add(row, cues=kw[e['doc_id']])
            else:
                self.index.add(row, title=(doc or {}).get('title'))
            a['srows'].append(sr.agg_row(row))
            a['found_by'].update(ctx.get('found_by_foods') or [])
        forms = {tid: t['normalized_form'] for tid, t in d['terms'].items()}
        classes = {tid: t['term_class'] for tid, t in d['terms'].items()}
        self.names = sr.Names(forms, classes, d['view']['lexicon'])
        self.names.blocked = {tid for tid, t in d['terms'].items() if t.get('override_json')}
        self.groups = sr.entity_groups({t: a['srows'] for t, a in self.aggs.items() if a['srows']}, self.names, self.names.blocked)
        self.coverage = simple_trend.fresh_coverage(coverage_of(d, at), at, d['settings'])


def stored_relevance(t):
    s = (t.get('stored') or {}).get('simple') or {}
    if not s or s.get('error'):
        return None
    return {'relevant': s.get('relevant'), 'type': s.get('type'), 'reason': s.get('reason')}


def settings_for(d, merge, filt, momentum, public):
    s = json.loads(json.dumps(d['settings']))
    alpha, min_events = MOMENTUM[momentum]
    s['simple'] = dict(s.get('simple') or {}, entity_merge=merge, context_filter=filt, momentum_alpha=alpha, momentum_min_events=min_events,
                       semantic=True, semantic_public=public)
    return s


def run_config(snap, s, extractor=None, semantic=True):
    """{term_id: parts} as the engine would store them under settings `s` (only names with a stored rule relevance)."""
    d, at, names, index = snap.d, snap.at, snap.names, snap.index
    ss = simple_trend.settings_of(s)
    memo, out = {}, {}
    rels = {tid: stored_relevance(t) for tid, t in d['terms'].items()}
    for tid, a in snap.aggs.items():
        t = d['terms'].get(tid)
        rel = rels.get(tid)
        if t is None or rel is None:
            continue
        group = snap.groups.get(tid)
        rep = bool(group) and group['rep'] == tid
        ent = entity_merge(snap.aggs, group['members']) if rep else a
        erel = strongest(rels.get(m) for m in group['members']) if rep else None
        unrelated = sr.unrelated_signals(tid, ent['srows'], index, names) if ss['context_filter'] else None
        stored = t.get('stored') or {}
        verdict = {'term_class': t['term_class'], 'food_confidence': t['food_confidence'], 'generic': stored.get('generic')}
        lex = stored.get('lexicon')
        use_rel = erel if (ss['entity_merge'] and erel) else rel
        simple = simple_trend.evaluate(t['normalized_form'], verdict, stored.get('filter'), ent if ss['entity_merge'] else a, snap.coverage, at, s,
                                       lex, memo=memo, exclude=unrelated, relevance=use_rel)
        if group and not rep and ss['entity_merge']:
            simple['merged_into'] = names.forms.get(group['rep'])
        parts = {'simple': simple}
        if semantic:
            norm = t['normalized_form']
            rare = bool(extractor and len(norm) <= 4 and extractor.rare_word(t['surface_form']))
            approved = d['view']['names'].get(t.get('food_id') or t.get('alias_of_food_id') or '')
            rin = dict(simple, **erel) if erel else simple
            sem = sr.refine({'term_id': tid, 'normalized_form': norm, 'surface_form': t['surface_form']}, verdict, rin, a['srows'], index, names, at,
                            lexicon_category=lex, rare=rare, approved_name=approved,
                            members={m: snap.aggs[m]['srows'] for m in group['members'] if m != tid and m in snap.aggs} if rep else None,
                            entity=group)
            own = set(sem.pop('_own', ()))
            own_independent = set(sem.pop('_own_independent', ()))
            if sem['decision'] in ('KEEP', 'GENERIC'):
                o = simple_trend.evaluate(norm, verdict, stored.get('filter'), ent, snap.coverage, at, s, lex, memo=memo, only=own if sem['decision'] == 'KEEP' else own_independent,
                                          exclude=unrelated, relevance=erel or rel)
                sem['own'] = {k: o.get(k) for k in ('mentions_7d', 'mentions_30d', 'popularity', 'momentum', 'momentum_basis', 'score')}
                win = (o.get('windows') or {}).get(o.get('momentum_basis') or '', {})
                sem['own']['window'] = {'recent': win.get('recent'), 'previous': win.get('previous')}
                if (sem['own']['momentum'] or 0) > 50 and (sem['own']['mentions_7d'] or 0) >= ss['rank_min_docs']:
                    sem['interest'] = True
            parts['semantic'] = sem
        out[tid] = parts
    return out


def lists_of(parts, s, d):
    approved = {tid for tid, t in d['terms'].items() if t.get('state') in ('AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING')}
    off = json.loads(json.dumps(s))
    off['simple']['semantic_public'] = False
    rank = sorted(((p['simple']['score'], tid) for tid, p in parts.items()
                   if tid not in approved and simple_trend.public_entry({'simple': p['simple']}, s=off)), reverse=True)
    out = {'public': [t for _, t in rank]}
    if s['simple'].get('semantic_public'):
        new = sorted((((p['semantic'].get('own') or {}).get('score') or 0, tid) for tid, p in parts.items()
                      if tid not in approved and 'semantic' in p and simple_trend.semantic_entry(p, s)
                      and not p['simple'].get('merged_into') and p['simple'].get('type') not in ('STORE', 'APPROVED_FOOD')), reverse=True)
        out['new'] = [t for _, t in new]
        for kind in ('rising', 'popular'):
            got = sorted(((simple_trend.candidate_value(p, kind, s), tid) for tid, p in parts.items()
                          if tid not in approved and 'semantic' in p and not p['simple'].get('merged_into')
                          and p['simple'].get('type') not in ('STORE', 'APPROVED_FOOD')
                          and simple_trend.candidate_value(p, kind, s) is not None), reverse=True)
            out[kind] = [t for _, t in got][:TOP_POPULAR if kind == 'popular' else None]
    return out


def old_labels():
    out = {}
    for f in ('labels.json',):
        p = OLD / f
        if p.exists():
            for i in json.loads(p.read_text(encoding='utf-8'))['items']:
                out[i['term_id']] = i
    p = OLD / 'label_items.json'
    seen = set(out)
    if p.exists():
        got = json.loads(p.read_text(encoding='utf-8'))
        for i in got if isinstance(got, list) else got.get('items', []):
            seen.add(i.get('term_id'))
    return out, seen


def context_lines(d, snap, tid, k=6):
    """Up to k document lines of a name for the label sheet: source, title (press / trending news; local only) or co-tags."""
    lines = []
    for key, source, at, ctx, signal, promo in sorted((snap.aggs.get(tid) or {}).get('srows', []), key=lambda r: r[2], reverse=True)[:k]:
        doc = d['docs'].get(key) or {}
        title = doc.get('title')
        others = sorted(snap.names.forms.get(m) or '' for m in snap.index.members.get(key, ()) if m != tid)[:8]
        if title:
            lines.append('%s | %s' % (source, title))
        else:
            lines.append('%s | co: %s' % (source, ', '.join(others)))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('export')
    ap.add_argument('--replay', action='store_true')
    ap.add_argument('--sheet', action='store_true')
    ap.add_argument('--no-kiwi', action='store_true')
    ap.add_argument('--tag', default='t2')
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    d = load(args.export)
    T = _at(d['generated_at'])
    kw = {g['kw_doc_id']: sr.keyword_cues(g['keyword'], g.get('news') or []) for g in d['gt_items']}
    extractor = None
    if not args.no_kiwi:
        from food_trends.term_extract import Extractor
        from simple_eval_prod import CachedExtractor
        extractor = CachedExtractor(Extractor([], use_kiwi=True))
    snap = Snapshot(d, T, kw)
    res = {'at': T.isoformat(), 'groups': [], 'lists': {}, 'momentum': {}, 'filter_changes': [], 'merge_changes': []}
    seen_g = set()
    for tid, g in snap.groups.items():
        k = tuple(g['members'])
        if k in seen_g:
            continue
        seen_g.add(k)
        res['groups'].append({'members': list(k), 'forms': [snap.names.forms.get(m) for m in k], 'rep': g['rep'], 'links': g['links']})
    configs = {'L0': settings_for(d, False, False, 'a1m3', False), 'L1': settings_for(d, True, True, 'a1m3', True),
               'L1_merge_only': settings_for(d, True, False, 'a1m3', False), 'L1_filter_only': settings_for(d, False, True, 'a1m3', False)}
    for m in MOMENTUM:
        if m != 'a1m3':
            configs['L1_' + m] = settings_for(d, True, True, m, True)
    parts_of = {}
    for name, s in configs.items():
        parts_of[name] = run_config(snap, s, extractor, semantic=name == 'L1' or name.startswith('L1_a'))
        res['lists'][name] = lists_of(parts_of[name], s, d)
    L0, L1 = res['lists']['L0']['public'], res['lists']['L1']['public']
    filt = res['lists']['L1_filter_only']['public']
    res['filter_changes'] = [{'term_id': t, 'out_by_filter': t in L0 and t not in filt, 'in_by_filter': t in filt and t not in L0,
                              'excluded_mentions': parts_of['L1_filter_only'][t]['simple'].get('excluded_mentions')}
                             for t in sorted(set(L0) ^ set(filt))]
    merged = res['lists']['L1_merge_only']['public']
    res['merge_changes'] = [{'term_id': t, 'out_by_merge': t in L0 and t not in merged, 'in_by_merge': t in merged and t not in L0}
                            for t in sorted(set(L0) ^ set(merged))]
    for m in MOMENTUM:
        if m == 'a1m3':
            continue
        lm = res['lists']['L1_' + m]
        res['momentum'][m] = {k: {'out': sorted(set(res['lists']['L1'].get(k, [])) - set(lm.get(k, []))),
                                  'in': sorted(set(lm.get(k, [])) - set(res['lists']['L1'].get(k, [])))} for k in ('public', 'new', 'rising')}
    # per-name features of every listed or grouped name (for the metrics and the label sheet)
    union = set()
    for lst in res['lists'].values():
        for v in lst.values():
            union.update(v)
    for g in res['groups']:
        union.update(g['members'])
    union.update(c['term_id'] for c in res['filter_changes'])
    gold, seen = old_labels()
    res['union'] = sorted(union)
    res['fresh'] = sorted(t for t in union if t not in seen)
    res['seen'] = sorted(t for t in union if t in seen)
    feats = {}
    for tid in union:
        p0, p1 = parts_of['L0'].get(tid) or {}, parts_of['L1'].get(tid) or {}
        sem = p1.get('semantic') or {}
        feats[tid] = {'form': d['terms'][tid]['normalized_form'], 'state': d['terms'][tid]['state'],
                      'l0': {k: (p0.get('simple') or {}).get(k) for k in ('tier', 'type', 'mentions_7d', 'momentum', 'score')},
                      'l1': {k: (p1.get('simple') or {}).get(k) for k in ('tier', 'type', 'mentions_7d', 'momentum', 'score', 'excluded_mentions', 'merged_into')},
                      'semantic': {k: sem.get(k) for k in ('decision', 'reason', 'specificity', 'entity_type', 'canonical_name', 'aliases',
                                                           'related_brand', 'parent_entity', 'interest', 'own', 'context_relevance')}}
    res['features'] = feats
    out_path = OUT / ('eval_%s.json' % args.tag)
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    summary = {k: {kk: len(vv) for kk, vv in v.items()} for k, v in res['lists'].items()}
    print(json.dumps({'written': str(out_path), 'lists': summary, 'groups': len(res['groups']), 'union': len(union),
                      'fresh': len(res['fresh']), 'seen': len(res['seen']), 'filter_changes': len(res['filter_changes']),
                      'merge_changes': len(res['merge_changes']),
                      'momentum': {m: {k: (len(v['out']), len(v['in'])) for k, v in x.items()} for m, x in res['momentum'].items()}},
                     ensure_ascii=False, indent=1))
    if args.sheet:
        order = sorted(union, key=lambda t: hashlib.sha256((t + 'v2').encode()).hexdigest())
        lines = []
        for n, tid in enumerate(order, 1):
            split = 'SEEN' if tid in seen else 'FRESH'
            lines.append('## %d %s [%s] %s' % (n, d['terms'][tid]['normalized_form'], split, tid))
            if split == 'SEEN' and tid in gold:
                lines.append('   old label: %s' % gold[tid]['decision'])
            for ln in context_lines(d, snap, tid):
                lines.append('   ' + ln)
        lines.append('')
        lines.append('# groups (same entity?)')
        for g in res['groups']:
            lines.append('G %s | %s' % (' / '.join(g['forms']), ', '.join('%s~%s:%s(%d)' % (l['a'], l['b'], l['why'], l['shared_docs']) for l in g['links'])))
        (OUT / ('label_sheet_%s.txt' % args.tag)).write_text('\n'.join(lines), encoding='utf-8')
        print('sheet', OUT / ('label_sheet_%s.txt' % args.tag))
    if args.replay:
        replay(d, kw, extractor, args.tag)


def replay(d, kw, extractor, tag):
    """Merge latency (R1): every 6 hours over the last 7 days, the first time each entity is on L1 vs any member on L0."""
    T = _at(d['generated_at'])
    first = defaultdict(dict)
    groups_seen = {}
    points = [T - timedelta(hours=STEP_HOURS * n) for n in range(REPLAY_DAYS * 24 // STEP_HOURS, -1, -1)]
    for at in points:
        snap = Snapshot(d, at, kw)
        for tid, g in snap.groups.items():
            groups_seen[tid] = g
        for name, s in (('L0', settings_for(d, False, False, 'a1m3', False)), ('L1', settings_for(d, True, False, 'a1m3', True))):
            parts = run_config(snap, s, extractor, semantic=name == 'L1')
            got = lists_of(parts, s, d)
            for tid in got['public']:
                first[tid].setdefault(name, at.isoformat())
            for tid in got.get('new', ()):
                first[tid].setdefault('L2', at.isoformat())
        print('replay', at.isoformat(), len(first), flush=True)
    ent = []
    done = set()
    for tid, g in groups_seen.items():
        k = tuple(g['members'])
        if k in done:
            continue
        done.add(k)
        l0 = [first[m].get('L0') for m in g['members'] if first[m].get('L0')]
        l1 = [first[m].get('L1') for m in g['members'] if first[m].get('L1')]
        l2 = [first[m].get('L2') for m in g['members'] if first[m].get('L2')]
        ent.append({'members': list(k), 'forms': [d['terms'][m]['normalized_form'] for m in k],
                    'first_L0': min(l0) if l0 else None, 'first_L1': min(l1) if l1 else None, 'first_L2': min(l2) if l2 else None,
                    'first_L2_each': {d['terms'][m]['normalized_form']: first[m].get('L2') for m in k}})
    out = {'points': [p.isoformat() for p in points], 'first': first, 'entities': ent}
    (OUT / ('replay_%s.json' % tag)).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(ent, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
