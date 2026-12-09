"""Read-only replay of the simplification round (2026-12-08, request §7-§8): the legacy lists and simple-v1 (methods B-F)
at the same time points on the same production data.

Runs in a one-off app container exactly like empirical_eval_prod.py (approval file, ONE `SET TRANSACTION READ ONLY`
transaction, SELECT only); the evaluated tree's food_trends package is mounted at /io/code and imported first. Nothing is
written to the database and nothing is sent anywhere. No LLM is called: method F reads the judgements production already
stored, as they stood at each time point.

Replay: every STEP_HOURS over the last DAYS days, each time point T sees only evidence available by T and only the reads
made by T. Available = when its document was collected (as if today's extractor had run when the document arrived: the
evidence table itself was re-extracted on 2026-12-07, so its own collected_at would hide everything before that); a co-tag
or a trending entry without a document at its observed time; an Instagram co-tag only while it was not yet expired. The
rule judgement is re-run at T on that evidence (with today's approved foods and lexicon: a small look-ahead, stated in the
report).

Methods at T (all over the same terms):
  A_public   legacy new_candidates: rule-only eligibility (FOOD/FOOD_PRODUCT, not generic or lexicon-known, rule confidence
             >= watchlist.min_food_confidence, >= rank_entry.min_documents-1 clusters) with a long-term discovery score
  A_early    legacy early_candidates (not shown by the frontend): same eligibility, early-v1 score, high-recall filter
  A_track    the real production history: first PROVISIONAL_TRACKING (LLM food verdict and the pipeline), from tr_events
  B          strict rule relevance + >= simple.rank_min_docs mentions in 7 days, by mention count
  C          strict rule relevance + mention momentum > 50, by momentum
  D          strict rule relevance + >= 3 mentions in 7 days + momentum > 50 (simple-v1 tier RANK as deployed), by the score
  E          D as the public list: approved foods left out (the same score; the deployed list, the API shows up to 30)
  F          D with the LLM's entity type where it had judged the name by T (internal path, admin only)
  D_pre      the pre-registered simple-v1: broad relevance (any rule BRAND, food words beside the name) + the same tiers
  D_nofloor  D without the momentum floor (every name with a known momentum, by the score)
  OBSERVE    strict relevance and >= 2 mentions in 30 days (worth observing); OBSERVE_llm with the LLM's type
  Semantic refinement round (2026-12-09, when the evaluated tree has food_trends.semantic_refine): the document index is
  rebuilt at T from the evidence available by T (titles read here only for their context cues; trending queries by their
  stored news titles; the co-occurring names' classes as stored now, a small look-ahead):
  S_new      semantic new discovery (semantic_refine as checked out; v1 at deploy 9eb31ea): decision KEEP, >= 3 own mentions in 7 days, a known momentum
             (simple_trend.semantic_entry), approved foods left out, by the score
  S_floor    S_new with the momentum floor (> 50) kept
  S_rank     E (simple-v1 RANK) kept only when the semantic record allows a list (KEEP, or GENERIC with interest)

Input  /io/names.json  [{name, variants, canonical}] evaluation names (git-ignored data/eval)
Output /io/out.json    (server audit folder and the PC's git-ignored data/eval only: production candidate names)
"""
import bisect
import json
import os
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, '/io/code')   # the evaluated tree first
sys.path.insert(1, '/app')
sys.path.insert(2, os.path.dirname(os.path.abspath(__file__)))

from food_trends import candidate_filter, food_judge, simple_trend  # noqa: E402
try:
    from food_trends import semantic_refine  # noqa: E402  (the evaluated tree of the semantic round)
except ImportError:   # an older tree: the simple methods only
    semantic_refine = None
from food_trends.discovery_engine import FOODISH, CoreView, DiscoveryEngine, _aware, _json, since_coverage, term_info  # noqa: E402
from food_trends.runtime_storage import select  # noqa: E402
from food_trends.term_extract import Extractor, flat  # noqa: E402
from food_trends.trend_scoring import discovery_score, early_discovery, momentum_events  # noqa: E402
from food_trends.trend_settings import TrendSettings  # noqa: E402
from food_trends.trend_store import Tx  # noqa: E402

