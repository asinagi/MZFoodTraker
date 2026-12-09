"""R2' of SEMANTIC_V2_PREREG.md §9 (2026-12-09, round 4): does simple.context_filter remove valid food evidence or a specific
name of interest?

    python scripts/llm_eval/r2prime_eval.py sheet EXPORT.json.gz EVAL.json      # the blind label sheet and its key
    python scripts/llm_eval/r2prime_eval.py judge EXPORT.json.gz EVAL.json LABELS.json [NAME_LABELS.json]

`sheet` takes, from one read-only export (semantic_export_prod.py) and its semantic_v2_eval.py result (EVAL, for the names
the filter takes off L1):
  removed pairs  the (name, document) pairs of the last 7 days the public path's context filter leaves out
                 (semantic_refine.unrelated_signals over the name's own rows), at most 10 per name, 60 drawn with seed
                 20261209 when there are more -- plus every removed pair of a name the filter takes off L1 (condition 3)
  control pairs  the same names' kept documents of the last 7 days, no more than the removed pairs, same seed
and writes the sheet (pairs shuffled, removed / control hidden; titles are local only and never leave the PC) and the key
under data/eval/semantic_v2/. `judge` reads the labels {pair id: FOOD_RELEVANT | NOT_FOOD | UNCLEAR} and the name labels
{term_id: KEEP | GENERIC | ...} of the names off L1 (old labels are read from data/eval/semantic/labels.json) and prints
the four conditions of §9.3.
"""
import hashlib
import json
import random
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(Path(__file__).resolve().parent))

from food_trends import semantic_refine as sr  # noqa: E402
from semantic_v2_eval import OUT, Snapshot, _at, load, old_labels, stored_relevance  # noqa: E402

SEED, PER_NAME, MAX_PAIRS = 20261209, 10, 60
LABELS = ('FOOD_RELEVANT', 'NOT_FOOD', 'UNCLEAR')


def text_of(d, kw_docs, key, source):
    """What a labeller reads of one document: a press title, or a trending query and its news titles."""
    if key in kw_docs:
        g = kw_docs[key]
        return 'query "%s" | news: %s' % (g['keyword'], ' / '.join((g.get('news') or [])[:4]))
    doc = d['docs'].get(key) or {}
    return doc.get('title') or '(no title: %s)' % source


def pairs(d, snap):
    """{term_id: {'removed': [(key, source)], 'kept': [(key, source)]}} of the last 7 days for every name the public path
    evaluates (a stored rule relevance) that has at least one removed document."""
    T = snap.at
    out = {}
    for tid, a in snap.aggs.items():
        t = d['terms'].get(tid)
        if t is None or stored_relevance(t) is None or not a['srows']:
            continue
        gone = sr.unrelated_signals(tid, a['srows'], snap.index, snap.names)
        if not gone:
            continue
        removed, kept, seen = [], [], set()
        for key, source, at, ctx, signal, promo in a['srows']:
            if at is None or not timedelta(0) <= T - at < timedelta(days=7) or (key, signal) in seen:
                continue
            seen.add((key, signal))
            (removed if signal in gone else kept).append((key, source))
        if removed:
            out[tid] = {'removed': sorted(set(removed)), 'kept': sorted(set(kept))}
    return out


