"""TREND-UPGRADE: the parts around the candidate pipeline. Press RSS collection (policy, budgets, duplicates, retention, no
article lead stored), the trend worker (no request unless TREND_COLLECT_ENABLED, failure isolation per step, status file
without secrets), the rankings (movement, revoked foods left out, LLM output not public) and the admin routes through the
real admin server (token, loopback, validation, manual approval carried out by the bridge with HUMAN_APPROVAL)."""
import json
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path

from trend_support import LLM_ENV, NOW, Clock, World, approve, doc, press_runs, target

try:
    import kiwipiepy  # noqa: F401
    KIWI = True
except ImportError:
    KIWI = False

RSS = '''<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>t</title>
<item><title>두쫀쿠 품절 행렬… 디저트 카페 매출 증가</title><link>https://www.kfoodtimes.com/news/1?utm_source=x</link>
<description>본문 앞부분 비밀문장</description><pubDate>2026-12-07 10:00:00</pubDate><author>기자A</author></item>
<item><title>[보도자료] 두쫀쿠 출시 기념 할인 이벤트</title><link>https://www.kfoodtimes.com/news/2</link>
<pubDate>Mon, 07 Dec 2026 01:00:00 +0000</pubDate><author>홍보팀</author></item>
<item><title>두쫀쿠 품절 행렬... 디저트 카페 매출 증가!</title><link>https://www.kfoodtimes.com/news/3</link>
<pubDate>2026-12-07T02:00:00Z</pubDate></item>
</channel></rss>'''.encode()


class FakeFeed:
    def __init__(self, status=200, body=RSS, error=None):
        self.status, self.body, self.error, self.calls = status, body, error, []

    def __call__(self, url, headers=None):
        self.calls.append((url, dict(headers or {})))
        if self.error:
            raise self.error
        return self.status, self.body if self.status == 200 else b'', {'ETag': '"v1"'}


