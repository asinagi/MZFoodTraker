"""2026-12-07 discovery-engine round: three separate scores (early discovery, short-term momentum, long-term), the post-Kiwi
high-recall filter with a budgeted priority queue, the rule-only watchlist corroboration path (Instagram-only names wait
for an independent source; nothing from Instagram is sent), Explore related queries read from gt_store (no collector
here), the experimental early gates (recorded, never applied) and the v2 contract fields. SQLite stand-in, fake NIM."""
import sys
import types
import unittest
from datetime import timedelta

from trend_support import NOW, World, approve, doc, press_runs, verdict

try:
    import kiwipiepy  # noqa: F401
    KIWI = True
except ImportError:
    KIWI = False

DJ = verdict('두쫀쿠', canonical_name='두바이 쫀득 쿠키')


def swap_module(test, name, module):
    """Put a stand-in for a gt_* module (mz-cf) in sys.modules for one test and restore whatever was there."""
    missing = object()
    before = sys.modules.get(name, missing)
    sys.modules[name] = module
    test.addCleanup(lambda: sys.modules.pop(name, None) if before is missing else sys.modules.__setitem__(name, before))


def headlines(w, base=NOW):
    doc(w.store, 'press_kfoodtimes', "두쫀쿠 품절 행렬… '두바이 쫀득 쿠키' 열풍", base - timedelta(days=2))
    doc(w.store, 'press_thinkfood', '편의점 업계, 두쫀쿠 디저트 잇따라 선보여', base - timedelta(days=1))
    doc(w.store, 'press_kfoodtimes', '두쫀쿠 인기에 디저트 카페 매출 증가', base - timedelta(hours=10))