from candidate_dossier_prod import ReadOnlyStore, iso  # noqa: E402

STEP_HOURS = 6
DAYS = 14
TOP = 30
APPROVED_STATES = ('AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING')


class CachedExtractor:
    """Extractor.rare_word once per word (the replay asks for the same short names at every time point)."""

    def __init__(self, inner):
        self.inner, self.cache = inner, {}
        self.engine = getattr(inner, 'engine', None)

    def rare_word(self, word):
        if word not in self.cache:
            self.cache[word] = self.inner.rare_word(word)
        return self.cache[word]


def r1(v):
    return round(v, 1) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def new_agg():
    return {'events': [], 'sources': set(), 'clusters': set(), 'docs': set(), 'outlets': set(), 'quoted_docs': 0, 'contexts': defaultdict(int),
            'brands': set(), 'promo_docs': 0, 'parts': 0, 'mentions': 0, 'proper_noun': False, 'reports': 0, 'makers': 0, 'last': None,
            'found_by': set(), 'outlet_events': []}


def add_row(a, r):
    """DiscoveryEngine.aggregate for one evidence row (kept in step with it)."""
    ctx, at = r['ctx'], r['at']
    a['events'].append((r['source_code'], at, r['cluster_id'] or r['signal_key'], bool(r['promo'])))
    a['last'] = max(a['last'] or at, at)
    if r['evidence_kind'] == 'PRODUCT_REPORT':
        a['reports'] = max(a['reports'], ctx.get('reports') or 0)
        a['makers'] = max(a['makers'], ctx.get('makers') or 0)
        a['sources'].add(r['source_code'])
        return
    a['mentions'] += 1
    a['sources'].add(r['source_code'])
    key = r['cluster_id'] or r['signal_key']
    a['clusters'].add(key)
    a['docs'].add(r['doc_id'] or r['signal_key'])
    if r['promo']:
        a['promo_docs'] += 1
    elif r['outlet']:
        a['outlets'].add(r['outlet'])
        a['outlet_events'].append((at, r['outlet']))
    a['quoted_docs'] += bool(ctx.get('quoted'))
    a['contexts']['food'] += bool(ctx.get('food_words'))
    a['contexts']['trend'] += bool(ctx.get('trend_words'))
    a['contexts']['person'] += bool(ctx.get('person_cue'))
    a['contexts']['product'] += bool(ctx.get('product_cue'))
    a['brands'].update(ctx.get('brands') or [])
    a['parts'] += bool(ctx.get('part_of'))
    a['proper_noun'] = a['proper_noun'] or bool(ctx.get('proper_noun'))
    a['found_by'].update(ctx.get('found_by_foods') or [])


def cut_coverage(cov, until):
    out = {src: [x for x in runs if x[0] <= until] for src, runs in cov.items() if src != 'instagram_by_food'}
    out = {k: v for k, v in out.items() if v}
    out['instagram_by_food'] = {f: kept for f, kept in ((f, [x for x in runs if x[0] <= until])
                                                        for f, runs in cov.get('instagram_by_food', {}).items()) if kept}
    return out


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
    print(json.dumps({'written': out_path, 'points': len(out['points']), 'terms_meta': len(out['terms']), 'meta': out['meta']},
                     ensure_ascii=False, default=str))