class Press(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.clock = Clock()
        from food_trends.trend_store import TrendStore
        self.store = TrendStore(target(self.tmp.name), self.clock)
        self.store.migrate()

    def tearDown(self):
        self.tmp.cleanup()

    def collector(self, fetch):
        from food_trends.press_rss import PressCollector
        return PressCollector(self.store, fetch, {})

    def docs(self):
        with self.store.tx() as t:
            return t.rows('SELECT * FROM tr_documents ORDER BY url', table='tr_documents')

    def test_items_are_stored_without_the_lead_and_copies_cluster(self):
        out = self.collector(FakeFeed()).collect('press_kfoodtimes', 'all', NOW)
        self.assertEqual((out['status'], out['new_docs']), ('SUCCEEDED', 3))
        docs = self.docs()
        self.assertNotIn('비밀문장', json.dumps(docs, ensure_ascii=False, default=str))   # description never stored
        by_url = {d['url'].rsplit('/', 1)[1]: d for d in docs}
        self.assertEqual(by_url['2']['promo'], 1)                                         # press release flagged
        self.assertEqual(by_url['3']['status'], 'DUPLICATE')                              # same headline = one cluster
        self.assertEqual(by_url['3']['cluster_id'], by_url['1?utm_source=x']['cluster_id'])
        self.assertEqual(by_url['1?utm_source=x']['published_at'].utcoffset(), timedelta(0))  # KST pubDate stored as an instant

    def test_conditional_request_budget_and_failures_never_raise(self):
        from food_trends.press_rss import FetchError
        feed = FakeFeed()
        c = self.collector(feed)
        c.collect('press_kfoodtimes', 'all', NOW)
        feed.status = 304
        self.assertEqual(c.collect('press_kfoodtimes', 'all', NOW + timedelta(hours=2))['status'], 'NOT_MODIFIED')
        self.assertEqual(feed.calls[1][1], {'If-None-Match': '"v1"'})
        blocked = self.collector(FakeFeed(error=FetchError('blocked', 403))).collect('press_thinkfood', 'all', NOW)
        self.assertEqual((blocked['status'], blocked['error_kind']), ('BLOCKED', 'blocked'))
        with self.store.tx() as t:   # spend the rest of the day's ceiling (24 requests)
            t.execute("UPDATE tr_runs SET requests=24 WHERE source_code='press_kfoodtimes' AND status='NOT_MODIFIED'")
        before = len(feed.calls)
        self.assertEqual(c.collect('press_kfoodtimes', 'all', NOW + timedelta(hours=4))['status'], 'SKIPPED_BUDGET')
        self.assertEqual(len(feed.calls), before)

    def test_only_active_feeds_are_due_and_titles_expire(self):
        c = self.collector(FakeFeed())
        due = c.due(NOW)
        self.assertEqual(sorted(due), [('press_foodbank', 'all'), ('press_foodicon', 'all'), ('press_foodnews', 'all'), ('press_foodtoday', 'all'),
                                       ('press_kfoodtimes', 'all'), ('press_smdnewsroom', 'all'), ('press_thinkfood', 'all'),
                                       ('press_thinkfood', 'new_products')])
        c.collect('press_kfoodtimes', 'all', NOW)
        self.assertNotIn(('press_kfoodtimes', 'all'), c.due(NOW + timedelta(minutes=30)))   # interval honoured
        self.assertEqual(c.purge_titles(NOW + timedelta(days=29)), 0)
        self.assertEqual(c.purge_titles(NOW + timedelta(days=31)), 3)
        self.assertTrue(all(d['title'] is None and d['url'] for d in self.docs()))

    def test_a_makers_newsroom_is_owned_media_and_a_trade_copy_still_counts(self):
        # Backend round 2026-12-08 (request §6): a maker's own release names a product on launch day, so the name is found
        # early, but it is never an independent mention or source. A trade paper printing the same release joins its
        # cluster and still counts once, as itself.
        headline = "파리바게뜨, 달콤 쫀득한 '초코 쫀득 츄러스' 출시"
        feed = ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>t</title><item><title>%s</title>'
                '<link>https://example.test/%s/1</link><pubDate>Mon, 07 Dec 2026 01:00:00 +0000</pubDate></item></channel></rss>')
        self.collector(FakeFeed(body=(feed % (headline, 'owned')).encode())).collect('press_smdnewsroom', 'all', NOW)
        self.collector(FakeFeed(body=(feed % (headline, 'trade')).encode())).collect('press_foodnews', 'all', NOW + timedelta(hours=1))
        docs = {d['source_code']: d for d in self.docs()}
        self.assertEqual((docs['press_smdnewsroom']['promo'], docs['press_foodnews']['promo']), (1, 0))
        self.assertEqual(docs['press_foodnews']['cluster_id'], docs['press_smdnewsroom']['cluster_id'])
        from food_trends.trend_pipeline import term_metrics
        events = [(d['source_code'], d['published_at'], d['cluster_id'], bool(d['promo'])) for d in docs.values()]
        metrics = term_metrics({'events': events}, NOW + timedelta(hours=2))
        self.assertEqual((metrics['independent_docs'], metrics['sources_7d']), (1, ['press_foodnews']))
        owned_only = term_metrics({'events': [e for e in events if e[0] == 'press_smdnewsroom']}, NOW + timedelta(hours=2))
        self.assertEqual((owned_only['independent_docs'], owned_only['sources_7d'], owned_only['diffusion']), (0, [], 0.0))
        from food_trends import source_policy
        self.assertEqual(source_policy.llm_transfer('press_smdnewsroom', {}), 'TERM_AND_FEATURES')   # no title leaves the server
        self.assertNotIn('count_mentions', source_policy.SOURCES['press_smdnewsroom']['operations'])
        from food_trends.trend_scoring import DOC_SOURCES, GROWTH_SOURCES
        self.assertIn('press_smdnewsroom', DOC_SOURCES)          # its read log still gives observed days
        self.assertNotIn('press_smdnewsroom', GROWTH_SOURCES)    # never a basis of mention growth


