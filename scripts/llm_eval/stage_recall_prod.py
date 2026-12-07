"""Read-only production evaluation of the discovery engine (2026-12-07 discovery-engine round, request §3 §5 §6 §9).

Runs in a one-off app container (the trend_data_audit pattern: approval file, ONE `SET TRANSACTION READ ONLY` transaction,
SELECT only). The code under evaluation is mounted at /io/code (this branch's food_trends package) and imported first, so
the deployed code is not changed; nothing is written to the database (every store call goes through the read-only cursor).
The public lexicon files are mounted at /io/lexicon and used in memory only (they are not loaded into tr_lexicon here).

Output (one JSON, kept in the server audit folder and the git-ignored data/eval on the PC): no title, URL, caption or
credential. It contains candidate names, which is why it never goes into the repository.
  gap          per-KST-day counts of collection runs and stored items (10-01 .. today): what was never collected
  filter       strict (pre-round) vs high-recall (this round) on every production term, same input; noise reasons;
               agreement with the LLM judgements and the admin labels that exist (proxies, not ground truth)
  queue        what the budgeted priority queue would send first
  scores       how many terms get an early discovery score / short-term momentum / long-term score now
  stages       stage recall for real trend foods: 1 source has it, 2 Kiwi extracted, 3 filter kept, 4 LLM reached,
               5 provisional, 6 score computable, 7 gates evaluable (with the reason a stage was missed)
  instagram    why each Instagram-only watchlist name is stuck (request §6)
"""
import json
import os
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

sys.path.insert(0, '/io/code')   # the evaluated branch first
sys.path.insert(1, '/app')

from food_trends import candidate_filter, food_judge, source_policy  # noqa: E402
from food_trends import food_lexicon as lex  # noqa: E402
from food_trends.discovery_engine import FOODISH, CoreView, DiscoveryEngine, term_info  # noqa: E402
from food_trends.lexicon_loader import collect  # noqa: E402
from food_trends.runtime_storage import select  # noqa: E402
from food_trends.term_extract import Extractor, flat  # noqa: E402
from food_trends.trend_scoring import discovery_score, early_discovery, short_momentum  # noqa: E402
from food_trends.trend_settings import TrendSettings  # noqa: E402
from food_trends.trend_store import Tx  # noqa: E402

KST = timezone(timedelta(hours=9))
# Stage-recall targets (real trend foods not approved in production) come from the git-ignored data/eval/discovery_targets.json,
# mounted as /io/targets.json: the list is built from third-party pages and is never committed.
LONG_ROUNDUP = ('오늘의 새상품', '신상품', '새상품', '신제품')


class ReadOnlyStore:
    """Every tx() is the one read-only transaction; nothing here can commit a write."""

    def __init__(self, cur, now, dialect='oracle'):
        self.cur, self._now, self.dialect = cur, now, dialect

        class _Db:
            pass
        self.db = _Db()
        self.db.dialect = dialect

    @contextmanager
    def tx(self):
        yield Tx(self.cur, self.dialect)

    def now(self):
        return self._now


def jload(v):
    if hasattr(v, 'read'):
        v = v.read()
    return json.loads(v) if isinstance(v, str) else (v or {})


def main():
    out_path = sys.argv[1]
    repo = select('oracle-production', dict(os.environ))
    with repo.db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        now = datetime.now(timezone.utc)
        targets = json.load(open('/io/targets.json', encoding='utf-8'))['targets'] if os.path.exists('/io/targets.json') else []
        out = evaluate(ReadOnlyStore(cur, now), Tx(cur, 'oracle'), now, '/io/lexicon', targets)
    repo.db.close()
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({'written': out_path, 'errors': out['errors'], 'terms': out['terms_evaluated'], 'filter': {k: v for k, v in out['filter'].items()
                      if not isinstance(v, dict)}, 'scores': out['scores'], 'instagram': out['instagram']['by_category']}, ensure_ascii=False))


