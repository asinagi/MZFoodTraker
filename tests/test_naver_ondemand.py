"""On-demand NAVER search interest (food_trends.naver_ondemand + GET /api/v1/foods/{id}/search-interest).

A fake sender stands in for NAVER: nothing leaves the process. Checks the daily budget across restarts, the debounce,
that only the date and the count are kept (no response anywhere), failures as 503 reasons, and mock mode refusing.
"""
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from food_trends import app_contract as contract
from food_trends import app_mock
from food_trends.analytics_reader import SQLiteAnalyticsStore
from food_trends.analytics_service import FoodAnalytics
from food_trends.app_api import AppApi
from food_trends.config import NaverConfig
from food_trends.naver_datalab import NaverClient, NaverError
from food_trends.naver_ondemand import NaverOnDemand

HOST = {'Host': '127.0.0.1:8020'}


class FakeNaver:
    def __init__(self, status=200):
        self.bodies, self.status = [], status

    def __call__(self, request, timeout):
        body = json.loads(request.data)
        self.bodies.append(body)
        if self.status != 200:
            from urllib.error import HTTPError
            import io
            raise HTTPError(request.full_url, self.status, 'x', {}, io.BytesIO(b'{}'))
        start = date.fromisoformat(body['startDate'])
        days = (date.fromisoformat(body['endDate']) - start).days + 1
        step = 7 if body['timeUnit'] == 'week' else 1               # weekly points are labelled with the week's first day
        count = -(-days // step)
        group = body['keywordGroups'][0]
        return {'startDate': body['startDate'], 'endDate': body['endDate'], 'timeUnit': body['timeUnit'],
                'results': [{'title': group['groupName'], 'keywords': group['keywords'],
                             'data': [{'period': (start + timedelta(days=i * step)).isoformat(), 'ratio': 100.0 * (i + 1) / count}
                                      for i in range(count)]}]}


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


def service(tmp, sender, clock, limit=3):
    config = NaverConfig(client_id='synthetic', client_secret='synthetic', enabled=True)
    return NaverOnDemand(config, Path(tmp) / 'ledger.json', daily_limit=limit, debounce_seconds=10,
                         client=NaverClient(config, sender=sender, sleeper=lambda s: None), clock=clock)


FOOD = {'food_id': 'F_DJ', 'canonical_name': '두쫀쿠', 'entity_kind': 'PRODUCT'}


class OnDemand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock, self.fake = Clock(), FakeNaver()

    def test_one_request_returns_relative_points_and_keeps_only_the_count(self):
        naver = service(self.tmp.name, self.fake, self.clock)
        data = naver.trend(FOOD, ['두쫀쿠', '두바이쫀득쿠키'], '7d')
        self.assertEqual(len(self.fake.bodies), 1)
        self.assertEqual(self.fake.bodies[0]['keywordGroups'][0]['keywords'], ['두쫀쿠', '두바이쫀득쿠키'])
        self.assertEqual((len(data['points']), data['scale'], data['provider']['stored']), (7, 'RELATIVE_0_100_WITHIN_REQUEST', False))
        self.assertIn('검색량이 아닙니다', data['notes'][0])
        files = list(Path(self.tmp.name).iterdir())
        self.assertEqual([f.name for f in files], ['ledger.json'])
        self.assertEqual(set(json.loads(files[0].read_text(encoding='utf-8'))), {'day', 'count'})   # no response, no keyword

    def test_debounce_and_daily_budget_hold_across_a_restart(self):
        naver = service(self.tmp.name, self.fake, self.clock)
        naver.trend(FOOD, [], '30d')
        with self.assertRaises(NaverError) as again:
            naver.trend(FOOD, [], '30d')
        self.assertEqual(again.exception.kind, 'duplicate')
        naver.trend(FOOD, [], '7d')                                   # another period is another request
        self.clock.t += 11
        restarted = service(self.tmp.name, self.fake, self.clock)      # a restart keeps the day's count
        restarted.trend(FOOD, [], '30d')
        self.clock.t += 11
        with self.assertRaises(NaverError) as spent:
            restarted.trend(FOOD, [], '90d')
        self.assertEqual((spent.exception.kind, len(self.fake.bodies)), ('budget', 3))
        self.clock.t += 86400                                          # next day (KST): the budget is back
        self.assertEqual(restarted.trend(FOOD, [], '90d')['budget']['used_today'], 1)

    def test_long_periods_ask_for_whole_weeks_starting_on_a_monday(self):
        naver = service(self.tmp.name, self.fake, self.clock, limit=10)
        for period, least in (('180d', 180), ('365d', 365)):
            data = naver.trend(FOOD, [], period)
            body = self.fake.bodies[-1]
            start, end = date.fromisoformat(body['startDate']), date.fromisoformat(body['endDate'])
            self.assertEqual((body['timeUnit'], start.weekday(), data['time_unit']), ('week', 0, 'week'))
            self.assertEqual(end, date.today() - timedelta(days=1))
            self.assertTrue(least <= data['period']['days'] == (end - start).days + 1 < least + 7)
            self.assertEqual(len(data['points']), -(-data['period']['days'] // 7))
            self.assertEqual(data['partial_last_point'], end.weekday() != 6)  # a week cut short by yesterday is flagged
        daily = naver.trend(FOOD, [], '90d')
        self.assertEqual((self.fake.bodies[-1]['timeUnit'], daily['time_unit'], len(daily['points']), daily['partial_last_point']),
                         ('date', 'date', 90, False))

    def test_device_gender_and_age_are_separate_requests_with_their_own_scale(self):
        naver = service(self.tmp.name, self.fake, self.clock, limit=10)
        plain = naver.trend(FOOD, [], '30d')
        self.assertFalse({'device', 'gender', 'ages'} & set(self.fake.bodies[-1]))
        self.assertEqual(plain['filters'], {'device': None, 'gender': None, 'age': None, 'age_codes': [], 'label': None})
        narrowed = naver.trend(FOOD, [], '30d', device='mo', gender='f', age='20s')   # not a repeat: other filters
        body = self.fake.bodies[-1]
        self.assertEqual((body['device'], body['gender'], body['ages']), ('mo', 'f', ['3', '4']))
        self.assertEqual(narrowed['filters'], {'device': 'mo', 'gender': 'f', 'age': '20s', 'age_codes': ['3', '4'],
                                               'label': '모바일 · 여성 · 19~29세'})
        self.assertIn('비교하지 마세요', narrowed['notes'][-1])
        self.assertNotIn(narrowed['notes'][-1], plain['notes'])
        self.assertEqual(naver.trend(FOOD, [], '30d', age='60s')['filters']['label'], '60세 이상')
        for bad in ({'device': 'tablet'}, {'gender': 'x'}, {'age': '0s'}):
            with self.subTest(bad=bad):
                with self.assertRaises(NaverError) as caught:
                    naver.trend(FOOD, [], '30d', **bad)
                self.assertEqual(caught.exception.kind, 'validation')
        self.assertEqual(len(self.fake.bodies), 3)
        self.assertEqual([f.name for f in Path(self.tmp.name).iterdir()], ['ledger.json'])   # still only the day's count

    def test_not_configured_and_provider_errors_send_nothing_more(self):
        config = NaverConfig(client_id='', client_secret='', enabled=True)
        bare = NaverOnDemand(config, Path(self.tmp.name) / 'l.json', client=NaverClient(config, sender=self.fake), clock=self.clock)
        with self.assertRaises(NaverError) as missing:
            bare.trend(FOOD, [], '7d')
        self.assertEqual((missing.exception.kind, self.fake.bodies), ('not_configured', []))
        denied = service(self.tmp.name, FakeNaver(401), self.clock)
        with self.assertRaises(NaverError) as auth:
            denied.trend(FOOD, [], '7d')
        self.assertEqual(auth.exception.kind, 'authentication')


class Route(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.storage = app_mock.cached_dataset(cls.temp.name)
        cls.doc = contract.openapi()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def api(self, naver, mode='database'):
        analytics = FoodAnalytics(SQLiteAnalyticsStore(self.storage), clock=lambda: app_mock.MOCK_NOW, origin='mock')
        return AppApi(analytics, data_mode=mode, naver=naver)

    def get(self, api, path):
        status, body, _ = api.handle('GET', path, HOST)
        _, op = contract.operation_for(self.doc, path.split('?')[0])
        schema = contract.response_schema(self.doc, op, str(status)) if str(status) in op['responses'] else {'$ref': '#/components/schemas/ErrorResponse'}
        self.assertEqual(contract.check(self.doc, body, schema), [])
        return status, body

    def test_route_answers_the_contract_and_reports_failures_as_reasons(self):
        tmp = tempfile.mkdtemp(dir=self.temp.name)
        fake = FakeNaver()
        naver = service(tmp, fake, Clock(), limit=1)
        api = self.api(naver)
        status, body = self.get(api, '/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest?period=7d')
        self.assertEqual((status, len(body['data']['points'])), (200, 7))
        self.assertIn('[MOCK] 두쫀쿠', fake.bodies[0]['keywordGroups'][0]['keywords'])
        status, body = self.get(api, '/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest?period=30d')
        self.assertEqual((status, body['error']['details'][0]['reason']), (503, 'naver_daily_budget'))
        status, _ = self.get(api, '/api/v1/foods/FOOD_NOPE/search-interest')
        self.assertEqual(status, 404)
        status, body = self.get(api, '/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest?period=1y')
        self.assertEqual(status, 400)
        status, body = self.get(api, '/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest?device=tablet')
        self.assertEqual(status, 400)
        self.assertEqual(len(fake.bodies), 1)

    def test_long_period_with_filters_answers_the_contract(self):
        fake = FakeNaver()
        api = self.api(service(tempfile.mkdtemp(dir=self.temp.name), fake, Clock()))
        status, body = self.get(api, '/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest?period=365d&device=mo&age=30s')
        data = body['data']
        self.assertEqual((status, data['time_unit'], data['filters']['label']), (200, 'week', '모바일 · 30~39세'))
        self.assertEqual((fake.bodies[0]['device'], fake.bodies[0]['ages']), ('mo', ['5', '6']))
        mock = self.api(service(tempfile.mkdtemp(dir=self.temp.name), fake, Clock()), mode='mock')
        status, body = self.get(mock, '/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest?period=180d&gender=m')
        self.assertEqual((status, body['data']['provider']['origin'], body['data']['time_unit'], body['data']['filters']['gender']),
                         (200, 'mock', 'week', 'm'))
        self.assertEqual(len(fake.bodies), 1)                          # mock mode never calls out

    def test_mock_mode_and_a_server_without_naver_never_call_out(self):
        fake = FakeNaver()
        mock = self.api(service(tempfile.mkdtemp(dir=self.temp.name), fake, Clock()), mode='mock')
        status, body = self.get(mock, '/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest')
        self.assertEqual((status, body['data']['provider']['origin'], len(body['data']['points'])), (200, 'mock', 30))
        self.assertIn('가상', body['data']['notes'][0])
        status, body = self.get(mock, '/api/v1/foods/FOOD_MOCK_DUJJONKU/videos?limit=3')
        self.assertEqual((status, body['data']['provider']['origin'], len(body['data']['items'])), (200, 'mock', 3))
        self.assertTrue(all(v['title'].startswith('[MOCK]') for v in body['data']['items']))
        status, body = self.get(mock, '/api/v1/foods/FOOD_MOCK_MALATANG/videos')
        self.assertEqual(body['data']['state'], 'NOT_COLLECTED')
        status, body = self.get(self.api(None), '/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest')
        self.assertEqual((status, body['error']['details'][0]['reason']), (503, 'naver_not_configured'))
        self.assertEqual(fake.bodies, [])


if __name__ == '__main__':
    unittest.main()
