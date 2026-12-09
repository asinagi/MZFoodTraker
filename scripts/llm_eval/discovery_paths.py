"""Which collection path discovers the names (top-level request §4), from one read-only export (semantic_export_prod.py):
  A  independent discovery: press RSS titles and the Google Trends trending RSS (no approved food involved)
  B  discovery through approved foods: Instagram co-tags of the posts the approved foods' own hashtag searches found
  C  active per-name tracking of a candidate: none exists (Instagram collects approved foods' hashtags only)
Counts names with evidence in the last 7 days by path, and the same for the lists of a semantic_v2_eval run (--eval).
Prints counts only; --json writes the per-name detail (production names: git-ignored data/eval only).

    python scripts/llm_eval/discovery_paths.py EXPORT.json.gz [--eval data/eval/semantic_v2/eval_t2b.json] [--json OUT]
"""
import argparse
import gzip
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta


def _at(v):
    return datetime.fromisoformat(str(v).replace('Z', '+00:00')) if v else None


def path_of(sources):
    a = any(s.startswith('press_') or s == 'google_trends_rss' for s in sources)
    b = 'instagram_cotag' in sources
    return 'A+B' if a and b else 'A' if a else 'B' if b else 'OTHER'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('export')
    ap.add_argument('--eval')
    ap.add_argument('--json')
    args = ap.parse_args(argv)
    with gzip.open(args.export, 'rt', encoding='utf-8') as fh:
        d = json.load(fh)
    T = _at(d['generated_at'])
    src7 = defaultdict(set)
    keys7 = defaultdict(lambda: defaultdict(set))
    found_by = defaultdict(set)
    first = {}
    for e in d['evidence']:
        at = _at(e['observed_at'])
        tid = e['term_id']
        first[tid] = min(first.get(tid) or at, at)
        if e['kind'] == 'PRODUCT_REPORT' or e['promo'] or not (timedelta(0) <= T - at < timedelta(days=7)):
            continue
        src7[tid].add(e['source'])
        keys7[tid][e['source']].add(e['cluster_id'] or e['signal_key'])
        found_by[tid].update((e['ctx'] or {}).get('found_by_foods') or [])
    approved = {tid for tid, t in d['terms'].items() if t.get('state') in ('AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING')}
    out = {'at': T.isoformat(), 'names_7d': {}, 'names_7d_3plus': {}, 'new_in_7d': {}, 'sources_7d': Counter()}
    for tid, srcs in src7.items():
        if tid in approved:
            continue
        p = path_of(srcs)
        out['names_7d'][p] = out['names_7d'].get(p, 0) + 1
        if len(set().union(*keys7[tid].values())) >= 3:
            out['names_7d_3plus'][p] = out['names_7d_3plus'].get(p, 0) + 1
        if first[tid] >= T - timedelta(days=7):
            out['new_in_7d'][p] = out['new_in_7d'].get(p, 0) + 1
        for s in srcs:
            out['sources_7d'][s] += 1
    out['instagram_found_by_foods'] = len(set().union(*found_by.values())) if found_by else 0
    detail = {}
    if args.eval:
        ev = json.loads(open(args.eval, encoding='utf-8').read())
        lists = {'L0_public': ev['lists']['L0']['public']}
        for k, v in ev['lists']['L1'].items():
            lists['L1_' + k] = v
        keep = [tid for tid, f in ev['features'].items() if (f['semantic'] or {}).get('decision') == 'KEEP']
        lists['union_KEEP'] = keep
        out['lists'] = {}
        for name, ids in lists.items():
            c = Counter(path_of(src7.get(t, ())) for t in ids)
            out['lists'][name] = {'size': len(ids), 'paths': dict(c)}
            detail[name] = {t: {'form': d['terms'][t]['normalized_form'], 'path': path_of(src7.get(t, ())),
                                'sources_7d': {s: len(k) for s, k in keys7[t].items()}, 'found_by_foods': len(found_by[t])} for t in ids}
    out['sources_7d'] = dict(out['sources_7d'])
    out['C_active_candidate_tracking'] = 0
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as fh:
            json.dump({'summary': out, 'detail': detail}, fh, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
