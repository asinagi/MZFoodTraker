"""식품안전나라 ↔ FOOD_ID 연결과 앱 API(/foods/{food_id}/public-supply) 오프라인 테스트.

외부 접속 없음: 식품안전나라는 test_foodsafety.FakeAPI로, 음식 목록은 Mock 데이터셋(실제 B4·B5 서비스로 만든 SQLite)으로 대신한다.
"""
import json
import tempfile
import unittest
from pathlib import Path

from food_trends import app_contract as contract
from food_trends import app_mock, foodsafety
from food_trends import public_supply as ps
from food_trends.analytics_reader import SQLiteAnalyticsStore
from food_trends.analytics_service import FoodAnalytics
from food_trends.app_api import AppApi

from test_foodsafety import DUJJON_MATERIALS, DUJJON_PRODUCTS, FakeAPI

HOST = {'Host': '127.0.0.1:8020'}
REF = {'food_id': 'FOOD_X', 'canonical_name': '두쫀쿠', 'entity_kind': 'PRODUCT', 'aliases': ['두쫀쿠', '두바이쫀득쿠키']}


def dujjon_report():
    return foodsafety.build_report('두쫀쿠', ['두바이쫀득쿠키'], DUJJON_PRODUCTS, DUJJON_MATERIALS, fetched_at='2026-11-10T01:00:00Z')


class FakeAnalytics:
    def __init__(self, foods):
        self._foods = foods

    def foods(self, q=None, kind=None, sort='name'):
        return [dict(f) for f in self._foods]


