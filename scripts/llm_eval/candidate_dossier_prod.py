"""Read-only production dossiers of real candidates, 9-stage recall and queue / provisional health (2026-12-08 backend round,
request §4 §5 §8 §10 §11).

Runs in a one-off app container exactly like stage_recall_prod.py (approval file, ONE `SET TRANSACTION READ ONLY`
transaction, SELECT only); the evaluated branch's food_trends package is mounted at /io/code and imported first, so the
deployed tree and the database are not changed. Inputs in /io/targets.json (git-ignored data/eval, never committed):
  targets      the 2026-12-07 baseline (19 real trend foods)
  new_sample   [{name, label}] recent names from press reports of 2026-11/12; label TREND_FOOD / TREND_PRODUCT / RECIPE_TREND
               are positives, LAUNCH / SEASONAL_GENERIC / BRAND are controls (a control that reaches approval is a false one)
  dossier      names that get a full dossier (every current candidate with an LLM food verdict gets one too)

Output (server audit folder and the PC's git-ignored data/eval only): candidate names and press titles, so never in git.
  dossiers  first sighting and first source, evidence, independent sources, LLM verdicts (food and trend context apart),
            early v1/v2, momentum, long-term, the three tracks, provisional state, every real gate with its value, the two
            experimental gate sets, decisions, the state history and the next re-evaluation
  stages    9-stage recall per group: 1 source has it, 2 Kiwi term, 3 rule filter, 4 LLM queue, 5 LLM food, 6 trend
            context, 7 provisional, 8 quantitative score, 9 approval conditions; the first stage each name missed and why
  health    LLM queue backlog and daily use, judgement validity, provisional churn, overdue reviews, table growth
  scores    early-v1 vs early-v2 discrimination on the labelled names; computable counts of every score and track
"""
import json
import os
import sys
import types
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

sys.path.insert(0, '/io/code')   # the evaluated branch first
sys.path.insert(1, '/app')

from food_trends import candidate_filter, food_judge  # noqa: E402
from food_trends.discovery_engine import FOODISH, CoreView, DiscoveryEngine, term_info  # noqa: E402
from food_trends.llm_client import LlmConfig  # noqa: E402
from food_trends.runtime_storage import select  # noqa: E402
from food_trends.term_extract import Extractor, flat  # noqa: E402
from food_trends.trend_pipeline import TrendPipeline, term_metrics  # noqa: E402
from food_trends.trend_scoring import discovery_score, early_discovery, early_discovery_v2, short_momentum  # noqa: E402
from food_trends.trend_settings import TrendSettings  # noqa: E402
from food_trends.trend_store import Tx  # noqa: E402
from food_trends.trend_tracks import no_search_gates  # noqa: E402

KST = timezone(timedelta(hours=9))
POSITIVE_LABELS = ('TREND_FOOD', 'TREND_PRODUCT', 'RECIPE_TREND')
STAGES = ('1_source', '2_kiwi_term', '3_rule_filter', '4_llm_queue', '5_llm_food', '6_trend_context', '7_provisional',
          '8_quant_score', '9_approval_conditions')


class ReadOnlyStore:
    def __init__(self, cur, now, dialect='oracle'):
        self.cur, self._now, self.dialect = cur, now, dialect
        self.db = types.SimpleNamespace(dialect=dialect)

    @contextmanager
    def tx(self):
        yield Tx(self.cur, self.dialect)

    def now(self):
        return self._now

    def event(self, *a, **k):
        raise RuntimeError('read-only evaluation: no events')


def iso(v):
    return v.isoformat() if hasattr(v, 'isoformat') else v


def main():
    out_path = sys.argv[1]
    repo = select('oracle-production', dict(os.environ))
    spec = json.load(open('/io/targets.json', encoding='utf-8')) if os.path.exists('/io/targets.json') else {}
    with repo.db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        now = datetime.now(timezone.utc)
        out = evaluate(ReadOnlyStore(cur, now), Tx(cur, 'oracle'), now, spec, dict(os.environ))
    repo.db.close()
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({'written': out_path, 'errors': out['errors'], 'stages': {g: v['reached'] for g, v in out['stages'].items()},
                      'health': {k: out['health'].get(k) for k in ('states', 'llm_pending', 'eligible_unjudged')},
                      'dossiers': len(out['dossiers'])}, ensure_ascii=False, default=str))