class Filter(unittest.TestCase):
    """The high-recall filter removes only clear non-names; ambiguous compounds, spaced names and abbreviations stay."""

    def check(self, surface, cls='UNCERTAIN', conf=0.0, **info):
        from food_trends import food_lexicon as lex
        from food_trends.candidate_filter import noise_reason
        from food_trends.term_extract import flat
        base = {'normalized': flat(surface), 'surface': surface, 'head': lex.dish_head(flat(surface)), 'quoted_docs': 0, 'contexts': {},
                'proper_noun': False, 'parts_only': False, 'sources': ['press_kfoodtimes'], 'clusters': 1}
        base.update(info)
        return noise_reason({'surface_form': surface}, base, {'term_class': cls, 'food_confidence': conf})

    def test_clear_non_names_are_removed(self):
        self.assertEqual(self.check('Chelsea vs Liverpool LIVE'), 'LATIN_ONLY')
        self.assertEqual(self.check('구미 금오산 하늘다리 개통'), 'HEADLINE_PHRASE')
        self.assertEqual(self.check('LG전자TV사업매각설'), 'EVENT_WORD')
        self.assertEqual(self.check('코어위브 나스닥'), 'OTHER_DOMAIN')
        self.assertEqual(self.check('2025년'), 'NUMERIC')
        self.assertEqual(self.check('검거'), 'EVENT_WORD')
        self.assertEqual(self.check('주인'), 'COMMON_NOUN')
        self.assertEqual(self.check('삼계탕', cls='FOOD', conf=70, parts_only=True), 'PART_OF_LONGER_NAME')
        self.assertEqual(self.check('스타벅스', cls='BRAND'), 'RULE_CLASS_BRAND')

    def test_ambiguous_food_names_are_kept(self):
        for name, info in (('피스타치오스프레드', {}), ('수제두바이', {}), ('고디바 모찌', {}), ('요아정', {'proper_noun': True}),
                           ('감바스 짜파게티', {}), ('대방어', {'contexts': {'food': 1}}), ('솥뚜껑 닭볶음탕', {})):
            self.assertIsNone(self.check(name, **info), name)

    def test_a_coined_short_name_is_not_a_common_noun(self):
        """Production 2026-12-07: 요아정 (Instagram co-tag, no proper-noun cue) was dropped as COMMON_NOUN."""
        self.assertEqual(self.check('요아정'), 'COMMON_NOUN')
        self.assertIsNone(self.check('요아정', rare_word=True))
        self.assertEqual(self.check('주인', rare_word=False), 'COMMON_NOUN')

    @unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
    def test_kiwi_tells_coinages_from_dictionary_words(self):
        from food_trends.term_extract import Extractor
        ext = Extractor([])
        self.assertEqual([ext.rare_word(w) for w in ('요아정', '두쫀쿠', '카다이프')], [True, True, True])
        self.assertEqual([ext.rare_word(w) for w in ('주인', '이슈', '일상', '결혼', '모찌')], [False] * 5)
        self.assertIsNone(Extractor([], use_kiwi=False).rare_word('요아정'))

    def test_strict_and_high_recall_on_the_same_input(self):
        from food_trends.candidate_filter import prefilter
        from food_trends.trend_settings import DEFAULTS
        info = {'normalized': '피스타치오스프레드', 'surface': '피스타치오스프레드', 'head': None, 'clusters': 1, 'sources': ['press_thinkfood']}
        out = prefilter({'surface_form': '피스타치오스프레드'}, info, {'term_class': 'UNCERTAIN', 'food_confidence': 10.0}, None, DEFAULTS)
        self.assertEqual((out['strict'], out['high_recall'], out['sendable']), (False, True, True))
        ig = prefilter({'surface_form': '피스타치오스프레드'}, dict(info, sources=['instagram_cotag']),
                       {'term_class': 'UNCERTAIN', 'food_confidence': 10.0}, None, DEFAULTS)
        self.assertFalse(ig['sendable'])   # Instagram-only: kept as a name, never sent

    def test_trending_search_only_names_without_food_signal_wait(self):
        """Production 2026-12-07: politicians and places from the all-topic trending feed filled 256 of the first 300 slots."""
        from food_trends import food_lexicon as lex
        from food_trends.candidate_filter import prefilter, queue_priority
        from food_trends.term_extract import flat

        def prio(surface, sources, contexts=None):
            info = {'normalized': flat(surface), 'surface': surface, 'head': lex.dish_head(flat(surface)), 'clusters': 3, 'sources': sources,
                    'contexts': contexts or {}, 'proper_noun': True}
            verdict = {'term_class': 'UNCERTAIN', 'food_confidence': 25.0}
            filt = prefilter({'surface_form': surface}, info, verdict)
            return filt, queue_priority(info, verdict, 70.0, filt)
        filt, person = prio('윤석열', ['google_trends_rss'])
        self.assertEqual((filt['general_only'], filt['food_signal'], filt['high_recall']), (True, False, True))   # kept, not dropped
        _, corroborated = prio('윤석열', ['google_trends_rss', 'press_thinkfood'])
        _, food_news = prio('두쫀쿠', ['google_trends_rss'], {'food': 1})             # a food word in the news title beside it
        _, dish = prio('머랭롤', ['google_trends_rss'])                                  # a dish head word
        self.assertGreaterEqual(corroborated, 2 * person - 0.1)                       # halved, never removed
        self.assertGreater(food_news, person)
        self.assertGreater(dish, person)


