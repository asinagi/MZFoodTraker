"""2026-12-08 simplification round: simple-v1 (food relevance as a gate, mention popularity and momentum, OBSERVE / RANK
tiers), its place in the engine, the rows, the public candidate list and the admin list, and the legacy paths it leaves
unchanged. SQLite stand-in, fake NIM."""
import copy
import unittest
from datetime import timedelta

from trend_support import NOW, World, approve, doc, press_runs, verdict

try:
    import kiwipiepy  # noqa: F401
    KIWI = True
except ImportError:
    KIWI = False

SRC = 'press_kfoodtimes'


def runs(hours=400, step=2, end=NOW):
    return sorted((end - timedelta(hours=h), False) for h in range(0, hours, step))


def agg(*hours_ago, src=SRC, promo=False):
    return {'events': [(src, NOW - timedelta(hours=h), '%s-%s' % (src, h), promo) for h in hours_ago], 'found_by': set()}


def judged(cls='FOOD', generic=False, relation=None):
    return {'term_class': cls, 'food_confidence': 70.0, 'generic': generic, 'relation': relation}


def settings(**simple):
    from food_trends.trend_settings import DEFAULTS
    s = copy.deepcopy(DEFAULTS)
    s['simple'].update(simple)
    return s


class Relevance(unittest.TestCase):
    """Only what is clearly not food is out; the type is metadata and never a score."""

    def rel(self, name, cls='UNCERTAIN', noise=None, signal=False, lexicon=None, override=None, **kw):
        from food_trends.simple_trend import rule_relevance
        from food_trends.term_extract import flat
        return rule_relevance(flat(name), judged(cls, **kw), {'noise': noise, 'food_signal': signal}, lexicon, override)

    def test_dishes_products_everyday_dishes_brands_and_stores_count(self):
        self.assertEqual(self.rel('머랭롤', 'FOOD')['type'], 'DISH')
        self.assertEqual(self.rel('삼계탕라면', 'FOOD_PRODUCT')['type'], 'FOOD_PRODUCT')
        self.assertEqual(self.rel('김밥', 'FOOD', generic=True), {'relevant': True, 'type': 'GENERIC_DISH', 'reason': 'RULE_CLASS_FOOD'})
        self.assertEqual(self.rel('성심당', 'BRAND')['type'], 'BRAND')
        self.assertEqual(self.rel('연남동 베이커리', 'RESTAURANT')['type'], 'STORE')
        self.assertTrue(self.rel('요아정', signal=True)['relevant'])                     # a coinage with a food word beside it
        self.assertEqual(self.rel('고메', lexicon='BRAND')['type'], 'BRAND')

    def test_strict_relevance_needs_the_names_own_evidence(self):
        """The public path since the 2026-12-08 replay: context words, a low-confidence class, a short Latin BRAND token, a
        business-name lexicon entry and an ingredient word only the all-topic feed carries are unknown, not food."""
        def strict(name, cls='UNCERTAIN', conf=70.0, **kw):
            from food_trends.simple_trend import rule_relevance
            from food_trends.term_extract import flat
            filt = {'noise': None, 'food_signal': kw.pop('signal', False), 'general_only': kw.pop('general_only', False)}
            lexicon = kw.pop('lexicon', None)
            verdict = dict(judged(cls, **kw), food_confidence=conf)
            return rule_relevance(flat(name), verdict, filt, lexicon, None, strict=True, min_confidence=60)
        self.assertEqual(strict('도전', 'FOOD', 35.0)['reason'], 'RULE_CONFIDENCE_BELOW_60')        # a word ending in a dish syllable
        self.assertEqual(strict('김밥', 'FOOD', 87.0, generic=True)['type'], 'GENERIC_DISH')        # an everyday dish counts
        self.assertEqual(strict('파블로바', 'FOOD', 40.0, lexicon='GENERAL_FOOD')['relevant'], True)   # a lexicon food counts
        self.assertIsNone(strict('아시아', signal=True)['relevant'])                                  # food words beside it only
        self.assertEqual(strict('Dec', 'BRAND')['reason'], 'BRAND_CLASS_NOT_A_KNOWN_FOOD_BRAND')
        self.assertEqual(strict('맥도날드', 'BRAND')['type'], 'BRAND')
        self.assertIsNone(strict('하루', lexicon='BRAND')['relevant'])                                # a business-name entry
        self.assertIsNone(strict('은행', 'INGREDIENT', 65.0, general_only=True)['relevant'])          # bank, not ginkgo nut
        self.assertTrue(strict('카다이프', 'INGREDIENT', 70.0)['relevant'])
        self.assertEqual(strict('CU', 'BRAND')['reason'], 'DISTRIBUTION_CHANNEL')

    def test_clear_non_food_is_out_and_unknown_stays_unknown(self):
        self.assertEqual(self.rel('CU', 'BRAND')['reason'], 'DISTRIBUTION_CHANNEL')     # a store chain that sells everything
        self.assertEqual(self.rel('배달의민족', 'BRAND')['relevant'], False)
        self.assertEqual(self.rel('홍길동', 'PERSON')['relevant'], False)
        self.assertEqual(self.rel('을지로 골목', 'RESTAURANT')['type'], 'PLACE')
        self.assertEqual(self.rel('코어위브 나스닥', noise='OTHER_DOMAIN')['relevant'], False)
        self.assertIsNone(self.rel('주인')['relevant'])                                  # nothing says food or not food

    def test_a_name_that_is_exactly_a_country_or_a_place_is_not_food(self):
        # 2026-12-10: a country name reached the public list as an ingredient through the public lexicon (origin entries)
        self.assertEqual(self.rel('베트남', 'INGREDIENT', lexicon='GENERAL_FOOD'), {'relevant': False, 'type': 'PLACE', 'reason': 'PLACE_NAME'})
        self.assertEqual(self.rel('영국', 'UNCERTAIN', signal=True)['reason'], 'PLACE_NAME')
        self.assertEqual(self.rel('광주', 'FOOD')['reason'], 'PLACE_NAME')                     # a Korean region (discovery.PLACES)
        self.assertEqual(self.rel('베트남쌀국수', 'FOOD')['type'], 'DISH')                       # a compound keeps its food class
        self.assertEqual(self.rel('뉴욕치즈케이크', 'FOOD')['type'], 'DISH')
        self.assertEqual(self.rel('부산어묵', 'FOOD')['type'], 'DISH')
        self.assertEqual(self.rel('가나', 'BRAND')['reason'], 'FOOD_BRAND')                     # also a chocolate brand: not listed
        self.assertTrue(self.rel('베트남', 'INGREDIENT', override={'entity_type': 'FOOD'})['relevant'])   # an admin decision wins

    def test_an_approved_name_or_its_abbreviation_is_not_new_and_admin_decisions_win(self):
        self.assertEqual(self.rel('두쫀쿠', 'FOOD', relation=('EXISTING', 'F1'))['type'], 'APPROVED_FOOD')
        self.assertEqual(self.rel('두쫀쿠', 'UNCERTAIN', relation=('ALIAS', 'F1'))['reason'], 'ALIAS_OF_APPROVED')
        self.assertEqual(self.rel('머랭롤', 'FOOD', override={'manual': 'REJECT'})['relevant'], False)
        self.assertEqual(self.rel('주인', override={'entity_type': 'FOOD'}), {'relevant': True, 'type': 'DISH', 'reason': 'ADMIN_FOOD'})

    def test_the_internal_path_reads_the_llm_type_only_where_it_judged(self):
        from food_trends.simple_trend import llm_relevance
        unknown = {'relevant': None, 'type': 'UNKNOWN', 'reason': 'NO_FOOD_SIGNAL'}
        dish = {'relevant': True, 'type': 'DISH', 'reason': 'RULE_CLASS_FOOD'}
        self.assertEqual(llm_relevance(unknown, 'FOOD', 92)['relevant'], True)
        self.assertEqual(llm_relevance(unknown, 'FOOD', 60)['by'], 'rule')            # below the entry confidence: the rule
        self.assertEqual(llm_relevance(dish, 'NON_FOOD', 5)['relevant'], False)
        self.assertEqual(llm_relevance(unknown, 'BRAND', 90)['relevant'], False)       # a business: only a food one the rule knows
        self.assertEqual(llm_relevance(dish, None, None)['by'], 'rule')
        admin = {'relevant': True, 'type': 'DISH', 'reason': 'ADMIN_FOOD'}
        self.assertEqual(llm_relevance(admin, 'NON_FOOD', 5)['relevant'], True)        # an admin decision is never replaced