class Worker(unittest.TestCase):
    def setUp(self):
        self.w = World(use_kiwi=KIWI)
        approve(self.w.backend.foods, '두바이 초콜릿')
        press_runs(self.w.store, NOW)
        doc(self.w.store, 'press_kfoodtimes', '두쫀쿠 인기에 디저트 카페 매출 증가', NOW - timedelta(hours=10))
        doc(self.w.store, 'press_thinkfood', '편의점 업계, 두쫀쿠 디저트 잇따라 선보여', NOW - timedelta(days=1))
        self.status = Path(self.w.tmp.name) / 'run' / 'trend-worker.json'

    def tearDown(self):
        self.w.close()

    def worker(self, **env):
        from food_trends.trend_worker import TrendWorker
        feed = FakeFeed()
        worker = TrendWorker(self.w.db, dict(LLM_ENV, LLM_ENABLED='false', **env), clock=self.w.clock, status_path=self.status,
                             fetch=feed, use_kiwi=KIWI)
        worker.stop_event.wait = lambda s: False
        worker.setup()
        return worker, feed

    def test_no_request_without_the_collection_switch_and_no_secret_in_the_status(self):
        worker, feed = self.worker()
        worker.cycle(force=True)
        self.assertEqual(feed.calls, [])
        status = json.loads(self.status.read_text(encoding='utf-8'))
        self.assertFalse(status['collect_enabled'])
        self.assertNotIn('nvapi-test-not-a-key', self.status.read_text(encoding='utf-8'))
        for step in ('pipeline', 'scores', 'retention'):
            self.assertIsNone(status['steps'][step]['last_error'], status['steps'][step])
            self.assertIsNotNone(status['steps'][step]['last_ok_at'])
        self.assertGreaterEqual(status['steps']['pipeline']['last_result']['discovery']['terms'], 1)
        self.assertIn('new_candidates', status['steps']['scores']['last_result']['ranks'])

    def test_one_failing_step_does_not_stop_the_others(self):
        worker, feed = self.worker(TREND_COLLECT_ENABLED='true')
        worker.pipeline.run = lambda now: (_ for _ in ()).throw(RuntimeError('boom'))
        worker.cycle(force=True)
        self.assertEqual(sorted(c[0] for c in feed.calls), sorted([      # the feeds not run in the last 2 h (press_runs seeds the two 'all' feeds)
            'https://www.thinkfood.co.kr/rss/S1N8.xml', 'https://www.foodnews.co.kr/rss/allArticle.xml', 'https://www.foodtoday.or.kr/data/rss/news.xml',
            'https://www.foodicon.co.kr/rss/allArticle.xml', 'https://www.foodbank.co.kr/rss/allArticle.xml', 'https://www.smdnewsroom.co.kr/feed/']))
        st = worker.status()['steps']
        self.assertEqual((st['pipeline']['errors'], st['pipeline']['last_error']), (1, 'RuntimeError: boom'))
        self.assertIsNone(st['scores']['last_error'])
        self.assertEqual({r['status'] for r in st['press']['last_result']['runs']}, {'SUCCEEDED'})
        worker.cycle()                          # nothing due again within the interval
        self.assertEqual(len(feed.calls), 6)


def row(food_id, name, **components):
    return {'subject_kind': 'FOOD', 'subject_id': food_id, 'subject_name': name, 'components': components, 'confidence': 'MEDIUM',
            'lifecycle': components.pop('lifecycle', 'RISING'), 'info': {'growth': {'bound': 'EXACT'}}}