def search_context(t):
    """trend_tracks' search context through the read-only cursor (GtStore needs a real database object)."""
    try:
        ids = {r['subject_id'] for r in t.rows("SELECT DISTINCT s.subject_id FROM gt_batch_subjects s JOIN gt_batches b ON b.batch_id=s.batch_id "
                                               "WHERE s.subject_kind='TERM' AND b.status='STORED' AND b.kind='TIME_SERIES'")}
        related = t.scalar("SELECT count(*) n FROM gt_batches WHERE status='STORED' AND kind IN ('RELATED_QUERIES','RELATED_TOPICS')") or 0
    except Exception as exc:
        return {'ids': None, 'related': None, 'reason': 'GT_SCHEMA_NOT_READY:%s' % type(exc).__name__}
    return {'ids': ids, 'related': [] if not related else None,
            'reason': None if ids else 'NO_TERM_BATCH:AUTOMATIC_COLLECTION_OFF', 'related_batches': related}


def evaluate(store, t, now, spec, env):
    out = {'read_only': True, 'generated_at': now.isoformat(), 'errors': {}}
    settings = TrendSettings(store).load()
    engine = DiscoveryEngine(store, Extractor([]), environ=env, settings=TrendSettings(store))
    pipeline = TrendPipeline(store, engine, client=types.SimpleNamespace(config=LlmConfig(env)), environ=env, settings=TrendSettings(store))
    view = CoreView(store)
    observed, coverage, aggregates = engine._observed(now), engine._coverage(now), engine.aggregate(now)
    search = search_context(t)
    out['search_context'] = {k: (len(v) if isinstance(v, (set, list)) else v) for k, v in search.items()}
    terms = t.rows('SELECT * FROM tr_terms', table='tr_terms')
    by_norm = {r['normalized_form']: r for r in terms}
    judgements = defaultdict(list)
    for j in t.rows('SELECT judgement_id, term_id, model, created_at, valid, decision, entity_type, is_food, food_confidence, canonical_name, '
                    'category, trend_context, trend_context_confidence, advertisement_risk, reason, superseded_at, errors_json '
                    'FROM tr_llm_judgements ORDER BY created_at', table='tr_llm_judgements'):
        judgements[j['term_id']].append(j)
    events = defaultdict(list)
    for e in t.rows("SELECT subject_id, occurred_at, action, actor_ref, from_state, to_state, reason FROM tr_events WHERE subject_kind='TERM' "
                    "AND action IN ('STATE','EXPERIMENT_EARLY','EXPERIMENT_NO_SEARCH') ORDER BY occurred_at", table='tr_events'):
        events[e['subject_id']].append(e)
    decisions = defaultdict(list)
    for d in t.rows('SELECT term_id, decided_at, stage, outcome, status, actor_ref, error FROM tr_decisions ORDER BY decided_at', table='tr_decisions'):
        decisions[d['term_id']].append(d)

    # ------------------------------------------------------------ recompute every foodish term with the branch code (no write)
    rows = {}
    for term in terms:
        a = aggregates.get(term['term_id'])
        info = term_info(term, a, engine.extractor)
        verdict = food_judge.judge(info, view.known, view.rejected, view.lexicon)
        filt = candidate_filter.prefilter(term, info, verdict, view, settings)
        r = {'term': term, 'a': a, 'info': info, 'verdict': verdict, 'filter': filt, 'score': None, 'parts': {}}
        if a and verdict['term_class'] in FOODISH:
            try:
                score, parts = discovery_score(info, verdict, a, observed, term, now, settings)
                early, early_parts = early_discovery(info, verdict, a, term, now, settings)
                mom, mom_parts = short_momentum(a, coverage, observed, now, settings)
                parts.update(early_discovery_score=early, early=early_parts, short_term_momentum=mom, momentum=mom_parts)
                v2, v2_parts = early_discovery_v2(info, verdict, a, term, now, settings, observed)
                parts['early_v2'] = dict(v2_parts, score=v2)
                parts['tracks'] = engine._tracks(term, a, parts, now, settings, search)
                r.update(score=score, parts=parts)
            except Exception as exc:
                out['errors'].setdefault('score', []).append('%s: %s' % (type(exc).__name__, str(exc)[:160]))
        r['priority'] = candidate_filter.queue_priority(info, verdict, (r['parts'] or {}).get('early_discovery_score'), filt)
        rows[term['term_id']] = r

    def gates_of(r):
        term = dict(r['term'], discovery_parts_json=dict(r['term']['discovery_parts_json'] or {}, **r['parts']), discovery_score=r['score'])
        checks, metrics = pipeline.gates(term, r['a'], now, settings, view)
        return checks, metrics, pipeline.early_gates(term, checks, metrics, settings), no_search_gates(term, checks, settings)

    def current_j(term):
        js = [j for j in judgements.get(term['term_id'], []) if j['judgement_id'] == term['llm_judgement_id']]
        return js[0] if js else None

    # ------------------------------------------------------------ dossiers (request §4)
    names = list(spec.get('dossier') or [])
    names += [n for n in (spec.get('targets') or []) + [x['name'] for x in spec.get('new_sample') or [] if x['label'] in POSITIVE_LABELS]
              if n not in names]
    for term in terms:
        j = current_j(term)
        if j and j['is_food'] and term['state'] in ('PROVISIONAL_TRACKING', 'PENDING_APPROVAL', 'WATCHLIST', 'AUTO_APPROVED') \
                and term['surface_form'] not in names:
            names.append(term['surface_form'])
    titles = {d['doc_id']: d for d in t.rows('SELECT doc_id, title, source_code, outlet, promo, published_at FROM tr_documents', table='tr_documents')}
    q = settings['llm_queue']
    eligible = sorted((r for r in rows.values() if r['term']['state'] in ('NLP_FILTERED', 'DISCOVERED', 'VALIDATING', 'REACTIVATED')
                       or (r['term']['state'] == 'WATCHLIST' and not r['term']['llm_judgement_id'] and not r['term']['override_json'])),
                      key=lambda r: (-(r['priority'] or -1), -(r['term']['last_seen_at'].timestamp() if r['term']['last_seen_at'] else 0)))
    eligible = [r for r in eligible if r['verdict']['term_class'] in FOODISH and r['filter'].get('high_recall') and r['filter'].get('sendable')
                and r['priority'] is not None and r['priority'] >= q['min_priority']
                and (r['info']['clusters'] >= settings['llm']['min_clusters'] or r['priority'] >= q['single_doc_priority'])]
    queue_rank = {r['term']['term_id']: i + 1 for i, r in enumerate(eligible)}
    dossiers = []
    for name in names:
        term = by_norm.get(flat(name))
        if term is None:
            dossiers.append({'name': name, 'term': None})
            continue
        r = rows[term['term_id']]
        ev = t.rows('SELECT source_code, evidence_kind, doc_id, cluster_id, observed_at, outlet, status FROM tr_evidence WHERE term_id=:b_t '
                    'ORDER BY observed_at', {'b_t': term['term_id']}, 'tr_evidence')
        first = ev[0] if ev else None
        try:
            checks, metrics, early_set, ns_set = gates_of(r) if term['llm_judgement_id'] or term['override_json'] else (None, term_metrics(r['a'], now), None, None)
        except Exception as exc:
            checks, metrics, early_set, ns_set = {'error': '%s: %s' % (type(exc).__name__, str(exc)[:160])}, {}, None, None
        j = current_j(term)
        prod_gates = term['gates_json'] or {}
        p = r['parts'] or {}
        dossiers.append({
            'name': name, 'surface': term['surface_form'], 'state': term['state'], 'state_changed_at': iso(term['state_changed_at']),
            'first_seen_at': iso(term['first_seen_at']), 'first_source': first and {'source': first['source_code'], 'kind': first['evidence_kind'],
                                                                                    'at': iso(first['observed_at'])},
            'last_seen_at': iso(term['last_seen_at']), 'queue_rank': queue_rank.get(term['term_id']), 'queue_eligible': len(eligible),
            'evidence_sources': dict(Counter(e['source_code'] for e in ev)),
            'evidence': [{'at': iso(e['observed_at']), 'source': e['source_code'], 'kind': e['evidence_kind'], 'outlet': e['outlet'],
                          'cluster': (e['cluster_id'] or '')[:10], 'status': e['status'],
                          'promo': bool((titles.get(e['doc_id']) or {}).get('promo')), 'title': (titles.get(e['doc_id']) or {}).get('title')} for e in ev][:40],
            'evidence_count': len(ev), 'independent': {k: metrics.get(k) for k in ('independent_docs', 'sources_7d', 'outlets_7d', 'mentions_72h',
                                                                                    'mentions_7d', 'evidence_days', 'diffusion')},
            'rule': {'class': r['verdict']['term_class'], 'food_confidence': r['verdict']['food_confidence'], 'generic': r['verdict'].get('generic'),
                     'lexicon': view.lexicon.get(term['normalized_form']), 'high_recall': r['filter'].get('high_recall'),
                     'sendable': r['filter'].get('sendable'), 'noise': r['filter'].get('noise'), 'queue_priority': r['priority']},
            'llm': j and {'food': {'is_food': bool(j['is_food']), 'entity_type': j['entity_type'], 'food_confidence': j['food_confidence'],
                                   'decision': j['decision'], 'category': j['category'], 'canonical_name': j['canonical_name']},
                          'trend': {'trend_context': j['trend_context'], 'confidence': j['trend_context_confidence'],
                                    'advertisement_risk': j['advertisement_risk']},
                          'model': j['model'], 'at': iso(j['created_at']), 'reason': j['reason']},
            'llm_history': [{'at': iso(x['created_at']), 'valid': x['valid'], 'decision': x['decision'], 'is_food': x['is_food'],
                             'food_confidence': x['food_confidence'], 'trend_context': x['trend_context']} for x in judgements.get(term['term_id'], [])],
            'scores_production': {'discovery_score': term['discovery_score'], 'growth': (term['discovery_parts_json'] or {}).get('growth'),
                                  'early': (term['discovery_parts_json'] or {}).get('early_discovery_score'),
                                  'momentum': (term['discovery_parts_json'] or {}).get('short_term_momentum')},
            'scores_branch': {'long_discovery_score': r['score'], 'long_growth': p.get('growth'), 'growth_source': p.get('growth_source'),
                              'growth_detail': p.get('growth_detail'), 'early_v1': p.get('early_discovery_score'),
                              'early_v1_parts': {k: (p.get('early') or {}).get(k) for k in ('food', 'burst', 'spread', 'newness', 'context', 'docs_72h')},
                              'early_v2': (p.get('early_v2') or {}).get('score'),
                              'early_v2_parts': {k: (p.get('early_v2') or {}).get(k) for k in ('newness', 'context', 'credibility', 'prior_observed_days')},
                              'momentum': p.get('short_term_momentum'), 'momentum_windows': (p.get('momentum') or {}).get('windows'),
                              'search_growth': ((p.get('tracks') or {}).get('search') or {}).get('long_growth')},
            'tracks': p.get('tracks'),
            'provisional': {'since': iso(term['provisional_since']), 'next_review_at': iso(term['next_review_at']),
                            'last_checked_at': prod_gates.get('checked_at'), 'production_failed': prod_gates.get('failed'),
                            'production_mode': prod_gates.get('mode')},
            'gates_branch': checks, 'unmet': [k for k, v in (checks or {}).items() if isinstance(v, dict) and not v.get('passed')],
            'experimental_early': early_set and {'passed': early_set['passed'], 'failed': early_set['failed']},
            'experimental_no_search': ns_set and {'passed': ns_set['passed'], 'failed': ns_set['failed'],
                                                  'values': {k: v['value'] for k, v in ns_set['checks'].items()}},
            'decisions': [{k: iso(d[k]) for k in ('decided_at', 'stage', 'outcome', 'status', 'actor_ref', 'error')} for d in decisions.get(term['term_id'], [])],
            'history': [{'at': iso(e['occurred_at']), 'action': e['action'], 'by': e['actor_ref'], 'from': e['from_state'], 'to': e['to_state'],
                         'reason': e['reason']} for e in events.get(term['term_id'], [])][-25:]})
    out['dossiers'] = dossiers

    # ------------------------------------------------------------ 9-stage recall (request §5)
    doc_norms = [(flat(d['title'] or ''), d['source_code']) for d in titles.values()]
    tags = {r['normalized_form'] for r in t.rows("SELECT DISTINCT m.normalized_form FROM tr_evidence e JOIN tr_terms m ON m.term_id=e.term_id "
                                                  "WHERE e.source_code='instagram_cotag'")}
    groups = {'baseline_19': [(n, 'BASELINE') for n in spec.get('targets') or []],
              'new_sample_positive': [(x['name'], x['label']) for x in spec.get('new_sample') or [] if x['label'] in POSITIVE_LABELS],
              'new_sample_control': [(x['name'], x['label']) for x in spec.get('new_sample') or [] if x['label'] not in POSITIVE_LABELS]}
    stages = {}
    for group, items in groups.items():
        per = []
        for name, label in items:
            k = flat(name)
            src = sorted({s for tn, s in doc_norms if k and k in tn})
            insta = any(k in tg for tg in tags)
            term = by_norm.get(k)
            row = {'name': name, 'label': label, 'sources': src, 'instagram_tag': insta, 'state': term and term['state']}
            reached = {'1_source': bool(src) or insta, '2_kiwi_term': term is not None}
            why = {}
            if term is not None:
                r = rows[term['term_id']]
                j = current_j(term)
                ev = events.get(term['term_id'], [])
                reached['3_rule_filter'] = r['verdict']['term_class'] in FOODISH and bool(r['filter'].get('high_recall'))
                why['3_rule_filter'] = r['filter'].get('noise') or r['verdict']['term_class']
                reached['4_llm_queue'] = bool(term['llm_judgement_id']) or any(e['to_state'] == 'LLM_PENDING' for e in ev)
                why['4_llm_queue'] = 'not_sendable' if not r['filter'].get('sendable') else 'priority %s' % r['priority']
                reached['5_llm_food'] = bool(j and j['is_food'] and (j['food_confidence'] or 0) >= settings['auto_approval_gates']['min_llm_food_confidence'])
                why['5_llm_food'] = j and '%s/%s/%s' % (j['entity_type'], j['food_confidence'], j['decision'])
                reached['6_trend_context'] = bool(j and j['trend_context'] == 'POSITIVE')
                why['6_trend_context'] = j and '%s/%s' % (j['trend_context'], j['trend_context_confidence'])
                reached['7_provisional'] = any(e['to_state'] == 'PROVISIONAL_TRACKING' for e in ev) or term['state'] in (
                    'PROVISIONAL_TRACKING', 'PENDING_APPROVAL', 'AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING')
                why['7_provisional'] = term['state']
                reached['8_quant_score'] = r['score'] is not None
                why['8_quant_score'] = ((r['parts'] or {}).get('incomplete') or ['no foodish evidence'])
                row.update(early_v1=(r['parts'] or {}).get('early_discovery_score'), early_v2=((r['parts'] or {}).get('early_v2') or {}).get('score'),
                           momentum=(r['parts'] or {}).get('short_term_momentum'), long=r['score'])
                if term['llm_judgement_id'] or term['override_json']:
                    checks, metrics, early_set, ns_set = gates_of(r)
                    failed = [g for g, v in checks.items() if not v['passed']]
                    reached['9_approval_conditions'] = not failed or any(d['outcome'] in ('WOULD_APPROVE', 'APPROVE') for d in decisions.get(term['term_id'], []))
                    why['9_approval_conditions'] = failed
                    row.update(early_set_passed=early_set['passed'], no_search_set_passed=ns_set['passed'], no_search_failed=ns_set['failed'])
                else:
                    reached['9_approval_conditions'] = False
                    why['9_approval_conditions'] = 'no LLM judgement'
            first_miss = next((s for s in STAGES if not reached.get(s)), None)
            row.update(reached={s: bool(reached.get(s)) for s in STAGES}, first_miss=first_miss, first_miss_reason=why.get(first_miss))
            per.append(row)
        stages[group] = {'n': len(per), 'reached': {s: sum(1 for x in per if x['reached'][s]) for s in STAGES},
                         'first_miss': dict(Counter(x['first_miss'] or 'NONE' for x in per)), 'names': per}
    out['stages'] = stages

    # ------------------------------------------------------------ health (request §8 §11)
    h = {'states': dict(Counter(r['state'] for r in terms))}
    pending = [r for r in terms if r['state'] == 'LLM_PENDING']
    h['llm_pending'] = len(pending)
    h['llm_pending_oldest_hours'] = round(max(((now - r['state_changed_at']).total_seconds() / 3600 for r in pending), default=0), 1)
    h['eligible_unjudged'] = len(eligible)
    h['eligible_priority_quantiles'] = [eligible[int(i * (len(eligible) - 1) / 4)]['priority'] for i in range(5)] if eligible else []
    day = lambda v: v.astimezone(KST).date().isoformat()   # noqa: E731
    calls = t.rows('SELECT started_at, status, candidates, valid_items, error_kind, model FROM tr_llm_calls WHERE started_at>=:b_s',
                   {'b_s': now - timedelta(days=8)}, 'tr_llm_calls')
    per_day = defaultdict(Counter)
    for c in calls:
        per_day[day(c['started_at'])]['calls'] += 1
        per_day[day(c['started_at'])]['status:' + c['status']] += 1
        per_day[day(c['started_at'])]['candidates'] += c['candidates'] or 0
        per_day[day(c['started_at'])]['valid_items'] += c['valid_items'] or 0
    h['llm_calls_by_kst_day'] = {k: dict(v) for k, v in sorted(per_day.items())}
    moves = Counter()
    churn = Counter()
    to_llm = Counter()
    for tid, evs in events.items():
        for e in evs:
            if e['action'] != 'STATE' or (now - e['occurred_at']).total_seconds() > 72 * 3600:
                continue
            moves['%s>%s' % (e['from_state'], e['to_state'])] += 1
            churn[tid] += 1
        for e in evs:
            if e['action'] == 'STATE' and e['to_state'] == 'LLM_PENDING':
                to_llm[day(e['occurred_at'])] += 1
    h['transitions_72h'] = dict(moves.most_common(25))
    h['terms_with_3plus_state_changes_72h'] = sum(1 for v in churn.values() if v >= 3)
    h['queued_to_llm_by_kst_day'] = dict(sorted(to_llm.items()))
    h['overdue_reviews'] = sum(1 for r in terms if r['state'] in ('PROVISIONAL_TRACKING', 'PENDING_APPROVAL', 'WATCHLIST') and r['next_review_at']
                               and r['next_review_at'] < now - timedelta(hours=1))
    h['experiment_events'] = dict(Counter(e['action'] for evs in events.values() for e in evs if e['action'].startswith('EXPERIMENT')))
    counts = {}
    for table in ('tr_terms', 'tr_evidence', 'tr_documents', 'tr_llm_judgements', 'tr_llm_calls', 'tr_events', 'tr_scores', 'tr_decisions',
                  'tr_lexicon', 'tr_runs', 'tr_lifecycle', 'gt_batches', 'gt_points', 'gt_jobs'):
        try:
            counts[table] = t.scalar('SELECT count(*) n FROM %s' % table)
        except Exception as exc:
            counts[table] = 'ERR:%s' % type(exc).__name__
    h['row_counts'] = counts
    growth = {}
    for table, col in (('tr_evidence', 'collected_at'), ('tr_events', 'occurred_at'), ('tr_scores', 'calculated_at'), ('tr_documents', 'collected_at'),
                       ('tr_llm_judgements', 'created_at')):
        try:
            growth[table] = {r['d']: r['n'] for r in t.rows("SELECT TO_CHAR(%s AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') d, COUNT(*) n FROM %s WHERE %s>=:b_s "
                                                            "GROUP BY TO_CHAR(%s AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')" % (col, table, col, col),
                                                            {'b_s': now - timedelta(days=7)})}
        except Exception as exc:
            growth[table] = 'ERR:%s' % type(exc).__name__
    h['rows_per_kst_day'] = growth
    try:
        runs24 = defaultdict(Counter)
        for r in t.rows('SELECT source_code, status, new_docs, requests FROM tr_runs WHERE started_at>=:b_s', {'b_s': now - timedelta(hours=24)}):
            c = runs24[r['source_code']]
            c['runs'] += 1
            c['status:%s' % r['status']] += 1
            c['new_docs'] += r['new_docs'] or 0
            c['requests'] += r['requests'] or 0
        h['runs_by_source_24h'] = {k: dict(v) for k, v in sorted(runs24.items())}
    except Exception as exc:
        h['runs_by_source_24h'] = 'ERR:%s' % type(exc).__name__
    try:
        h['segment_mb'] = {r['segment_name']: round(r['mb'], 1) for r in t.rows(
            "SELECT segment_name, SUM(bytes)/1048576 mb FROM user_segments WHERE segment_name LIKE 'TR\\_%' ESCAPE '\\' OR segment_name LIKE 'GT\\_%' ESCAPE '\\' "
            "GROUP BY segment_name ORDER BY 2 DESC")[:20]}
        h['schema_mb_total'] = round(t.scalar('SELECT SUM(bytes)/1048576 n FROM user_segments') or 0, 1)
    except Exception as exc:
        h['segment_mb'] = 'ERR:%s' % type(exc).__name__
    out['health'] = h
    # ------------------------------------------------------------ lexicon (request §7): categories, brand = food collisions, effect
    lx = {}
    try:
        lx['by_category'] = {r['category']: r['n'] for r in t.rows('SELECT category, count(*) n FROM tr_lexicon GROUP BY category')}
        lx['by_source'] = {r['lexicon_source']: r['n'] for r in t.rows('SELECT lexicon_source, count(*) n FROM tr_lexicon GROUP BY lexicon_source')}
        lx['distinct_forms'] = t.scalar('SELECT count(DISTINCT normalized_form) n FROM tr_lexicon')
        brand = {r['normalized_form'] for r in t.rows("SELECT DISTINCT normalized_form FROM tr_lexicon WHERE category='BRAND'")}
        food = {r['normalized_form'] for r in t.rows("SELECT DISTINCT normalized_form FROM tr_lexicon WHERE category IN "
                                                      "('GENERAL_FOOD','PROCESSED_FOOD','INGREDIENT','ALIAS_FOOD','ALIAS_INGREDIENT','BRAND_PRODUCT')")}
        both = sorted(brand & food)
        lx['brand_forms'], lx['brand_and_food_forms'] = len(brand), len(both)
        lx['brand_and_food_examples'] = both[:40]
        lx['brand_and_food_as_terms'] = sorted(by_norm[k]['surface_form'] for k in both if k in by_norm)[:40]
    except Exception as exc:
        lx['error'] = '%s: %s' % (type(exc).__name__, str(exc)[:160])
    cross = Counter()
    for term in terms:
        j = current_j(term)
        if j:
            cross['%s|%s|%s' % (view.lexicon.get(term['normalized_form']) or 'NONE', j['entity_type'], j['trend_context'])] += 1
    lx['judged_lexicon_vs_llm'] = dict(sorted(cross.items()))
    lx['judged_not_in_lexicon'] = sum(v for k, v in cross.items() if k.startswith('NONE|'))
    lx['judged_total'] = sum(cross.values())
    lx['foodish_terms_by_lexicon'] = dict(Counter(view.lexicon.get(r['term']['normalized_form']) or 'NONE' for r in rows.values() if r['parts']))
    out['lexicon'] = lx

    # ------------------------------------------------------------ scores: computable counts and v1/v2 discrimination
    foodish = [r for r in rows.values() if r['parts']]
    sc = {'foodish_with_evidence': len(foodish), 'long': sum(r['score'] is not None for r in foodish),
          'early_v1': sum(r['parts'].get('early_discovery_score') is not None for r in foodish),
          'early_v2': sum((r['parts'].get('early_v2') or {}).get('score') is not None for r in foodish),
          'momentum': sum(r['parts'].get('short_term_momentum') is not None for r in foodish),
          'track_mentions': sum(bool(((r['parts'].get('tracks') or {}).get('mentions') or {}).get('available')) for r in foodish),
          'track_market': sum(bool(((r['parts'].get('tracks') or {}).get('market') or {}).get('available')) for r in foodish),
          'track_search': sum(bool(((r['parts'].get('tracks') or {}).get('search') or {}).get('available')) for r in foodish),
          'newness_ge_99_v1': sum(((r['parts'].get('early') or {}).get('newness') or 0) >= 99 for r in foodish),
          'newness_ge_99_v2': sum(((r['parts'].get('early_v2') or {}).get('newness') or 0) >= 99 for r in foodish)}
    from stage_recall_prod import auc   # noqa: E402  (mounted beside this script)
    labelled = {flat(n): 'POS' for n in spec.get('targets') or []}
    labelled.update({flat(x['name']): ('POS' if x['label'] in POSITIVE_LABELS else 'NEG') for x in spec.get('new_sample') or []})
    judged = [r for r in foodish if current_j(r['term'])]

    def llm_trend(r):
        j = current_j(r['term'])
        return bool(j['is_food']) and (j['food_confidence'] or 0) >= 80 and j['trend_context'] == 'POSITIVE' and not r['verdict'].get('generic')
    for label, pos, neg in (('target_vs_other', [r for r in foodish if labelled.get(r['term']['normalized_form']) == 'POS'],
                             [r for r in foodish if labelled.get(r['term']['normalized_form']) != 'POS']),
                            ('llm_trending_vs_other_judged', [r for r in judged if llm_trend(r)], [r for r in judged if not llm_trend(r)]),
                            ('llm_food_vs_not', [r for r in judged if current_j(r['term'])['is_food']], [r for r in judged if not current_j(r['term'])['is_food']])):
        res = {'positives': len(pos), 'negatives': len(neg)}
        for key, get in (('early_v1', lambda r: r['parts'].get('early_discovery_score')), ('early_v2', lambda r: (r['parts'].get('early_v2') or {}).get('score'))):
            res[key] = auc([get(r) for r in pos if get(r) is not None], [get(r) for r in neg if get(r) is not None])
        sc['auc_' + label] = res
    generic = [r for r in foodish if r['verdict'].get('generic')]
    sc['generic_mean'] = {'early_v1': round(sum(r['parts'].get('early_discovery_score') or 0 for r in generic) / max(1, len(generic)), 1),
                          'early_v2': round(sum((r['parts'].get('early_v2') or {}).get('score') or 0 for r in generic) / max(1, len(generic)), 1),
                          'n': len(generic)}
    ranked1 = sorted(foodish, key=lambda r: -(r['parts'].get('early_discovery_score') or 0))
    ranked2 = sorted(foodish, key=lambda r: -((r['parts'].get('early_v2') or {}).get('score') or 0))
    pos_norms = {k for k, v in labelled.items() if v == 'POS'}
    sc['target_ranks'] = {r['term']['surface_form']: {'v1': ranked1.index(r) + 1, 'v2': ranked2.index(r) + 1, 'of': len(foodish)}
                          for r in foodish if r['term']['normalized_form'] in pos_norms}
    sc['top50_generic_or_lexicon'] = {'v1': sum(1 for r in ranked1[:50] if r['verdict'].get('generic') or view.lexicon.get(r['term']['normalized_form'])),
                                      'v2': sum(1 for r in ranked2[:50] if r['verdict'].get('generic') or view.lexicon.get(r['term']['normalized_form']))}
    out['scores'] = sc
    return out


if __name__ == '__main__':
    main()
