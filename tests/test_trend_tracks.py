"""2026-12-08 backend round: the three evidence tracks of a candidate (A search, B mentions, C market) computed separately,
the shadow gate set for candidates without search data (recorded, never applied) and the experimental early-v2 beside
early-v1. SQLite stand-in, fake NIM; the gt_* TERM batch test stores a real batch through mz-cf's GtStore."""
import unittest
from datetime import date, datetime, timedelta, timezone

from trend_support import NOW, World, approve, doc, press_runs, verdict

try:
    import kiwipiepy  # noqa: F401
    KIWI = True
except ImportError:
    KIWI = False

DJ = verdict('두쫀쿠', canonical_name='두바이 쫀득 쿠키')
S = None


def settings():
    from food_trends.trend_settings import DEFAULTS
    import copy
    return copy.deepcopy(DEFAULTS)


def agg(events, outlets=(), reports=0, makers=0, contexts=None, quoted=0, found_by=()):
    """A DiscoveryEngine.aggregate entry: events are (source, at, cluster key, promo)."""
    return {'events': list(events), 'outlet_events': list(outlets), 'reports': reports, 'makers': makers,
            'contexts': contexts or {}, 'quoted_docs': quoted, 'found_by': set(found_by), 'last': max(e[1] for e in events) if events else None}


def headlines(w, base=NOW):
    doc(w.store, 'press_kfoodtimes', "두쫀쿠 품절 행렬… '두바이 쫀득 쿠키' 열풍", base - timedelta(days=2))
    doc(w.store, 'press_thinkfood', '편의점 업계, 두쫀쿠 디저트 잇따라 선보여', base - timedelta(days=1))
    doc(w.store, 'press_kfoodtimes', '두쫀쿠 인기에 디저트 카페 매출 증가', base - timedelta(hours=10))


class MentionTrack(unittest.TestCase):
    def test_independent_documents_days_and_dominance(self):
        from food_trends.trend_tracks import mention_track
        a = agg([('press_a', NOW - timedelta(hours=5), 'c1', False), ('press_a', NOW - timedelta(hours=4), 'c1', False),   # one headline twice
                 ('press_b', NOW - timedelta(days=2), 'c2', False), ('press_a', NOW - timedelta(days=3), 'c3', False),
                 ('press_a', NOW - timedelta(hours=2), 'c4', True),                                                       # promo: left out
                 ('foodsafety_reports', NOW - timedelta(days=1), 'fs:1', False)],                                       # a report, not a mention
                outlets=[(NOW - timedelta(hours=5), 'A'), (NOW - timedelta(days=2), 'B')])
        b = mention_track(a, {'short_term_momentum': 71.0, 'momentum': {'basis': '72h'}, 'growth': None}, NOW)
        self.assertTrue(b['available'])
        self.assertEqual((b['docs_24h'], b['docs_72h'], b['docs_7d']), (1, 2, 3))
        self.assertEqual(b['docs_by_source_7d'], {'press_a': 2, 'press_b': 1})
        self.assertEqual(b['sources_7d'], ['press_a', 'press_b'])
        self.assertEqual(b['promo_mentions'], 1)
        self.assertEqual(b['repeated_headline_share'], 0.25)              # 4 mentions, 3 clusters
        self.assertEqual(b['top_source'], 'press_a')
        self.assertAlmostEqual(b['top_source_share'], 0.667, places=3)
        self.assertEqual(b['new_evidence_days_7d'], 3)
        self.assertEqual(b['short_momentum'], 71.0)
        self.assertIsNone(b['long_growth'])                                  # unknown stays unknown

    def test_no_mentions_is_not_available_never_zero(self):
        from food_trends.trend_tracks import mention_track
        self.assertEqual(mention_track(None, {}, NOW), {'track': 'B_mentions', 'available': False, 'reason': 'NO_EVIDENCE'})
        promo = mention_track(agg([('press_a', NOW - timedelta(hours=1), 'c1', True)]), {}, NOW)
        self.assertEqual((promo['available'], promo['reason']), (False, 'PROMO_ONLY'))
        self.assertNotIn('docs_7d', promo)


class MarketTrack(unittest.TestCase):
    def test_product_reports_are_a_separate_track(self):
        from food_trends.trend_tracks import market_track
        self.assertEqual(market_track(agg([('press_a', NOW, 'c1', False)]))['reason'], 'NO_PRODUCT_REPORT')
        c = market_track(agg([('foodsafety_reports', NOW - timedelta(days=2), 'fs:a', False),
                              ('foodsafety_reports', NOW - timedelta(days=1), 'fs:b', False)], reports=3, makers=2))
        self.assertEqual((c['available'], c['reports'], c['makers'], c['report_days']), (True, 3, 2, 2))
        self.assertIn('신고 ≠ 판매·유행', c['basis'])