class Ranking(unittest.TestCase):
    def setUp(self):
        self.w = World(use_kiwi=False)

    def tearDown(self):
        self.w.close()

    def test_movement_revoked_foods_and_private_llm_output(self):
        from food_trends.trend_ranking import latest, snapshot
        from food_trends.trend_settings import TrendSettings
        s = TrendSettings(self.w.store).load()
        s['simple']['public_lists'] = False   # the legacy candidate list (simple-v1: tests/test_simple_trend.py)
        llm_only = {'subject_kind': 'TERM', 'subject_id': 'T1', 'subject_name': '두쫀쿠', 'confidence': 'LOW', 'lifecycle': 'NEW',
                    'components': {'discovery_score': 80, 'rule_confidence': 10},
                    'info': {'term_class': 'UNCERTAIN', 'state': 'PROVISIONAL_TRACKING', 'discovery_parts': {'clusters': 3}}}
        first = snapshot(self.w.store, [row('F1', '가', popularity=50, growth=60), row('F2', '나', popularity=70, growth=40)], [llm_only],
                         NOW, s, {})
        self.assertEqual((first['popular'], first['new_candidates']), (2, 0))   # LLM verdict alone stays admin-side
        self.assertEqual([(i['subject_id'], i['movement']) for i in latest(self.w.store, 'popular')['items']], [('F2', 'NEW'), ('F1', 'NEW')])
        with self.w.store.tx() as t:   # F2's approval was revoked
            t.insert('tr_terms', dict(self._term('T2', 'F2'), override_json={'revoked': True}))
        snapshot(self.w.store, [row('F1', '가', popularity=50, growth=60), row('F2', '나', popularity=70, growth=40),
                                row('F3', '다', popularity=60, growth=10)], [llm_only], NOW + timedelta(hours=6), s,
                 {'TREND_LLM_OUTPUT_PUBLIC': 'true', 'TREND_ENVIRONMENT': 'isolated-test'})
        items = latest(self.w.store, 'popular')['items']
        self.assertEqual([(i['subject_id'], i['rank_no'], i['movement']) for i in items], [('F3', 1, 'NEW'), ('F1', 2, 'SAME')])
        self.assertEqual([i['subject_id'] for i in latest(self.w.store, 'new_candidates')['items']], ['T1'])

    def _term(self, term_id, food_id):
        return {'term_id': term_id, 'normalized_form': term_id.lower(), 'surface_form': term_id, 'first_seen_at': NOW, 'last_seen_at': NOW,
                'term_class': 'FOOD', 'food_confidence': 80, 'class_reasons_json': [], 'state': 'REJECTED', 'state_changed_at': NOW,
                'food_id': food_id, 'classifier_version': 'test', 'revision': 1, 'updated_at': NOW, 'llm_attempts': 0}


    @unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
    def test_an_llm_only_rejection_does_not_change_the_public_candidates(self):
        """Trial-terms shadow: the public list is what the rule judgement gives; only a public LLM switch lets the verdict act."""
        from food_trends.trend_ranking import latest, snapshot
        from food_trends.trend_scoring import term_rows
        from food_trends.trend_settings import TrendSettings
        from trend_support import verdict
        w = World(verdicts={'두쫀쿠': verdict('두쫀쿠', entity_type='GENERAL_KEYWORD', is_food=False, food_confidence=5, decision='REJECT')})
        self.addCleanup(w.close)
        press_runs(w.store, NOW)
        doc(w.store, 'press_kfoodtimes', '두쫀쿠 인기에 디저트 카페 매출 증가', NOW - timedelta(hours=10))
        doc(w.store, 'press_thinkfood', '편의점 업계, 두쫀쿠 디저트 잇따라 선보여', NOW - timedelta(days=1))
        w.pipeline.run(NOW)
        self.assertEqual(w.term('두쫀쿠')['state'], 'REJECTED')
        s = TrendSettings(w.store).load()
        s['simple']['public_lists'] = False   # the legacy candidate list (simple-v1: tests/test_simple_trend.py)
        rows = term_rows(w.store, NOW, {})
        self.assertEqual([(r['subject_name'], r['info']['llm_hidden']) for r in rows], [('두쫀쿠', True)])
        snapshot(w.store, [], rows, NOW, s, {})
        self.assertEqual([i['subject_name'] for i in latest(w.store, 'new_candidates')['items']], ['두쫀쿠'])
        # the switch alone does nothing in a production deployment on the evaluation-only NVIDIA trial key
        self.assertEqual([r['subject_name'] for r in term_rows(w.store, NOW, {'TREND_LLM_OUTPUT_PUBLIC': 'true'})], ['두쫀쿠'])
        public = {'TREND_LLM_OUTPUT_PUBLIC': 'true', 'TREND_ENVIRONMENT': 'isolated-test'}
        self.assertEqual(term_rows(w.store, NOW, public), [])
        from food_trends import trend_admin
        trend_admin.TrendAdmin(w.store, clock=w.clock, environ=w.env).act(
            'override', {'term_id': w.term('두쫀쿠')['term_id'], 'entity_type': 'GENERAL_KEYWORD', 'actor_ref': 'reviewer', 'reason': '일반어'})
        self.assertEqual(term_rows(w.store, NOW, {}), [])          # an admin decision does act publicly