class Records(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_keeps_supply_and_ingredients_in_api_shape(self):
        record = ps.record_from_report(REF, dujjon_report())
        self.assertEqual(record['counts'], {'products': 3, 'core_products': 3, 'derived_products': 0, 'with_raw_materials': 3})
        self.assertEqual((record['first_permitted_on'], record['latest_permitted_on']), ('2026-01-13', '2026-03-18'))
        self.assertEqual([m['month'] for m in record['monthly_permits']], ['2026-01', '2026-02', '2026-03'])
        self.assertEqual(record['recent_products'][0]['permitted_on'], '2026-03-18')
        estimated = {i['ingredient']: i['estimated'] for i in record['top_ingredients']}
        self.assertTrue(estimated['면류(카다이프 추정)'])
        self.assertFalse(estimated['카카오'])
        self.assertEqual(record['searched_names'], ['두쫀쿠', '두바이쫀득쿠키'])

    def test_market_summary_counts_makers_types_production_and_ingredient_pairs(self):
        def product(match, maker, food_type, raw=None, industry=None, ended=None):
            return {'match': match, 'maker': maker, 'food_type': food_type, 'raw_materials': raw, 'industry': industry,
                    'production_ended': ended}
        products = [product('core', '가제과', '과자', '설탕, 버터, 피스타치오', '과자류제조업', False),
                    product('core', '가제과', '과자', '설탕, 버터', None, True),
                    product('derived', '나식품', '빵류', '밀가루, 설탕', '즉석판매제조가공업'),
                    product('core', ' ', '', '정제수, 버터, 설탕', None, False),
                    product('unrelated', '다식품', '과자', '설탕')]                    # not counted: not this food
        report = {'products': products, 'top_ingredients_basis': 'all',
                  'source_totals': {'두쫀쿠': {foodsafety.SERVICE_PRODUCTS: 10, foodsafety.SERVICE_MATERIALS: 3}}}
        market = ps.market_summary(report)
        self.assertEqual(market['products'], 4)
        self.assertEqual(market['makers'], {'distinct': 3, 'top3_share': 1.0, 'hhi': 0.375,
                                            'top': [{'name': '가제과', 'products': 2, 'share': 0.5},
                                                    {'name': '(업소명 미기재)', 'products': 1, 'share': 0.25},
                                                    {'name': '나식품', 'products': 1, 'share': 0.25}]})
        self.assertEqual([(t['name'], t['products']) for t in market['food_types']], [('과자', 2), ('(유형 미기재)', 1), ('빵류', 1)])
        self.assertEqual([(t['name'], t['products']) for t in market['industries']], [('과자류제조업', 1), ('즉석판매제조가공업', 1)])
        self.assertEqual(market['production'], {'active': 2, 'ended': 1, 'unknown': 1})   # 미기재는 생산 중으로 치지 않음
        self.assertEqual((market['ingredient_basis'], market['ingredient_products']), ('all', 4))
        self.assertEqual(market['ingredient_pairs'][0], {'a': '버터', 'b': '설탕', 'products': 3, 'share': 0.75})
        self.assertNotIn('정제수', {p['a'] for p in market['ingredient_pairs']} | {p['b'] for p in market['ingredient_pairs']})
        self.assertEqual([(i['name'], i['products']) for i in market['main_ingredients']], [('설탕', 2), ('밀가루', 1), ('버터', 1)])
        self.assertEqual(market['source_totals'], [{'name': '두쫀쿠', 'products_in_source': 10, 'materials_in_source': 3}])
        self.assertTrue(market['truncated'])                                      # 제공자 총건수 10 > 받은 5행
        core = ps.market_summary(dict(report, top_ingredients_basis='core', source_totals=None))
        self.assertEqual((core['ingredient_basis'], core['ingredient_products'], core['truncated'], core['source_totals']),
                         ('core', 3, None, []))
        self.assertIsNone(ps.market_summary({'products': products[4:]}))         # 관련 제품이 없으면 요약하지 않음

    def test_production_flag_and_new_i1250_fields(self):
        self.assertEqual([foodsafety.production_ended(v) for v in ('예', 'Y', 'yes', '아니오', '아니요', 'N', '', None, '모름')],
                         [True, True, True, False, False, False, None, None, None])
        row = dict(DUJJON_PRODUCTS[0], PRODUCTION='아니오', INDUTY_CD_NM='과자류제조업', LCNS_NO='20200280351',
                   POG_DAYCNT='제조일로부터 30일', LAST_UPDT_DTM='2026-01-14 10:00:00')
        report = foodsafety.build_report('두쫀쿠', [], [row], [], fetched_at='2026-11-10T01:00:00Z',
                                         source_totals={'두쫀쿠': {foodsafety.SERVICE_PRODUCTS: 1, foodsafety.SERVICE_MATERIALS: 0}})
        kept = report['products'][0]
        self.assertEqual((kept['license_no'], kept['industry'], kept['production_ended'], kept['shelf_life']),
                         ('20200280351', '과자류제조업', False, '제조일로부터 30일'))
        record = ps.record_from_report(REF, report)
        self.assertEqual((record['record_version'], record['market']['production'], record['market']['truncated']),
                         (2, {'active': 1, 'ended': 0, 'unknown': 0}, False))
        old = ps.record_from_report(REF, dujjon_report())                        # 필드 보관 전 응답: 모두 unknown
        self.assertEqual(old['market']['production'], {'active': 0, 'ended': 0, 'unknown': 3})
        self.assertIsNone(old['market']['truncated'])

    def test_file_store_round_trip_and_rejects_bad_ids_and_stale_files(self):
        store = ps.FilePublicSupply(self.tmp.name)
        self.assertIsNone(store.get('FOOD_X'))
        store.put(ps.record_from_report(REF, dujjon_report()))
        self.assertEqual(store.get('FOOD_X')['counts']['products'], 3)
        for bad in ('../etc', 'a/b', '', 'x' * 129):
            with self.assertRaises(ValueError):
                store.get(bad)
        path = Path(self.tmp.name) / 'FOOD_X.json'
        self.assertTrue(store.get('FOOD_X')['recent_products'][0]['report_no'])   # 제품 식별자(품목보고번호)
        path.write_text('{broken', encoding='utf-8')
        with self.assertRaises(ps.RecordUnreadable):           # 깨진 파일은 '미수집'이 아니라 오류
            store.get('FOOD_X')
        path.write_text(json.dumps({'record_version': 99, 'food_id': 'FOOD_X'}), encoding='utf-8')
        with self.assertRaises(ps.RecordUnreadable):           # 다른 버전 기록은 읽지 않음
            store.get('FOOD_X')
        path.write_text(json.dumps({'record_version': 1, 'food_id': 'FOOD_Y'}), encoding='utf-8')
        with self.assertRaises(ps.RecordUnreadable):           # 다른 음식의 기록을 이 음식으로 보여주지 않음
            store.get('FOOD_X')

    def test_not_collected_differs_from_zero(self):
        empty = ps.api_data(REF, None)
        self.assertEqual((empty['state'], empty['counts'], empty['fetched_at']), ('NOT_COLLECTED', None, None))
        zero = ps.api_data(REF, ps.record_from_report(REF, foodsafety.build_report('두쫀쿠', [], [], [], fetched_at='2026-11-10T01:00:00Z')))
        self.assertEqual((zero['state'], zero['counts']['products']), ('AVAILABLE', 0))


class Sync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keys = {'I1250': 'k1', 'C002': 'k2'}

    def tearDown(self):
        self.tmp.cleanup()

    def test_sync_uses_approved_names_and_aliases_per_food_id(self):
        api = FakeAPI({('I1250', '두쫀쿠'): DUJJON_PRODUCTS, ('I1250', '두바이쫀득쿠키'): DUJJON_PRODUCTS,
                       ('C002', '두쫀쿠'): DUJJON_MATERIALS})
        foods = [REF, {'food_id': 'FOOD_Y', 'canonical_name': '마라탕', 'entity_kind': 'DISH', 'aliases': ['마라탕']}]
        store = ps.FilePublicSupply(Path(self.tmp.name) / 'by_food')
        results = ps.sync(FakeAnalytics(foods), store, client=foodsafety.FoodSafetyClient(self.keys, fetch_json=api),
                          cache_dir=Path(self.tmp.name) / 'cache')
        self.assertEqual([(r['food_id'], r['ok'], r['products']) for r in results], [('FOOD_X', True, 3), ('FOOD_Y', True, 0)])
        searched = sorted({(s, n) for s, n, _, _ in api.calls})
        self.assertEqual(searched, [('C002', '두바이쫀득쿠키'), ('C002', '두쫀쿠'), ('C002', '마라탕'),
                                    ('I1250', '두바이쫀득쿠키'), ('I1250', '두쫀쿠'), ('I1250', '마라탕')])
        self.assertEqual(store.get('FOOD_X')['counts']['products'], 3)   # 별칭 두 개로 찾은 같은 제품은 한 번만
        self.assertEqual(store.get('FOOD_Y')['counts']['products'], 0)

    def test_daily_refresh_covers_every_food_within_the_budget_and_keeps_only_counts(self):
        from datetime import datetime, timedelta, timezone
        api = FakeAPI({('I1250', '두쫀쿠'): DUJJON_PRODUCTS, ('C002', '두쫀쿠'): DUJJON_MATERIALS})
        foods = [dict(REF, aliases=['두쫀쿠']), {'food_id': 'FOOD_Y', 'canonical_name': '마라탕', 'entity_kind': 'DISH', 'aliases': ['마라탕']},
                 {'food_id': 'FOOD_Z', 'canonical_name': '약과', 'entity_kind': 'PRODUCT', 'aliases': ['약과']}]
        store, ledger = ps.FilePublicSupply(Path(self.tmp.name) / 'by_food'), Path(self.tmp.name) / 'daily.json'
        client = foodsafety.FoodSafetyClient(self.keys, fetch_json=api)
        # build_report stamps fetched_at with the wall clock, so 'now' is the real time (a fixed date passed only on that day);
        # freshness and the ledger both use the Korean day
        now = datetime.now(timezone.utc)
        kst_day = (now + timedelta(hours=9)).date().isoformat()
        report = ps.daily_refresh(FakeAnalytics(foods), store, ledger, client=client, now=now, daily_limit=5,
                                  cache_dir=Path(self.tmp.name) / 'cache')
        self.assertEqual((len(report['refreshed']), len(report['skipped_for_budget']), report['requests']), (2, 1, 4))
        self.assertEqual(json.loads(ledger.read_text(encoding='utf-8')), {'day': kst_day, 'requests': 4})   # no response kept
        again = ps.daily_refresh(FakeAnalytics(foods), store, ledger, client=client, now=now, daily_limit=5,
                                 cache_dir=Path(self.tmp.name) / 'cache')
        self.assertEqual((again['refreshed'], again['requests']), ([], 0))                 # fetched today + budget nearly spent
        self.assertEqual(len(api.calls), 4)
        nxt = ps.daily_refresh(FakeAnalytics(foods), store, ledger, client=client, now=now + timedelta(days=1), daily_limit=5,
                               cache_dir=Path(self.tmp.name) / 'cache')
        self.assertEqual(len(nxt['refreshed']), 2)                                         # next day: oldest records first
        from unittest.mock import patch
        with patch.object(foodsafety, 'load_keys', return_value={'I1250': '', 'C002': ''}):   # never the real .env
            self.assertIsNone(ps.daily_refresh(FakeAnalytics(foods), store, ledger, now=now))  # no key: nothing at all

    def test_freshness_follows_the_korean_day_the_run_is_stamped_with(self):
        """A run between KST 00:00 and 09:00 must not treat records fetched the previous KST day (same UTC date) as fresh."""
        from datetime import datetime, timezone
        api = FakeAPI({('I1250', '두쫀쿠'): DUJJON_PRODUCTS, ('C002', '두쫀쿠'): DUJJON_MATERIALS})
        foods = [dict(REF, aliases=['두쫀쿠'])]
        store, ledger = ps.FilePublicSupply(Path(self.tmp.name) / 'by_food'), Path(self.tmp.name) / 'daily.json'
        client = foodsafety.FoodSafetyClient(self.keys, fetch_json=api)
        store.put(dict(ps.record_from_report(foods[0], foodsafety.build_report('두쫀쿠', [], [], [], fetched_at='2026-12-02T01:20:00Z'))))
        early_kst = datetime(2026, 12, 2, 16, 0, tzinfo=timezone.utc)   # 2026-12-03 01:00 KST, same UTC date as the record
        report = ps.daily_refresh(FakeAnalytics(foods), store, ledger, client=client, now=early_kst, daily_limit=10,
                                  cache_dir=Path(self.tmp.name) / 'cache')
        self.assertEqual((report['day'], report['refreshed']), ('2026-12-03', ['FOOD_X']))
        same_kst_day = datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc)  # 2026-12-02 12:00 KST: fetched that KST day -> fresh
        store.put(dict(ps.record_from_report(foods[0], foodsafety.build_report('두쫀쿠', [], [], [], fetched_at='2026-12-02T01:20:00Z'))))
        again = ps.daily_refresh(FakeAnalytics(foods), store, Path(self.tmp.name) / 'daily2.json', client=client, now=same_kst_day,
                                 daily_limit=10, cache_dir=Path(self.tmp.name) / 'cache')
        self.assertEqual(again['refreshed'], [])

    def test_one_failing_food_does_not_stop_the_rest(self):
        def flaky(url, timeout):
            if '%EB%A7%88%EB%9D%BC%ED%83%95' in url:       # 마라탕
                return {'RESULT': {'CODE': 'INFO-100', 'MSG': '인증키가 유효하지 않습니다.'}}
            return FakeAPI({('I1250', '두쫀쿠'): DUJJON_PRODUCTS})(url, timeout)
        foods = [{'food_id': 'FOOD_Y', 'canonical_name': '마라탕', 'entity_kind': 'DISH', 'aliases': []}, dict(REF, aliases=[])]
        store = ps.FilePublicSupply(Path(self.tmp.name) / 'by_food')
        results = ps.sync(FakeAnalytics(foods), store, client=foodsafety.FoodSafetyClient(self.keys, fetch_json=flaky),
                          cache_dir=Path(self.tmp.name) / 'cache')
        self.assertEqual([r['ok'] for r in results], [False, True])
        self.assertNotIn('k1', results[0]['error'])
        self.assertIsNone(store.get('FOOD_Y'))
        self.assertIsNotNone(store.get('FOOD_X'))

    def test_food_filter(self):
        foods = [REF, {'food_id': 'FOOD_Y', 'canonical_name': '마라탕', 'entity_kind': 'DISH', 'aliases': []}]
        self.assertEqual([f['food_id'] for f in ps.approved_foods(FakeAnalytics(foods), ['FOOD_Y'])], ['FOOD_Y'])