class Momentum(unittest.TestCase):
    def test_window_needs_reads_on_both_sides_and_no_long_gap(self):
        from food_trends.trend_scoring import window_covered
        runs = sorted((NOW - timedelta(hours=h), False) for h in range(0, 50, 2))
        self.assertTrue(window_covered(runs, NOW - timedelta(hours=48), NOW, 6))
        holed = [r for r in runs if not NOW - timedelta(hours=30) < r[0] < NOW - timedelta(hours=20)]
        self.assertFalse(window_covered(holed, NOW - timedelta(hours=48), NOW, 6))        # 10 h without a read
        self.assertFalse(window_covered(runs, NOW - timedelta(hours=60), NOW, 6))         # reads do not reach back
        flagged = [(at, at == NOW - timedelta(hours=10)) for at, _ in runs]
        self.assertFalse(window_covered(flagged, NOW - timedelta(hours=48), NOW, 6))     # the reader reported a possible gap

    def test_one_event_against_none_is_not_a_momentum(self):
        from food_trends.trend_scoring import short_momentum
        from food_trends.trend_settings import DEFAULTS
        coverage = {'press_kfoodtimes': sorted((NOW - timedelta(hours=h), False) for h in range(0, 160, 2))}
        one = {'events': [('press_kfoodtimes', NOW - timedelta(hours=3), 'c1', False)], 'found_by': set()}
        value, parts = short_momentum(one, coverage, {}, NOW, DEFAULTS)
        self.assertIsNone(value)                                                         # was 87.9 for 1 vs 0
        self.assertEqual(parts['windows']['72h']['reason'], 'TOO_FEW_EVENTS')
        self.assertEqual(parts['missing']['short_term_momentum'], 'TOO_FEW_EVENTS')
        three = {'events': [('press_kfoodtimes', NOW - timedelta(hours=h), 'c%d' % h, False) for h in (3, 20, 100)], 'found_by': set()}
        value, parts = short_momentum(three, coverage, {}, NOW, DEFAULTS)
        self.assertEqual(parts['basis'], '72h')
        self.assertGreater(value, 50)                                                    # 2 recent vs 1 previous


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class Scores(unittest.TestCase):
    def world(self, days):
        w = World(verdicts={'두쫀쿠': DJ})
        self.addCleanup(w.close)
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW, days=days)
        headlines(w)
        return w

    def test_early_score_exists_on_the_first_day_while_long_term_is_unknown(self):
        w = self.world(days=3)
        w.engine.run(NOW)
        parts = w.term('두쫀쿠')['discovery_parts_json']
        self.assertIsNone(w.term('두쫀쿠')['discovery_score'])              # long-term: no 7-day observed baseline
        self.assertEqual(parts['long_term']['missing'], 'NOT_ENOUGH_OBSERVED_DAYS')
        self.assertIsNotNone(parts['early_discovery_score'])                # early: no baseline needed
        self.assertEqual(parts['early']['docs_72h'], 3)
        self.assertEqual(parts['momentum']['windows']['24h']['value'] is not None, True)   # 48 h of reads every 6 h
        self.assertIsNone(parts['momentum']['windows']['72h']['value'])     # 144 h not read yet: unknown, not zero
        self.assertEqual(parts['momentum']['windows']['72h']['reason'], 'WINDOW_NOT_OBSERVED')

    def test_three_scores_are_kept_apart_in_the_rows(self):
        from food_trends.trend_scoring import term_rows
        w = self.world(days=25)
        w.engine.run(NOW)
        parts = w.term('두쫀쿠')['discovery_parts_json']
        self.assertIsNotNone(w.term('두쫀쿠')['discovery_score'])
        self.assertEqual(parts['short_term_momentum'], parts['momentum']['windows']['72h']['value'])
        (row,) = [r for r in term_rows(w.store, NOW) if r['subject_name'] == '두쫀쿠']
        c = row['components']
        self.assertEqual(c['momentum'], c['short_term_momentum'])           # v2: momentum is the short-term one for terms
        self.assertEqual(c['growth'], parts['growth'])                      # growth stays the 7-vs-23-day value
        self.assertNotEqual(c['early_discovery_score'], c['discovery_score'])

    def test_promotional_only_names_get_no_early_score(self):
        w = self.world(days=3)
        doc(w.store, 'press_thinkfood', '[광고] 말차크림빵 신제품 할인 이벤트', NOW - timedelta(hours=5), promo=1)
        w.engine.run(NOW)
        term = w.term('말차크림빵')
        self.assertIsNotNone(term)
        self.assertIsNone(term['discovery_parts_json'].get('early_discovery_score'))
        self.assertEqual(term['discovery_parts_json']['early']['missing']['early_discovery_score'], 'PROMO_ONLY')


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class Queue(unittest.TestCase):
    def setUp(self):
        self.w = World(verdicts={'두쫀쿠': DJ, '피스타치오스프레드': verdict('피스타치오스프레드', food_confidence=88)})
        self.addCleanup(self.w.close)
        approve(self.w.backend.foods, '두바이 초콜릿')
        press_runs(self.w.store, NOW, days=3)
        headlines(self.w)
        doc(self.w.store, 'press_thinkfood', "요즘 뜨는 '피스타치오스프레드' 디저트", NOW - timedelta(hours=6))

    def test_a_single_document_name_reaches_the_llm_when_its_priority_is_high(self):
        from food_trends.trend_settings import TrendSettings
        TrendSettings(self.w.store).update('llm_queue', {'single_doc_priority': 20}, 'test', '한 건 후보 시험')
        report = self.w.pipeline.run(NOW)
        names = {c['candidate_name'] for r in self.w.nim.requests for c in r['candidates']}
        self.assertIn('피스타치오스프레드', names)           # one document, rule score low: the strict rule never sent it
        self.assertEqual(self.w.term('피스타치오스프레드')['state'], 'PROVISIONAL_TRACKING')
        self.assertIn('eligible', report['pre_llm'])

    def test_the_daily_budget_and_priority_decide_who_goes_first(self):
        from food_trends.trend_settings import TrendSettings
        TrendSettings(self.w.store).update('llm_queue', {'per_cycle': 1, 'single_doc_priority': 0, 'min_priority': 0}, 'test', '예산 시험')
        report = self.w.pipeline.run(NOW)
        self.assertEqual(report['pre_llm'].get('LLM_PENDING'), 1)
        self.assertGreater(report['pre_llm']['eligible'], 1)
        moved = [c['candidate_name'] for r in self.w.nim.requests for c in r['candidates']]
        self.assertEqual(len(moved), 1)
        TrendSettings(self.w.store).update('llm_queue', {'per_cycle': 30, 'daily_new_terms': 1}, 'test', '하루 예산 시험')
        report = self.w.pipeline.run(NOW + timedelta(minutes=30))
        self.assertEqual((report['pre_llm']['room'], report['pre_llm'].get('LLM_PENDING')), (0, None))   # budget used: the rest wait

    def test_an_instagram_only_name_waits_and_goes_once_an_independent_source_names_it(self):
        from food_trends.term_extract import flat
        w = self.w
        eng = w.engine
        cand = {'normalized': flat('말차크림빵'), 'surface': '말차크림빵', 'head': '빵', 'quoted': False, 'brands': [], 'part_of': None}
        with w.store.tx() as t:
            for i in range(3):
                eng._evidence(t, cand, {'extra': {'found_by_foods': ['F1']}}, source='instagram_cotag', kind='HASHTAG',
                              signal='ig:post%d' % i, observed=NOW - timedelta(hours=3 + i), now=NOW, expires=NOW + timedelta(days=30))
        w.verdicts = None
        w.nim.verdicts['말차크림빵'] = verdict('말차크림빵', food_confidence=90)
        w.pipeline.run(NOW)
        term = w.term('말차크림빵')
        self.assertIn(term['state'], ('NLP_FILTERED', 'WATCHLIST'))
        self.assertIsNone(term['llm_judgement_id'])
        with w.store.tx() as t:
            t.update('tr_terms', {'term_id': term['term_id']}, {'state': 'WATCHLIST'})   # where the 121 production names sit
        sent = [c['candidate_name'] for r in w.nim.requests for c in r['candidates']]
        self.assertNotIn('말차크림빵', sent)
        doc(w.store, 'press_kfoodtimes', "편의점 '말차크림빵' 품절 행렬", NOW + timedelta(minutes=10))
        doc(w.store, 'press_thinkfood', '말차크림빵 인기에 베이커리 신메뉴 잇따라', NOW + timedelta(minutes=20))
        w.clock.advance(minutes=40)
        w.pipeline.run(w.clock())
        term = w.term('말차크림빵')
        self.assertIsNotNone(term['llm_judgement_id'])
        (req,) = [r for r in w.nim.requests if any(c['candidate_name'] == '말차크림빵' for c in r['candidates'])]
        (c,) = [c for c in req['candidates'] if c['candidate_name'] == '말차크림빵']
        self.assertTrue(all(e['source_type'] == 'PRESS_HEADLINE_FEATURES' for e in c['evidence']))   # nothing from Instagram


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class EarlyGates(unittest.TestCase):
    def test_the_experimental_set_is_recorded_and_never_applied(self):
        from food_trends.trend_settings import TrendSettings
        w = World(verdicts={'두쫀쿠': DJ})
        self.addCleanup(w.close)
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW, days=7)
        headlines(w)
        s = TrendSettings(w.store)
        s.update('auto_approval_gates', {'min_growth': 99}, 'test', '실제 관문은 막고')
        s.update('early_gates', {'min_early_score': 1, 'min_momentum': 1}, 'test', '실험 관문은 통과시키는 시험')
        w.pipeline.run(NOW)
        w.clock.advance(hours=30)
        doc(w.store, 'press_thinkfood', '두쫀쿠 열풍 지속, 버터떡도 품절', w.clock() - timedelta(hours=3))
        w.pipeline.run(w.clock())
        term = w.term('두쫀쿠')
        early = term['gates_json']['experimental_early']
        self.assertEqual((early['passed'], early['applied']), (True, False), early)
        self.assertEqual(term['state'], 'PROVISIONAL_TRACKING')              # the real gates decide: growth blocked it
        self.assertEqual(w.decisions(term['term_id']), [])                   # no decision row from the experiment
        with w.store.tx() as t:
            events = t.rows("SELECT action FROM tr_events WHERE subject_id=:b_t AND action='EXPERIMENT_EARLY'", {'b_t': term['term_id']})
        self.assertEqual(len(events), 1)


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class ExploreRelated(unittest.TestCase):
    def setUp(self):
        rows = [{'batch_id': 'GTB1', 'method': 'MANUAL_CSV', 'subject_kind': 'FOOD', 'subject_id': 'F1', 'seed': '두쫀쿠',
                 'text': '피스타치오 크림빵', 'section': 'RISING', 'value': None, 'value_text': '+350%', 'collected_at': NOW - timedelta(hours=4)},
                {'batch_id': 'GTB1', 'method': 'MANUAL_CSV', 'subject_kind': 'FOOD', 'subject_id': 'F1', 'seed': '두쫀쿠',
                 'text': '두쫀쿠 만들기', 'section': 'TOP', 'value': 100, 'value_text': '100', 'collected_at': NOW - timedelta(hours=4)}]

        class GtStore:
            def __init__(self, db, clock=None, environ=None):   # gt_store.GtStore at mz-cf 3b8f691
                self.db = db

            def related(self, since, sections=('TOP', 'RISING'), kinds=('QUERY', 'TOPIC'), methods=None):
                return list(rows)
        module = types.ModuleType('food_trends.gt_store')
        module.GtStore = GtStore
        swap_module(self, 'food_trends.gt_store', module)

    def test_rising_queries_become_discovery_documents_without_any_request(self):
        w = World()
        self.addCleanup(w.close)
        report = w.engine.run(NOW)
        self.assertEqual(report['explore_related']['documents'], 2)
        self.assertEqual(report['explore_related']['rising'], 1)
        with w.store.tx() as t:
            docs = t.rows("SELECT source_code, feed_code, query_group FROM tr_documents WHERE source_code='trends_explore_related'")
        self.assertEqual(sorted(d['query_group'] for d in docs), ['RISING', 'TOP'])
        term = w.term('피스타치오 크림빵')
        self.assertIsNotNone(term)
        with w.store.tx() as t:
            src = t.rows('SELECT source_code FROM tr_evidence WHERE term_id=:b_t', {'b_t': term['term_id']})
        self.assertEqual({r['source_code'] for r in src}, {'trends_explore_related'})
        self.assertEqual(w.engine.run(NOW + timedelta(hours=1))['explore_related'], {})   # idempotent

    def test_without_gt_store_discovery_goes_on(self):
        swap_module(self, 'food_trends.gt_store', None)   # import fails
        w = World()
        self.addCleanup(w.close)
        self.assertEqual(w.engine.run(NOW)['explore_related'], {'skipped': 'gt_store_unavailable'})


