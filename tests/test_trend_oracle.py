"""TREND-UPGRADE on a real Oracle test schema (ORACLE_TEST_*, under the machine-wide test-schema lock).

What the SQLite stand-in cannot show: the tr_* DDL and its migration record on Oracle (twice: idempotent), the candidate
pipeline's shadow and automatic paths through the core review / tracking commands, the scorer over the Oracle analytics
reader, the ranking snapshot, and the public reads in a READ ONLY transaction. A fake NIM transport answers (no request
leaves the machine). At the end the trend tables are dropped again, so the shared test schema owns only target tables,
which a reset from any branch accepts.
"""
import unittest
from datetime import timedelta

from oracle_support import ORACLE_READY, SKIP_REASON, drop_trend_tables, oracle_target, reset_target_schema, settle_after_ddl
from test_trend_pipeline import DJ, bridge, headlines, second_day
from trend_support import NOW, World, approve, press_runs, verdict

try:
    import kiwipiepy  # noqa: F401
    KIWI = True
except ImportError:
    KIWI = False


@unittest.skipUnless(ORACLE_READY and KIWI, SKIP_REASON if not ORACLE_READY else 'kiwipiepy is not installed')
class TrendOnOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = oracle_target()

    @classmethod
    def tearDownClass(cls):
        try:
            drop_trend_tables(cls.db)
        finally:
            cls.db.close()

    def world(self, **kw):
        from food_trends.target_repository import TargetRepository
        reset_target_schema(self.db)          # takes the machine-wide lock first
        TargetRepository(self.db).migrate()
        w = World(db=self.db, use_kiwi=True, **kw)
        self.addCleanup(w.close)              # the temporary directory only; the Oracle connection is the class's
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW)
        headlines(w)
        return w

    def test_schema_shadow_mode_and_a_second_migration(self):
        from food_trends.trend_schema import TABLES
        from food_trends.trend_store import TrendStore
        w = self.world(verdicts={'두쫀쿠': DJ, '버터떡': verdict('버터떡', food_confidence=70, decision='WATCHLIST')})
        with w.store.tx() as t:
            sql = ("SELECT table_name FROM user_tables WHERE table_name LIKE 'TR\\_%' ESCAPE '\\'" if self.db.dialect == 'oracle'
                   else "SELECT name table_name FROM sqlite_master WHERE type='table' AND name LIKE 'tr\\_%' ESCAPE '\\'")
            present = {r['table_name'].lower() for r in t.rows(sql)}
        self.assertEqual({t.name for t in TABLES} - present, set())
        TrendStore(self.db, w.clock).migrate()                     # a restart of the worker: nothing to do, no error
        first = w.pipeline.run(NOW)
        self.assertEqual(first['llm']['calls'], 1)
        term = w.term('두쫀쿠')
        self.assertEqual((term['state'], term['canonical_name']), ('PROVISIONAL_TRACKING', '두바이 쫀득 쿠키'))
        second_day(w)
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'PENDING_APPROVAL', term['gates_json'])
        (d,) = w.decisions(term['term_id'])
        self.assertEqual((d['outcome'], d['status'], d['stage']), ('WOULD_APPROVE', 'RECORDED', 'SHADOW'))
        self.assertEqual([f['canonical_name'] for f in w.backend.foods.foods()], ['두바이 초콜릿'])   # nothing approved in the core
        self.assertEqual(bridge(w).run(), {'executed': 0, 'failed': 0})
        # the admin's reads work on Oracle too
        from food_trends.trend_admin import TrendAdmin
        admin = TrendAdmin(w.store, clock=w.clock, environ=w.env)
        self.assertEqual(admin.overview()['mode']['effective'], 'SHADOW')
        self.assertIn(term['term_id'], [c['term_id'] for c in admin.candidates()])
        self.assertEqual(admin.term(term['term_id'])['state'], 'PENDING_APPROVAL')

    def test_term_walks_in_batches(self):
        """2026-12-09 worker memory: the IN-list batch read with named binds, the condition checked again, on Oracle."""
        from unittest import mock
        w = self.world(verdicts={'두쫀쿠': DJ})
        w.pipeline.run(NOW)
        with w.store.tx() as t:
            ids = [r['term_id'] for r in t.rows('SELECT term_id FROM tr_terms ORDER BY term_id')]
            full = {r['term_id']: r for r in t.rows('SELECT * FROM tr_terms', table='tr_terms')}
        self.assertGreater(len(ids), 3)
        batches = list(w.store.term_batches(size=2))
        self.assertEqual([r['term_id'] for b in batches for r in b], ids)
        self.assertEqual({r['term_id']: r for b in batches for r in b}, full)
        state = w.term('두쫀쿠')['state']
        same = [i for i in ids if full[i]['state'] == state]
        walk = w.store.term_batches('state=:b_s', {'b_s': state}, size=1)
        self.assertEqual([r['term_id'] for r in next(walk)], same[:1])
        with mock.patch('food_trends.trend_store.TERM_BATCH', 2):
            report = w.engine.run(w.clock(), ingest=False)
        self.assertEqual(report['terms'], len(ids))
        self.assertEqual([r['term_id'] for b in walk for r in b], [i for i in same[1:] if w.term(full[i]['surface_form'])['state'] == state])

    def test_automatic_approval_scores_rankings_and_public_reads(self):
        from food_trends.analytics_reader import TargetAnalyticsStore
        from food_trends.analytics_service import FoodAnalytics
        from food_trends.target_repository import TargetRepository
        from food_trends.trend_public import TrendPublic
        from food_trends.trend_ranking import snapshot
        from food_trends.trend_scoring import FoodScorer, save_scores, term_rows
        from food_trends.trend_settings import TrendSettings
        w = self.world(verdicts={'두쫀쿠': DJ})
        w.env['AUTO_APPROVAL_ENABLED'] = 'true'
        TrendSettings(w.store).update('auto_approval', {'mode': 'ON'}, 'test', '자동 승인 시험(Oracle)')
        w.pipeline.run(NOW)
        second_day(w)
        self.assertEqual(w.term('두쫀쿠')['state'], 'AUTO_APPROVED')
        b = bridge(w)
        self.assertEqual(b.run(), {'executed': 1, 'failed': 0})
        self.assertEqual(b.run(), {'executed': 0, 'failed': 0})
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'TRACKING')
        self.assertEqual(w.backend.foods.food(term['food_id'])['canonical_name'], '두바이 쫀득 쿠키')
        # the worker's scoring step over the Oracle analytics reader, then the ranking snapshot
        now = w.clock()
        analytics = FoodAnalytics(TargetAnalyticsStore(TargetRepository(self.db, clock=w.clock)), clock=w.clock)
        s = TrendSettings(w.store).load()
        foods = FoodScorer(w.store, analytics, s).score_all(now)
        self.assertEqual(sorted(f['subject_name'] for f in foods), ['두바이 쫀득 쿠키', '두바이 초콜릿'])
        terms = term_rows(w.store, now, w.env)
        self.assertGreater(save_scores(w.store, foods, terms, now, s), 0)
        snapshot(w.store, foods, terms, now, s, w.env)
        settle_after_ddl(self.db)                                   # READ ONLY transactions refuse freshly defined tables
        public = TrendPublic(self.db, environ=w.env)
        detail = public.food({'food_id': term['food_id'], 'canonical_name': '두바이 쫀득 쿠키', 'entity_kind': 'DISH'})
        self.assertEqual(detail['state'], 'SCORED')
        self.assertEqual(sorted(j['job_kind'] for j in detail['search_backfill']), ['REGION', 'RELATED', 'TS_12M', 'TS_5Y', 'TS_90D'])
        self.assertTrue(all(j['status'] == 'WAITING_PROVIDER' for j in detail['search_backfill']))
        self.assertTrue(detail['press_links'] and all(set(l) >= {'outlet', 'url'} and 'title' not in l for l in detail['press_links']))
        for kind in ('popular', 'rising', 'trend', 'sustained', 'resurgent', 'market', 'new_candidates'):
            lists = public.lists(kind, 10)
            self.assertEqual(lists['type'], kind)
            self.assertTrue(all(i['rank'] >= 1 for i in lists['items']))
        w.clock.advance(hours=7)                                    # a later cycle decides nothing again
        w.pipeline.run(w.clock())
        self.assertEqual(len([x for x in w.decisions(term['term_id']) if x['outcome'] == 'APPROVE']), 1)