def export(store, t, now, names, env):
    t0 = time.time()
    settings = TrendSettings(store).load()
    ss = simple_trend.settings_of(settings)
    engine = DiscoveryEngine(store, Extractor([]), environ=env, settings=TrendSettings(store))
    extractor = CachedExtractor(engine.extractor)
    view = CoreView(store)
    start = now - timedelta(days=DAYS)
    horizon = start - timedelta(days=32)
    terms = {r['term_id']: r for r in t.rows('SELECT * FROM tr_terms', table='tr_terms')}
    forms = {tid: r['normalized_form'] for tid, r in terms.items()}
    classes = {tid: r['term_class'] for tid, r in terms.items()}

    # evidence that was active at some time of the replay (an expired co-tag counts until it expired)
    rows = t.rows("SELECT e.term_id, e.source_code, e.evidence_kind, e.doc_id, e.cluster_id, e.signal_key, e.observed_at, e.collected_at, "
                  "e.outlet, e.context_json, e.status, e.expires_at, d.promo, d.collected_at doc_collected, d.title FROM tr_evidence e "
                  "LEFT JOIN tr_documents d ON d.doc_id=e.doc_id "
                  "WHERE e.status IN ('ACTIVE','EXPIRED') AND e.observed_at>=:b_h", {'b_h': horizon})
    by_term = defaultdict(list)
    for r in rows:
        at, ecol, dcol = _aware(r['observed_at']), _aware(r['collected_at']), _aware(r['doc_collected'])
        avail = min(ecol, dcol) if dcol else max(at, min(ecol, at))
        r = dict(r, at=at, col=avail, exp=_aware(r['expires_at']), ctx=_json(r['context_json']))
        if r['status'] == 'EXPIRED' and r['exp'] is None:
            continue
        by_term[r['term_id']].append(r)
    n_rows = len(rows)
    del rows
    for lst in by_term.values():
        lst.sort(key=lambda r: r['at'])
    keys_at = {tid: [r['at'] for r in lst] for tid, lst in by_term.items()}
    load_s = time.time() - t0

    # judgements and admin overrides as they stood at a time point
    judged = defaultdict(list)
    for j in t.rows('SELECT term_id, created_at, valid, entity_type, food_confidence FROM tr_llm_judgements WHERE valid=1 ORDER BY created_at',
                    table='tr_llm_judgements'):
        judged[j['term_id']].append((_aware(j['created_at']), j['entity_type'], j['food_confidence']))
    llm_calls = Counter()
    for j in t.rows('SELECT created_at FROM tr_llm_judgements', table='tr_llm_judgements'):
        llm_calls[_aware(j['created_at']).date().isoformat()] += 1
    first_state = defaultdict(dict)
    for e in t.rows("SELECT subject_id, occurred_at, to_state, actor_ref FROM tr_events WHERE subject_kind='TERM' AND action='STATE' ORDER BY occurred_at",
                    table='tr_events'):
        first_state[e['subject_id']].setdefault(e['to_state'], (_aware(e['occurred_at']), e['actor_ref']))

    def llm_at(tid, at):
        got = None
        for when, kind, conf in judged.get(tid, ()):
            if when <= at:
                got = {'entity_type': kind, 'food_confidence': conf}
        return got

    def override_at(term, at):
        ov = term.get('override_json') or {}
        if not ov:
            return None
        when = ov.get('at')
        try:
            ok = when is None or datetime.fromisoformat(str(when).replace('Z', '+00:00')) <= at
        except ValueError:
            ok = True
        return ov if ok else None

    kw_cues = engine._keyword_cues(now, days=DAYS + 32) if semantic_refine else {}
    sem_settings = dict(settings, simple=dict(settings.get('simple') or {}, semantic=True, semantic_public=True))   # S_new as if public
    cov_all = engine._coverage(now, days=DAYS + 16)
    points = [now - timedelta(hours=h) for h in range(DAYS * 24, -1, -STEP_HOURS)]
    if points[-1] != now:
        points.append(now)
    known = settings['watchlist']['min_food_confidence']
    min_clusters = settings['rank_entry']['min_documents'] - 1
    prev_simple = {}
    first = defaultdict(dict)
    out_points = []
    timing = {}
    now_rows = {}
    for T in points:
        tp = time.time()
        cov_T = cut_coverage(cov_all, T)
        fresh = simple_trend.fresh_coverage(since_coverage(cov_T, T - timedelta(days=15)), T, settings)
        observed_T = engine._observed(T)
        end_day = (T.astimezone(timezone(timedelta(hours=9))).date() - timedelta(days=1))
        observed_T['instagram_by_food'] = {f: {d for d in days if d <= end_day} for f, days in observed_T.get('instagram_by_food', {}).items()}
        memo = {}
        lists = defaultdict(list)
        counts = Counter()
        simple_s = legacy_s = 0.0
        index = semantic_refine.DocIndex() if semantic_refine else None
        if index is not None:
            index.kw_cues = kw_cues
        aggs = {}
        for tid, lst in by_term.items():
            ats = keys_at[tid]
            lo, hi = bisect.bisect_left(ats, T - timedelta(days=31)), bisect.bisect_right(ats, T)
            if lo >= hi:
                continue
            a = None
            for r in lst[lo:hi]:
                if r['col'] > T or (r['exp'] is not None and r['exp'] <= T):
                    continue
                if a is None:
                    a = new_agg()
                    a['srows'] = []
                add_row(a, r)
                if index is not None and r['evidence_kind'] != 'PRODUCT_REPORT':
                    row = {'term_id': tid, 'source_code': r['source_code'], 'evidence_kind': r['evidence_kind'], 'doc_id': r['doc_id'],
                           'signal_key': r['signal_key'], 'cluster_id': r['cluster_id'], 'observed_at': r['at'], 'context': r['ctx'],
                           'promo': r['promo']}
                    index.add(row, title=r.get('title'), cues=kw_cues.get(r['doc_id']) if r['doc_id'] else None)
                    a['srows'].append(semantic_refine.agg_row(row))
            if a is not None:
                aggs[tid] = a
        sem_names = semantic_refine.Names(forms, classes, view.lexicon) if index is not None else None
        sem_groups = semantic_refine.entity_groups({t: a['srows'] for t, a in aggs.items() if a['srows']}, sem_names) if sem_names else {}
        for tid, a in aggs.items():
            term = terms.get(tid)
            if term is None:
                continue
            n30 = len({k for _, _, k in momentum_events(a)})
            if n30 < 2:
                counts['seen'] += 1
                prev_simple.pop(tid, None)
                continue
            ts = time.time()
            info = term_info(term, a, extractor)
            verdict = food_judge.judge(info, view.known, view.rejected, view.lexicon)
            filt = candidate_filter.prefilter(term, info, verdict, view, settings)
            lexicon = view.lexicon.get(term['normalized_form'])
            simple = simple_trend.evaluate(term['normalized_form'], verdict, filt, a, fresh, T, settings, lexicon,
                                           previous=prev_simple.get(tid), llm=llm_at(tid, T), override=override_at(term, T), memo=memo)
            prev_simple[tid] = simple
            simple_s += time.time() - ts
            counts['tier_' + simple['tier']] += 1
            approved_T = term['state'] in APPROVED_STATES and bool(term['state_changed_at']) and _aware(term['state_changed_at']) <= T
            n7, mom, sc = simple['mentions_7d'], simple['momentum'], simple['score']
            ov, lj = override_at(term, T), llm_at(tid, T)
            rels = {'broad': simple_trend.rule_relevance(term['normalized_form'], verdict, filt, lexicon, ov, strict=False),
                    'strict': simple_trend.rule_relevance(term['normalized_form'], verdict, filt, lexicon, ov, strict=True, min_confidence=known)}
            rels['llm'] = simple_trend.llm_relevance(rels['strict'], lj['entity_type'], lj['food_confidence'],
                                                     settings['auto_approval_gates']['min_llm_food_confidence']) if lj else rels['strict']
            ok = {k: r['relevant'] is True and r['type'] != 'APPROVED_FOOD' for k, r in rels.items()}
            enough = n7 >= ss['rank_min_docs']
            rising = mom is not None and mom > 50
            if ok['strict'] and enough:
                lists['B'].append((tid, n7))                               # B: relevance + mention count
            if ok['strict'] and rising:
                lists['C'].append((tid, mom))                              # C: relevance + mention growth
            if ok['strict'] and enough and rising:
                lists['D'].append((tid, sc))                               # D: relevance + popularity + growth (deployed RANK)
                if not approved_T:
                    lists['E'].append((tid, sc))                           # E: the public list (no LLM), approved foods left out
            if ok['llm'] and enough and rising and not approved_T:
                lists['F'].append((tid, sc))                               # F: internal, the LLM's type where it judged
            if ok['broad'] and enough and rising:
                lists['D_pre'].append((tid, sc))                           # the pre-registered simple-v1 (broad relevance)
            if ok['strict'] and enough and sc is not None:
                lists['D_nofloor'].append((tid, sc))                       # D without the momentum floor (popularity + momentum)
            sem = None
            if sem_names is not None:
                rel_rec = {'relevant': simple['relevant'], 'type': simple['type'], 'reason': simple['reason']}   # what the engine passes
                relation = verdict.get('relation') or (None, None)
                sem = semantic_refine.refine(term, verdict, rel_rec, a['srows'], index, sem_names, T, lexicon_category=lexicon,
                                             rare=bool(info.get('rare_word')),
                                             approved_name=view.names.get(relation[1]) if len(relation) > 1 else None,
                                             members={m: aggs[m]['srows'] for m in sem_groups[tid]['members'] if m != tid and m in aggs}
                                             if tid in sem_groups and sem_groups[tid]['rep'] == tid else None,
                                             entity=sem_groups.get(tid))
                sem.pop('_own', None)
                sem.pop('_own_independent', None)
                counts['sem_' + sem['decision']] += 1
                sparts = {'simple': simple, 'semantic': sem}
                if simple_trend.semantic_entry(sparts, sem_settings) and not approved_T:
                    lists['S_new'].append((tid, sc))
                    if rising:
                        lists['S_floor'].append((tid, sc))
                if ok['strict'] and enough and rising and not approved_T and semantic_refine.list_ok(sem):
                    lists['S_rank'].append((tid, sc))
            if ok['strict'] and simple['mentions_30d'] >= ss['observe_min_docs']:
                lists['OBSERVE'].append((tid, sc if sc is not None else -1))
            if ok['llm'] and simple['mentions_30d'] >= ss['observe_min_docs']:
                lists['OBSERVE_llm'].append((tid, sc if sc is not None else -1))
            if T == now:
                for k, r in rels.items():
                    counts['rel_%s_%s' % (k, r['type'] if r['relevant'] is True else 'NO_' + r['reason'] if r['relevant'] is False
                                          else 'UNKNOWN_' + r['reason'])] += 1
            # the legacy public lists, replayed with the legacy code at T
            tl = time.time()
            legacy = {}
            if verdict['term_class'] in FOODISH and not (verdict.get('relation') and verdict['relation'][0] == 'EXISTING'):
                gen = bool(verdict.get('generic')) or lexicon not in (None, 'BRAND')
                rule_ok = verdict['term_class'] in ('FOOD', 'FOOD_PRODUCT') and not gen and verdict['food_confidence'] >= known
                l_enough = len(a['clusters']) >= min_clusters
                if (rule_ok and l_enough) or T == now or ok['strict']:
                    score, parts = discovery_score(info, verdict, a, observed_T, term, T, settings)
                    early, _ = early_discovery(info, verdict, a, term, T, settings)
                    legacy = {'discovery_score': score, 'growth': parts.get('growth'), 'early': early, 'rule_ok': rule_ok, 'enough': l_enough}
                    if rule_ok and l_enough and score is not None:
                        lists['A_public'].append((tid, score))
                    if rule_ok and l_enough and early is not None and filt.get('high_recall'):
                        lists['A_early'].append((tid, early))
            legacy_s += time.time() - tl
            if T == now:
                now_rows[tid] = {'simple': simple, 'legacy': legacy, 'class': verdict['term_class'], 'conf': verdict['food_confidence'],
                                 'semantic': sem,
                                 'strict': rels['strict'], 'broad': rels['broad'], 'internal_strict': rels['llm'],
                                 'generic': bool(verdict.get('generic')), 'lexicon': lexicon, 'noise': filt.get('noise'),
                                 'food_signal': filt.get('food_signal'), 'relation': verdict.get('relation')}
            if ok['strict'] and enough and rising and legacy:
                counts['rank_with_long_growth'] += legacy.get('growth') is not None
                counts['rank_with_discovery'] += legacy.get('discovery_score') is not None
                counts['rank_foodish'] += 1
        for method, items in lists.items():
            for tid, _ in items:
                first[tid].setdefault(method, T.isoformat())
        top = {m: [[tid, r1(sc)] for tid, sc in sorted(items, key=lambda x: (-x[1], terms[x[0]]['surface_form']))[:TOP]] for m, items in lists.items()}
        out_points.append({'at': T.isoformat(), 'counts': dict(counts, **{'n_' + m: len(v) for m, v in lists.items()}), 'top': top,
                           'seconds': round(time.time() - tp, 2), 'simple_seconds': round(simple_s, 2), 'legacy_seconds': round(legacy_s, 2)})
        timing[T.isoformat()] = round(time.time() - tp, 2)

    # actual production history of the legacy pipeline (A_track): first PROVISIONAL_TRACKING and first public appearance
    for tid, st in first_state.items():
        if 'PROVISIONAL_TRACKING' in st:
            first[tid].setdefault('A_track', st['PROVISIONAL_TRACKING'][0].isoformat())
    actual = {}
    for rt in ('new_candidates', 'early_candidates'):
        snaps = t.rows('SELECT DISTINCT subject_id, MIN(calculated_at) first_at FROM tr_rank_history WHERE rank_type=:b_r GROUP BY subject_id',
                       {'b_r': rt})
        for s_ in snaps:
            first[s_['subject_id']].setdefault('actual_' + rt, iso(_aware(s_['first_at'])))
        last = t.one('SELECT snapshot_id, calculated_at FROM tr_rank_history WHERE rank_type=:b_r ORDER BY calculated_at DESC' + t.limit(1), {'b_r': rt})
        actual[rt] = {'calculated_at': iso(last['calculated_at']) if last else None,
                      'items': [r['subject_id'] for r in t.rows('SELECT subject_id FROM tr_rank_history WHERE snapshot_id=:b_s AND rank_type=:b_r ORDER BY rank_no',
                                                                {'b_s': last['snapshot_id'], 'b_r': rt})] if last else []}

    # evaluation names -> term ids
    by_norm = {r['normalized_form']: tid for tid, r in terms.items()}
    res = {}
    for item in names:
        keys = sorted({flat(x) for x in [item.get('name'), item.get('canonical')] + list(item.get('variants') or []) if x and flat(x)})
        res[item['name']] = {'keys': keys, 'terms': sorted({by_norm[k] for k in keys if k in by_norm})}
    wanted = set(first) | {tid for v in res.values() for tid in v['terms']} | {tid for p in out_points for items in p['top'].values() for tid, _ in items}
    meta_terms = {}
    for tid in wanted:
        term = terms.get(tid)
        if term is None:
            continue
        lst = by_term.get(tid) or []
        st = first_state.get(tid, {})
        j = judged.get(tid)
        meta_terms[tid] = {
            'norm': term['normalized_form'], 'surface': term['surface_form'], 'state': term['state'], 'state_changed_at': iso(term['state_changed_at']),
            'first_seen_at': iso(term['first_seen_at']), 'first_collected': iso(min((r['col'] for r in lst), default=None)),
            'first_observed': iso(min((r['at'] for r in lst), default=None)), 'food_id': term['food_id'],
            'override': {k: (term.get('override_json') or {}).get(k) for k in ('manual', 'entity_type')} if term.get('override_json') else None,
            'llm': {'entity_type': j[-1][1], 'food_confidence': j[-1][2], 'at': iso(j[-1][0])} if j else None,
            'states': {k: [iso(v[0]), v[1]] for k, v in st.items()}, 'first': first.get(tid, {}),
            'now': now_rows.get(tid)}
    # resources: the size of the simple parts and the time per method at T=now
    sizes = [len(json.dumps(v['simple'], ensure_ascii=False, default=str)) for v in now_rows.values()]
    return {'read_only': True, 'generated_at': now.isoformat(), 'step_hours': STEP_HOURS, 'days': DAYS,
            'meta': {'settings_simple': ss, 'terms_total': len(terms), 'terms_with_evidence': len(by_term), 'evidence_rows': n_rows,
                     'load_seconds': round(load_s, 1), 'total_seconds': round(time.time() - t0, 1),
                     'simple_parts_bytes_mean': round(sum(sizes) / len(sizes), 1) if sizes else None, 'now_rows': len(now_rows),
                     'llm_calls_by_day': dict(sorted(llm_calls.items())[-21:]), 'rare_word_cache': len(extractor.cache),
                     'known_foods': len(set(view.known.values())), 'lexicon_forms': len(view.lexicon)},
            'points': out_points, 'terms': meta_terms, 'names': res, 'actual_lists': actual}


if __name__ == '__main__':
    main()