TOKEN = 'b2' * 20


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class AdminRoutes(unittest.TestCase):
    """/api/trend-admin/* on the real admin server (oracle_admin_server over the SQLite stand-in)."""

    def setUp(self):
        from food_trends.__main__ import oracle_admin_server
        from food_trends.discovery_engine import DiscoveryEngine
        from food_trends.target_repository import TargetRepository
        from food_trends.term_extract import Extractor
        from food_trends.trend_pipeline import TrendPipeline
        from food_trends.trend_store import TrendStore
        from test_admin_oracle import AdminClient
        from test_oracle_backend import Feed
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)   # runs last: the server and the lease go first
        self.clock = Clock()
        db = target(self.tmp.name)
        repo = TargetRepository(db, clock=self.clock)
        server, self.backend = oracle_admin_server(repo, 0, TOKEN, lambda timeout: (b'', 200), self.clock, Feed())
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(self.backend.execution.release)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.http = AdminClient(server)
        self.store = TrendStore(db, self.clock)
        self.store.migrate()
        press_runs(self.store, NOW)
        doc(self.store, 'press_kfoodtimes', '두쫀쿠 인기에 디저트 카페 매출 증가', NOW - timedelta(hours=10))
        doc(self.store, 'press_thinkfood', '편의점 업계, 두쫀쿠 디저트 잇따라 선보여', NOW - timedelta(days=1))
        TrendPipeline(self.store, DiscoveryEngine(self.store, Extractor([]), environ={}), environ={'LLM_ENABLED': 'false'}).run(NOW)

    def call(self, method, path, body=None, **kw):
        return self.http.call(method, path, body, **dict({'token': TOKEN}, **kw))

    def test_reads_need_no_secret_and_actions_are_guarded_and_audited(self):
        status, overview = self.call('GET', '/api/trend-admin/overview')
        self.assertEqual(status, 200, overview)
        self.assertEqual(overview['mode']['effective'], 'OFF' if overview['mode']['setting'] == 'OFF' else overview['mode']['effective'])
        self.assertNotIn('NVIDIA_API_KEY', json.dumps(overview))
        status, cands = self.call('GET', '/api/trend-admin/candidates')
        term = next(c for c in cands['items'] if c['surface_form'] == '두쫀쿠')
        self.assertEqual(self.call('GET', '/api/trend-admin/candidates?state=NOPE')[0], 400)
        self.assertEqual(self.call('GET', '/api/trend-admin/terms/none')[0], 404)
        body = {'term_id': term['term_id'], 'actor_ref': 'reviewer', 'reason': '근거 확인 후 승인'}
        self.assertEqual(self.call('POST', '/api/trend-admin/approve', body, token='wrong')[0], 401)
        self.assertEqual(self.call('POST', '/api/trend-admin/approve', dict(body, reason=' '))[0], 400)
        self.assertEqual(self.call('POST', '/api/trend-admin/approve', dict(body, expected_revision=-1))[0], 409)
        self.assertEqual(self.call('POST', '/api/trend-admin/explode', body)[0], 404)
        status, detail = self.call('POST', '/api/trend-admin/approve', body)
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail['state'], 'TRACKING')                     # the bridge ran in the same request
        (d,) = detail['decisions']
        self.assertEqual((d['outcome'], d['status'], d['stage']), ('MANUAL_APPROVE', 'EXECUTED', 'MANUAL'))
        self.assertEqual(d['result_json']['tracking']['status'], 'NO_LIVE_ACCOUNT')   # mock accounts: no Instagram request
        foods = {f['food_id']: f for f in self.backend.foods.foods()}
        self.assertEqual(foods[detail['food_id']]['canonical_name'], '두쫀쿠')
        again = self.call('POST', '/api/trend-admin/approve', body)
        self.assertEqual(again[0], 409)                                      # approved once; replays never duplicate
        status, setting = self.call('POST', '/api/trend-admin/setting', {'key': 'auto_approval', 'value': {'mode': 'BOGUS'},
                                                                         'actor_ref': 'reviewer', 'reason': '시험'})
        self.assertEqual(status, 400, setting)
        status, page = self.call('GET', '/trend_admin.js')
        self.assertEqual(status, 200)
        self.assertIn(b"'/api/trend-admin/overview'", page)
        status, html = self.call('GET', '/')
        self.assertIn(b'id="trend-admin"', html)
        # trend-v2.0 admin (2026-12-14, F08): the panel, its overview, candidate lists moved here, bad input answered 400
        self.assertIn(b'id="trend-v2-admin"', html)
        status, page = self.call('GET', '/trend_v2_admin.js')
        self.assertEqual(status, 200)
        self.assertIn(b"'/api/trend-admin/v2'", page)
        status, v2 = self.call('GET', '/api/trend-admin/v2')
        self.assertEqual(status, 200, v2)
        self.assertEqual(v2['policy_version'], 'trend-v2.0')
        self.assertEqual(set(v2['settings']), {'v2', 'v2_lifecycle', 'v2_detection_weights', 'v2_tracking_weights'})
        self.assertEqual(self.call('GET', '/api/trend-admin/candidate-lists?type=new_candidates&limit=abc')[0], 400)
        self.assertEqual(self.call('GET', '/api/trend-admin/candidate-lists?type=new_candidates')[0], 200)
        self.assertEqual(self.call('GET', '/api/trend-admin/v2/foods/FOOD_NONE')[0], 404)



