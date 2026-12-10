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


class RiseEvidence(unittest.TestCase):
    """2026-12-11 (final spec F04 re-check): a rise is an increase seen with enough of the name's own mentions on both sides
    of the comparison, spread over days; fewer is an early signal, never a rise. The candidate lists and the lifecycle read
    it, and the level and the rise come from the collection that ran alike before and after (no candidate probe posts)."""

    def rise(self, *hours, previous=None):
        from food_trends.simple_trend import evaluate, fresh_coverage, rise_view
        s = settings()
        o = evaluate('머랭롤', judged(), {'noise': None, 'food_signal': True}, agg(*hours), fresh_coverage({SRC: runs()}, NOW, s), NOW, s)
        return rise_view(o, previous, NOW, s)

    def test_an_increase_with_enough_mentions_on_both_sides_and_days_is_a_rise(self):
        r = self.rise(2, 5, 10, 20, 26, 30, 35, 40, 50, 55, 60, 70, 80, 100, 120, 140)   # 12 in the last 72 h, 4 in the 72 h before
        self.assertEqual((r['status'], r['reason'], r['window'], r['recent'], r['previous']), ('RISING', 'INCREASE_WITH_EVIDENCE', '72h', 12, 4))
        self.assertEqual(r['change_pct'], 200.0)
        self.assertGreaterEqual(r['active_days'], 2)
        self.assertGreaterEqual(r['momentum'], 65)
        self.assertEqual(r['since'], NOW.isoformat())

    def test_an_increase_without_that_evidence_is_an_early_signal(self):
        first = self.rise(*range(2, 62, 5), 100)                                      # 12 against 1: a first appearance
        self.assertEqual((first['status'], first['reason'], first['change_pct']), ('EARLY_SIGNAL', 'NO_BASELINE', None))
        few = self.rise(2, 10, 20, 30, 40, 50, 80, 100, 120)                          # 6 against 3
        self.assertEqual((few['status'], few['reason'], few['change_pct']), ('EARLY_SIGNAL', 'FEW_MENTIONS', 100.0))
        burst = self.rise(*[0.1 * n for n in range(1, 13)], 80, 100, 120, 140)        # 12 within 1.2 hours
        self.assertEqual((burst['status'], burst['reason'], burst['active_days']), ('EARLY_SIGNAL', 'ONE_DAY', 1))

    def test_falling_steady_and_unknown(self):
        fall = self.rise(2, 30, *range(80, 140, 5))                                   # 2 against 12
        self.assertEqual((fall['status'], fall['reason']), ('FALLING', 'DECREASE_WITH_EVIDENCE'))
        same = self.rise(*range(2, 72, 7), *range(75, 145, 7))                        # 10 against 10
        self.assertEqual((same['status'], same['reason']), ('STEADY', 'NO_INCREASE'))
        small = self.rise(*range(2, 72, 6), *range(75, 145, 7))                       # 12 against 10: below the rising level
        self.assertEqual((small['status'], small['reason']), ('STEADY', 'SMALL_CHANGE'))
        unknown = self.rise(5)
        self.assertEqual((unknown['status'], unknown['reason'], unknown['momentum']), ('UNKNOWN', 'TOO_FEW_EVENTS', None))

    def test_the_status_keeps_its_start_while_it_holds(self):
        hours = (2, 5, 10, 20, 26, 30, 35, 40, 50, 55, 60, 70, 80, 100, 120, 140)
        earlier = (NOW - timedelta(hours=30)).isoformat()
        self.assertEqual(self.rise(*hours, previous={'status': 'RISING', 'since': earlier})['since'], earlier)
        self.assertEqual(self.rise(*hours, previous={'status': 'EARLY_SIGNAL', 'since': earlier})['since'], NOW.isoformat())

    def test_a_tracked_name_compares_two_whole_periods_of_its_own_search(self):
        # 2026-12-11 (scope check after the final spec): a name under active tracking, once its own search has read six
        # consecutive whole KST days, compares the last three with the three before -- one search, one scope. The search's
        # first day (read only in part: what starting a search adds) is no complete day and never compared; later days are.
        from food_trends.simple_trend import rise_view, tracking_window
        s = settings()
        days = ['2026-12-0%d' % d for d in range(1, 7)]                  # KST 12-01 .. 12-06: yesterday at NOW
        stats = {'complete_days': days, 'posts_by_day': {'2026-11-30': 400, **dict(zip(days, (10, 11, 9, 20, 18, 22)))}}
        w = tracking_window(stats, NOW, s)
        self.assertEqual((w['scope'], w['momentum_basis'], w['windows']['72h']['recent'], w['windows']['72h']['previous']),
                         ('TRACKING', '72h', 60, 30))
        self.assertEqual(w['periods'], {'previous': ['2026-12-01', '2026-12-03'], 'recent': ['2026-12-04', '2026-12-06']})
        r = rise_view(dict(w, mentions_7d=4), None, NOW, s)
        self.assertEqual((r['status'], r['reason'], r['scope'], r['recent'], r['previous'], r['active_days'], r['change_pct'], r['mentions_7d']),
                         ('RISING', 'INCREASE_WITH_EVIDENCE', 'TRACKING', 60, 30, 3, 100.0, 4))
        same = tracking_window(dict(stats, posts_by_day=dict(zip(days, (10,) * 6))), NOW, s)
        self.assertEqual((rise_view(same, None, NOW, s)['status'], rise_view(same, None, NOW, s)['reason']), ('STEADY', 'NO_INCREASE'))
        # not yet two whole periods, a gap, a search that stopped reading, too few posts: None (the own mentions decide)
        self.assertIsNone(tracking_window(dict(stats, complete_days=days[1:]), NOW, s))
        self.assertIsNone(tracking_window(dict(stats, complete_days=['2026-11-29', '2026-11-30'] + days[:2] + days[3:5]), NOW, s))
        self.assertIsNone(tracking_window(stats, NOW + timedelta(days=3), s))
        self.assertIsNone(tracking_window(dict(stats, posts_by_day={days[-1]: 1}), NOW, s))
        self.assertIsNone(tracking_window(None, NOW, s))
        # the own-mentions rise says so
        own = self.rise(2, 5, 10, 20, 26, 30, 35, 40, 50, 55, 60, 70, 80, 100, 120, 140)
        self.assertEqual((own['scope'], own['periods']), ('OWN_MENTIONS', None))

    def test_the_candidate_lists_read_the_rise_and_the_constant_scope_view(self):
        from food_trends.trend_ranking import _entries

        def row(tid, status, base_popularity, base_mentions=12):
            parts = {'clusters': 3, 'filter': {'high_recall': True}, 'simple': {'version': 'simple-v1', 'tier': 'RANK', 'score': 80.0},
                     'semantic': {'decision': 'KEEP', 'own': {
                         'mentions_7d': 40, 'popularity': 90.0, 'momentum': 99.0, 'score': 94.5,
                         'base': {'mentions_7d': base_mentions, 'popularity': base_popularity, 'momentum': 80.0},
                         'rise': {'status': status, 'momentum': 80.0 if status == 'RISING' else 99.0}}}}
            return {'subject_kind': 'TERM', 'subject_id': tid, 'subject_name': tid, 'confidence': 'LOW', 'lifecycle': 'NEW',
                    'components': {'discovery_score': 60.0, 'early_discovery_score': 71.0, 'rule_confidence': 75},
                    'info': {'term_class': 'FOOD', 'state': 'NLP_FILTERED', 'discovery_parts': parts}}
        rows = [row('UP', 'RISING', 40.0), row('EARLY', 'EARLY_SIGNAL', 60.0), row('SEARCHED', 'UNKNOWN', 20.0, base_mentions=2)]
        lists = _entries([], rows, settings(), {}, set())
        self.assertEqual([(r['subject_id'], v) for r, v in lists['candidate_rising']], [('UP', 80.0)])
        # popular: the level without the probes' own posts; a name seen mostly through its own search is not lifted by it
        self.assertEqual(sorted((r['subject_id'], v) for r, v in lists['candidate_popular']), [('EARLY', 60.0), ('UP', 40.0)])
        # new discoveries still read every own mention (a name found by a probe is a discovery)
        self.assertEqual(sorted(r['subject_id'] for r, _ in lists['new_candidates']), ['EARLY', 'SEARCHED', 'UP'])

    def test_the_lifecycle_follows_the_rise(self):
        from food_trends.trend_scoring import term_lifecycle
        own = {'mentions_7d': 5, 'mentions_30d': 5, 'popularity': 35.0, 'momentum': 99.0}
        self.assertEqual(term_lifecycle({'semantic': {'own': own}}, 3), 'EMERGING')                # a record without a rise
        early = dict(own, base={'mentions_7d': 5, 'popularity': 35.0}, rise={'status': 'EARLY_SIGNAL', 'momentum': 99.0})
        self.assertEqual(term_lifecycle({'semantic': {'own': early}}, 3), 'NEW')                   # early, never "rising"
        self.assertEqual(term_lifecycle({'semantic': {'own': early}}, 40), 'INSUFFICIENT_DATA')
        up = dict(own, base={'mentions_7d': 30, 'mentions_30d': 40, 'popularity': 50.0}, rise={'status': 'RISING', 'momentum': 80.0})
        self.assertEqual(term_lifecycle({'semantic': {'own': up}}, 20), 'RISING')
        down = dict(own, base={'mentions_7d': 30, 'mentions_30d': 40, 'popularity': 50.0}, rise={'status': 'FALLING', 'momentum': 20.0})
        self.assertEqual(term_lifecycle({'semantic': {'own': down}}, 20), 'DECLINING')

    def test_a_post_only_a_candidate_search_found_is_its_own_series(self):
        from food_trends.trend_public import family_of
        self.assertEqual(family_of('instagram_cotag', {'found_by_probes': ['T1']}), 'instagram_probe')
        self.assertEqual(family_of('instagram_cotag', {'found_by_foods': ['F1'], 'found_by_probes': ['T1']}), 'instagram_cotag')
        self.assertEqual(family_of('instagram_cotag', {'found_by_foods': ['F1']}), 'instagram_cotag')
        self.assertEqual(family_of('press_thinkfood', None), 'press')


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

    def test_a_list_that_came_out_empty_is_empty_not_its_older_rows(self):
        # 2026-12-11: a scores step writes no row for an empty list; the public list is then empty as of that step, and a
        # candidate's detail no longer says it is on the list
        from food_trends.trend_public import TrendPublic
        w = World(use_kiwi=False)
        self.addCleanup(w.close)
        with w.store.tx() as t:
            for snap, at, types in (('SNAP_A', NOW - timedelta(hours=6), ('candidate_rising', 'candidate_tracked')), ('SNAP_B', NOW, ('candidate_tracked',))):
                for rank_type in types:
                    t.insert('tr_rank_history', dict(entry_id='RANK_%s_%s' % (snap, rank_type), snapshot_id=snap, calculated_at=at, rank_type=rank_type,
                                                     subject_kind='TERM', subject_id='TERM_X', subject_name='머랭롤', rank_no=1, previous_rank=None,
                                                     rank_change=None, movement='NEW', score=70.0, components_json={}, evidence_confidence='LOW',
                                                     lifecycle_state='NEW', verified=0, algorithm_version='semantic-rules-v2'))
        public = TrendPublic(w.store.db)
        rising, tracked = public.lists('candidate_rising', 10), public.lists('candidate_tracked', 10)
        self.assertEqual((rising['items'], rising['calculated_at'], rising['algorithm_version']), ([], tracked['calculated_at'], None))
        self.assertEqual([i['name'] for i in tracked['items']], ['머랭롤'])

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
        # a known brand with its own press mentions (outside the approved foods' searches) is popular now, never a new
        # discovery; three mentions against none in the window before are an early signal (no baseline, no rate), never a
        # rise (2026-12-11, final spec F04 re-check), so neither name is on candidate_rising
        self.assertEqual(report['shadow'], {'new_candidates': 1, 'candidate_rising': 0, 'candidate_popular': 2})
        for name in ('머랭롤', '스타벅스'):
            rise = rows[name]['info']['discovery_parts']['semantic']['own']['rise']
            self.assertEqual((rise['status'], rise['reason'], rise['window'], rise['recent'], rise['previous']),
                             ('EARLY_SIGNAL', 'NO_BASELINE', '72h', 3, 0), name)
            self.assertEqual(rows[name]['components']['semantic']['own']['rise']['status'], 'EARLY_SIGNAL')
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
        # three mentions against none: early signals, shown with their rise on the popular list, never on the rising one
        self.assertEqual(public.lists('candidate_rising', 10)['items'], [])
        popular = {i['name']: i for i in public.lists('candidate_popular', 10)['items']}
        self.assertEqual(sorted(popular), ['머랭롤', '스타벅스'])
        self.assertEqual({(i['rise']['status'], i['rise']['reason'], i['rise']['recent'], i['rise']['previous']) for i in popular.values()},
                         {('EARLY_SIGNAL', 'NO_BASELINE', 3, 0)})
        self.assertEqual(popular['머랭롤']['lifecycle_state'], 'NEW')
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
