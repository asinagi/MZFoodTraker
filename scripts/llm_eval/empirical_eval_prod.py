"""Read-only feature export for the empirical evaluation (2026-12-08 final validation round, request §4-§8).

Runs in a one-off app container exactly like candidate_dossier_prod.py (approval file, ONE `SET TRANSACTION READ ONLY`
transaction, SELECT only); the evaluated tree's food_trends package is mounted at /io/code and imported first. Nothing is
written to the database and nothing is sent anywhere.

Input  /io/names.json   optional [{name, variants, canonical}] of the labelled evaluation names (no labels needed here)
Output /io/out.json     (server audit folder and the PC's git-ignored data/eval only: production candidate names, never in git)
  terms      one row per term with evidence or an LLM judgement: rule verdict with and without the public lexicon, both
             filters (STRICT = the rule before the 12-07 round, HIGH_RECALL), queue priority, mention counts per window (for
             the simple baselines), early v1 / v2 with parts, momentum, long-term score with parts, the three tracks, the
             current LLM judgement, state timestamps (first LLM_PENDING, first PROVISIONAL_TRACKING), every real approval
             gate (pipeline.gates, the same function production uses) and the two experimental gate sets
  names      for each evaluation name: the matching terms, the sources whose stored titles contain it (matched here, so
             titles never leave the server), Instagram co-tag presence, the first stored document that names it
  payloads   the exact LLM input production would build now (llm_judge.build_inputs: transfer policy applied, no titles of
             press sources) for evaluation names with a term, for the isolated LLM run
  lists      the latest public ranking snapshot per list type
  queue      the LLM queue order now (same eligibility as the worker)
"""
import json
import os
import sys
import types
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, '/io/code')   # the evaluated tree first
sys.path.insert(1, '/app')
sys.path.insert(2, os.path.dirname(os.path.abspath(__file__)))

from food_trends import candidate_filter, food_judge, llm_judge  # noqa: E402
from food_trends.discovery_engine import FOODISH, CoreView, DiscoveryEngine, term_info  # noqa: E402
from food_trends.llm_client import LlmConfig  # noqa: E402
from food_trends.runtime_storage import select  # noqa: E402
from food_trends.term_extract import Extractor, flat  # noqa: E402
from food_trends.trend_pipeline import TrendPipeline, term_metrics  # noqa: E402
from food_trends.trend_scoring import discovery_score, early_discovery, early_discovery_v2, short_momentum  # noqa: E402
from food_trends.trend_settings import TrendSettings  # noqa: E402
from food_trends.trend_store import Tx  # noqa: E402
from food_trends.trend_tracks import no_search_gates  # noqa: E402

from candidate_dossier_prod import ReadOnlyStore, iso, search_context  # noqa: E402

KST = timezone(timedelta(hours=9))
INSTAGRAM = 'instagram_cotag'


def r1(v):
    return round(v, 1) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def window_counts(events, now):
    """Independent non-promotional mentions (clusters / signals) per window, all sources and per source family."""
    out = Counter()
    fam = Counter()
    for source, at, key, promo in events:
        if promo or source == 'foodsafety_reports':
            continue
        h = (now - at).total_seconds() / 3600
        family = 'instagram' if source == INSTAGRAM else 'gt' if source.startswith('google_trends') else 'press'
        for label, lo, hi in (('24h', 0, 24), ('72h', 0, 72), ('prev72h', 72, 144), ('7d', 0, 168), ('prev23d', 168, 720), ('all', 0, 10 ** 6)):
            if lo <= h < hi:
                out[label] += 1
                fam['%s_%s' % (family, label)] += 1
    return dict(out), dict(fam)


def main():
    out_path = sys.argv[1]
    repo = select('oracle-production', dict(os.environ))
    names = json.load(open('/io/names.json', encoding='utf-8')) if os.path.exists('/io/names.json') else []
    with repo.db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        now = datetime.now(timezone.utc)
        out = export(ReadOnlyStore(cur, now), Tx(cur, 'oracle'), now, names, dict(os.environ))
    repo.db.close()
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, default=str)
    print(json.dumps({'written': out_path, 'terms': len(out['terms']), 'names': len(out['names']), 'payloads': len(out['payloads']),
                      'errors': {k: len(v) for k, v in out['errors'].items()}}, ensure_ascii=False))


