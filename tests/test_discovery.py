"""New-food discovery from collected Instagram co-hashtags (food_trends.discovery).

Unit cases for the rules, then the whole path on the live assembly with the fake provider wire (no request leaves the
process): collect -> discover -> review queue with evidence -> approval -> FOOD_ID -> tracking. Stand-in and MZ_TEST.
"""
import json
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from food_trends import discovery as d
from food_trends.execution_mock import MockResponse
from oracle_support import ORACLE_READY, SKIP_REASON, oracle_target, reset_target_schema
import test_oracle_live
from test_oracle_backend import Feed

NOW = datetime(2026, 11, 2, 3, tzinfo=timezone.utc)
S = d.DiscoverySettings()


def post(i, tags, hours_ago=2, foods=('F_DJ',)):
    return {'item_key': 'ig:%d' % i, 'at': NOW - timedelta(hours=hours_ago), 'tags': list(tags), 'foods': list(foods)}


class Rules(unittest.TestCase):
    known = {'두쫀쿠': 'F_DJ', '버터떡': 'F_BT'}

    def run_(self, posts, candidates=None, settings=S):
        return d.analyse(posts, self.known, candidates or {}, NOW, settings)

    def test_food_tag_seen_in_enough_posts_is_proposed_with_its_evidence(self):
        report = self.run_([post(i, ['두쫀쿠', '머랭롤', '디저트']) for i in range(4)] + [post(9, ['두쫀쿠', '머랭롤'], hours_ago=24 * 9)])
        (p,) = report['proposals']
        self.assertEqual((p['tag'], p['kind'], p['posts'], p['previous_posts'], p['last_24h']), ('머랭롤', 'NEW_FOOD', 4, None, 4))
        self.assertEqual(p['trend']['status'], 'INSUFFICIENT_DATA')   # the food was first seen 9 days ago: no observed earlier week
        self.assertEqual(p['score_parts']['food_words'], 3)          # 머랭/롤 are food words
        self.assertEqual(report['dropped']['generic'], 1)            # 디저트
        self.assertEqual(report['dropped']['existing_food'], 1)      # 두쫀쿠 itself

    def test_noise_place_promo_and_existing_names_are_dropped(self):
        tags = ['맛스타그램', '서울', '성수동', '울산답례떡', '김해두바이쫀득쿠키', '두쫀쿠디저트', '쿠팡꿀템', 'asmr', '12345', '버터떡',
                '인스타툰', '편의점디저트', '편의점신상', 'shorts']   # the four false positives of the first live day
        report = self.run_([post(i, ['두쫀쿠'] + tags) for i in range(6)])
        self.assertEqual(report['proposals'], [])
        dropped = report['dropped']
        for reason in ('generic', 'place', 'noise_substring', 'place_prefixed', 'existing_food_noise', 'symbol_or_number', 'existing_food'):
            self.assertIn(reason, dropped, reason)

    def test_too_few_posts_and_plain_words_need_more_evidence(self):
        self.assertEqual(self.run_([post(i, ['머랭롤']) for i in range(2)])['dropped'], {'too_few_posts': 1})
        report = self.run_([post(i, ['블루샥']) for i in range(4)])     # no food word, one food, 4 posts
        self.assertEqual((report['proposals'], report['dropped']), ([], {'no_food_word': 1}))
        many = self.run_([post(i, ['블루샥']) for i in range(8)])       # enough posts: proposed, without the food-word points
        self.assertEqual(many['proposals'][0]['score_parts']['food_words'], 0)

    def test_alias_and_variant_are_kept_apart_from_new_foods(self):
        posts = [post(i, ['두쫀쿠', '두바이쫀득쿠키', '흑임자두쫀쿠']) for i in range(4)]
        kinds = {p['tag']: (p['kind'], p['alias_of'], p['variant_of']) for p in self.run_(posts)['proposals']}
        self.assertEqual(kinds['두바이쫀득쿠키'], ('ALIAS', 'F_DJ', None))     # 두쫀쿠 abbreviates it
        self.assertEqual(kinds['흑임자두쫀쿠'], ('VARIANT', None, 'F_DJ'))      # alias plus a real qualifier

    def test_one_dominant_food_does_not_turn_co_tags_into_its_aliases(self):
        report = self.run_([post(i, ['두쫀쿠', '파블로바']) for i in range(6)])
        self.assertEqual(report['proposals'][0]['kind'], 'NEW_FOOD')

    def test_existing_candidates_and_old_or_future_posts_are_not_proposed_again(self):
        posts = [post(i, ['머랭롤']) for i in range(5)]
        self.assertEqual(self.run_(posts, {'머랭롤': 'REJECTED'})['dropped'], {'already_candidate': 1})
        stale = [post(i, ['머랭롤'], hours_ago=24 * 20) for i in range(5)] + [post(9, ['머랭롤'], hours_ago=-48)]
        self.assertEqual(self.run_(stale)['posts'], 0)

    def test_trend_is_judged_apart_from_identification_and_never_from_an_unobserved_week(self):
        since = post(99, ['두쫀쿠'], hours_ago=24 * 14 - 2)                       # the food was observed from the start of the earlier week
        falling = [since] + [post(i, ['찹쌀떡']) for i in range(3)] + [post(10 + i, ['찹쌀떡'], hours_ago=24 * 10) for i in range(5)]
        (p,) = self.run_(falling)['proposals']
        self.assertEqual((p['posts'], p['previous_posts'], p['trend']['status']), (3, 5, 'NOT_RISING'))
        self.assertNotIn('growing', p['score_parts'])                             # identification has no growth part
        rising = [since] + [post(i, ['찹쌀떡']) for i in range(6)] + [post(10 + i, ['찹쌀떡'], hours_ago=24 * 10) for i in range(2)]
        (p,) = self.run_(rising)['proposals']
        self.assertEqual((p['trend']['status'], p['trend']['growth']), ('RISING', 2.0))
        new = [post(i, ['찹쌀떡']) for i in range(6)]                              # tracking began this week
        (p,) = self.run_(new)['proposals']
        self.assertEqual((p['trend']['status'], p['previous_posts'], p['trend']['growth']), ('INSUFFICIENT_DATA', None, None))
        self.assertIn('미관측', d.summary(p))

    def test_settings_come_from_the_environment(self):
        s = d.DiscoverySettings.from_env({'DISCOVERY_MIN_POSTS': '5', 'DISCOVERY_MIN_SCORE': '7.5'})
        self.assertEqual((s.min_posts, s.min_score, s.window_days), (5, 7.5, 7))
        self.assertEqual(self.run_([post(i, ['머랭롤']) for i in range(4)], settings=s)['dropped'], {'too_few_posts': 1})