class ExploreCheck(unittest.TestCase):
    """A term that just became provisional asks the gt_* pipeline (mz-cf) for a candidate check; Instagram-only names never."""

    def fake(self):
        calls = []
        jobs = types.ModuleType('food_trends.gt_jobs')
        jobs.enqueue = lambda store, kind, sid, names, kinds, **kw: calls.append((kind, sid, names, kinds, kw.get('priority'))) or 2
        gt = types.ModuleType('food_trends.gt_store')

        class GtStore:
            def __init__(self, db, clock=None, environ=None):
                self.db = db
        gt.GtStore = GtStore
        for name, mod in (('food_trends.gt_jobs', jobs), ('food_trends.gt_store', gt)):
            swap_module(self, name, mod)
        return calls

    @unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
    def test_a_new_provisional_term_asks_for_an_explore_check(self):
        calls = self.fake()
        w = World(verdicts={'두쫀쿠': DJ})
        self.addCleanup(w.close)
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW, days=3)
        headlines(w)
        w.pipeline.run(NOW)
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'PROVISIONAL_TRACKING')
        self.assertIn(('TERM', term['term_id'], ['두쫀쿠'], ['TS_90D', 'RELATED'], 8), calls)

    @unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
    def test_the_real_gt_jobs_queue_gets_one_candidate_check(self):
        try:
            from food_trends.gt_store import GtStore
        except ImportError:
            self.skipTest('gt_* pipeline not merged')
        w = World(environ={'GT_JOBS_ENABLED': 'true'}, verdicts={'두쫀쿠': DJ})
        self.addCleanup(w.close)
        GtStore(w.db, environ=w.env).migrate()
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW, days=3)
        headlines(w)
        w.pipeline.run(NOW)
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'PROVISIONAL_TRACKING')
        with w.store.tx() as t:
            jobs = t.rows("SELECT job_type, subject_kind, subject_id FROM gt_jobs WHERE subject_id=:b_s", {'b_s': term['term_id']})
        self.assertTrue(jobs)
        self.assertEqual({(j['job_type'], j['subject_kind']) for j in jobs}, {('CANDIDATE_CHECK', 'TERM')})
        w.pipeline.run(NOW + timedelta(hours=1))   # already provisional: no second request
        with w.store.tx() as t:
            again = t.scalar('SELECT count(*) n FROM gt_jobs WHERE subject_id=:b_s', {'b_s': term['term_id']})
        self.assertEqual(again, len(jobs))

    def test_instagram_only_names_never_go_to_explore(self):
        from food_trends.trend_pipeline import TrendPipeline
        calls = self.fake()
        p = TrendPipeline.__new__(TrendPipeline)
        p.store, p.environ = types.SimpleNamespace(db=None), {}
        ig = {'term_id': 'T1', 'surface_form': '과일모찌', 'discovery_parts_json': {'sources': ['instagram_cotag'], 'filter': {'sendable': False}}}
        self.assertEqual(p.explore_check(ig, NOW), 0)
        self.assertEqual(calls, [])
        press = dict(ig, discovery_parts_json={'sources': ['instagram_cotag', 'press_foodnews'], 'filter': {'sendable': True}})
        self.assertEqual(p.explore_check(press, NOW), 2)

    def test_without_the_gt_modules_nothing_happens(self):
        from food_trends.trend_pipeline import TrendPipeline
        for name in ('food_trends.gt_jobs', 'food_trends.gt_store'):
            swap_module(self, name, None)
        p = TrendPipeline.__new__(TrendPipeline)
        p.store, p.environ = types.SimpleNamespace(db=None), {}
        term = {'term_id': 'T1', 'surface_form': '두쫀쿠', 'discovery_parts_json': {'filter': {'sendable': True}}}
        self.assertEqual(p.explore_check(term, NOW), 0)