def export(store, t, now, names, env):
    out = {'read_only': True, 'generated_at': now.isoformat(), 'errors': defaultdict(list)}
    settings = TrendSettings(store).load()
    engine = DiscoveryEngine(store, Extractor([]), environ=env, settings=TrendSettings(store))
    pipeline = TrendPipeline(store, engine, client=types.SimpleNamespace(config=LlmConfig(env)), environ=env, settings=TrendSettings(store))
    view = CoreView(store)
    nolex_view = types.SimpleNamespace(**{k: getattr(view, k) for k in ('known', 'rejected', 'names') if hasattr(view, k)})
    nolex_view.lexicon = {}
    observed, coverage, aggregates = engine._observed(now), engine._coverage(now), engine.aggregate(now)
    search = search_context(t)
    out['meta'] = {'settings': {k: settings[k] for k in ('early_weights', 'discovery_weights', 'auto_approval_gates', 'early_gates', 'no_search_gates',
                                                         'llm_queue', 'llm', 'watchlist', 'rank_entry') if k in settings},
                   'observed_days': {k: len(v) for k, v in observed.items() if isinstance(v, dict)},
                   'search_context': {k: (len(v) if isinstance(v, (set, list)) else v) for k, v in search.items()},
                   'known_foods': len(set(view.known.values())), 'lexicon_forms': len(view.lexicon)}
    terms = t.rows('SELECT * FROM tr_terms', table='tr_terms')
    by_norm = {r['normalized_form']: r for r in terms}
    judgements = {}
    for j in t.rows('SELECT judgement_id, term_id, model, created_at, valid, decision, entity_type, is_food, food_confidence, canonical_name, '
                    'category, trend_context, trend_context_confidence, advertisement_risk FROM tr_llm_judgements', table='tr_llm_judgements'):
        judgements[j['judgement_id']] = j
    first_event = defaultdict(dict)
    for e in t.rows("SELECT subject_id, occurred_at, to_state FROM tr_events WHERE subject_kind='TERM' AND action='STATE' "
                    "AND to_state IN ('LLM_PENDING','PROVISIONAL_TRACKING','WATCHLIST','PENDING_APPROVAL','REJECTED') ORDER BY occurred_at", table='tr_events'):
        first_event[e['subject_id']].setdefault(e['to_state'], e['occurred_at'])
    decisions = defaultdict(list)
    for d in t.rows('SELECT term_id, decided_at, stage, outcome, status FROM tr_decisions ORDER BY decided_at', table='tr_decisions'):
        decisions[d['term_id']].append({k: iso(d[k]) for k in ('decided_at', 'stage', 'outcome', 'status')})
    first_ev = {r['term_id']: r for r in t.rows('SELECT term_id, MIN(observed_at) first_obs, MIN(collected_at) first_col FROM tr_evidence GROUP BY term_id')}

    rows = []
    for term in terms:
        a = aggregates.get(term['term_id'])
        j = judgements.get(term['llm_judgement_id']) if term['llm_judgement_id'] else None
        if not a and not j:
            continue
        try:
            info = term_info(term, a, engine.extractor)
            verdict = food_judge.judge(info, view.known, view.rejected, view.lexicon)
            filt = candidate_filter.prefilter(term, info, verdict, view, settings)
            v_nl = food_judge.judge(info, view.known, view.rejected, {})
            f_nl = candidate_filter.prefilter(term, info, v_nl, nolex_view, settings)
        except Exception as exc:
            out['errors']['judge'].append('%s: %s' % (type(exc).__name__, str(exc)[:160]))
            continue
        row = {'id': term['term_id'], 'norm': term['normalized_form'], 'surface': term['surface_form'], 'state': term['state'],
               'state_changed_at': iso(term['state_changed_at']), 'first_seen_at': iso(term['first_seen_at']), 'last_seen_at': iso(term['last_seen_at']),
               'first_evidence_observed_at': iso((first_ev.get(term['term_id']) or {}).get('first_obs')),
               'first_evidence_collected_at': iso((first_ev.get(term['term_id']) or {}).get('first_col')),
               'food_id': term['food_id'], 'alias_of_food_id': term['alias_of_food_id'], 'merged_into': term['merged_into'],
               'evidence_confidence': term['evidence_confidence'],
               'rule': {'class': verdict['term_class'], 'conf': verdict['food_confidence'], 'generic': bool(verdict.get('generic')),
                        'lexicon': view.lexicon.get(term['normalized_form']),
                        'lexicon_reason': any('사전 일치' in r for r in verdict.get('reasons') or ())},
               'rule_nolex': {'class': v_nl['term_class'], 'conf': v_nl['food_confidence'], 'generic': bool(v_nl.get('generic'))},
               'filter': {k: filt.get(k) for k in ('high_recall', 'noise', 'strict', 'sendable', 'general_only', 'food_signal')},
               'filter_nolex': {k: f_nl.get(k) for k in ('high_recall', 'noise', 'strict')},
               'info': {'sources': sorted(info.get('sources') or ()), 'docs': info.get('docs'), 'promo_docs': info.get('promo_docs'),
                        'clusters': info.get('clusters'), 'quoted_docs': info.get('quoted_docs'), 'proper_noun': bool(info.get('proper_noun')),
                        'rare_word': bool(info.get('rare_word')), 'head': info.get('head'), 'contexts': info.get('contexts') or {}},
               'events': len(a['events']) if a else 0, 'found_by': len(a.get('found_by') or ()) if a else 0,
               'llm': j and {'valid': j['valid'], 'is_food': j['is_food'], 'entity_type': j['entity_type'], 'food_conf': j['food_confidence'],
                             'trend_context': j['trend_context'], 'trend_conf': j['trend_context_confidence'], 'ad_risk': j['advertisement_risk'],
                             'decision': j['decision'], 'category': j['category'], 'model': j['model'], 'at': iso(j['created_at'])},
               'times': {k: iso(v) for k, v in first_event.get(term['term_id'], {}).items()},
               'provisional_since': iso(term['provisional_since']), 'decisions': decisions.get(term['term_id'], [])}
        if a:
            row['windows'], row['windows_by_family'] = window_counts(a['events'], now)
            m = term_metrics(a, now)
            row['metrics'] = {k: m.get(k) for k in ('mentions_24h', 'mentions_72h', 'mentions_7d', 'sources_7d', 'outlets_7d', 'independent_docs',
                                                    'evidence_days', 'diffusion')}
            source_events = Counter(src for src, at, key, promo in a['events'] if not promo)
            row['source_share_max'] = r1(max(source_events.values()) / sum(source_events.values())) if source_events else None
            row['promo_events'] = sum(1 for e in a['events'] if e[3])
        parts, score = {}, None
        if a and verdict['term_class'] in FOODISH:
            try:
                score, parts = discovery_score(info, verdict, a, observed, term, now, settings)
                early, ep = early_discovery(info, verdict, a, term, now, settings)
                mom, mp = short_momentum(a, coverage, observed, now, settings)
                v2, v2p = early_discovery_v2(info, verdict, a, term, now, settings, observed)
                early_nl, ep_nl = early_discovery(info, v_nl, a, term, now, settings) if v_nl['term_class'] in FOODISH else (None, {})
                tracks = engine._tracks(term, a, dict(parts, early_discovery_score=early, short_term_momentum=mom), now, settings, search)
                row['long'] = {'score': score, **{k: r1(parts.get(k)) for k in ('food', 'growth', 'evidence', 'recency', 'novelty')},
                               'growth_source': parts.get('growth_source'), 'incomplete': parts.get('incomplete')}
                row['early'] = {'score': early, **{k: r1(ep.get(k)) for k in ('food', 'burst', 'spread', 'newness', 'context', 'docs_24h', 'docs_72h', 'docs_7d')},
                                'missing': ep.get('missing')}
                row['early_nolex'] = {'score': early_nl, 'newness': r1(ep_nl.get('newness')), 'food': r1(ep_nl.get('food'))}
                row['early_v2'] = {'score': v2, **{k: r1(v2p.get(k)) for k in ('newness', 'context', 'credibility')}}
                row['momentum'] = {'score': mom, 'basis': mp.get('basis'), 'missing': mp.get('missing'),
                                   'windows': {k: {kk: v.get(kk) for kk in ('value', 'recent', 'previous', 'reason')} for k, v in (mp.get('windows') or {}).items()}}
                keep = {'search': ('available', 'reason', 'recent_interest', 'short_growth', 'long_growth', 'persistence'),
                        'mentions': ('available', 'reason', 'docs_7d', 'docs_31d', 'new_evidence_days_7d', 'repeated_headline_share', 'top_source',
                                     'top_source_share', 'outlets_7d', 'promo_mentions'),
                        'market': ('available', 'reason', 'reports', 'makers', 'report_days', 'first_report_day')}
                row['tracks'] = {k: {kk: r1((tracks or {}).get(k, {}).get(kk)) for kk in fields if kk in ((tracks or {}).get(k) or {})}
                                 for k, fields in keep.items()}
                parts = dict(parts, early_discovery_score=early, early=ep, short_term_momentum=mom, momentum=mp)
            except Exception as exc:
                out['errors']['score'].append('%s: %s' % (type(exc).__name__, str(exc)[:160]))
        row['priority'] = candidate_filter.queue_priority(info, verdict, (row.get('early') or {}).get('score'), filt)
        row['priority_nolex'] = candidate_filter.queue_priority(info, v_nl, (row.get('early_nolex') or {}).get('score'), f_nl)
        if a and verdict['term_class'] in FOODISH:
            try:
                term2 = dict(term, discovery_parts_json=dict(term['discovery_parts_json'] or {}, **parts), discovery_score=score)
                checks, metrics = pipeline.gates(term2, a, now, settings, view)
                row['gates'] = {k: v['passed'] for k, v in checks.items()}
                row['gate_values'] = {k: (v['value'] if not isinstance(v['value'], (list, dict)) else str(v['value'])[:60]) for k, v in checks.items()}
                if term['llm_judgement_id'] or term['override_json']:
                    es = pipeline.early_gates(term2, checks, metrics, settings)
                    ns = no_search_gates(term2, checks, settings)
                    row['experimental'] = {'early_passed': es['passed'], 'early_failed': es['failed'], 'no_search_passed': ns['passed'],
                                           'no_search_failed': ns['failed']}
            except Exception as exc:
                out['errors']['gates'].append('%s: %s' % (type(exc).__name__, str(exc)[:160]))
        rows.append(row)
    out['terms'] = rows

    # ------------------------------------------------------------ the LLM queue as the worker orders it now
    q = settings['llm_queue']
    eligible = [r for r in rows if (r['state'] in ('NLP_FILTERED', 'DISCOVERED', 'VALIDATING', 'REACTIVATED')
                                    or (r['state'] == 'WATCHLIST' and not r['llm']))
                and r['rule']['class'] in FOODISH and r['filter'].get('high_recall') and r['filter'].get('sendable')
                and r['priority'] is not None and r['priority'] >= q['min_priority']
                and ((r['info'].get('clusters') or 0) >= settings['llm']['min_clusters'] or r['priority'] >= q['single_doc_priority'])]
    eligible.sort(key=lambda r: r['last_seen_at'] or '', reverse=True)     # ties: the most recently seen first
    eligible.sort(key=lambda r: -(r['priority'] or -1))                    # stable: priority first, as the worker orders
    out['queue'] = [{'id': r['id'], 'rank': i + 1, 'priority': r['priority']} for i, r in enumerate(eligible)]

    # ------------------------------------------------------------ evaluation names: matching terms and source presence
    docs = t.rows('SELECT doc_id, source_code, title, published_at, collected_at, promo FROM tr_documents WHERE title IS NOT NULL', table='tr_documents')
    doc_norm = [(flat(d['title']), d['source_code'], d['published_at'] or d['collected_at'], d['collected_at'], d['promo']) for d in docs]
    tags = {r['normalized_form'] for r in t.rows("SELECT DISTINCT m.normalized_form FROM tr_evidence e JOIN tr_terms m ON m.term_id=e.term_id "
                                                  "WHERE e.source_code='instagram_cotag'")}
    out['doc_stats'] = {'titled_docs': len(docs), 'by_source': dict(Counter(d['source_code'] for d in docs)),
                        'oldest_titled': iso(min((d['collected_at'] for d in docs), default=None))}
    res = {}
    wanted_terms = set()
    for item in names:
        keys = sorted({flat(x) for x in [item.get('name'), item.get('canonical')] + list(item.get('variants') or []) if x and flat(x)})
        exact = sorted({by_norm[k]['term_id'] for k in keys if k in by_norm})
        hits = [(src, pub, col, promo) for tn, src, pub, col, promo in doc_norm if any(k and k in tn for k in keys)]
        first = min(hits, key=lambda h: h[2]) if hits else None
        res[item['name']] = {'keys': keys, 'terms': exact,
                             'title_sources': dict(Counter(h[0] for h in hits)), 'title_nonpromo': sum(1 for h in hits if not h[3]),
                             'first_title_doc': first and {'source': first[0], 'published_at': iso(first[1]), 'collected_at': iso(first[2])},
                             'instagram_tag': any(k in tg for k in keys for tg in tags),
                             'instagram_exact': any(k in tags for k in keys),
                             'longer_terms': sorted({r['norm'] for r in rows for k in keys if len(k) >= 2 and k in r['norm'] and r['norm'] != k})[:8]}
        wanted_terms.update(exact)
    out['names'] = res

    # ------------------------------------------------------------ the exact LLM inputs production would build now (eval names only)
    payloads = {}
    as_of = now.astimezone(KST).date()
    term_by_id = {x['term_id']: x for x in terms}
    want = [term_by_id[tid] for tid in sorted(wanted_terms) if tid in term_by_id]
    for chunk in [want[i:i + 50] for i in range(0, len(want), 50)]:
        try:
            built = llm_judge.build_inputs(store, view, chunk, settings, env)
        except Exception as exc:
            out['errors']['payloads'].append('%s: %s' % (type(exc).__name__, str(exc)[:160]))
            continue
        for term, (ci, reason) in zip(chunk, built):
            if ci is None:
                payloads[term['term_id']] = {'reason': reason}
            else:
                payloads[term['term_id']] = {'surface': term['surface_form'], 'payload': ci.payload(as_of),
                                             'items': ci.items, 'existing': ci.existing, 'lexicon_match': ci.lexicon_match}
    out['payloads'] = payloads

    # ------------------------------------------------------------ the latest public list snapshots
    lists = {}
    for rt in ('popular', 'rising', 'trend', 'sustained', 'resurgent', 'market', 'new_candidates', 'early_candidates'):
        last = t.one('SELECT snapshot_id, calculated_at FROM tr_rank_history WHERE rank_type=:b_r ORDER BY calculated_at DESC' + t.limit(1), {'b_r': rt})
        if not last:
            lists[rt] = {'items': []}
            continue
        items = t.rows('SELECT rank_no, subject_kind, subject_id, subject_name, score, verified FROM tr_rank_history WHERE snapshot_id=:b_s AND rank_type=:b_r '
                       'ORDER BY rank_no', {'b_s': last['snapshot_id'], 'b_r': rt})
        lists[rt] = {'calculated_at': iso(last['calculated_at']), 'items': [{k: r[k] for k in ('rank_no', 'subject_kind', 'subject_id', 'subject_name', 'score', 'verified')}
                                                                             for r in items]}
    out['lists'] = lists
    out['errors'] = {k: v[:20] for k, v in out['errors'].items()}
    return out


if __name__ == '__main__':
    main()