class FreshFeed(Feed):
    """recent_media dated just before the fixture clock, so the posts fall in the current window."""
    def __call__(self, request, timeout=None):
        if urlsplit(request.full_url).path.endswith('recent_media'):
            self.calls.append('recent_media')
            stamp = (NOW - timedelta(hours=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
            data = [{'id': i, 'timestamp': stamp, 'media_type': 'IMAGE', 'caption': c, 'permalink': 'https://www.instagram.com/p/m%s/' % i}
                    for i, c in self.posts]
            return MockResponse(json.dumps({'data': data}, ensure_ascii=False).encode())
        return super().__call__(request, timeout)


class DiscoveryStandInTests(test_oracle_live.OracleLiveStandInTests):
    locals().update({name: None for name in dir(test_oracle_live.OracleLiveStandInTests) if name.startswith('test_')})

    def test_collected_co_tags_reach_the_review_queue_and_an_approval_starts_tracking(self):
        self.wire.provider = FreshFeed()
        self.wire.provider.posts = [('9100%02d' % i, '#두쫀쿠 #머랭롤 #디저트 #맛스타그램 #두바이쫀득쿠키') for i in range(5)]
        self.transfer_all()
        backend = self.live()
        food = self.food(backend, '두쫀쿠')
        self.activate(backend, food['food_id'], 'instagram_graph')
        backend.execution.schedule(mode='live')
        results = self.run_all(backend)
        self.assertTrue(any(r['source_id'] == 'instagram_graph' and r['status'] in ('SUCCEEDED', 'LIMITED') for r in results), results)
        sent = len(self.wire.calls)
        report = backend.controller.discover()
        self.assertEqual(len(self.wire.calls), sent)
        self.assertEqual(report['posts'], 5, report)                                  # discovery sends nothing
        kinds = {p['tag']: p['kind'] for p in report['proposals']}
        self.assertEqual(kinds, {'머랭롤': 'NEW_FOOD', '두바이쫀득쿠키': 'ALIAS'})
        candidates = {c['surface_form']: c for c in backend.foods.candidates()}
        meringue = candidates['머랭롤']
        self.assertEqual((meringue['status'], meringue['source_code'], meringue['origin']), ('NEEDS_REVIEW', 'instagram_cotag', 'live_api'))
        self.assertIn('자동 승인하지 않습니다', meringue['description'])
        self.assertIsNone(meringue['resolved_food_id'])                              # not approved by discovery
        self.assertEqual(backend.controller.last_discovery['submitted'][0]['status'], 'NEEDS_REVIEW')
        again = backend.controller.discover()                                         # a second run proposes nothing new
        self.assertEqual(again['proposals'], [])
        self.assertEqual(again['dropped'].get('already_candidate'), 2)
        approved = backend.foods.command('review', dict(request_key=uuid.uuid4().hex, candidate_id=meringue['candidate_id'], approved=True,
                                                        expected_revision=meringue['revision'], action='create', canonical_name='머랭롤',
                                                        actor_ref='reviewer', reason='발견 후보 승인'))['resolution']
        target = self.activate(backend, approved['food_id'], 'instagram_graph')
        self.assertEqual(target['effective_status'], 'ACTIVE')

    def test_maintenance_purges_expired_captions_and_logs_the_counts(self):
        import os, tempfile
        from unittest.mock import patch
        self.wire.provider = FreshFeed()
        self.wire.provider.posts = [('9200%02d' % i, '#두쫀쿠 #머랭롤') for i in range(3)]
        self.transfer_all()
        backend = self.live()
        food = self.food(backend, '두쫀쿠')
        self.activate(backend, food['food_id'], 'instagram_graph')
        backend.execution.schedule(mode='live')
        self.run_all(backend)
        log = os.path.join(tempfile.mkdtemp(dir=self.temp.name), 'retention.jsonl')
        with patch.dict(os.environ, {'MZ_RETENTION_LOG': log}):
            first = backend.controller.maintain()
            self.assertEqual(first['staging']['purged_captions'], 0)               # inside the 30-day caption window
            self.now = self.now + timedelta(days=31)
            later = backend.controller.maintain()
        self.assertEqual(later['staging']['purged_captions'], 3)                   # the window closed: captions dropped
        self.assertEqual(later['retention_days']['instagram_graph'], 30)
        with open(log, encoding='utf-8') as handle:
            lines = [json.loads(line) for line in handle]
        self.assertEqual([l['staging']['purged_captions'] for l in lines], [0, 3])
        self.assertEqual(backend.controller.status()['automatic']['last_maintenance']['at'], later['at'])
        self.assertEqual(backend.controller.discover(submit=False)['posts'], 0)     # discovery never reads a purged caption

    def test_videos_endpoint_lists_a_foods_youtube_results_as_returned(self):
        from food_trends import app_contract as contract
        from food_trends.analytics_reader import TargetAnalyticsStore
        from food_trends.analytics_service import FoodAnalytics
        from food_trends.app_api import AppApi
        from oracle_support import settle_after_ddl
        self.transfer_all()
        backend = self.live()
        food = self.food(backend, '두쫀쿠')
        api = AppApi(FoodAnalytics(TargetAnalyticsStore(self.repo), clock=lambda: self.now, origin='live_api'), data_mode='database')
        host = {'Host': '127.0.0.1:8020'}
        settle_after_ddl(self.target)
        status, before, _ = api.handle('GET', '/api/v1/foods/%s/videos' % food['food_id'], host)
        self.assertEqual((status, before['data']['state'], before['data']['items']), (200, 'NOT_COLLECTED', []))
        self.activate(backend, food['food_id'], 'youtube')
        backend.execution.schedule(mode='live')
        results = self.run_all(backend)
        self.assertTrue(any(r['source_id'] == 'youtube' and r['status'] in ('SUCCEEDED', 'LIMITED') for r in results), results)
        status, body, _ = api.handle('GET', '/api/v1/foods/%s/videos?limit=5' % food['food_id'], host)
        self.assertEqual(status, 200, body)
        doc = contract.openapi()
        _, op = contract.operation_for(doc, '/api/v1/foods/%s/videos' % food['food_id'])
        self.assertEqual(contract.check(doc, body, contract.response_schema(doc, op, '200')), [])
        data = body['data']
        self.assertEqual(data['state'], 'AVAILABLE')
        self.assertTrue(data['items'] and all(v['video_url'].startswith('https://www.youtube.com/watch?v=') for v in data['items']))
        self.assertIn('합산', data['notes'][0])
        self.assertNotIn('total_views', json.dumps(data))
        status, bad, _ = api.handle('GET', '/api/v1/foods/FOOD_NOPE/videos', host)
        self.assertEqual(status, 404)
        self.now = self.now + timedelta(days=30)                                  # past the 29-day window: nothing is shown
        status, later, _ = api.handle('GET', '/api/v1/foods/%s/videos' % food['food_id'], host)
        self.assertEqual(later['data']['items'], [])

    def test_instagram_insights_describe_confirmed_posts_and_show_only_food_hashtags(self):
        from food_trends import app_contract as contract
        from food_trends.analytics_reader import TargetAnalyticsStore
        from food_trends.analytics_service import KST, FoodAnalytics
        from food_trends.app_api import AppApi
        from oracle_support import settle_after_ddl
        self.wire.provider = FreshFeed()
        self.wire.provider.posts = [('9300%02d' % i, '#두쫀쿠 #머랭롤 #두바이쫀득쿠키 #맛스타그램 #홍길동') for i in range(4)] + \
                                   [('930099', '#두쫀쿠 #머랭롤')]
        self.transfer_all()
        backend = self.live()
        food = self.food(backend, '두쫀쿠')
        api = AppApi(FoodAnalytics(TargetAnalyticsStore(self.repo), clock=lambda: self.now, origin='live_api'), data_mode='database')
        host, path = {'Host': '127.0.0.1:8020'}, '/api/v1/foods/%s/instagram-insights' % food['food_id']
        settle_after_ddl(self.target)
        status, before, _ = api.handle('GET', path, host)
        self.assertEqual((status, before['data']['state'], before['data']['window']['posts']), (200, 'NOT_COLLECTED', 0))
        self.activate(backend, food['food_id'], 'instagram_graph')
        backend.execution.schedule(mode='live')
        self.run_all(backend)
        sent = len(self.wire.calls)
        status, body, _ = api.handle('GET', path, host)
        self.assertEqual(len(self.wire.calls), sent)                                 # read time only: nothing is requested
        self.assertEqual(status, 200, body)
        doc = contract.openapi()
        _, op = contract.operation_for(doc, path)
        self.assertEqual(contract.check(doc, body, contract.response_schema(doc, op, '200')), [])
        data = body['data']
        self.assertEqual((data['state'], data['window']['posts']), ('AVAILABLE', 5))
        self.assertEqual(data['media_types'], [{'media_type': 'IMAGE', 'posts': 5, 'share': 1.0}])
        posted = (NOW - timedelta(hours=3)).astimezone(KST)
        self.assertEqual(data['posting_time']['weekday_hour'][posted.weekday()]['hours'][posted.hour], 5)
        self.assertEqual(sum(data['posting_time']['by_hour']), 5)
        tags = {t['tag']: t['posts'] for t in data['co_tags']['items']}
        self.assertEqual(tags, {'머랭롤': 5, '두바이쫀득쿠키': 4})                     # generic and name-like tags are not shown
        self.assertEqual(data['co_tags']['excluded_tags'], 2)
        self.assertIn(data['sampling']['state'], ('COMPLETE', 'LIMITED'))
        self.now = self.now + timedelta(days=31)                                      # captions purged, links expired
        backend.controller.maintain()
        status, later, _ = api.handle('GET', path, host)
        self.assertEqual((later['data']['state'], later['data']['window']['posts']), ('NOT_COLLECTED', 0))

    def test_scheduling_previews_do_not_pile_up(self):
        self.transfer_all()
        backend = self.live()
        food = self.food(backend, '두쫀쿠')
        self.activate(backend, food['food_id'], 'instagram_graph')
        backend.planner.commit('ADMIN_KEEP', options=None)                       # an operator's own commit key
        for _ in range(5):
            backend.execution.schedule(mode='live')
        keys = lambda: [r['request_key'] for r in self.repo.rows('planner_commands')]
        self.assertEqual(sum(k.startswith('SCHEDULE') for k in keys()), 5)
        self.assertEqual(backend.controller.maintain()['execution']['purged_schedule_commands'], 0)   # younger than an hour
        self.now = self.now + timedelta(hours=2)
        self.assertEqual(backend.controller.maintain()['execution']['purged_schedule_commands'], 5)
        self.assertEqual(keys(), ['ADMIN_KEEP'])
        self.assertEqual(backend.controller.tick_seconds, 60)

    def test_the_command_refuses_malformed_evidence(self):
        from food_trends.food_service import FoodError
        self.transfer_all()
        backend = self.live()
        for evidence, relations in (({'kind': 'OTHER'}, []), ({'kind': 'VARIANT'}, []), ('x', [])):
            with self.assertRaises(FoodError):
                backend.foods.command('discover', {'request_key': uuid.uuid4().hex, 'name': '머랭롤', 'evidence': evidence, 'relations': relations})


@unittest.skipUnless(ORACLE_READY, SKIP_REASON)
class DiscoveryOracleTests(DiscoveryStandInTests):
    def make_target(self):
        db = oracle_target()
        self.addCleanup(db.close)
        reset_target_schema(db)
        return db


if __name__ == '__main__':
    unittest.main()