class Signals(unittest.TestCase):
    def evaluate(self, a, cov=None, verdict_=None, **kw):
        from food_trends.simple_trend import evaluate, fresh_coverage
        s = kw.pop('s', None) or settings()
        cov = {SRC: runs()} if cov is None else cov
        return evaluate('머랭롤', verdict_ or judged(), {'noise': None, 'food_signal': True}, a, fresh_coverage(cov, NOW, s), NOW, s, **kw)

    def test_popularity_is_independent_mentions_on_a_log_scale(self):
        from food_trends.simple_trend import popularity, settings_of
        from food_trends.trend_scoring import momentum_events
        ss = settings_of(settings())
        self.assertEqual(popularity([], NOW, ss), (0.0, 0))
        self.assertEqual(popularity(momentum_events(agg(1, 2, 3)), NOW, ss), (30.0, 3))
        self.assertEqual(popularity(momentum_events(agg(*range(1, 101))), NOW, ss)[0], 100.0)
        self.assertEqual(popularity(momentum_events(agg(1, 2, 3, promo=True)), NOW, ss), (0.0, 0))   # promotion is not interest
        self.assertEqual(popularity(momentum_events(agg(1, 200)), NOW, ss)[1], 1)                    # 7 days only

    def test_three_recent_mentions_against_none_rank(self):
        out = self.evaluate(agg(3, 20, 40))
        self.assertEqual((out['tier'], out['momentum_basis'], out['mentions_7d'], out['rising']), ('RANK', '72h', 3, True))
        self.assertGreater(out['momentum'], 90)
        self.assertEqual(out['score'], round(0.5 * out['popularity'] + 0.5 * out['momentum'], 1))

    def test_a_steady_name_is_observed_not_ranked_unless_the_floor_is_lowered(self):
        steady = self.evaluate(agg(3, 30, 80, 100))                                    # 2 recent vs 2 before
        self.assertEqual((steady['momentum'], steady['rising'], steady['tier']), (50.0, False, 'OBSERVE'))
        self.assertEqual(self.evaluate(agg(5, 100))['tier'], 'OBSERVE')                # too few for a momentum, still observed
        self.assertEqual(self.evaluate(agg(3, 30, 80, 100), s=settings(rank_min_momentum=0))['tier'], 'RANK')   # any known momentum

    def test_the_seven_day_window_speaks_when_72_hours_are_too_few(self):
        out = self.evaluate(agg(100, 150, 160))                                         # 72 h pair 0 vs 1; 7 d pair 3 vs 0
        self.assertEqual((out['windows']['72h']['reason'], out['momentum_basis'], out['tier']), ('TOO_FEW_EVENTS', '7d', 'RANK'))
        falling = self.evaluate(agg(100, 110, 120))                                     # 72 h pair 0 vs 3
        self.assertEqual((falling['momentum_basis'], falling['rising'], falling['tier']), ('72h', False, 'OBSERVE'))
        self.assertLess(falling['momentum'], 50)

    def test_an_unread_window_is_unknown_never_zero(self):
        out = self.evaluate(agg(3, 20, 40), cov={SRC: runs(hours=100)})               # reads reach back 98 h only
        self.assertEqual(out['windows']['72h']['reason'], 'WINDOW_NOT_OBSERVED')
        self.assertEqual(out['windows']['7d']['reason'], 'WINDOW_NOT_OBSERVED')
        self.assertEqual(out['momentum_basis'], '24h')                                  # 2 vs 1 in the windows that were read
        stale = self.evaluate(agg(30, 40, 50), cov={SRC: runs(end=NOW - timedelta(hours=20))})   # the feed stopped 20 h ago
        self.assertEqual((stale['momentum'], stale['score'], stale['tier']), (None, None, 'OBSERVE'))

    def test_tiers_for_little_and_old_evidence(self):
        self.assertEqual(self.evaluate(agg(3))['tier'], 'SEEN')
        self.assertEqual(self.evaluate(agg(200, 300))['tier'], 'LOW_FREQUENCY')
        self.assertEqual(self.evaluate(agg(3, 20, 40), verdict_=judged('PERSON'))['tier'], 'EXCLUDED')
        self.assertEqual(self.evaluate(agg(3, 20, 40), verdict_=judged('FOOD', relation=('EXISTING', 'F1')))['tier'], 'APPROVED')

    def test_food_relevance_never_raises_the_score(self):
        dish = self.evaluate(agg(3, 20, 40))
        everyday = self.evaluate(agg(3, 20, 40), verdict_=judged('FOOD', generic=True))
        unsure = self.evaluate(agg(3, 20, 40), verdict_=dict(judged('FOOD'), food_confidence=35.0))
        self.assertEqual({dish['score'], everyday['score'], unsure['score']}, {dish['score']})
        self.assertEqual(everyday['tier'], 'RANK')                                      # a rising 김밥 may be tracked (§2)
        self.assertEqual(unsure['tier'], 'UNKNOWN')                                     # strict: the rule is not sure
        self.assertEqual(self.evaluate(agg(3, 20, 40), verdict_=dict(judged('FOOD'), food_confidence=35.0),
                                       s=settings(strict_relevance=False))['tier'], 'RANK')

    def test_tier_history_and_track_recommendation(self):
        two = {'events': agg(3, 20).get('events') + agg(40, src='press_thinkfood')['events'], 'found_by': set()}
        cov = {SRC: runs(), 'press_thinkfood': runs()}
        first = self.evaluate(two, cov=cov)
        self.assertEqual((first['tier'], first['track_recommended']), ('RANK', False))
        later = self.evaluate(two, cov=cov, previous=dict(first, rank_since=(NOW - timedelta(hours=30)).isoformat(),
                                                           tier_since=(NOW - timedelta(hours=30)).isoformat()))
        self.assertTrue(later['track_recommended'])                                     # 30 h in RANK, two sources
        self.assertEqual(later['tier_since'], (NOW - timedelta(hours=30)).isoformat())
        one_source = self.evaluate(agg(3, 20, 40), previous={'tier': 'RANK', 'rank_since': (NOW - timedelta(hours=30)).isoformat()})
        self.assertFalse(one_source['track_recommended'])

    def test_the_internal_tier_is_kept_apart(self):
        out = self.evaluate(agg(3, 20, 40), verdict_=judged('FOOD'), llm={'entity_type': 'NON_FOOD', 'food_confidence': 3})
        self.assertEqual((out['tier'], out['internal']['tier']), ('RANK', 'EXCLUDED'))
        unsure = self.evaluate(agg(3, 20, 40), verdict_=dict(judged('FOOD'), food_confidence=35.0),
                               llm={'entity_type': 'FOOD', 'food_confidence': 92})
        self.assertEqual((unsure['tier'], unsure['internal']['tier']), ('UNKNOWN', 'RANK'))   # the LLM decides it, admin side only
        self.assertNotIn('internal', self.evaluate(agg(3, 20, 40)))

    def test_the_memo_gives_the_same_windows(self):
        from food_trends.simple_trend import fresh_coverage, momentum
        from food_trends.trend_scoring import momentum_events
        s = settings()
        cov = fresh_coverage({SRC: runs(), 'press_thinkfood': runs(hours=50)}, NOW, s)
        memo = {}
        for a in (agg(3, 20, 40), agg(100, 110, 120, 200), agg(1, 2, src='press_thinkfood')):
            events = momentum_events(a)
            self.assertEqual(momentum(events, cov, [], s, memo), momentum(events, cov, [], s))