def evaluate(store, t, now, lexicon_dir, targets=()):
    """Everything below reads through `t` / `store` only."""
    out = {'read_only': True, 'code': 'mounted branch', 'errors': {}}
    entries, files = collect(lexicon_dir) if os.path.isdir(lexicon_dir) else ([], [])
    best = {}
    for r in entries:
        rank = lex.lexicon_rank(r['lexicon_source'], r['category'])
        if r['normalized_form'] not in best or rank < best[r['normalized_form']][0]:
            best[r['normalized_form']] = (rank, r['category'])
    lexicon_files = {k: v[1] for k, v in best.items()}
    out['lexicon'] = {'files': files, 'forms': len(lexicon_files)}
    if True:   # (one block: everything reads through `t` / `store`)
        out['generated_at'] = now.isoformat()
        # ---------------------------------------------------------------- gap (request §3)
        gap = defaultdict(dict)
        for name, sql in (
                ('rss_runs', "SELECT TO_CHAR(started_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') d, COUNT(*) n FROM rss_runs WHERE success=1 GROUP BY TO_CHAR(started_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')"),
                ('ingest_runs', "SELECT TO_CHAR(observed_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') d, COUNT(*) n FROM ingest_runs GROUP BY TO_CHAR(observed_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')"),
                ('execution_runs', "SELECT TO_CHAR(observed_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') d, COUNT(*) n FROM execution_runs GROUP BY TO_CHAR(observed_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')"),
                ('source_items_first_seen', "SELECT TO_CHAR(first_seen AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') d, COUNT(*) n FROM source_items GROUP BY TO_CHAR(first_seen AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')"),
                ('metric_observations', "SELECT TO_CHAR(observed_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') d, COUNT(*) n FROM metric_observations GROUP BY TO_CHAR(observed_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')"),
                ('tr_runs', "SELECT TO_CHAR(started_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') d, COUNT(*) n FROM tr_runs GROUP BY TO_CHAR(started_at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')")):
            try:
                for r in t.rows(sql):
                    if r['d'] and r['d'] >= '2026-10-01':
                        gap[r['d']][name] = r['n']
            except Exception as exc:
                out['errors']['gap:' + name] = '%s: %s' % (type(exc).__name__, str(exc)[:200])
        out['gap'] = dict(sorted(gap.items()))
        # ---------------------------------------------------------------- engine view (new code, read only)
        settings = TrendSettings(store).load()   # production values over this branch's defaults (new keys from the branch)
        engine = DiscoveryEngine(store, Extractor([]), environ={}, settings=TrendSettings(store))
        out['settings'] = {k: settings[k] for k in ('llm', 'llm_queue', 'early_weights', 'early', 'momentum', 'early_gates') if k in settings}
        view = CoreView(store)
        view.lexicon = dict(lexicon_files, **view.lexicon)   # production tr_lexicon (admin) wins
        observed = engine._observed(now)
        coverage = engine._coverage(now)
        aggregates = engine.aggregate(now)
        out['coverage'] = {k: len(v) for k, v in coverage.items() if k != 'instagram_by_food'}
        out['coverage']['instagram_foods'] = len(coverage.get('instagram_by_food', {}))
        terms = t.rows('SELECT * FROM tr_terms', table='tr_terms')
        current = {r['llm_judgement_id'] for r in terms if r['llm_judgement_id']}
        judged = {r['term_id']: r for r in t.rows('SELECT judgement_id, term_id, model, is_food, food_confidence, entity_type, trend_context, decision '
                                                   'FROM tr_llm_judgements WHERE valid=1') if r['judgement_id'] in current}
        rows = []
        for term in terms:
            a = aggregates.get(term['term_id'])
            info = term_info(term, a, engine.extractor)
            old = food_judge.judge(info, view.known, view.rejected, {})            # production had no lexicon rows
            new = food_judge.judge(info, view.known, view.rejected, view.lexicon)
            filt = candidate_filter.prefilter(term, info, new, view, settings)
            strict_old = candidate_filter.strict_pass(info, old, settings)
            early = momentum = long_score = None
            mparts = {}
            if a and new['term_class'] in FOODISH:
                long_score, _ = discovery_score(info, new, a, observed, term, now, settings)
                early, _ = early_discovery(info, new, a, term, now, settings)
                momentum, mparts = short_momentum(a, coverage, observed, now, settings)
            prio = candidate_filter.queue_priority(info, new, early, filt)
            prio_v0 = candidate_filter.queue_priority(info, new, early, dict(filt, general_only=False))   # before the general-only rule
            j = judged.get(term['term_id'])
            rows.append({'term_id': term['term_id'], 'name': term['surface_form'], 'norm': term['normalized_form'], 'state': term['state'],
                         'class_old': old['term_class'], 'conf_old': old['food_confidence'], 'class_new': new['term_class'],
                         'conf_new': new['food_confidence'], 'lexicon': view.lexicon.get(term['normalized_form']), 'generic': new.get('generic'),
                         'strict': strict_old, 'high_recall': filt['high_recall'], 'noise': filt['noise'], 'sendable': filt['sendable'],
                         'clusters': info['clusters'], 'sources': info['sources'], 'early': early, 'momentum': momentum, 'long': long_score,
                         'rare_word': info.get('rare_word'), 'priority': prio, 'priority_v0': prio_v0, 'food_signal': filt['food_signal'], 'general_only': filt['general_only'],
                         'momentum_basis': mparts.get('basis'), 'momentum_missing': (mparts.get('missing') or {}).get('short_term_momentum'),
                         'llm': j and {k: j[k] for k in ('model', 'is_food', 'food_confidence', 'entity_type', 'trend_context', 'decision')},
                         'gates_checked': bool(term['gates_json']), 'last_seen': term['last_seen_at'].isoformat() if term['last_seen_at'] else None,
                         'found_by': sorted(a['found_by']) if a else []})
        out['terms_evaluated'] = len(rows)
        # ---------------------------------------------------------------- filter comparison (request §5)
        live = [r for r in rows if r['clusters'] >= 1]
        f = {'terms_with_evidence': len(live), 'strict_pass': sum(r['strict'] for r in live), 'high_recall_pass': sum(r['high_recall'] for r in live),
             'high_recall_sendable': sum(r['high_recall'] and r['sendable'] for r in live),
             'both': sum(r['strict'] and r['high_recall'] for r in live), 'strict_only': sum(r['strict'] and not r['high_recall'] for r in live),
             'high_recall_only': sum(r['high_recall'] and not r['strict'] for r in live),
             'noise_reasons': dict(Counter(r['noise'] for r in live if r['noise']).most_common())}
        judged_rows = [r for r in live if r['llm']]
        for key in ('strict', 'high_recall'):
            kept = [r for r in judged_rows if r[key]]
            dropped = [r for r in judged_rows if not r[key]]
            f['llm_agreement_' + key] = {'kept_judged': len(kept), 'kept_llm_food': sum(bool(r['llm']['is_food']) for r in kept),
                                         'dropped_judged': len(dropped), 'dropped_llm_food': sum(bool(r['llm']['is_food']) for r in dropped),
                                         'dropped_llm_food_names': sorted(r['name'] for r in dropped if r['llm']['is_food'])[:40]}
        out['filter'] = f
        out['high_recall_only_sample'] = [{'name': r['name'], 'conf_old': r['conf_old'], 'class_new': r['class_new'], 'lexicon': r['lexicon'],
                                           'priority': r['priority'], 'sources': r['sources'], 'clusters': r['clusters']}
                                          for r in sorted((r for r in live if r['high_recall'] and not r['strict']), key=lambda r: r['term_id'])[::7][:150]]
        out['noise_sample'] = [{'name': r['name'], 'noise': r['noise']} for r in sorted((r for r in live if r['noise']), key=lambda r: r['term_id'])[::40][:150]]
        # ---------------------------------------------------------------- queue (request §5)
        q = settings['llm_queue']

        def queue(key):
            return sorted((r for r in rows if r['high_recall'] and r['sendable'] and r[key] is not None and r[key] >= q['min_priority']
                           and (r['clusters'] >= settings['llm']['min_clusters'] or r[key] >= q['single_doc_priority'])
                           and r['state'] in ('NLP_FILTERED', 'DISCOVERED', 'VALIDATING', 'REACTIVATED', 'WATCHLIST') and not r['llm']),
                          key=lambda r: (-r[key], r['term_id']))

        def mix(lst):
            return {'n': len(lst), 'general_only_no_food_signal': sum(r['general_only'] and not r['food_signal'] for r in lst),
                    'food_signal': sum(r['food_signal'] for r in lst), 'food_specific_source': sum(not r['general_only'] for r in lst),
                    'rule_food_class': sum(r['class_new'] in ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT') for r in lst)}
        eligible, eligible_v0 = queue('priority'), queue('priority_v0')
        n = q['daily_new_terms']
        out['queue_compare'] = {'v0_first_day': mix(eligible_v0[:n]), 'v1_first_day': mix(eligible[:n]),
                                'v0_eligible': mix(eligible_v0), 'v1_eligible': mix(eligible)}
        rank = {r['term_id']: i + 1 for i, r in enumerate(eligible)}
        rank_v0 = {r['term_id']: i + 1 for i, r in enumerate(eligible_v0)}
        out['queue'] = {'eligible_unjudged': len(eligible), 'first_day_budget': q['daily_new_terms'],
                        'first_day': [{'name': r['name'], 'priority': r['priority'], 'early': r['early'], 'conf_new': r['conf_new'], 'lexicon': r['lexicon'],
                                       'state': r['state'], 'sources': r['sources']} for r in eligible[:q['daily_new_terms']]]}
        # ---------------------------------------------------------------- scores (request §4)
        foodish = [r for r in rows if r['class_new'] in FOODISH and r['clusters'] >= 1]
        out['scores'] = {'momentum_basis': dict(Counter(r['momentum_basis'] or r['momentum_missing'] or 'NOT_COMPUTED' for r in foodish)),
                         'foodish_with_evidence': len(foodish), 'early_computable': sum(r['early'] is not None for r in foodish),
                         'momentum_computable': sum(r['momentum'] is not None for r in foodish), 'long_computable': sum(r['long'] is not None for r in foodish),
                         'early_ge_60': sum((r['early'] or 0) >= 60 for r in foodish), 'early_ge_70': sum((r['early'] or 0) >= 70 for r in foodish)}
        def candidate(r):
            return (r['llm'] and r['llm']['is_food'] and (r['llm']['food_confidence'] or 0) >= 80 and r['llm']['trend_context'] == 'POSITIVE'
                    and not r['generic'] and r['state'] not in ('MERGED', 'REJECTED'))
        out['new_trend_candidates'] = [{'name': r['name'], 'state': r['state'], 'early': r['early'], 'momentum': r['momentum'], 'long': r['long'],
                                        'llm': r['llm'], 'sources': r['sources'], 'clusters': r['clusters']}
                                       for r in sorted(foodish, key=lambda r: -(r['early'] or 0)) if candidate(r)][:60]
        out['top_early'] = [{'name': r['name'], 'state': r['state'], 'early': r['early'], 'momentum': r['momentum'], 'conf_new': r['conf_new'],
                             'lexicon': r['lexicon'], 'llm': r['llm'], 'sources': r['sources'], 'noise': r['noise']}
                            for r in sorted(foodish, key=lambda r: -(r['early'] or 0))[:60]]
        # ---------------------------------------------------------------- stage recall (request §9)
        docs = t.rows('SELECT doc_id, source_code, feed_code, title FROM tr_documents WHERE title IS NOT NULL', table='tr_documents')
        tags = defaultdict(set)
        for r in t.rows("SELECT m.normalized_form FROM tr_evidence e JOIN tr_terms m ON m.term_id=e.term_id WHERE e.source_code='instagram_cotag'"):
            tags[r['normalized_form']].add(1)
        by_norm = {r['norm']: r for r in rows}
        extractor = Extractor(list(view.names.values()))
        title_norms = [flat(d['title']) for d in docs]
        stages = []
        for name in targets:
            k = flat(name)
            hits = [d for d, tn in zip(docs, title_norms) if k in tn]
            src = sorted({d['source_code'] for d in hits})
            insta = any(k in n for n in tags)
            extracted_now = set()
            roundup = 0
            for d in hits[:30]:
                found = {c['normalized'] for c in extractor.extract(d['title'])}
                extracted_now |= found
                roundup += any(w in d['title'] for w in LONG_ROUNDUP)
            r = by_norm.get(k)
            row = {'name': name, '1_source_has_it': bool(hits) or insta, 'sources': src, 'instagram_tag': insta, 'docs': len(hits),
                   'roundup_titles': roundup, '2_kiwi_extracts_now': k in extracted_now, '2_term_exists': r is not None,
                   'longer_terms': sorted({n for n in extracted_now if k in n and n != k})[:6]}
            if r:
                row.update({'state': r['state'], '3_strict': r['strict'], '3_high_recall': r['high_recall'], 'noise': r['noise'],
                            'conf_old': r['conf_old'], 'conf_new': r['conf_new'], 'lexicon': r['lexicon'], 'sendable': r['sendable'],
                            '4_llm_judged': bool(r['llm']), '4_queue_priority': r['priority'], '4_queue_rank': rank.get(r['term_id']),
                            '4_queue_rank_v0': rank_v0.get(r['term_id']), 'food_signal': r['food_signal'], 'llm': r['llm'],
                            '5_provisional': r['state'] in ('PROVISIONAL_TRACKING', 'PENDING_APPROVAL'),
                            '6_early': r['early'], '6_momentum': r['momentum'], '6_momentum_missing': r['momentum_missing'], '6_long': r['long'],
                            '7_gates_checked': r['gates_checked']})
            stages.append(row)
        out['stages'] = stages
        approved = []
        for fid, fname in view.names.items():
            r = by_norm.get(flat(fname))
            approved.append({'name': fname, 'term_state': r and r['state'], 'in_titles': sum(1 for tn in title_norms if flat(fname) in tn)})
        out['approved_foods'] = approved
        # ---------------------------------------------------------------- Instagram-only (request §6)
        ig = [r for r in rows if r['sources'] == ['instagram_cotag'] and r['state'] in ('WATCHLIST', 'NLP_FILTERED', 'DISCOVERED')]
        known_parts = [flat(n) for n in view.names.values()] + [k for k in view.known]
        cats = []
        for r in ig:
            if r['noise'] or r['class_new'] not in FOODISH:
                cat = 'NOT_A_FOOD_NAME'
            elif any(kp and kp in r['norm'] and kp != r['norm'] for kp in known_parts):
                cat = 'VARIANT_OF_TRACKED_FOOD'
            elif r['generic'] or r['lexicon'] in ('GENERAL_FOOD', 'INGREDIENT', 'FOOD_TYPE', 'PROCESSED_FOOD'):
                cat = 'EVERYDAY_FOOD_OR_INGREDIENT'
            elif any(r['norm'] in tn for tn in title_norms):
                cat = 'CORROBORATED_BY_PRESS_OR_TRENDS_TITLE'
            else:
                cat = 'SPECIFIC_UNCORROBORATED'
            cats.append({'name': r['name'], 'state': r['state'], 'category': cat, 'class_new': r['class_new'], 'conf_new': r['conf_new'],
                         'lexicon': r['lexicon'], 'noise': r['noise'], 'clusters': r['clusters'], 'found_by': len(r['found_by']),
                         'last_seen': r['last_seen']})
        out['instagram'] = {'total': len(ig), 'by_category': dict(Counter(c['category'] for c in cats)), 'by_state': dict(Counter(c['state'] for c in cats)),
                            'names': cats}
    out['rows'] = [{k: r[k] for k in ('name', 'state', 'class_old', 'conf_old', 'class_new', 'conf_new', 'lexicon', 'generic', 'strict', 'high_recall',
                                      'noise', 'sendable', 'food_signal', 'general_only', 'rare_word', 'clusters', 'sources', 'early', 'momentum',
                                      'momentum_basis', 'momentum_missing', 'long', 'priority', 'priority_v0', 'llm')} for r in rows]
    return out


if __name__ == '__main__':
    main()
