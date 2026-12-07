"""Google 트렌드 Explore 수동 CSV 가져오기: 파서, 기록, 파일 저장소, 관리 API, 앱 API (오프라인, Google에 요청하지 않음)."""
import json
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from food_trends import app_contract as contract
from food_trends import app_mock
from food_trends import trends_explore as tx
from food_trends.analytics_reader import SQLiteAnalyticsStore
from food_trends.analytics_service import FoodAnalytics
from food_trends.api import make_server
from food_trends.app_api import AppApi
from food_trends.service import CollectionService
from food_trends.storage import Storage

NOW = datetime(2026, 12, 7, 3, tzinfo=timezone.utc)
HOST = {'Host': '127.0.0.1:8020'}
TOKEN = 'T' * 40
# Explore 화면(한국어·영어)에서 내려받는 파일 모양. 값은 시험용으로 지어낸 숫자다.
WEEKLY_KO = '﻿카테고리: 모든 카테고리\n\n주,탕후루: (대한민국),약과: (대한민국)\n2025-12-07,57,12\n2025-12-14,<1,\n2025-12-21,100,9\n'
WEEKLY_EN = 'Category: All categories\r\n\r\nWeek,tanghulu: (South Korea)\r\n2026-11-29,40\r\n2026-11-22,61\r\n'
GEO = 'Category: All categories\n\nRegion,탕후루: (12/7/25 - 12/7/26)\nSeoul,100\nGyeonggi,85\nJeju,<1\nUlsan,\n'
QUERIES = ('Category: All categories\n\nTOP\n탕후루 만들기,100\n탕후루 - 가게,<1\n탕후루 만들기,40\n\n'
           'RISING\n두바이 탕후루,Breakout\n탕후루 가게,"+1,250%"\n')
TOPICS = 'Category: All categories\n\nTOP\nTanghulu - Food,100\nCandied fruit - Topic,23\n\nRISING\nTanghulu - Food,+90%\n'


# 계획 시험용 음식 5개(지어낸 ID). 두쫀쿠에는 의미 별칭과 띄어쓰기 변형이 함께 있다.
PLAN_FOODS = [
    {'food_id': 'FOOD_DUJJONKU', 'canonical_name': '두쫀쿠', 'aliases': ['두쫀쿠', '두바이쫀득쿠키', '두바이 쫀득쿠키']},
    {'food_id': 'FOOD_BUTTERTTEOK', 'canonical_name': '버터떡', 'aliases': ['버터떡']},
    {'food_id': 'FOOD_YAKGWA', 'canonical_name': '약과', 'aliases': ['약과']},
    {'food_id': 'FOOD_TANGHULU', 'canonical_name': '탕후루', 'aliases': ['탕후루']},
    {'food_id': 'FOOD_PIZZASEOLGI', 'canonical_name': '피자설기', 'aliases': ['피자설기']},
]