class TermLifecycle(unittest.TestCase):
    """2026-12-10 (final service spec F05): a candidate name's state from its own mentions by the approved foods' rule; no
    momentum is early (NEW) or insufficient, never a guessed state."""

    def life(self, age, **own):
        from food_trends.trend_scoring import term_lifecycle
        base = {'mentions_7d': 10, 'mentions_30d': 20, 'popularity': 50.0, 'momentum': None}
        return term_lifecycle({'semantic': {'own': dict(base, **own)}}, age)

    def test_states(self):
        self.assertEqual(self.life(3), 'NEW')                                   # no momentum yet, first seen 3 days ago
        self.assertEqual(self.life(40), 'INSUFFICIENT_DATA')
        self.assertEqual(self.life(3, momentum=80.0, popularity=30.0), 'EMERGING')
        self.assertEqual(self.life(20, momentum=80.0), 'RISING')
        self.assertEqual(self.life(20, momentum=80.0, popularity=90.0), 'HOT')
        self.assertEqual(self.life(20, momentum=50.0, popularity=70.0), 'SUSTAINED')
        self.assertEqual(self.life(20, momentum=20.0), 'DECLINING')
        self.assertEqual(self.life(20, momentum=35.0), 'COOLING')
        # quiet for days 8-30 after an older sighting, rising again
        self.assertEqual(self.life(60, momentum=80.0, mentions_7d=6, mentions_30d=6), 'RESURGENT')
        # the simple record when there is no semantic one
        from food_trends.trend_scoring import term_lifecycle
        self.assertEqual(term_lifecycle({'simple': {'momentum': 20.0, 'popularity': 40.0}}, 20), 'DECLINING')