class Contract(unittest.TestCase):
    def test_early_list_uses_rule_eligibility_and_missing_reasons_are_codes(self):
        from food_trends.trend_ranking import _entries
        from food_trends.trend_settings import DEFAULTS
        row = {'subject_kind': 'TERM', 'subject_id': 'T1', 'subject_name': '요아정', 'confidence': 'LOW', 'lifecycle': 'NEW',
               'components': {'discovery_score': None, 'early_discovery_score': 71.0, 'rule_confidence': 75, 'short_term_momentum': None,
                              'missing': {'discovery_score': 'NOT_ENOUGH_OBSERVED_DAYS'}},
               'info': {'term_class': 'FOOD', 'state': 'NLP_FILTERED', 'discovery_parts': {'clusters': 3, 'filter': {'high_recall': True}}}}
        lists = _entries([], [row], DEFAULTS, {}, set())
        self.assertEqual([r['subject_id'] for r, _ in lists['early_candidates']], ['T1'])
        self.assertEqual(lists['new_candidates'], [])                       # long-term score unknown: not in that list
        from food_trends.trend_public import TrendPublic
        reasons = TrendPublic._missing({'components_json': row['components']})
        self.assertEqual(reasons['discovery_score'], 'NOT_ENOUGH_OBSERVED_DAYS')
        self.assertEqual(reasons['short_term_momentum'], 'NOT_COMPUTED')
        self.assertNotIn('early_discovery_score', reasons)

    def test_known_names_are_not_rule_only_public_candidates(self):
        """Request §8 (legacy list, simple.public_lists off): common is not trending. A lexicon food name or an everyday dish
        needs the LLM or admin path. simple-v1 (tests/test_simple_trend.py) lets a rising everyday dish in."""
        import copy
        from food_trends.trend_ranking import _entries
        from food_trends.trend_settings import DEFAULTS
        DEFAULTS = copy.deepcopy(DEFAULTS)
        DEFAULTS['simple']['public_lists'] = False

        def row(tid, **parts):
            return {'subject_kind': 'TERM', 'subject_id': tid, 'subject_name': tid, 'confidence': 'LOW', 'lifecycle': 'NEW',
                    'components': {'discovery_score': 60.0, 'early_discovery_score': 71.0, 'rule_confidence': 75},
                    'info': {'term_class': 'FOOD', 'state': 'NLP_FILTERED', 'discovery_parts': dict({'clusters': 3, 'filter': {'high_recall': True}}, **parts)}}
        lists = _entries([], [row('NEW'), row('LEX', lexicon='GENERAL_FOOD'), row('GEN', generic=True), row('BRD', lexicon='BRAND')],
                         DEFAULTS, {}, set())
        self.assertEqual(sorted(r['subject_id'] for r, _ in lists['early_candidates']), ['BRD', 'NEW'])
        self.assertEqual(sorted(r['subject_id'] for r, _ in lists['new_candidates']), ['BRD', 'NEW'])
        provisional = row('LEX', lexicon='GENERAL_FOOD')
        provisional['info']['state'] = 'PROVISIONAL_TRACKING'
        lists = _entries([], [provisional], DEFAULTS, {'TREND_LLM_OUTPUT_PUBLIC': 'true', 'TREND_ENVIRONMENT': 'isolated-test'}, set())
        self.assertEqual([r['subject_id'] for r, _ in lists['early_candidates']], ['LEX'])   # the LLM path still decides


if __name__ == '__main__':
    unittest.main()
