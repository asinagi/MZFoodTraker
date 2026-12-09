"""Read-only export for the semantic refinement round (2026-12-09): everything the rule judge, simple-v1 and the semantic
refinement read about every name with evidence in the last 31 days, at one time point (now), so the methods can be run and
labelled offline on the same production data.

Runs in a one-off app container like simple_eval_prod.py (approval file, ONE `SET TRANSACTION READ ONLY` transaction,
SELECT only). Nothing is written to the database and nothing is sent anywhere; no LLM is called.

What it holds (the output stays in the server audit folder and the PC's git-ignored data/eval, and is deleted there once the
round's evaluation is done):
  terms      every tr_terms row with ACTIVE evidence in 31 days (stored state, class, LLM fields, override)
  evidence   those evidence rows with their document's feed, status, promo flag and context features
  docs       press and Google Trends documents of that evidence: source, feed, outlet, title (local labelling only: a press
             title never goes to an LLM, see source_policy.LLM_TRANSFER) -- Instagram rows have no document and no caption
  gt_items   Google Trends RSS items of 31 days: keyword, day and the news titles under it (links a keyword to its news)
  view       approved names and aliases, rejected names, the lexicon category of every exported name
  coverage   the reads simple-v1's momentum windows use (DiscoveryEngine._coverage over 15 days)
  judgements the latest valid LLM judgement per term (food-llm-v3; internal path only)
  ledger     DISCOVERY / PROBE_* events and admin term decisions of 31 days (forward measurement, 2026-12-09)
  probes     every tr_probes row (round 4: the candidates really searched, their path and own observation); null before v2
"""
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, '/io/code')   # the evaluated tree first
sys.path.insert(1, '/app')
sys.path.insert(2, os.path.dirname(os.path.abspath(__file__)))

from food_trends.discovery_engine import CoreView, DiscoveryEngine, _aware, _json  # noqa: E402
from food_trends.runtime_storage import select  # noqa: E402
from food_trends.term_extract import Extractor, flat  # noqa: E402
from food_trends.trend_settings import TrendSettings  # noqa: E402
from food_trends.trend_store import Tx, digest  # noqa: E402

from candidate_dossier_prod import ReadOnlyStore, iso  # noqa: E402

DAYS = 31


