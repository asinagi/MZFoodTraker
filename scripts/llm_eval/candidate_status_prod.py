"""Read-only status of the public candidate list and of named cases (2026-12-09 follow-up to the simplification round).

Runs in a one-off app container like simple_eval_prod.py (approval file, ONE `SET TRANSACTION READ ONLY` transaction,
SELECT only). Nothing is written to the database, nothing is sent anywhere and no LLM is called.

For every item of the latest new_candidates snapshot, and for every term whose normalized form is in /io/cases.json:
  - the simple-v1 parts the worker stored (tier, type, relevance reason, mentions, popularity, momentum and its windows,
    tier_since / rank_since, track_recommended) and the term's state, rule class and rule confidence;
  - evidence by source (independent signal keys and clusters in 7 / 30 days, first and last observation), the press
    papers of the last 7 days (by source, never the stored byline) and the source of the first evidence;
  - the term's tracking footprint: approved food id, LLM state fields (internal use only), provisional_since.
Also: the tier counts over every term with simple parts, and the latest snapshot size of every list.

Output /io/out.json: production candidate names, so the server audit folder and the PC's git-ignored data/eval only.
"""
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, '/app')
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))

from food_trends.discovery_engine import _aware, _json  # noqa: E402
from food_trends.runtime_storage import select  # noqa: E402
from food_trends.trend_store import Tx  # noqa: E402

TYPES = ('popular', 'rising', 'trend', 'sustained', 'resurgent', 'market', 'new_candidates', 'early_candidates')


def iso(v):
    return v.isoformat() if hasattr(v, 'isoformat') else v


def latest(t, rank_type):
    last = t.one('SELECT snapshot_id, calculated_at FROM tr_rank_history WHERE rank_type=:b_r ORDER BY calculated_at DESC' + t.limit(1),
                 {'b_r': rank_type})
    if not last:
        return None, []
    rows = t.rows('SELECT subject_kind, subject_id, subject_name, rank_no, score, components_json, algorithm_version FROM tr_rank_history '
                  'WHERE snapshot_id=:b_s AND rank_type=:b_r ORDER BY rank_no', {'b_s': last['snapshot_id'], 'b_r': rank_type},
                  'tr_rank_history')
    return last['calculated_at'], rows


def term_status(t, term, now):
    parts = _json(term['discovery_parts_json']) or {}
    simple = parts.get('simple') or {}
    ev = t.rows("SELECT e.source_code, e.signal_key, e.cluster_id, e.observed_at, e.status, d.promo FROM tr_evidence e "
                "LEFT JOIN tr_documents d ON d.doc_id=e.doc_id WHERE e.term_id=:b_t", {'b_t': term['term_id']})
    by_src = defaultdict(lambda: {'keys_7d': set(), 'keys_30d': set(), 'clusters_7d': set(), 'first': None, 'last': None, 'promo': 0})
    first = None
    for r in ev:
        at = _aware(r['observed_at'])
        s = by_src[r['source_code']]
        s['first'] = at if s['first'] is None or at < s['first'] else s['first']
        s['last'] = at if s['last'] is None or at > s['last'] else s['last']
        if first is None or at < first[0]:
            first = (at, r['source_code'])
        if r['promo']:
            s['promo'] += 1
            continue
        if r['status'] != 'ACTIVE':
            continue
        if at >= now - timedelta(days=30):
            s['keys_30d'].add(r['signal_key'])
        if at >= now - timedelta(days=7):
            s['keys_7d'].add(r['signal_key'])
            s['clusters_7d'].add(r['cluster_id'] or r['signal_key'])
    sources = {k: {'mentions_7d': len(v['keys_7d']), 'mentions_30d': len(v['keys_30d']), 'clusters_7d': len(v['clusters_7d']),
                   'first': iso(v['first']), 'last': iso(v['last']), 'promo_rows': v['promo']} for k, v in sorted(by_src.items())}
    return {'term_id': term['term_id'], 'surface': term['surface_form'], 'normalized': term['normalized_form'], 'state': term['state'],
            'state_changed_at': iso(term['state_changed_at']), 'term_class': term['term_class'], 'rule_confidence': term['food_confidence'],
            'first_seen_at': iso(term['first_seen_at']), 'last_seen_at': iso(term['last_seen_at']), 'food_id': term['food_id'],
            'alias_of_food_id': term['alias_of_food_id'], 'provisional_since': iso(term['provisional_since']),
            'llm_internal': {'entity_type': term['llm_entity_type'], 'food_confidence': term['llm_food_confidence'],
                             'trend_context': term['trend_context']},
            'simple': simple, 'early_discovery_score': parts.get('early_discovery_score'), 'filter': parts.get('filter'),
            'generic': parts.get('generic'), 'lexicon': parts.get('lexicon'),
            'sources': sources, 'first_source': first[1] if first else None,
            'press_papers_7d': sorted(k for k, v in sources.items() if k.startswith('press_') and v['mentions_7d'])}


def run(t, now, cases):
    out = {'generated_at': now.isoformat(), 'lists': {}, 'candidates': [], 'cases': {}, 'tiers': {}}
    for rank_type in TYPES:
        at, rows = latest(t, rank_type)
        out['lists'][rank_type] = {'calculated_at': iso(at), 'n': len(rows), 'subjects': dict(Counter(r['subject_kind'] for r in rows)),
                                   'version': rows[0]['algorithm_version'] if rows else None}
        if rank_type == 'new_candidates':
            for r in rows:
                term = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': r['subject_id']}, 'tr_terms')
                st = term_status(t, term, now) if term else {}
                out['candidates'].append(dict(rank=r['rank_no'], name=r['subject_name'], score=r['score'],
                                              components=_json(r['components_json']), **st))
    for norm in cases:
        rows = t.rows('SELECT * FROM tr_terms WHERE normalized_form=:b_n', {'b_n': norm}, 'tr_terms')
        out['cases'][norm] = [term_status(t, term, now) for term in rows]
    tiers, types = Counter(), Counter()
    for r in t.rows('SELECT discovery_parts_json FROM tr_terms WHERE discovery_parts_json IS NOT NULL', table='tr_terms'):
        simple = (_json(r['discovery_parts_json']) or {}).get('simple') or {}
        if simple.get('version'):
            tiers[simple.get('tier')] += 1
            if simple.get('tier') == 'RANK':
                types[simple.get('type')] += 1
    out['tiers'] = {'by_tier': dict(tiers), 'rank_by_type': dict(types)}
    return out


def main():
    out_path = sys.argv[1]
    cases = json.load(open('/io/cases.json', encoding='utf-8')) if os.path.exists('/io/cases.json') else []
    repo = select('oracle-production', dict(os.environ))
    with repo.db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        now = datetime.now(timezone.utc)
        out = run(Tx(cur, 'oracle'), now, cases)
    repo.db.close()
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({'written': out_path, 'candidates': len(out['candidates']), 'cases': {k: len(v) for k, v in out['cases'].items()},
                      'tiers': out['tiers']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
