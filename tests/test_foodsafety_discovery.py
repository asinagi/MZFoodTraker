"""Food names in newly reported products (food_trends.foodsafety_discovery), offline with a fake I1250 feed."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from food_trends import foodsafety_discovery as fd

NOW = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


def row(no, name, maker, permitted='20261130', kind='과자'):
    return {'PRDLST_REPORT_NO': no, 'PRDLST_NM': name, 'BSSH_NM': maker, 'PRMS_DT': permitted, 'PRDLST_DCNM': kind}


class Feed:
    def __init__(self, rows):
        self.rows, self.urls = rows, []

    def __call__(self, url, timeout):
        self.urls.append(url)
        start, end = (int(x) for x in url.split('/I1250/json/')[1].split('/')[:2])
        page = self.rows[start - 1:end]
        if not self.rows:
            return {'I1250': {'total_count': '0', 'RESULT': {'CODE': 'INFO-200'}}}
        return {'I1250': {'total_count': str(len(self.rows)), 'RESULT': {'CODE': 'INFO-000'}, 'row': page}}


ROWS = [row('1', '흑임자 두쫀쿠(냉동) 6개입', '파파브레드'), row('2', '피스타치오 두쫀쿠 120g', '가나식품'),
        row('3', '말차 두쫀쿠', '다라제과'), row('4', '두쫀쿠 대용량', '라마베이커리'),
        row('5', '소금빵', '마바식품'), row('6', '버터 소금빵', '사아제과'), row('7', '소금빵 10입', '자차베이커리'),
        row('8', '머랭롤 바닐라', '카타푸드'),
        row('9', '옛날 소금빵', '파하제과', permitted='20250101'),                    # an old product whose record changed
        row('10', '꽁치통조림', '수산'), row('11', '향료 베이스', '향료사', kind='혼합제제')]


class Analyse(unittest.TestCase):
    def test_names_from_several_makers_are_listed_known_names_are_not(self):
        report = fd.analyse(ROWS, known={'두쫀쿠': 'F_DJ'}, candidates={'머랭롤': 'NEEDS_REVIEW'}, now=NOW)
        names = {n['name']: n for n in report['names']}
        self.assertIn('소금빵', names)
        self.assertEqual((names['소금빵']['reports'], names['소금빵']['makers']), (3, 3))   # the 2025 permit is not new
        self.assertNotIn('두쫀쿠', names)                     # already a food
        self.assertNotIn('머랭롤', names)                     # only one maker
        self.assertEqual(report['candidate_reports'], {'머랭롤': 1})   # evidence for a candidate found elsewhere
        self.assertEqual(report['new_reports'], 9)            # the old permit and the additive are not new products
        self.assertIn('판매량·유행 지표가 아닙니다', report['note'])

    def test_maker_names_units_and_packaging_are_not_food_names(self):
        self.assertEqual(fd.name_tokens('흑임자 두쫀쿠(냉동) 6개입', '파파브레드'), ['두쫀쿠', '흑임자'])
        self.assertEqual(fd.name_tokens('파파 소금빵', '파파브레드'), ['소금빵'])
        self.assertEqual(fd.name_tokens('냉동 소금빵 10입', 'X'), ['소금빵'])
        self.assertEqual(fd.name_tokens('꽁치통조림', '수산'), [])


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = Path(self.tmp.name) / 'daily.json'

    def test_one_incremental_query_within_the_shared_budget(self):
        feed = Feed(ROWS)
        report = fd.run({'I1250': 'k'}, {}, {}, self.ledger, now=NOW, fetch_json=feed)
        self.assertEqual(report['requests'], 1)
        self.assertIn('CHNG_DT=20261130', feed.urls[0])                    # changed since yesterday (KST)
        self.assertEqual(json.loads(self.ledger.read_text(encoding='utf-8')), {'day': '2026-12-01', 'requests': 1})

    def test_paging_and_the_budget_stop_requests(self):
        many = [row(str(i), '소금빵 %d' % i, '제조사%d' % (i % 5)) for i in range(2500)]
        self.ledger.write_text(json.dumps({'day': '2026-12-01', 'requests': 48}), encoding='utf-8')
        feed = Feed(many)
        report = fd.run({'I1250': 'k'}, {}, {}, self.ledger, now=NOW, daily_limit=50, fetch_json=feed)
        self.assertEqual((report['requests'], len(feed.urls)), (2, 2))         # only what the day's budget leaves
        self.assertEqual(json.loads(self.ledger.read_text(encoding='utf-8'))['requests'], 50)
        self.assertEqual(fd.run({'I1250': 'k'}, {}, {}, self.ledger, now=NOW, daily_limit=50, fetch_json=feed)['skipped'], 'daily_budget')
        self.assertEqual(len(feed.urls), 2)

    def test_no_key_means_no_request(self):
        self.assertIsNone(fd.run({'I1250': ''}, {}, {}, self.ledger, now=NOW))


if __name__ == '__main__':
    unittest.main()