@unittest.skipUnless(ORACLE_READY, SKIP_REASON)
class TrendV2OnOracle(unittest.TestCase):
    """trend-v2.0 (2026-12-14, request F04/F05): the v3 tables on Oracle, the daily worker step written twice (idempotent), a
    restart after a crash mid-run, the public TOP read in a READ ONLY transaction, and the audited manual lifecycle change
    with its revision check. Observations are injected as in test_trend_v2.WorkerTest; nothing is collected."""

    @classmethod
    def setUpClass(cls):
        cls.db = oracle_target()

    @classmethod
    def tearDownClass(cls):
        try:
            drop_trend_tables(cls.db)
        finally:
            cls.db.close()

    def test_daily_step_persists_once_and_reads_back(self):
        from datetime import datetime, timezone
        from unittest import mock
        from food_trends import trend_v2 as v2
        from food_trends.target_repository import TargetRepository
        from food_trends.trend_admin import TrendAdmin
        from food_trends.trend_public import TrendPublic
        from food_trends.trend_settings import TrendSettings
        from food_trends.trend_store import TrendStore
        from food_trends.food_service import FoodError
        from test_trend_v2 import D0, hourly_runs, posts_by_day
        reset_target_schema(self.db)
        TargetRepository(self.db).migrate()
        now = [datetime(2026, 12, 12, 0, tzinfo=timezone.utc)]
        store = TrendStore(self.db, lambda: now[0])
        self.assertEqual(store.migrate()['version'], 3)
        self.assertEqual(store.migrate()['applied'], [])                        # a restart: nothing to do
        runs = hourly_runs(D0 - timedelta(days=1), D0 + timedelta(days=11))
        obs = {'FOOD_A': {'runs': runs, 'posts': posts_by_day([4] * 8 + [10, 20, 40])},
               'FOOD_B': {'runs': runs, 'posts': posts_by_day([30] * 11)}}
        foods = {'FOOD_A': '가', 'FOOD_B': '나', 'FOOD_C': '다'}

        def run(crash_at=None):
            real, calls = v2.TrendV2._write_day, {'n': 0}

            def write(self_, *a, **k):
                calls['n'] += 1
                if calls['n'] == crash_at:
                    raise RuntimeError('crash')
                return real(self_, *a, **k)
            with mock.patch.object(v2, 'load_observations', lambda s, since: obs), \
                    mock.patch.object(v2.TrendV2, 'foods', lambda self_: foods), \
                    mock.patch.object(v2.TrendV2, '_write_day', write):
                return v2.TrendV2(store, None, TrendSettings(store)).run(now[0])

        def count(table):
            with store.tx() as t:
                return t.scalar('SELECT count(*) n FROM %s' % table)
        with self.assertRaises(RuntimeError):
            run(crash_at=5)
        self.assertEqual(count('tr_food_days'), 4)                              # each day's writes commit together
        out = run()
        self.assertEqual((out['last_final_day'], out['not_observed_yet']), ('2026-12-11', 1))
        self.assertEqual(count('tr_food_days'), 24)
        again = run()
        self.assertEqual((count('tr_food_days'), again['up_to_date']), (24, 2))
        self.assertTrue(again['snapshot']['unchanged'])
        self.assertEqual(count('tr_top_snapshots'), 1)
        with store.tx() as t:
            a = t.one("SELECT * FROM tr_food_state WHERE food_id='FOOD_A'", table='tr_food_state')
            b = t.one("SELECT * FROM tr_food_state WHERE food_id='FOOD_B'", table='tr_food_state')
        self.assertEqual((a['lifecycle'], a['public_status'], a['last_day_key']), ('ACTIVE', 'RISING', '2026-12-11'))
        self.assertEqual(b['public_status'], 'SUSTAINED')
        settle_after_ddl(self.db)                                               # READ ONLY transactions refuse fresh tables
        public = TrendPublic(self.db)
        top = public.top()
        self.assertEqual((top['as_of_date'], [i['name'] for i in top['rising']['items']], [i['name'] for i in top['sustained']['items']]),
                         ('2026-12-11', ['가'], ['나']))
        self.assertNotIn('FOOD_C', str(top))
        # manual lifecycle change: audited, revision-checked, and it takes the food out of the next snapshot
        admin = TrendAdmin(store, clock=lambda: now[0])
        with self.assertRaises(FoodError) as stale:
            admin.act('v2_lifecycle', {'food_id': 'FOOD_B', 'lifecycle': 'DORMANT', 'expected_revision': b['revision'] - 1,
                                       'actor_ref': 'tester', 'reason': 'stale revision'})
        self.assertEqual(stale.exception.status, 409)
        moved = admin.act('v2_lifecycle', {'food_id': 'FOOD_B', 'lifecycle': 'DORMANT', 'expected_revision': b['revision'],
                                           'actor_ref': 'tester', 'reason': 'manual check'})
        self.assertEqual(moved['state']['lifecycle'], 'DORMANT')
        self.assertIn('V2_LIFECYCLE_MANUAL', [e['action'] for e in moved['events']])
        now[0] += timedelta(days=1)                                             # next day (12-12 final): the dormant food is off the lists
        obs['FOOD_A']['runs'] = obs['FOOD_B']['runs'] = hourly_runs(D0 - timedelta(days=1), D0 + timedelta(days=12))
        run()
        top = TrendPublic(self.db).top()
        self.assertEqual(top['as_of_date'], '2026-12-12')
        self.assertNotIn('나', [i['name'] for i in top['sustained']['items'] + top['rising']['items']])
        with store.tx() as t:
            st = t.one("SELECT * FROM tr_food_state WHERE food_id='FOOD_B'", table='tr_food_state')
            eps = t.rows("SELECT * FROM tr_food_episodes WHERE food_id='FOOD_B' ORDER BY episode_no", table='tr_food_episodes')
            kept = t.scalar("SELECT count(*) n FROM tr_food_days WHERE food_id='FOOD_B'")
        # P >= 30 woke it the next day: a new episode of the same FOOD_ID, off the lists until three fresh sustained days
        self.assertEqual((st['lifecycle'], st['public_status'], st['episode_no']), ('ACTIVE', 'NONE', 2))
        self.assertEqual([(e['episode_no'], e['start_reason'], e['end_reason']) for e in eps],
                         [(1, 'FIRST_EVALUATION', 'MANUAL'), (2, 'REENTRY', None)])
        self.assertEqual(kept, 13)                                              # 11-30 .. 12-12: nothing deleted


if __name__ == '__main__':
    unittest.main()