class SearchTrack(unittest.TestCase):
    def daily(self, values, end=date(2026, 12, 6), weak=False, fetched=None):
        days = [end - timedelta(days=len(values) - 1 - i) for i in range(len(values))]
        return {'batch_id': 'GTB1', 'provider': 'gt_official_api', 'resolution': 'day', 'normalization': 'MAX_POINT_IN_REQUEST_100',
                'timeframe': '90d', 'fetched_at': fetched or datetime(2026, 12, 7, tzinfo=timezone.utc), 'method_rank': 2, 'solo': True,
                'weak': weak, 'series': {'머랭롤': [{'day': d, 'value': v, 'partial': False} for d, v in zip(days, values)]}}

    def test_without_a_term_batch_the_track_says_why(self):
        from food_trends.trend_tracks import search_track
        out = search_track([], ['머랭롤'], NOW, settings(), reason='NO_TERM_BATCH:AUTOMATIC_COLLECTION_OFF')
        self.assertEqual(out, {'track': 'A_search', 'available': False, 'reason': 'NO_TERM_BATCH:AUTOMATIC_COLLECTION_OFF'})
        self.assertEqual(search_track([], ['머랭롤'], NOW, settings())['reason'], 'NO_TERM_BATCH')
        weekly = dict(self.daily([10] * 40), resolution='week')
        self.assertEqual(search_track([weekly], ['머랭롤'], NOW, settings())['reason'], 'NO_DAILY_TERM_BATCH')

    def test_growth_inside_one_daily_batch(self):
        from food_trends.trend_tracks import search_track
        values = [5] * 76 + [20, 30, 45, 60, 80, 100, 95] + [0] * 0
        values = [5] * 76 + [8, 9, 10, 9, 11, 10, 12] + [20, 30, 45, 60, 80, 100, 95]
        out = search_track([self.daily(values)], ['머랭롤'], NOW, settings())
        self.assertTrue(out['available'])
        self.assertEqual(out['daily_points'], 90)
        self.assertGreater(out['short_growth'], 85)
        self.assertGreater(out['long_growth'], 85)
        self.assertAlmostEqual(out['recent_interest'], 61.4, places=1)
        self.assertEqual(out['stale_days'], (NOW.astimezone(timezone(timedelta(hours=9))).date() - date(2026, 12, 6)).days)

    def test_rising_related_rows_of_the_term(self):
        from food_trends.trend_tracks import search_track
        related = [{'seed_term': '두쫀쿠', 'text': '머랭 롤', 'section': 'RISING', 'value_text': 'Breakout', 'breakout': True},
                   {'seed_term': '머랭롤', 'text': '머랭롤 만들기', 'section': 'TOP', 'value': 100, 'breakout': False},
                   {'seed_term': '두쫀쿠', 'text': '버터떡', 'section': 'RISING', 'value_text': '+50%', 'breakout': False}]
        out = search_track([], ['머랭롤'], NOW, settings(), related=related, reason='NO_TERM_BATCH')
        self.assertEqual(out['related']['seed_rows'], 1)
        self.assertEqual(out['related']['rising_beside_other_seed'], 1)
        self.assertEqual(out['related']['breakout'], 1)


class Tracks(unittest.TestCase):
    def test_one_failing_track_never_removes_the_others(self):
        from unittest import mock
        from food_trends import trend_tracks
        a = agg([('press_a', NOW - timedelta(hours=5), 'c1', False)])
        with mock.patch.object(trend_tracks, 'search_track', side_effect=RuntimeError('boom')):
            out = trend_tracks.tracks(a, {}, NOW, settings(), names=['x'])
        self.assertEqual(out['search'], {'available': False, 'reason': 'ERROR:RuntimeError'})
        self.assertTrue(out['mentions']['available'])
        self.assertEqual(out['available'], ['mentions'])