def chunks(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def export(store, t, now):
    t0 = time.time()
    settings = TrendSettings(store).load()
    view = CoreView(store)
    horizon = now - timedelta(days=DAYS)
    rows = t.rows("SELECT e.evidence_id, e.term_id, e.source_code, e.evidence_kind, e.doc_id, e.cluster_id, e.signal_key, e.observed_at, "
                  "e.collected_at, e.outlet, e.context_json, d.promo, d.status doc_status, d.feed_code FROM tr_evidence e "
                  "LEFT JOIN tr_documents d ON d.doc_id=e.doc_id WHERE e.status='ACTIVE' AND e.observed_at>=:b_h", {'b_h': horizon})
    evidence = []
    term_ids, doc_ids = set(), set()
    for r in rows:
        evidence.append({'term_id': r['term_id'], 'source': r['source_code'], 'kind': r['evidence_kind'], 'doc_id': r['doc_id'],
                         'cluster_id': r['cluster_id'], 'signal_key': r['signal_key'], 'observed_at': iso(_aware(r['observed_at'])),
                         'collected_at': iso(_aware(r['collected_at'])), 'outlet': r['outlet'], 'ctx': _json(r['context_json']),
                         'promo': int(r['promo'] or 0), 'doc_status': r['doc_status'], 'feed': r['feed_code']})
        term_ids.add(r['term_id'])
        if r['doc_id']:
            doc_ids.add(r['doc_id'])
    del rows
    terms = {}
    for ids in chunks(term_ids):
        binds = {'b_%d' % n: v for n, v in enumerate(ids)}
        for r in t.rows('SELECT * FROM tr_terms WHERE term_id IN (%s)' % ','.join(':' + k for k in binds), binds, 'tr_terms'):
            parts = _json(r.get('discovery_parts_json')) or {}
            terms[r['term_id']] = {k: iso(r[k]) if hasattr(r[k], 'isoformat') else r[k] for k in (
                'term_id', 'normalized_form', 'surface_form', 'first_seen_at', 'last_seen_at', 'term_class', 'food_confidence', 'state',
                'state_changed_at', 'food_id', 'candidate_id', 'alias_of_food_id', 'llm_entity_type', 'llm_food_confidence', 'canonical_name',
                'trend_context', 'provisional_since', 'revision', 'llm_judgement_id')}
            terms[r['term_id']]['override_json'] = _json(r.get('override_json')) or None
            terms[r['term_id']]['stored'] = {'simple': parts.get('simple'), 'filter': parts.get('filter'), 'generic': parts.get('generic'),
                                             'lexicon': parts.get('lexicon')}
    docs = {}
    for ids in chunks(doc_ids):
        binds = {'b_%d' % n: v for n, v in enumerate(ids)}
        for r in t.rows('SELECT doc_id, source_code, feed_code, title, cluster_id, outlet, published_at, collected_at, status, promo '
                        'FROM tr_documents WHERE doc_id IN (%s)' % ','.join(':' + k for k in binds), binds, 'tr_documents'):
            docs[r['doc_id']] = {'source': r['source_code'], 'feed': r['feed_code'], 'title': r['title'], 'cluster_id': r['cluster_id'],
                                 'outlet': r['outlet'], 'published_at': iso(_aware(r['published_at'])),
                                 'collected_at': iso(_aware(r['collected_at'])), 'status': r['status'], 'promo': int(r['promo'] or 0)}
    gt_items = []
    for r in t.rows("SELECT c.item_key, c.content_json, c.captured_at, s.published_at FROM source_contents c JOIN source_items s "
                    "ON s.item_key=c.item_key WHERE c.source_code='google_trends_rss' AND c.captured_at>=:b_c", {'b_c': horizon}):
        body = _json(r['content_json'])
        published = _aware(r['published_at']) or _aware(r['captured_at'])
        keyword = (body.get('keyword') or body.get('title') or '').strip()
        if not keyword:
            continue
        day = published.astimezone(timezone(timedelta(hours=9))).date().isoformat()
        gt_items.append({'keyword': keyword, 'day': day, 'kw_doc_id': digest('google_trends_rss', 'kw:' + flat(keyword) + ':' + day),
                         'news': [n.get('title') for n in body.get('news') or [] if n.get('title')],
                         'published_at': iso(published)})
    # the discovery ledger and the probe plan (trend_ranking.ledger, candidate_probe; 2026-12-09) and the admin's term
    # decisions (manual interventions), for the forward measurement
    ledger = []
    for r in t.rows("SELECT subject_id, action, actor_ref, reason, occurred_at, from_state, to_state, details_json FROM tr_events "
                    "WHERE subject_kind='TERM' AND occurred_at>=:b_c AND (action IN ('DISCOVERY','PROBE_SELECTED','PROBE_RELEASED') "
                    "OR action IN ('MANUAL_APPROVE','MANUAL_REJECT','OVERRIDE','REQUEUE','UNDO_MERGE','REVOKE_REQUESTED'))",
                    {'b_c': horizon}, 'tr_events'):
        auto = r['action'] in ('DISCOVERY', 'PROBE_SELECTED', 'PROBE_RELEASED')
        ledger.append({'term_id': r['subject_id'], 'action': r['action'], 'actor': r['actor_ref'] if auto else 'admin',
                       'reason': r['reason'] if auto else None, 'at': iso(_aware(r['occurred_at'])), 'to_state': r['to_state'],
                       'details': _json(r['details_json']) if auto else None})
    # the candidate probes (round 4, LIVE since 2026-12-09): what was searched, from which path, and its own observation
    probes = []
    try:
        for r in t.rows('SELECT probe_id, term_id, tag, status, selected_at, released_at, release_reason, found_path, reason_json, stats_json '
                        'FROM tr_probes ORDER BY selected_at', table='tr_probes'):
            probes.append({'probe_id': r['probe_id'], 'term_id': r['term_id'], 'tag': r['tag'], 'status': r['status'],
                           'selected_at': iso(_aware(r['selected_at'])), 'released_at': iso(_aware(r['released_at'])) if r['released_at'] else None,
                           'release_reason': r['release_reason'], 'found_path': r['found_path'], 'reason': _json(r['reason_json']),
                           'stats': _json(r['stats_json'])})
    except Exception:   # trend schema before v2: no probe table
        probes = None
    judgements = {}
    for r in t.rows('SELECT term_id, created_at, prompt_version, decision, entity_type, food_confidence, canonical_name, aliases_json, '
                    'trend_context, existing_food_id, reason FROM tr_llm_judgements WHERE valid=1 ORDER BY created_at', table='tr_llm_judgements'):
        if r['term_id'] in terms:
            judgements[r['term_id']] = {'at': iso(_aware(r['created_at'])), 'prompt_version': r['prompt_version'], 'decision': r['decision'],
                                        'entity_type': r['entity_type'], 'food_confidence': r['food_confidence'],
                                        'canonical_name': r['canonical_name'], 'aliases': _json(r['aliases_json']) or [],
                                        'trend_context': r['trend_context'], 'existing_food_id': r['existing_food_id']}
    engine = DiscoveryEngine(store, Extractor([], use_kiwi=False), settings=TrendSettings(store))
    coverage = engine._coverage(now, days=15)
    cov = {src: [[iso(a), bool(g)] for a, g in runs] for src, runs in coverage.items() if src != 'instagram_by_food'}
    cov['instagram_by_food'] = {f: [[iso(a), bool(g)] for a, g in runs] for f, runs in coverage.get('instagram_by_food', {}).items()}
    names = {x['normalized_form'] for x in terms.values()}
    lexicon = {k: v for k, v in view.lexicon.items() if k in names}
    out_view = {'known': view.known, 'names': view.names, 'rejected': sorted(view.rejected), 'lexicon': lexicon,
                'candidate_status': {k: sorted({r['status'] for r in rows_}) for k, rows_ in view.candidates.items() if k in names}}
    return {'read_only': True, 'generated_at': now.isoformat(), 'days': DAYS, 'settings': settings, 'terms': terms, 'evidence': evidence,
            'docs': docs, 'gt_items': gt_items, 'judgements': judgements, 'coverage': cov, 'view': out_view, 'ledger': ledger, 'probes': probes,
            'meta': {'evidence_rows': len(evidence), 'terms': len(terms), 'docs': len(docs), 'gt_items': len(gt_items),
                     'seconds': round(time.time() - t0, 1)}}


def main():
    out_path = sys.argv[1]
    repo = select('oracle-production', dict(os.environ))
    with repo.db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        now = datetime.now(timezone.utc)
        out = export(ReadOnlyStore(cur, now), Tx(cur, 'oracle'), now)
    repo.db.close()
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, default=str)
    print(json.dumps({'written': out_path, 'meta': out['meta']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