class MarketExpansion(unittest.TestCase):
    """The score reads the per-food record public_supply really stores (monthly_permits, v2 market), not a product list."""

    def test_record_shape_partial_month_and_missing_summary(self):
        from datetime import datetime, timezone
        from food_trends.trend_scoring import market_expansion
        now = datetime(2026, 12, 7, 3, tzinfo=timezone.utc)
        record = {'record_version': 1, 'counts': {'products': 40},
                  'monthly_permits': [{'month': '2026-12', 'products': 50}, {'month': '2026-11', 'products': 6},
                                      {'month': '2026-10', 'products': 4}, {'month': '2026-09', 'products': 5},
                                      {'month': '2026-03', 'products': 2}, {'month': '2025-11', 'products': 30}]}
        score, info = market_expansion(record, now)
        self.assertIsNone(score)                                   # v1 record: no maker summary, no re-weighting
        self.assertEqual((info['reason'], info['recent_3m'], info['previous_9m']), ('NO_MARKET_SUMMARY', 15, 2))  # 12월(진행 중)·13개월 전 제외
        record.update(record_version=2, market={'makers': {'distinct': 12}, 'truncated': None,
                                                'food_types': [{'name': '과자', 'products': 5}, {'name': '(유형 미기재)', 'products': 1}]})
        score, info = market_expansion(record, now)
        self.assertEqual((info['makers_distinct'], info['food_types']), (12, 1))
        self.assertTrue(0 < score <= 100)
        self.assertEqual(market_expansion(None, now), (None, {'reason': 'NO_PUBLIC_SUPPLY_RECORD'}))


class ManualExplore(unittest.TestCase):
    """The scorer reads the records trends_explore.build_record really writes (mz-cf's admin CSV import)."""

    def test_daily_import_becomes_one_search_batch(self):
        import json
        import tempfile
        from datetime import date, datetime, timedelta, timezone
        from pathlib import Path
        from food_trends import trends_explore as tx
        from food_trends.trend_scoring import manual_batches, search_series
        start = date(2026, 9, 1)
        rows = '\n'.join('%s,%s' % ((start + timedelta(days=i)).isoformat(), '<1' if i == 3 else (i % 50) + 1) for i in range(60))
        rec = tx.build_record('카테고리: 모든 카테고리\n\n일,버터떡: (대한민국)\n' + rows + '\n', file_name='multiTimeline.csv', retrieved_on='2026-12-07',
                              geo='KR', period_label='지난 90일', food_ids=['FOOD_B'], now=datetime(2026, 12, 7, 3, tzinfo=timezone.utc))
        with tempfile.TemporaryDirectory() as d:
            Path(d, rec['import_id'] + '.json').write_text(json.dumps(rec, ensure_ascii=False), encoding='utf-8')
            self.assertEqual(manual_batches(d, 'FOOD_OTHER'), [])
            batches = manual_batches(d, 'FOOD_B')
        self.assertEqual([(b['provider'], b['resolution'], b['batch_id']) for b in batches], [('manual_csv', 'day', rec['import_id'])])
        series = search_series(batches, ['버터 떡'])
        self.assertIsNotNone(series)
        self.assertEqual(len(series.days), 59)          # "<1" is kept out, never read as 0 or 1
        self.assertEqual(series.note['provider'], 'manual_csv')

    def test_gt_batches_replace_the_folder_once_migrated(self):
        """mz-cf's gt_* store (sync_csv of the same record): read through GtStore.scorer_batches, "<1" = 0.5, partial points
        dropped, one batch per growth; without the gt schema the scorer keeps the folder (never both for one food)."""
        import shutil
        import tempfile
        from datetime import date, datetime, timedelta, timezone
        from pathlib import Path
        from food_trends import trends_explore as tx
        from food_trends.gt_store import GtStore
        from food_trends.target_db import SQLiteTarget
        from food_trends.target_repository import TargetRepository
        from food_trends.trend_scoring import gt_batches, search_series
        start = date(2026, 9, 1)
        rows = '\n'.join('%s,%s' % ((start + timedelta(days=i)).isoformat(), '<1' if i == 3 else (i % 50) + 1) for i in range(60))
        now = datetime(2026, 12, 7, 3, tzinfo=timezone.utc)
        rec = tx.build_record('카테고리: 모든 카테고리\n\n일,버터떡: (대한민국)\n' + rows + '\n', file_name='multiTimeline.csv', retrieved_on='2026-12-07',
                              geo='KR', period_label='지난 90일', food_ids=['FOOD_B'], now=now)
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        db = SQLiteTarget(d / 'target.sqlite3')
        TargetRepository(db).migrate()
        self.assertIsNone(gt_batches(db, 'FOOD_B', {}))                     # no gt schema: the caller reads the folder
        store = GtStore(db, lambda: now, environ={})
        store.migrate()
        self.assertEqual(gt_batches(db, 'FOOD_B', {}), [])                  # migrated, nothing loaded: no folder fallback
        report = store.sync_csv([rec], {'FOOD_B': ['버터떡']})
        self.assertEqual(report['NEW'], 1, report)
        (batch,) = gt_batches(db, 'FOOD_B', {})
        self.assertEqual((batch['provider'], batch['resolution'], batch['method_rank']), ('gt_manual_csv', 'day', 1))
        self.assertEqual(gt_batches(db, 'FOOD_OTHER', {}), [])
        series = search_series([batch], ['버터떡'])
        self.assertEqual(len(series.days), 60)          # "<1" counts as 0.5 (gt_model.analysis_value), not left out and not 0
        self.assertEqual(series.days[start + timedelta(days=3)][0], 0.5)
        self.assertEqual(series.note['provider'], 'gt_manual_csv')