def series_csv(terms, start, days, step, values):
    """An Explore time-series export: header 'Week'/'Day', one column per term; values(i, column) gives the cell."""
    head = ('주' if step == 7 else '일') + ',' + ','.join('%s: (대한민국)' % t for t in terms)
    lines = ['카테고리: 모든 카테고리', '', head]
    for i in range(days // step + 1):
        lines.append((start + timedelta(days=i * step)).isoformat() + ',' + ','.join(values(i, c) for c in range(len(terms))))
    return '\ufeff' + '\n'.join(lines) + '\n'


def row_of(rows, plan_id):
    return next(r for r in rows if r['plan_id'] == plan_id)


def record(text=WEEKLY_KO, **kw):
    args = dict(file_name='multiTimeline.csv', retrieved_on='2026-12-07', geo='KR', period_label='지난 12개월', now=NOW)
    args.update(kw)
    return tx.build_record(text, **args)


class Parser(unittest.TestCase):
    def test_time_series_keeps_file_values_and_its_own_scale(self):
        data = record()['data']
        self.assertEqual((data['resolution'], data['start'], data['end'], data['point_count']), ('week', '2025-12-07', '2025-12-21', 3))
        self.assertEqual([(s['term'], s['header_label']) for s in data['series']], [('탕후루', '대한민국'), ('약과', '대한민국')])
        tang, yak = data['series']
        self.assertEqual([(p['value'], p['value_text']) for p in tang['points']], [(57, '57'), (None, '<1'), (100, '100')])
        self.assertEqual([(p['value'], p['value_text']) for p in yak['points']], [(12, '12'), (None, None), (9, '9')])  # blank = no data
        self.assertEqual(data['max_value_in_file'], 100)

    def test_english_export_with_crlf_is_sorted_by_date(self):
        rec = record(WEEKLY_EN)
        self.assertEqual(rec['query']['terms'], ['tanghulu'])
        self.assertEqual([p['at'] for p in rec['data']['series'][0]['points']], ['2026-11-22', '2026-11-29'])
        self.assertEqual(rec['data']['max_value_in_file'], 61)  # the file's own peak; never rescaled to 100
        self.assertEqual(rec['query']['category'], 'All categories')

    def test_monthly_and_hourly_resolutions(self):
        month = record('Month,두쫀쿠\n2026-01,3\n2026-02,100\n', retrieved_on='2026-03-01')['data']
        self.assertEqual((month['resolution'], month['start'], month['end']), ('month', '2026-01-01', '2026-02-01'))
        hour = record('Time,두쫀쿠\n2026-12-06T10,40\n2026-12-06T11,100\n')['data']
        self.assertEqual([p['at'] for p in hour['series'][0]['points']], ['2026-12-06T10:00', '2026-12-06T11:00'])

    def test_region_file(self):
        rec = record(GEO, file_name='geoMap.csv')
        self.assertEqual((rec['kind'], rec['normalization']), ('GEO', 'RELATIVE_0_100_TOP_REGION_IN_FILE'))
        self.assertEqual(rec['query']['terms'], ['탕후루'])
        values = {r['region']: (r['values'][0]['value'], r['values'][0]['value_text']) for r in rec['data']['regions']}
        self.assertEqual(values, {'Seoul': (100, '100'), 'Gyeonggi': (85, '85'), 'Jeju': (None, '<1'), 'Ulsan': (None, None)})

    def test_related_queries_keep_rank_and_growth_text(self):
        rec = record(QUERIES, file_name='relatedQueries.csv')
        self.assertEqual((rec['kind'], rec['normalization']), ('RELATED_QUERIES', 'TOP_RELATIVE_0_100_RISING_GROWTH_TEXT'))
        rows = [(i['section'], i['rank'], i['label'], i['value'], i['value_text'], i['breakout'], i['topic_type'])
                for i in rec['data']['related']]
        self.assertEqual(rows, [('TOP', 1, '탕후루 만들기', 100, '100', False, None),
                                ('TOP', 2, '탕후루 - 가게', None, '<1', False, None),   # a query with " - " stays a query
                                ('RISING', 1, '두바이 탕후루', None, 'Breakout', True, None),
                                ('RISING', 2, '탕후루 가게', None, '+1,250%', False, None)])  # growth is text, not a number

    def test_related_topics(self):
        rec = record(TOPICS, file_name='relatedEntities.csv')
        self.assertEqual(rec['kind'], 'RELATED_TOPICS')
        self.assertEqual([(i['label'], i['topic_type']) for i in rec['data']['related']][:2],
                         [('Tanghulu - Food', 'Food'), ('Candied fruit - Topic', 'Topic')])
        self.assertEqual(record(TOPICS, file_name='upload.csv')['kind'], 'RELATED_TOPICS')  # no hint: "label - type" rows

    def test_rejections(self):
        cases = {
            '': 'empty', 'a\x00b': 'binary', 'foo,bar\n1,2\n': 'unknown_format', 'Week,a\n2025-12-07,1\n2025-12-07,2\n': 'duplicate_point',
            'Week,a,b\n2025-12-07,1\n': 'ragged_row', 'Week,a\nnot-a-date,1\n': 'invalid_date', 'Week,a,a\n2025-12-07,1,2\n': 'invalid_header',
            'Week,a,b,c,d,e,f\n2025-12-07,1,2,3,4,5,6\n': 'invalid_header', 'TOP\nx,abc\n': 'invalid_value', 'Week,a\n': 'no_data',
            'Week,a\n' + '2025-12-07,1\n' * 50000: 'too_large', 'Region,a\nSeoul,1\nSeoul,2\n': 'duplicate_region',
        }
        for text, reason in cases.items():
            with self.subTest(reason=reason, text=text[:30]):
                with self.assertRaises(tx.ImportRejected) as caught:
                    tx.parse_csv(text)
                self.assertEqual(caught.exception.reason, reason)


class Record(unittest.TestCase):
    def test_query_facts_and_normalisation_are_recorded(self):
        rec = record(food_ids=['FOOD_A', 'FOOD_A', 'FOOD_B'], note='  한국 웹 검색  ', search_property='youtube')
        self.assertRegex(rec['import_id'], r'^GTX_[0-9a-f]{32}$')
        self.assertEqual(rec['query'], {'terms': ['탕후루', '약과'], 'geo': 'KR', 'period_label': '지난 12개월', 'category': '모든 카테고리',
                                        'search_property': 'youtube', 'retrieved_on': '2026-12-07', 'plan_id': None})
        self.assertEqual(rec['file']['normalized_name'], 'GT_manual_KR_TS_20261207.csv')
        self.assertEqual((rec['kind'], rec['normalization'], rec['origin']), ('TIME_SERIES', 'RELATIVE_0_100_MAX_POINT_IN_FILE', 'manual_csv'))
        self.assertEqual((rec['food_ids'], rec['note'], rec['imported_at']), (['FOOD_A', 'FOOD_B'], '한국 웹 검색', '2026-12-07T03:00:00Z'))

    def test_metadata_rejections(self):
        cases = [({'retrieved_on': '2026-12-08'}, 'invalid_retrieved_on'), ({'retrieved_on': '12/07/2026'}, 'invalid_retrieved_on'),
                 ({'retrieved_on': '2025-12-20'}, 'retrieved_before_data'), ({'geo': 'Korea'}, 'invalid_geo'),
                 ({'period_label': ' '}, 'invalid_period'), ({'search_property': 'video'}, 'invalid_property'),
                 ({'food_ids': ['A', 'B', 'C', 'D', 'E', 'F']}, 'invalid_food'), ({'food_ids': ['../x']}, 'invalid_food')]
        for extra, reason in cases:
            with self.subTest(reason=reason, extra=extra):
                with self.assertRaises(tx.ImportRejected) as caught:
                    record(**extra)
                self.assertEqual(caught.exception.reason, reason)
        self.assertEqual(record(geo='kr-11')['query']['geo'], 'KR-11')
        self.assertEqual(record(geo='worldwide')['query']['geo'], 'WORLDWIDE')

    def test_retrieved_on_is_a_kst_day(self):
        # 2026-12-07 16:00 UTC is 2026-12-08 01:00 KST: a same-day download (KST) is not a future date
        late = datetime(2026, 12, 7, 16, tzinfo=timezone.utc)
        self.assertEqual(record(retrieved_on='2026-12-08', now=late)['query']['retrieved_on'], '2026-12-08')
        with self.assertRaises(tx.ImportRejected) as caught:
            record(retrieved_on='2026-12-09', now=late)
        self.assertEqual(caught.exception.reason, 'invalid_retrieved_on')
        # 2026-12-07 14:59 UTC is still 2026-12-07 23:59 KST
        with self.assertRaises(tx.ImportRejected):
            record(retrieved_on='2026-12-08', now=datetime(2026, 12, 7, 14, 59, tzinfo=timezone.utc))

    def test_same_file_hashes_the_same_whatever_the_line_endings(self):
        crlf = record(WEEKLY_EN)['file']['sha256']
        self.assertEqual(record(WEEKLY_EN.replace('\r\n', '\n'))['file']['sha256'], crlf)
        self.assertEqual(record('﻿' + WEEKLY_EN)['file']['sha256'], crlf)


class Store(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = tx.FileTrendsExploreStore(Path(self.temp.name) / 'explore')

    def tearDown(self):
        self.temp.cleanup()

    def test_round_trip_duplicate_and_delete(self):
        self.assertEqual((self.store.all(), self.store.broken()), ([], 0))
        older = self.store.put(record(WEEKLY_EN, retrieved_on='2026-12-01', food_ids=['FOOD_C']))
        newer = self.store.put(record(food_ids=['FOOD_C', 'FOOD_D']))
        self.assertEqual([r['import_id'] for r in self.store.all()], [newer['import_id'], older['import_id']])
        self.assertEqual(len(self.store.for_food(['FOOD_D'])), 1)
        self.assertEqual(self.store.for_food(['FOOD_X']), [])
        with self.assertRaises(tx.ImportRejected) as caught:
            self.store.put(record(WEEKLY_EN, retrieved_on='2026-12-01', food_ids=['FOOD_C']))
        self.assertEqual(caught.exception.reason, 'duplicate')
        self.store.put(record(WEEKLY_EN, retrieved_on='2026-12-02'))  # the same file retrieved on another day is its own import
        self.assertTrue(self.store.delete(older['import_id']))
        self.assertFalse(self.store.delete(older['import_id']))
        self.assertEqual(len(self.store.all()), 2)

    def test_bad_ids_and_unreadable_files(self):
        for bad in ('../GTX_' + '0' * 32, 'GTX_' + 'g' * 32, '', 'GTX_' + '0' * 31):
            with self.assertRaises(ValueError):
                self.store.delete(bad)
        self.store.put(record())
        (self.store.directory / ('GTX_' + 'a' * 32 + '.json')).write_text('{not json', encoding='utf-8')
        other = record(WEEKLY_EN)
        (self.store.directory / ('GTX_' + 'b' * 32 + '.json')).write_text(json.dumps(other), encoding='utf-8')  # id != file name
        self.assertEqual((len(self.store.all()), self.store.broken()), (1, 2))

    def test_imports_are_never_joined(self):
        a, b = self.store.put(record(food_ids=['FOOD_C'])), self.store.put(record(WEEKLY_EN, food_ids=['FOOD_C']))
        items = [tx.api_item(r) for r in self.store.for_food(['FOOD_C'])]
        self.assertEqual(sorted(i['import_id'] for i in items), sorted([a['import_id'], b['import_id']]))
        self.assertEqual(sorted(i['time_series']['max_value_in_file'] for i in items), [61, 100])  # each keeps its own scale
        self.assertTrue(all('imported_by' not in i and 'file' not in i for i in items))


class Plan(unittest.TestCase):
    def test_one_term_per_food_with_its_aliases(self):
        self.assertEqual(tx.term_for(PLAN_FOODS[0]), '두쫀쿠 + 두바이쫀득쿠키')  # the spacing variant is the same search
        self.assertEqual(tx.term_for({'canonical_name': '약과', 'aliases': ['a', 'b', 'c', 'd', 'x+y', 'p,q']}), '약과 + a + b + c')

    def test_explore_url_has_the_query_filled_in(self):
        url = tx.explore_url(['두쫀쿠 + 두바이쫀득쿠키', '약과'], '12m')
        parts = urlsplit(url)
        self.assertEqual((parts.scheme, parts.netloc, parts.path), ('https', 'trends.google.com', '/trends/explore'))
        self.assertEqual(parse_qs(parts.query), {'date': ['today 12-m'], 'geo': ['KR'], 'q': ['두쫀쿠 + 두바이쫀득쿠키,약과'], 'hl': ['ko']})
        self.assertIn('%2B', url)  # '+' is Explore's OR, so it must not reach Google as a space
        self.assertEqual({p: parse_qs(urlsplit(tx.explore_url(['약과'], p)).query)['date'][0] for p in tx.PLAN_PERIODS},
                         {'30d': 'today 1-m', '90d': 'today 3-m', '12m': 'today 12-m', '5y': 'today 5-y'})

    def test_rows_cover_every_food_and_period(self):
        rows = tx.build_plan(PLAN_FOODS)
        self.assertEqual(len(rows), 2 + 5 * 4)
        self.assertEqual(len({r['plan_id'] for r in rows}), len(rows))
        group = row_of(rows, 'group1-12m')
        self.assertEqual((group['kind'], len(group['terms']), group['accepts'], group['recommended']),
                         ('GROUP', 5, ['TIME_SERIES', 'GEO'], ['TIME_SERIES']))
        solo = row_of(rows, 'solo-dujjonku-12m')
        self.assertEqual((solo['terms'], solo['food_ids'], solo['period_label']), (['두쫀쿠 + 두바이쫀득쿠키'], ['FOOD_DUJJONKU'], '지난 12개월'))
        self.assertEqual(solo['accepts'], ['TIME_SERIES', 'GEO', 'RELATED_QUERIES', 'RELATED_TOPICS'])
        self.assertEqual(solo['file_names']['RELATED_TOPICS'], 'GT_solo-dujjonku-12m_KR_RT_<조회일>.csv')
        self.assertEqual(row_of(rows, 'solo-dujjonku-30d')['accepts'], ['TIME_SERIES'])
        self.assertFalse(any(r['done'] or r['imported'] for r in rows))
        self.assertFalse(any(r['kind'] == 'LOW_VOLUME' for r in rows))  # only after a group file shows who is pressed down
        six = tx.build_plan(PLAN_FOODS + [{'food_id': 'FOOD_X', 'canonical_name': '마라탕', 'aliases': []}])
        self.assertEqual(sorted(len(r['terms']) for r in six if r['kind'] == 'GROUP'), [3, 3, 3, 3])  # nobody is left alone
        self.assertEqual([r['kind'] for r in tx.build_plan(PLAN_FOODS[:1])], ['SOLO'] * 4)

    def test_low_volume_foods_get_their_own_comparison(self):
        group = row_of(tx.build_plan(PLAN_FOODS), 'group1-12m')
        pressed = {'약과', '피자설기'}
        text = series_csv(group['terms'], date(2025, 12, 7), 364, 7,
                          lambda i, c: ('<1' if i % 2 else '1') if group['foods'][c] in pressed else str(40 + (i * 7 + c) % 60))
        rec = tx.build_record(text, file_name='multiTimeline.csv', retrieved_on='2026-12-07', geo='', period_label='', now=NOW, plan=group)
        flags = {t['term']: t['low_resolution'] for t in rec['data']['quality']['terms']}
        self.assertEqual({t for t, low in flags.items() if low}, pressed)
        self.assertEqual(len(rec['data']['quality']['warnings']), 2)
        self.assertEqual(rec['data']['series'][2]['points'][1]['value_text'], '<1')  # values stay as the file has them
        rows = tx.build_plan(PLAN_FOODS, [rec])
        low = row_of(rows, 'low1-12m')
        self.assertEqual((low['kind'], sorted(low['foods']), low['accepts']), ('LOW_VOLUME', sorted(pressed), ['TIME_SERIES']))
        self.assertTrue(row_of(rows, 'group1-12m')['done'])
        self.assertEqual(sorted(row_of(rows, 'group1-12m')['imported']['TIME_SERIES']['low_resolution_terms']), sorted(pressed))

    def test_planned_file_must_match_its_row(self):
        rows = tx.build_plan(PLAN_FOODS)
        solo30, solo12, group = row_of(rows, 'solo-tanghulu-30d'), row_of(rows, 'solo-tanghulu-12m'), row_of(rows, 'group1-12m')
        daily = series_csv(['탕후루'], date(2026, 11, 7), 29, 1, lambda i, c: str(30 + i))
        weekly = series_csv(['탕후루'], date(2025, 12, 7), 364, 7, lambda i, c: str(30 + i))

        def rejected(text, plan, file_name='multiTimeline.csv'):
            with self.assertRaises(tx.ImportRejected) as caught:
                tx.build_record(text, file_name=file_name, retrieved_on='2026-12-07', geo='', period_label='', now=NOW, plan=plan)
            return caught.exception.reason

        rec = tx.build_record(daily, file_name='multiTimeline (3).csv', retrieved_on='2026-12-07', geo='', period_label='', now=NOW,
                              plan=solo30, encoding='utf-8')
        self.assertEqual((rec['query']['plan_id'], rec['query']['period_label'], rec['query']['geo'], rec['food_ids']),
                         ('solo-tanghulu-30d', '지난 30일', 'KR', ['FOOD_TANGHULU']))
        self.assertEqual((rec['file']['name'], rec['file']['normalized_name'], rec['file']['encoding']),
                         ('multiTimeline (3).csv', 'GT_solo-tanghulu-30d_KR_TS_20261207.csv', 'utf-8'))
        self.assertEqual((rec['record_version'], rec['data']['resolution']), (1, 'day'))  # the trend scorer's reader is unchanged
        self.assertEqual(rejected(weekly, solo30), 'period_mismatch')  # a 12-month file on the 30-day row
        self.assertEqual(rejected(daily, solo12), 'period_mismatch')
        self.assertEqual(rejected(series_csv(['약과'], date(2025, 12, 7), 364, 7, lambda i, c: '5'), solo12), 'term_mismatch')
        self.assertEqual(rejected(weekly, group), 'term_mismatch')  # one term where five were planned
        self.assertEqual(rejected(QUERIES, group, 'relatedQueries.csv'), 'kind_not_planned')
        self.assertEqual(rejected(daily.replace('탕후루', '\ufffd\ufffd'), solo30), 'encoding')
        related = tx.build_record(QUERIES, file_name='relatedQueries.csv', retrieved_on='2026-12-07', geo='', period_label='', now=NOW,
                                  plan=solo12)
        self.assertEqual((related['kind'], related['query']['terms'], related['data']['quality']), ('RELATED_QUERIES', ['탕후루'], None))
        for name, kind in (('GT_solo-tanghulu-12m_KR_RT_20261207.csv', 'RELATED_TOPICS'), ('GT_solo-tanghulu-12m_KR_RQ_20261207.csv', 'RELATED_QUERIES')):
            renamed = tx.build_record(TOPICS, file_name=name, retrieved_on='2026-12-07', geo='', period_label='', now=NOW, plan=solo12)
            self.assertEqual(renamed['kind'], kind)  # the recommended names keep queries and topics apart
        spaced = series_csv(['탕 후루'], date(2025, 12, 7), 364, 7, lambda i, c: str(30 + i))  # spacing differs only
        self.assertEqual(tx.build_record(spaced, file_name='m.csv', retrieved_on='2026-12-07', geo='', period_label='', now=NOW,
                                         plan=solo12)['query']['plan_id'], 'solo-tanghulu-12m')

    def test_store_refuses_a_second_file_for_the_same_row_and_day(self):
        with tempfile.TemporaryDirectory() as temp:
            store = tx.FileTrendsExploreStore(Path(temp))
            row = row_of(tx.build_plan(PLAN_FOODS), 'solo-tanghulu-12m')
            make = lambda v, day='2026-12-07': tx.build_record(series_csv(['탕후루'], date(2025, 12, 7), 364, 7, lambda i, c: str(v + i % 3)),
                                                               file_name='m.csv', retrieved_on=day, geo='', period_label='', now=NOW, plan=row)
            store.put(make(10))
            with self.assertRaises(tx.ImportRejected) as caught:
                store.put(make(20))
            self.assertEqual(caught.exception.reason, 'already_imported')
            store.put(make(20, '2026-12-08') if False else tx.build_record(QUERIES, file_name='relatedQueries.csv', retrieved_on='2026-12-07',
                                                                            geo='', period_label='', now=NOW, plan=row))
            done = row_of(tx.build_plan(PLAN_FOODS, store.all()), 'solo-tanghulu-12m')
            self.assertEqual(sorted(done['imported']), ['RELATED_QUERIES', 'TIME_SERIES'])
            self.assertFalse(done['done'])  # regions and related topics are still to come

    def test_quality_counts_floor_values_per_term(self):
        q = record()['data']['quality']['terms']
        self.assertEqual([(t['term'], t['points'], t['zero'], t['below_one'], t['missing'], t['peak'], t['low_resolution']) for t in q],
                         [('탕후루', 3, 0, 1, 0, 100, False), ('약과', 3, 0, 0, 1, 12, False)])
        geo = record(GEO, file_name='geoMap.csv')['data']['quality']['terms'][0]
        self.assertEqual((geo['points'], geo['below_one'], geo['missing'], geo['low_resolution']), (4, 1, 1, False))
        item = tx.api_item(record())
        self.assertEqual(item['quality']['terms'][0]['term'], '탕후루')
        self.assertIsNone(tx.api_item(record(QUERIES, file_name='relatedQueries.csv'))['quality'])


class StubFoods:
    """Only what the import routes ask: is this an approved, active food, and which foods and aliases are approved?"""

    def foods(self):
        return [{'food_id': f['food_id'], 'canonical_name': f['canonical_name'], 'status': 'ACTIVE',
                 'approved_aliases': [{'surface_form': a, 'scope': 'food:ko'} for a in f['aliases']]} for f in PLAN_FOODS] + [
            {'food_id': 'FOOD_GONE', 'canonical_name': '사라진 음식', 'status': 'MERGED', 'approved_aliases': []}]

    def food(self, food_id):
        if food_id == 'FOOD_GONE':
            return {'food_id': food_id, 'status': 'MERGED'}
        if food_id.startswith('FOOD_'):
            return {'food_id': food_id, 'status': 'ACTIVE'}
        raise KeyError(food_id)


class AdminRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        service = CollectionService(Storage.create(Path(cls.temp.name) / 'admin.sqlite3'), fetcher=lambda _: ('', 200))
        cls.store = tx.FileTrendsExploreStore(Path(cls.temp.name) / 'explore')
        cls.server = make_server(service, port=0, foods=StubFoods(), admin_token=TOKEN, trends_explore=cls.store)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = 'http://127.0.0.1:%d' % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def call(self, path, body=None, token=TOKEN):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['X-MZ-Admin-Token'] = token
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        request = Request(self.base + path, data=data, headers=headers, method='GET' if body is None else 'POST')
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def test_import_list_and_delete(self):
        upload = {'csv_text': WEEKLY_KO, 'file_name': 'multiTimeline.csv', 'retrieved_on': '2026-12-01', 'geo': 'KR',
                  'period_label': '지난 12개월', 'search_property': 'web', 'food_ids': ['FOOD_TANGHULU'], 'note': None}
        self.assertEqual(self.call('/api/trends-explore/import', upload, token=None)[0], 401)
        self.assertEqual(self.call('/api/trends-explore/import', upload, token='W' * 40)[0], 401)
        status, raw = self.call('/api/trends-explore/import', dict(upload, food_ids=['FOOD_GONE']))
        self.assertEqual((status, json.loads(raw)['reason']), (400, 'unknown_food'))
        status, raw = self.call('/api/trends-explore/import', dict(upload, csv_text='foo,bar\n1,2\n'))
        self.assertEqual((status, json.loads(raw)['reason']), (400, 'unknown_format'))
        status, raw = self.call('/api/trends-explore/import', upload)
        self.assertEqual(status, 200, raw)
        imported = json.loads(raw)['imported']
        self.assertEqual((imported['kind'], imported['rows'], imported['food_ids']), ('TIME_SERIES', 3, ['FOOD_TANGHULU']))
        self.assertEqual(self.call('/api/trends-explore/import', upload)[0], 409)
        status, raw = self.call('/api/trends-explore')
        listed = json.loads(raw)
        self.assertEqual((status, [i['import_id'] for i in listed['items']], listed['unreadable_files']), (200, [imported['import_id']], 0))
        self.assertNotIn('data', listed['items'][0])  # the list carries no data points
        self.assertEqual(self.call('/api/trends-explore/delete', {'import_id': '../etc'})[0], 400)
        self.assertEqual(self.call('/api/trends-explore/delete', {'import_id': imported['import_id']})[0], 200)
        self.assertEqual(self.call('/api/trends-explore/delete', {'import_id': imported['import_id']})[0], 404)

    def test_plan_and_planned_import(self):
        status, raw = self.call('/api/trends-explore/plan')
        plan = json.loads(raw)
        self.assertEqual((status, plan['total'], plan['done']), (200, 22, 0))
        self.assertNotIn('FOOD_GONE', {f for r in plan['rows'] for f in r['food_ids']})
        row = row_of(plan['rows'], 'solo-tanghulu-90d')
        text = series_csv(['탕후루'], date(2026, 9, 8), 89, 1, lambda i, c: str(10 + i % 50))
        upload = {'csv_text': text, 'file_name': 'multiTimeline.csv', 'retrieved_on': '2026-12-06', 'plan_id': row['plan_id'], 'encoding': 'utf-8'}
        self.assertEqual(self.call('/api/trends-explore/import', upload, token=None)[0], 401)
        status, raw = self.call('/api/trends-explore/import', dict(upload, plan_id='solo-nope-90d'))
        self.assertEqual((status, json.loads(raw)['reason']), (400, 'unknown_plan'))
        status, raw = self.call('/api/trends-explore/import', dict(upload, plan_id='solo-tanghulu-30d'))
        self.assertEqual((status, json.loads(raw)['reason']), (400, 'period_mismatch'))
        status, raw = self.call('/api/trends-explore/import', dict(upload, csv_text=text.replace('탕후루', '\ufffd')))
        self.assertEqual((status, json.loads(raw)['reason']), (400, 'encoding'))
        status, raw = self.call('/api/trends-explore/import', dict(upload, csv_text=None))
        self.assertEqual((status, json.loads(raw)['reason']), (400, 'empty'))
        status, raw = self.call('/api/trends-explore/import', upload)
        self.assertEqual(status, 200, raw)
        imported = json.loads(raw)['imported']
        self.assertEqual((imported['query']['plan_id'], imported['file']['normalized_name'], imported['food_ids'], imported['warnings']),
                         ('solo-tanghulu-90d', 'GT_solo-tanghulu-90d_KR_TS_20261206.csv', ['FOOD_TANGHULU'], []))
        self.assertEqual(json.loads(self.call('/api/trends-explore/import', upload)[1])['reason'], 'duplicate')
        again = dict(upload, csv_text=text.replace(',10\n', ',11\n', 1))
        status, raw = self.call('/api/trends-explore/import', again)
        self.assertEqual((status, json.loads(raw)['reason']), (409, 'already_imported'))
        plan = json.loads(self.call('/api/trends-explore/plan')[1])
        self.assertEqual((plan['done'], row_of(plan['rows'], 'solo-tanghulu-90d')['imported']['TIME_SERIES']['retrieved_on']), (1, '2026-12-06'))
        self.assertEqual(self.call('/api/trends-explore/delete', {'import_id': imported['import_id']})[0], 200)

    def test_plan_is_local_only(self):
        request = Request(self.base + '/api/trends-explore/plan', headers={'Host': 'evil.example'})
        with self.assertRaises(HTTPError) as caught:
            urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 403)

    def test_admin_page_ships_the_import_panel(self):
        status, page = self.call('/')
        self.assertEqual(status, 200)
        self.assertIn(b'id="trends-explore"', page)
        self.assertIn(b'/trends_explore.js', page)
        status, script = self.call('/trends_explore.js')
        self.assertEqual(status, 200)
        self.assertIn(b'/api/trends-explore/import', script)
        self.assertIn(b'/api/trends-explore/plan', script)
        self.assertNotIn(b'https://', script)  # Explore links come from the plan API; the page itself calls no outside URL


class AppRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        storage = app_mock.cached_dataset(cls.temp.name)
        cls.store = tx.FileTrendsExploreStore(Path(cls.temp.name) / 'explore')
        cls.store.put(record(food_ids=['FOOD_MOCK_TANGHULU', 'FOOD_MOCK_YAKGWA']))
        cls.store.put(record(GEO, file_name='geoMap.csv', food_ids=['FOOD_MOCK_TANGHULU']))
        cls.store.put(record(QUERIES, file_name='relatedQueries.csv', food_ids=['FOOD_MOCK_DUJJONKU']))
        analytics = FoodAnalytics(SQLiteAnalyticsStore(storage), clock=lambda: app_mock.MOCK_NOW, origin='mock')
        cls.api = AppApi(analytics, trends_explore=cls.store)
        cls.bare = AppApi(analytics)
        cls.doc = contract.openapi()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def get(self, api, food_id):
        path = '/api/v1/foods/%s/trends-explore' % food_id
        status, body, _ = api.handle('GET', path, HOST)
        _, operation = contract.operation_for(self.doc, path)
        schema = contract.response_schema(self.doc, operation, str(status)) if str(status) in operation['responses'] \
            else {'$ref': '#/components/schemas/ErrorResponse'}
        self.assertEqual(contract.check(self.doc, body, schema), [])
        return status, body

    def test_each_import_stands_alone_and_follows_the_contract(self):
        status, body = self.get(self.api, 'FOOD_MOCK_TANGHULU')
        data = body['data']
        self.assertEqual((status, data['state'], data['total_imports'], data['provider']['origin']), (200, 'AVAILABLE', 2, 'manual_csv'))
        kinds = {i['kind']: i for i in data['items']}
        self.assertEqual(set(kinds), {'TIME_SERIES', 'GEO'})
        self.assertIsNone(kinds['GEO']['time_series'])
        self.assertEqual(kinds['TIME_SERIES']['related'], [])
        self.assertEqual(kinds['TIME_SERIES']['query']['retrieved_on'], '2026-12-07')

    def test_merged_id_reads_the_target_food(self):
        status, body = self.get(self.api, 'FOOD_MOCK_DUBAI_COOKIE')  # merged into 두쫀쿠
        self.assertEqual((status, body['data']['food']['food_id'], body['data']['items'][0]['kind']),
                         (200, 'FOOD_MOCK_DUJJONKU', 'RELATED_QUERIES'))

    def test_not_collected_and_unknown_food(self):
        status, body = self.get(self.api, 'FOOD_MOCK_MALATANG')
        self.assertEqual((status, body['data']['state'], body['data']['items']), (200, 'NOT_COLLECTED', []))
        self.assertEqual(self.get(self.bare, 'FOOD_MOCK_TANGHULU')[1]['data']['state'], 'NOT_COLLECTED')
        self.assertEqual(self.get(self.api, 'FOOD_NOPE')[0], 404)


if __name__ == '__main__':
    unittest.main()