class NoSearchGates(unittest.TestCase):
    CHECKS = {k: {'passed': True, 'value': None} for k in ('llm_food_confidence', 'llm_primary_model', 'trend_context', 'advertisement_risk',
                                                          'not_existing_food', 'provisional_hours', 'growth', 'discovery_score')}

    def term(self, **b):
        mentions = dict({'available': True, 'docs_7d': 4, 'sources_7d': ['press_a', 'press_b'], 'new_evidence_days_7d': 2,
                         'top_source_share': 0.5, 'short_momentum': 60.0}, **b)
        return {'discovery_parts_json': {'tracks': {'mentions': mentions, 'market': {'available': True, 'reports': 9, 'makers': 4}}}}

    def test_passes_on_mentions_alone_and_market_never_counts(self):
        from food_trends.trend_tracks import no_search_gates
        out = no_search_gates(self.term(), self.CHECKS, settings())
        self.assertEqual((out['passed'], out['applied'], out['set']), (True, False, 'no-search-gates-v1'))
        self.assertNotIn('growth', out['checks'])                     # the long-term baseline is not asked for
        self.assertEqual(out['market_shown_only']['reports'], 9)
        self.assertNotIn('market', out['checks'])

    def test_each_mention_condition_can_fail(self):
        from food_trends.trend_tracks import no_search_gates
        cases = {'docs_7d': {'docs_7d': 2}, 'independent_sources_7d': {'sources_7d': ['press_a']},
                 'new_evidence_days_7d': {'new_evidence_days_7d': 1}, 'source_dominance': {'top_source_share': 0.9},
                 'short_momentum': {'short_momentum': None, 'momentum_missing': 'TOO_FEW_EVENTS'}}
        for gate, change in cases.items():
            out = no_search_gates(self.term(**change), self.CHECKS, settings())
            self.assertEqual(out['failed'], [gate], gate)
        unknown = no_search_gates(self.term(short_momentum=None, momentum_missing='TOO_FEW_EVENTS'), self.CHECKS, settings())
        self.assertEqual(unknown['checks']['short_momentum']['value'], 'TOO_FEW_EVENTS')   # unknown is a reason, not 0
        semantic = dict(self.CHECKS, trend_context={'passed': False, 'value': 'NEUTRAL/40'})
        self.assertEqual(no_search_gates(self.term(), semantic, settings())['failed'], ['trend_context'])


class EarlyV2(unittest.TestCase):
    def term(self, first_seen):
        return {'first_seen_at': first_seen}

    def info(self):
        return {'sources': ['press_a'], 'clusters': 2}

    def test_newness_is_credited_only_after_the_source_was_read_without_the_name(self):
        from food_trends.trend_scoring import early_discovery, early_discovery_v2
        s = settings()
        verdict_ = {'food_confidence': 70, 'reasons': [], 'generic': False}
        events = [('press_a', NOW - timedelta(hours=3), 'c1', False), ('press_a', NOW - timedelta(hours=2), 'c2', False)]
        a = agg(events, contexts={'trend': 0, 'product': 2})
        today = (NOW - timedelta(hours=3)).astimezone(timezone(timedelta(hours=9))).date()
        fresh_feed = {'press_a': {today: 'COMPLETE'}}
        long_feed = {'press_a': {today - timedelta(days=i): 'COMPLETE' for i in range(0, 30)}}
        term = self.term(NOW - timedelta(hours=3))
        v1, p1 = early_discovery(self.info(), verdict_, a, term, NOW, s)
        v2_fresh, p_fresh = early_discovery_v2(self.info(), verdict_, a, term, NOW, s, fresh_feed)
        v2_long, p_long = early_discovery_v2(self.info(), verdict_, a, term, NOW, s, long_feed)
        self.assertEqual(p1['newness'], 100.0)
        self.assertEqual((p_fresh['credibility'], p_fresh['newness']), (0.0, 0.0))    # first day of the feed: cannot tell
        self.assertEqual((p_long['credibility'], p_long['newness']), (1.0, 100.0))    # absent for 29 read days, then seen
        self.assertGreater(p1['context'], 0)                                           # v1 counted the launch cues
        self.assertEqual(p_long['context'], 0.0)                                       # v2 does not
        self.assertLess(v2_fresh, v2_long)
        self.assertEqual(p_long['version'], 'early-v2-experimental')
        self.assertFalse(p_long['applied'])