class PublicApi(unittest.TestCase):
    """/api/v1/trends/lists and /api/v1/foods/{id}/trend: stored values only, schema-valid, no headline, 503 without data."""

    def setUp(self):
        from food_trends import app_contract as contract
        from food_trends.analytics_reader import TargetAnalyticsStore
        from food_trends.analytics_service import FoodAnalytics
        from food_trends.app_api import AppApi
        from food_trends.target_repository import TargetRepository
        from food_trends.trend_public import TrendPublic
        from food_trends.trend_ranking import snapshot
        from food_trends.trend_scoring import save_scores
        from food_trends.trend_settings import TrendSettings
        self.contract, self.doc = contract, contract.openapi()
        from trend_support import verdict
        self.w = World(use_kiwi=KIWI, verdicts={'두쫀쿠': verdict('두쫀쿠')})
        self.addCleanup(self.w.close)
        self.food_id = approve(self.w.backend.foods, '두바이 초콜릿')
        press_runs(self.w.store, NOW)
        doc(self.w.store, 'press_kfoodtimes', '두쫀쿠 인기에 디저트 카페 매출 증가', NOW - timedelta(hours=10))
        # the feed's author field is a reporter's byline for this paper: the public link must name the paper instead
        doc(self.w.store, 'press_thinkfood', '편의점 업계, 두쫀쿠 디저트 잇따라 선보여', NOW - timedelta(days=1), outlet='홍길동 기자')
        doc(self.w.store, 'press_thinkfood', "두쫀쿠 품절 행렬… '두바이 쫀득 쿠키' 열풍", NOW - timedelta(days=2), outlet='홍길동 기자')
        doc(self.w.store, 'press_kfoodtimes', '두바이 초콜릿 디저트 인기 계속', NOW - timedelta(hours=5))
        self.w.pipeline.run(NOW)
        s = TrendSettings(self.w.store).load()
        food = dict(row(self.food_id, '두바이 초콜릿', popularity=70, growth=62, acceleration=55, diffusion=40, recency=90, persistence=60,
                        trend_score=64.5, lifecycle='RISING'),
                    info={'growth': {'basis': 'instagram_graph', 'bound': 'EXACT'}, 'diffusion': {'sources': ['instagram_graph', 'press'], 'press_outlets': 1},
                          'recency': {'last_mention_at': (NOW - timedelta(hours=5)).isoformat()}})
        from food_trends.trend_scoring import term_rows
        terms = term_rows(self.w.store, NOW)
        save_scores(self.w.store, [food], terms, NOW, s)
        snapshot(self.w.store, [food], terms, NOW, s, {})
        repo = TargetRepository(self.w.db, clock=self.w.clock)
        self.analytics = FoodAnalytics(TargetAnalyticsStore(repo))
        self.api = AppApi(self.analytics, trends=TrendPublic(self.w.db))
        self.AppApi, self.TrendPublic = AppApi, TrendPublic

    def get(self, target, api=None):
        status, body, _ = (api or self.api).handle('GET', target, {'Host': '127.0.0.1'})
        _, operation = self.contract.operation_for(self.doc, target.split('?')[0])
        schema = self.contract.response_schema(self.doc, operation, status) if operation and str(status) in operation['responses']             else {'$ref': '#/components/schemas/ErrorResponse'}
        self.assertEqual(self.contract.check(self.doc, body, schema), [], (target, body))
        return status, body

    def test_lists_and_detail_follow_the_contract(self):
        status, body = self.get('/api/v1/trends/lists?type=popular')
        self.assertEqual(status, 200, body)
        (item,) = body['data']['items']
        self.assertEqual((item['food_id'], item['subject'], item['movement'], item['score']), (self.food_id, 'FOOD', 'NEW', 70.0))
        self.assertEqual(item['components']['trend_score'], 64.5)
        status, body = self.get('/api/v1/foods/%s/trend' % self.food_id)
        self.assertEqual(status, 200, body)
        data = body['data']
        self.assertEqual((data['state'], data['lifecycle']['state'], data['components']['trend_score']), ('SCORED', 'RISING', 64.5))
        self.assertEqual(data['basis']['diffusion_sources'], ['instagram_graph', 'press'])
        self.assertEqual(len(data['history']), 1)
        self.assertNotIn('인기 계속', json.dumps(body, ensure_ascii=False))
        self.assertNotIn('홍길동', json.dumps(body, ensure_ascii=False))   # press links name the paper, not the byline

    @unittest.skipUnless(KIWI, 'kiwipiepy is not installed')  # the rule tokenizer alone does not find 두쫀쿠 in these headlines
    def test_new_candidates_carry_links_not_headlines(self):
        # 2026-12-14 (trend-v2.0, F06): unverified candidates are admin-only. The public API refuses the candidate list types
        # and has no candidate detail route; the admin reads the same snapshots (trend_admin.candidate_lists / candidate_detail)
        self.assertEqual(self.get('/api/v1/trends/lists?type=new_candidates&limit=5')[0], 400)
        for kind in ('early_candidates', 'candidate_rising', 'candidate_popular', 'candidate_tracked'):
            self.assertEqual(self.get('/api/v1/trends/lists?type=' + kind)[0], 400)
        body = {'data': self.api.trends.lists('new_candidates', 5)}
        names = [i['name'] for i in body['data']['items']]
        self.assertIn('두쫀쿠', names)
        self.assertNotIn('매출 증가', json.dumps(body, ensure_ascii=False))   # links only, never a headline
        cand = body['data']['items'][names.index('두쫀쿠')]
        self.assertTrue(cand['links'] and all(l['url'].startswith('https://') for l in cand['links']))
        # outlet = the publication, never the stored byline (contract: outlet, date and link only)
        self.assertNotIn('홍길동', json.dumps(body, ensure_ascii=False))
        self.assertTrue({l['outlet'] for l in cand['links']} <= {'한국외식신문', '식품음료신문'}, cand['links'])
        # semantic-rules-v2 (default since 2026-12-10): the name's own mentions, three in 72 h against none before, no approval
        self.assertEqual(body['data']['algorithm_version'], 'semantic-rules-v2')
        self.assertIn('규칙 판정만', body['data']['basis'])
        self.assertEqual(cand['subject'], 'CANDIDATE')
        self.assertIn(cand['candidate_type'], ('DISH', 'FOOD_PRODUCT'))      # the rule judge's class (a launch cue makes a product)
        self.assertEqual(cand['canonical_name'], '두쫀쿠')
        self.assertGreater(cand['components']['mention_momentum'], 90)       # 3 in the last 72 h against none before
        # the candidate detail (2026-12-10): timeline, interest and the name's own mentions by day, links only
        self.assertEqual(self.get('/api/v1/trends/candidates/' + cand['candidate_id'])[0], 404)   # not a public route any more
        detail = {'data': self.api.trends.candidate(cand['candidate_id'], self.analytics.now())}
        self.assertEqual((detail['data']['name'], detail['data']['approved']), ('두쫀쿠', False))
        self.assertIn('new_candidates', [m['type'] for m in detail['data']['lists']])
        self.assertEqual(sum(d['count'] for x in detail['data']['series'] if x['source'] == 'press' for d in x['daily']), 3)
        self.assertNotIn('매출 증가', json.dumps(detail, ensure_ascii=False))
        status, body = self.get('/api/v1/trends/lists?type=popular')
        self.assertIsNone(body['data']['items'][0]['candidate_type'])
        self.assertEqual(body['data']['algorithm_version'], 'trend-score-v2')

    def test_parameters_and_unavailable_states(self):
        self.assertEqual(self.get('/api/v1/trends/lists')[0], 400)
        self.assertEqual(self.get('/api/v1/trends/lists?type=all')[0], 400)
        self.assertEqual(self.get('/api/v1/trends/lists?type=popular&limit=31')[0], 400)
        self.assertEqual(self.get('/api/v1/foods/FOOD_NONE/trend')[0], 404)
        status, body = self.get('/api/v1/trends/lists?type=rising', self.AppApi(self.analytics))
        self.assertEqual((status, body['error']['details'][0]['reason']), (503, 'schema_not_ready'))
        status, body = self.get('/api/v1/trends/lists?type=rising', self.AppApi(self.analytics, data_mode='mock', trends=self.api.trends))
        self.assertEqual((status, body['error']['details'][0]['reason']), (503, 'not_available_in_mock'))
        fresh = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(fresh.cleanup)
        status, body = self.get('/api/v1/trends/lists?type=rising', self.AppApi(self.analytics, trends=self.TrendPublic(target(fresh.name))))
        self.assertEqual((status, body['error']['details'][0]['reason']), (503, 'schema_not_ready'))


if __name__ == '__main__':
    unittest.main()