class Lists(unittest.TestCase):
    def row(self, tid, simple=None, cls='FOOD', **info):
        parts = {'clusters': 3, 'filter': {'high_recall': True}}
        if simple is not None:
            parts['simple'] = simple
        return {'subject_kind': 'TERM', 'subject_id': tid, 'subject_name': tid, 'confidence': 'LOW', 'lifecycle': 'NEW',
                'components': {'discovery_score': 60.0, 'early_discovery_score': 71.0, 'rule_confidence': 75},
                'info': dict({'term_class': cls, 'state': 'NLP_FILTERED', 'discovery_parts': parts}, **info)}

    def test_new_candidates_come_from_the_rank_tier_or_the_legacy_score(self):
        from food_trends.trend_ranking import _entries, list_version
        rank = {'version': 'simple-v1', 'tier': 'RANK', 'score': 80.0}
        rows = [self.row('A', rank), self.row('B', dict(rank, tier='OBSERVE')), self.row('GEN', dict(rank, score=70.0), generic=True),
                self.row('BRAND', dict(rank, score=75.0), cls='BRAND', simple_only=True), self.row('OLD')]
        rows[2]['info']['discovery_parts']['generic'] = True
        lists = _entries([], rows, settings(semantic_public=False), {}, set())
        self.assertEqual(sorted(r['subject_id'] for r, _ in lists['new_candidates']), ['A', 'BRAND', 'GEN'])
        self.assertEqual(sorted(r['subject_id'] for r, _ in lists['early_candidates']), ['A', 'B', 'OLD'])   # legacy: unchanged
        legacy = _entries([], rows, settings(public_lists=False), {}, set())
        self.assertEqual(sorted(r['subject_id'] for r, _ in legacy['new_candidates']), ['A', 'B', 'OLD'])
        self.assertEqual((list_version('new_candidates', settings(semantic_public=False)), list_version('new_candidates', settings()),
                          list_version('new_candidates', settings(public_lists=False)), list_version('popular', settings())),
                         ('simple-v1', 'semantic-rules-v2', 'trend-score-v2', 'trend-score-v2'))

    def test_a_food_store_stays_off_the_public_list_unless_switched_on(self):
        from food_trends.trend_ranking import _entries
        store = {'version': 'simple-v1', 'tier': 'RANK', 'score': 70.0, 'type': 'STORE'}
        rows = [self.row('CAFE', store, cls='RESTAURANT', simple_only=True),
                self.row('BRAND', dict(store, type='BRAND'), cls='BRAND', simple_only=True)]
        self.assertEqual([r['subject_id'] for r, _ in _entries([], rows, settings(), {}, set())['new_candidates']], ['BRAND'])
        self.assertEqual(sorted(r['subject_id'] for r, _ in _entries([], rows, settings(public_stores=True), {}, set())['new_candidates']),
                         ['BRAND', 'CAFE'])

    def test_press_links_name_the_paper_not_the_byline(self):
        from food_trends.trend_public import press_outlet
        self.assertEqual(press_outlet('press_thinkfood', '홍길동 기자'), '식품음료신문')
        self.assertEqual(press_outlet('press_kfoodtimes', None), '한국외식신문')
        self.assertEqual(press_outlet('google_trends_rss', 'Google 트렌드'), 'Google 트렌드')   # not a paper: as stored

    def test_the_llm_tier_acts_only_where_public_use_is_allowed(self):
        from food_trends.trend_ranking import _entries
        rows = [self.row('X', {'version': 'simple-v1', 'tier': 'RANK', 'score': 80.0, 'internal': {'tier': 'EXCLUDED'}})]
        self.assertEqual(len(_entries([], rows, settings(), {}, set())['new_candidates']), 1)
        self.assertEqual(len(_entries([], rows, settings(), {'TREND_LLM_OUTPUT_PUBLIC': 'true'}, set())['new_candidates']), 1)   # trial key
        public = {'TREND_LLM_OUTPUT_PUBLIC': 'true', 'TREND_ENVIRONMENT': 'isolated-test'}
        self.assertEqual(_entries([], rows, settings(), public, set())['new_candidates'], [])

    def test_settings_are_editable_and_checked(self):
        from food_trends.trend_settings import SettingsError, TrendSettings
        w = World(use_kiwi=False)
        self.addCleanup(w.close)
        ts = TrendSettings(w.store)
        ts.update('simple', {'public_lists': False}, 'admin', '이전 목록으로 되돌림')
        self.assertFalse(ts.load()['simple']['public_lists'])
        self.assertEqual(ts.load()['simple']['rank_min_docs'], 3)
        with self.assertRaises(SettingsError):
            ts.update('simple_weights', {'popularity': 0.9}, 'admin', '합이 1이 아님')
        with self.assertRaises(SettingsError):
            ts.update('simple', {'public_lists': 'yes'}, 'admin', '형식 오류')


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class Engine(unittest.TestCase):
    def world(self, **verdicts):
        w = World(verdicts=verdicts)
        self.addCleanup(w.close)
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW, days=20)
        return w

    def test_every_name_with_evidence_gets_simple_parts_and_legacy_parts_stay(self):
        w = self.world()
        for h, src in ((10, SRC), (30, 'press_thinkfood'), (50, SRC)):
            doc(w.store, src, '머랭롤 디저트 인기 %d' % h, NOW - timedelta(hours=h))
        w.engine.run(NOW)
        parts = w.term('머랭롤')['discovery_parts_json']
        self.assertEqual((parts['simple']['tier'], parts['simple']['mentions_7d']), ('RANK', 3))
        self.assertIn('early_discovery_score', parts)                                   # the legacy scores are still there
        self.assertIn('momentum', parts)

    def test_short_momentum_is_the_same_on_seven_days_cut_from_fifteen(self):
        from food_trends.discovery_engine import since_coverage
        w = self.world()
        a, b = w.engine._coverage(NOW), since_coverage(w.engine._coverage(NOW, days=15), NOW - timedelta(days=7))
        self.assertEqual(a, b)

    def test_rows_lists_and_admin_on_the_simple_path(self):
        from food_trends import trend_admin
        from food_trends.trend_ranking import latest, snapshot
        from food_trends.trend_scoring import term_rows
        from food_trends.trend_settings import TrendSettings
        # 머랭롤: the LLM alone rejects it (trial key: not public); 스타벅스: a food brand the rule judge rejects as BRAND
        w = self.world(머랭롤=verdict('머랭롤', entity_type='GENERAL_KEYWORD', is_food=False, food_confidence=5, decision='REJECT'))
        for h, src in ((10, SRC), (30, 'press_thinkfood'), (50, SRC)):
            doc(w.store, src, '머랭롤 디저트 인기 %d' % h, NOW - timedelta(hours=h))
            doc(w.store, src, '스타벅스, 겨울 시즌 %d' % h, NOW - timedelta(hours=h + 1))   # a brand on its own is a name
        w.pipeline.run(NOW)
        self.assertEqual(w.term('머랭롤')['state'], 'REJECTED')
        self.assertEqual(w.term('스타벅스')['state'], 'REJECTED')
        w.engine.run(NOW, ingest=False)        # the next cycle reads the LLM's entity type into the internal tier
        rows = {r['subject_name']: r for r in term_rows(w.store, NOW, {})}
        self.assertTrue(rows['머랭롤']['info']['llm_hidden'])
        self.assertTrue(rows['스타벅스']['info']['simple_only'])
        self.assertEqual(rows['스타벅스']['components']['candidate_type'], 'BRAND')
        s = TrendSettings(w.store).load()
        s = dict(s, simple=dict(s['simple'], semantic_public=False))   # the switch off first (on by default since 2026-12-10)
        report = snapshot(w.store, [], list(rows.values()), NOW, s, {})
        got = latest(w.store, 'new_candidates')
        self.assertEqual(got['algorithm_version'], 'simple-v1')
        self.assertEqual(sorted(i['subject_name'] for i in got['items']), ['머랭롤', '스타벅스'])
        # the discovery ledger: the first entry of each candidate list, public and shadow, once
        self.assertEqual(report['discoveries'].get('new_candidates'), 2)
        self.assertEqual(report['discoveries'].get('shadow:new_candidates'), 1)
        # a known brand with its own rising press mentions (outside the approved foods' searches) may trend again (rising,
        # popular), never as a new discovery
        self.assertEqual(report['shadow'], {'new_candidates': 1, 'candidate_rising': 2, 'candidate_popular': 2})
        with w.store.tx() as t:
            ledger = t.rows("SELECT subject_id, reason, details_json FROM tr_events WHERE action='DISCOVERY'", table='tr_events')
        shadow = [e for e in ledger if e['reason'] == 'shadow:new_candidates']
        self.assertEqual(shadow[0]['subject_id'], w.term('머랭롤')['term_id'])
        self.assertEqual((shadow[0]['details_json']['path'], shadow[0]['details_json']['public']), ('INDEPENDENT', False))
        again = snapshot(w.store, [], list(rows.values()), NOW + timedelta(seconds=30), s, {})
        self.assertEqual(again['discoveries'], {})
        # the probe loop (round 4, LIVE): the specific food name gets a probe (an Instagram search the core plans), the brand not
        self.assertEqual(report['probes']['mode'], 'LIVE')
        with w.store.tx() as t:
            probes = t.rows("SELECT term_id, tag, status, found_path FROM tr_probes", table='tr_probes')
        self.assertEqual([(p['term_id'], p['tag'], p['status']) for p in probes], [(w.term('머랭롤')['term_id'], '머랭롤', 'ACTIVE')])
        self.assertEqual(report['candidate_tracked'], 1)
        # the semantic fields stay null on a list not ranked by semantic-rules-v2 (no shadow record in public)
        from food_trends.trend_public import TrendPublic
        item = [i for i in TrendPublic(w.store.db).lists('new_candidates', 10)['items'] if i['name'] == '머랭롤'][0]
        self.assertEqual((item['canonical_name'], item['entity_type'], item['aliases']), (None, None, []))
        self.assertEqual(TrendPublic(w.store.db).lists('candidate_rising', 10)['items'], [])
        # the semantic record is computed (admin, shadow): a known brand on its own is a broad name, not a new discovery
        self.assertEqual(rows['스타벅스']['components']['semantic']['decision'], 'GENERIC')
        s_on = dict(s, simple=dict(s['simple'], semantic_public=True))
        snapshot(w.store, [], list(rows.values()), NOW + timedelta(minutes=1), s_on, {})
        got = latest(w.store, 'new_candidates')
        self.assertEqual((got['algorithm_version'], [i['subject_name'] for i in got['items']]), ('semantic-rules-v2', ['머랭롤']))
        public = TrendPublic(w.store.db)
        item = public.lists('new_candidates', 10)['items'][0]
        self.assertEqual((item['canonical_name'], item['entity_type'], item['related_brand']), ('머랭롤', 'FOOD', None))
        self.assertEqual(sorted(i['name'] for i in public.lists('candidate_rising', 10)['items']), ['머랭롤', '스타벅스'])
        self.assertEqual(public.lists('candidate_popular', 10)['algorithm_version'], 'semantic-rules-v2')
        self.assertNotIn('스타벅스', [i['subject_name'] for i in latest(w.store, 'early_candidates')['items']])
        admin = trend_admin.TrendAdmin(w.store, clock=w.clock, environ=w.env)
        listed = {c['surface_form']: c for c in admin.candidates('REJECTED')}
        self.assertEqual(listed['머랭롤']['simple']['tier'], 'RANK')
        self.assertEqual(listed['머랭롤']['simple']['internal_tier'], 'EXCLUDED')     # the LLM's view, admin only
        self.assertEqual(listed['머랭롤']['semantic']['decision'], 'KEEP')            # the rule-only semantic record, admin too
        # an admin rejection does act publicly
        admin.act('reject', {'term_id': w.term('스타벅스')['term_id'], 'actor_ref': 'reviewer', 'reason': '유통 채널로 봄'})
        w.engine.run(NOW + timedelta(minutes=30), ingest=False)
        names = [r['subject_name'] for r in term_rows(w.store, NOW + timedelta(minutes=30), {})]
        self.assertNotIn('스타벅스', names)


if __name__ == '__main__':
    unittest.main()