class ScoreHistory(unittest.TestCase):
    def test_only_foods_and_terms_under_review_get_a_score_row(self):
        from food_trends.trend_scoring import TERM_SCORE_HISTORY_STATES, save_scores
        w = World()
        self.addCleanup(w.close)

        def row(kind, sid, state=None):
            return {'subject_kind': kind, 'subject_id': sid, 'subject_name': sid, 'components': {'missing': {}}, 'lifecycle': 'NEW',
                    'confidence': 'LOW', 'info': {'state': state} if state else {}}
        foods = [row('FOOD', 'F1')]
        terms = [row('TERM', 'T_%s' % s, s) for s in ('NLP_FILTERED', 'DISCOVERED', 'DORMANT', 'PROVISIONAL_TRACKING', 'WATCHLIST', 'PENDING_APPROVAL')]
        self.assertEqual(save_scores(w.store, foods, terms, NOW, settings()), 4)
        with w.store.tx() as t:
            ids = sorted(r['subject_id'] for r in t.rows('SELECT subject_id FROM tr_scores'))
        self.assertEqual(ids, ['F1', 'T_PENDING_APPROVAL', 'T_PROVISIONAL_TRACKING', 'T_WATCHLIST'])
        self.assertIn('LLM_PENDING', TERM_SCORE_HISTORY_STATES)
        self.assertNotIn('NLP_FILTERED', TERM_SCORE_HISTORY_STATES)


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class Pipeline(unittest.TestCase):
    def world(self, **kw):
        w = World(verdicts={'두쫀쿠': DJ}, **kw)
        self.addCleanup(w.close)
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW, days=7)
        headlines(w)
        return w

    def test_tracks_and_the_no_search_set_are_recorded_and_never_applied(self):
        from food_trends.trend_settings import TrendSettings
        w = self.world()
        s = TrendSettings(w.store)
        s.update('auto_approval_gates', {'min_growth': 99}, 'test', '실제 관문은 막고')
        s.update('no_search_gates', {'min_momentum': 0, 'min_docs_7d': 1}, 'test', '실험 관문은 통과시키는 시험')
        w.pipeline.run(NOW)
        w.clock.advance(hours=30)
        doc(w.store, 'press_thinkfood', '두쫀쿠 열풍 지속, 버터떡도 품절', w.clock() - timedelta(hours=3))
        w.pipeline.run(w.clock())
        term = w.term('두쫀쿠')
        tracks = term['discovery_parts_json']['tracks']
        self.assertEqual(tracks['version'], 'tracks-v1')
        self.assertFalse(tracks['search']['available'])
        self.assertTrue(tracks['search']['reason'].startswith(('NO_TERM_BATCH', 'GT_SCHEMA_NOT_READY')), tracks['search'])
        self.assertTrue(tracks['mentions']['available'])
        self.assertEqual(tracks['market']['reason'], 'NO_PRODUCT_REPORT')
        self.assertIn('early_v2', term['discovery_parts_json'])
        ns = term['gates_json']['experimental_no_search']
        self.assertEqual(ns['applied'], False)
        self.assertEqual(ns['passed'], True, ns)
        self.assertEqual(term['state'], 'PROVISIONAL_TRACKING')              # the real gates decide: growth blocked it
        self.assertEqual(w.decisions(term['term_id']), [])                   # no decision row from the experiment
        with w.store.tx() as t:
            n = t.scalar("SELECT count(*) n FROM tr_events WHERE subject_id=:b_t AND action='EXPERIMENT_NO_SEARCH'", {'b_t': term['term_id']})
        self.assertEqual(n, 1)

    def test_a_stored_term_batch_flows_into_the_search_track_with_no_user_action(self):
        try:
            from food_trends import gt_model
            from food_trends.gt_store import GtStore
            from food_trends.trends_explore import build_record
        except ImportError:
            self.skipTest('gt_* pipeline not merged')
        w = self.world()
        GtStore(w.db, environ=w.env).migrate()
        w.pipeline.run(NOW)
        term = w.term('두쫀쿠')
        self.assertFalse(term['discovery_parts_json']['tracks']['search']['available'])
        # what a CANDIDATE_CHECK job stores once an automated adapter runs (gt_jobs.run_due: extra_subjects TERM, term_no 0)
        start = date(2026, 9, 8)
        values = [3] * 76 + [5, 6, 5, 6, 7, 6, 7] + [15, 25, 40, 55, 70, 100, 90]
        text = 'Day,두쫀쿠: (South Korea)\n' + '\n'.join('%s,%s' % ((start + timedelta(days=i)).isoformat(), v) for i, v in enumerate(values)) + '\n'
        rec = build_record(text, file_name='multiTimeline.csv', retrieved_on='2026-12-07', geo='KR', period_label='지난 90일',
                           food_ids=['F_UNUSED'], now=NOW)
        batch = gt_model.from_csv_record(rec)
        batch['extra_subjects'] = [('TERM', term['term_id'], 0)]
        self.assertEqual(GtStore(w.db, environ=w.env).load(batch)['outcome'], 'NEW')
        w.pipeline.run(NOW + timedelta(hours=1))
        a = w.term('두쫀쿠')['discovery_parts_json']['tracks']['search']
        self.assertTrue(a['available'], a)
        self.assertEqual(a['daily_points'], 90)
        self.assertGreater(a['long_growth'], 80)
        self.assertGreater(a['short_growth'], 80)
        self.assertTrue(w.term('두쫀쿠')['discovery_parts_json']['tracks']['mentions']['available'])   # B unchanged beside A


if __name__ == '__main__':
    unittest.main()