def sheet(export, eval_path):
    d = load(export)
    ev = json.loads(Path(eval_path).read_text(encoding='utf-8'))
    kw = {g['kw_doc_id']: sr.keyword_cues(g['keyword'], g.get('news') or []) for g in d['gt_items']}
    kw_docs = {g['kw_doc_id']: g for g in d['gt_items']}
    snap = Snapshot(d, _at(d['generated_at']), kw)
    by_name = pairs(d, snap)
    off_l1 = sorted(c['term_id'] for c in ev['filter_changes'] if c['out_by_filter'])
    rng = random.Random(SEED)
    pool = []
    for tid in sorted(by_name):
        got = list(by_name[tid]['removed'])
        rng.shuffle(got)
        pool += [(tid, k, s) for k, s in got[:PER_NAME]]
    drawn = sorted(rng.sample(pool, MAX_PAIRS)) if len(pool) > MAX_PAIRS else sorted(pool)
    forced = sorted((tid, k, s) for tid in off_l1 for k, s in (by_name.get(tid) or {}).get('removed', []))
    removed = sorted(set(drawn) | set(forced))
    control_pool = sorted((tid, k, s) for tid in sorted({p[0] for p in removed}) for k, s in by_name[tid]['kept'])
    control = sorted(rng.sample(control_pool, min(len(removed), len(control_pool))))
    items = [('R', p) for p in removed] + [('C', p) for p in control]
    rng.shuffle(items)
    key, lines = {}, []
    for n, (kind, (tid, doc, source)) in enumerate(items, 1):
        pid = 'P%03d' % n
        key[pid] = {'kind': 'removed' if kind == 'R' else 'control', 'term_id': tid, 'doc': doc, 'source': source,
                    'drawn': (tid, doc, source) in set(drawn), 'off_l1': tid in off_l1}
        lines.append('%s | %s | %s | %s' % (pid, d['terms'][tid]['normalized_form'], source, text_of(d, kw_docs, doc, source)))
    stats = {'names_with_removed': len(by_name), 'removed_pairs_7d': sum(len(v['removed']) for v in by_name.values()),
             'pool_after_per_name_cap': len(pool), 'drawn': len(drawn), 'forced_off_l1': len(forced), 'removed_in_sheet': len(removed),
             'control_in_sheet': len(control), 'off_l1_names': off_l1, 'seed': SEED, 'export_at': d['generated_at']}
    (OUT / 'r2p_key_t3.json').write_text(json.dumps({'stats': stats, 'key': key}, ensure_ascii=False, indent=1), encoding='utf-8')
    (OUT / 'r2p_sheet_t3.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False, indent=1))


def judge(export, eval_path, labels_path, names_path=None):
    blob = json.loads((OUT / 'r2p_key_t3.json').read_text(encoding='utf-8'))
    key, stats = blob['key'], blob['stats']
    raw = Path(labels_path).read_bytes()
    labels = json.loads(raw)['labels']
    bad = {p: v for p, v in labels.items() if v not in LABELS}
    if bad or set(labels) != set(key):
        raise SystemExit('labels must cover every pair with %s' % (LABELS,))
    gold, _ = old_labels()
    name_labels = {t: g['decision'] for t, g in gold.items()}
    if names_path:
        name_labels.update(json.loads(Path(names_path).read_text(encoding='utf-8'))['labels'])
    removed = {p: k for p, k in key.items() if k['kind'] == 'removed'}
    control = {p: k for p, k in key.items() if k['kind'] == 'control'}
    sample = {p: k for p, k in removed.items() if k['drawn']}
    decided = [p for p in removed if labels[p] != 'UNCLEAR']      # every labelled removed pair (drawn and forced)
    food = [p for p in decided if labels[p] == 'FOOD_RELEVANT']
    s_decided = [p for p in sample if labels[p] != 'UNCLEAR']
    off = stats['off_l1_names']
    off_food = sorted({k['term_id'] for p, k in removed.items() if k['off_l1'] and labels[p] == 'FOOD_RELEVANT'})
    off_keep = sorted(t for t in off if name_labels.get(t) == 'KEEP')
    off_unlabelled = sorted(t for t in off if t not in name_labels)
    c_decided = [p for p in control if labels[p] != 'UNCLEAR']
    out = {
        'labels_sha256': hashlib.sha256(raw).hexdigest(), 'labels_bytes': len(raw),
        'c1_decided_removed_pairs': len(decided), 'c1_pass': len(decided) >= 10,
        'c2_food_relevant': len(food), 'c2_share': round(len(food) / len(decided), 3) if decided else None,
        'c2_pass': bool(decided) and len(food) / len(decided) <= 0.10,
        'c3_off_l1_names_with_food_removal': off_food, 'c3_pass': not off_food,
        'c4_off_l1_keep_names': off_keep, 'c4_unlabelled': off_unlabelled, 'c4_pass': not off_keep and not off_unlabelled,
        'drawn_only_share': round(sum(1 for p in s_decided if labels[p] == 'FOOD_RELEVANT') / len(s_decided), 3) if s_decided else None,
        'removed_unclear': sum(1 for p in removed if labels[p] == 'UNCLEAR'),
        'forced_only_pairs': sum(1 for k in removed.values() if not k['drawn']),
        'forced_only_food_relevant': sum(1 for p, k in removed.items() if not k['drawn'] and labels[p] == 'FOOD_RELEVANT'),
        'control_decided': len(c_decided), 'control_not_food': sum(1 for p in c_decided if labels[p] == 'NOT_FOOD'),
        'off_l1_name_labels': {t: name_labels.get(t) for t in off},
        'stats': stats}
    out['verdict'] = ('HOLD' if not out['c1_pass'] else
                      'PASS' if out['c2_pass'] and out['c3_pass'] and out['c4_pass'] else 'FAIL')
    (OUT / 'r2p_result_t3.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'sheet':
        sheet(sys.argv[2], sys.argv[3])
    elif cmd == 'judge':
        judge(*sys.argv[2:])
    else:
        raise SystemExit(__doc__)