class AppApiPublicSupply(unittest.TestCase):
    """실제 B8 계층(FoodAnalytics + SQLite 저장소)에 파일 기록을 붙였을 때의 응답."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        storage = app_mock.cached_dataset(cls.temp.name)
        cls.records = ps.FilePublicSupply(Path(cls.temp.name) / 'by_food')
        ref = {'food_id': 'FOOD_MOCK_DUJJONKU', 'canonical_name': '[MOCK] 두쫀쿠', 'entity_kind': 'PRODUCT'}
        cls.records.put(ps.record_from_report(ref, dujjon_report()))
        analytics = FoodAnalytics(SQLiteAnalyticsStore(storage), clock=lambda: app_mock.MOCK_NOW, origin='mock')
        cls.api = AppApi(analytics, public_supply=cls.records)
        cls.bare = AppApi(analytics)                                  # 기록 저장소 없이 띄운 서버
        cls.doc = contract.openapi()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def get(self, api, food_id):
        path = '/api/v1/foods/%s/public-supply' % food_id
        status, body, _ = api.handle('GET', path, HOST)
        _, operation = contract.operation_for(self.doc, path)
        schema = contract.response_schema(self.doc, operation, str(status)) if str(status) in operation['responses'] \
            else {'$ref': '#/components/schemas/ErrorResponse'}
        self.assertEqual(contract.check(self.doc, body, schema), [])
        return status, body

    def test_available_record_follows_the_contract(self):
        status, body = self.get(self.api, 'FOOD_MOCK_DUJJONKU')
        data = body['data']
        self.assertEqual((status, data['state'], data['provider']['origin']), (200, 'AVAILABLE', 'live_api'))
        self.assertEqual(data['food']['food_id'], 'FOOD_MOCK_DUJJONKU')
        self.assertEqual(data['counts']['products'], 3)

    def test_merged_id_reads_the_target_food_record(self):
        status, body = self.get(self.api, 'FOOD_MOCK_DUBAI_COOKIE')
        self.assertEqual((status, body['data']['food']['food_id'], body['data']['state']), (200, 'FOOD_MOCK_DUJJONKU', 'AVAILABLE'))

    def test_not_collected_and_no_store(self):
        self.assertEqual(self.get(self.api, 'FOOD_MOCK_MALATANG')[1]['data']['state'], 'NOT_COLLECTED')
        self.assertEqual(self.get(self.bare, 'FOOD_MOCK_DUJJONKU')[1]['data']['state'], 'NOT_COLLECTED')

    def test_errors(self):
        self.assertEqual(self.get(self.api, 'FOOD_UNKNOWN')[0], 404)
        status, body, _ = self.api.handle('GET', '/api/v1/foods/FOOD_MOCK_DUJJONKU/public-supply?x=1', HOST)
        self.assertEqual((status, body['error']['code']), (400, 'INVALID_PARAMETER'))
        status, _, _ = self.api.handle('POST', '/api/v1/foods/FOOD_MOCK_DUJJONKU/public-supply', HOST)
        self.assertEqual(status, 405)

    def test_unreadable_record_is_503_not_not_collected(self):
        path = Path(self.temp.name) / 'by_food' / 'FOOD_MOCK_YAKGWA.json'
        path.write_text('{broken', encoding='utf-8')
        try:
            status, body = self.get(self.api, 'FOOD_MOCK_YAKGWA')
            self.assertEqual((status, body['error']['code'], body['error']['details'][0]['reason']),
                             (503, 'DATA_UNAVAILABLE', 'public_supply_record_unreadable'))
        finally:
            path.unlink()

    def test_legacy_record_without_report_no_answers_null(self):
        ref = {'food_id': 'FOOD_X', 'canonical_name': '두쫀쿠', 'entity_kind': 'PRODUCT'}
        record = ps.record_from_report(ref, dujjon_report())
        for product in record['recent_products']:
            del product['report_no']
        data = ps.api_data(ref, record)
        self.assertTrue(all(p['report_no'] is None for p in data['recent_products']))
        self.assertEqual(contract.check(self.doc, data, {'$ref': '#/components/schemas/PublicSupply'}), [])

    def test_existing_food_detail_is_unchanged(self):
        status, body, _ = self.api.handle('GET', '/api/v1/foods/FOOD_MOCK_DUJJONKU', HOST)
        self.assertEqual(status, 200)
        self.assertNotIn('public_supply', body['data'])               # 상세 응답에는 필드를 추가하지 않음


if __name__ == '__main__':
    unittest.main()
