"""NAVER news/blog/cafe search as an on-demand candidate check (food_trends.naver_search); a fake opener stands in for NAVER."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

from food_trends.config import NaverConfig
from food_trends.naver_search import NaverSearchCheck, NaverSearchError


class FakeOpener:
    def __init__(self, status=200):
        self.urls, self.status = [], status

    def open(self, request, timeout=None):
        self.urls.append(request.full_url)
        if self.status != 200:
            raise HTTPError(request.full_url, self.status, 'x', {}, io.BytesIO(b'{}'))
        kind = request.full_url.split('/search/v1/')[1].split('?')[0]
        item = {'title': '<b>머랭롤</b> 인기 &amp; 품절', 'link': 'https://example.com/a', 'pubDate' if kind == 'news' else 'postdate': '20261201'}
        if kind == 'blog':
            item['bloggername'] = '블로거'
        if kind == 'cafearticle':
            item = {'title': '<b>머랭롤</b> 후기', 'link': 'https://cafe.example/a', 'cafename': '디저트 카페'}
        body = json.dumps({'total': {'news': 1234, 'blog': 5678, 'cafearticle': 91}[kind], 'items': [item] * 5}).encode()
        return io.BytesIO(body)


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = NaverConfig(client_id='synthetic', client_secret='synthetic', enabled=True)

    def checker(self, opener, limit=6):
        return NaverSearchCheck(self.config, Path(self.tmp.name) / 'ledger.json', daily_limit=limit, opener=opener, clock=lambda: 1_800_000_000)

    def test_totals_and_first_results_are_shown_as_given_and_nothing_is_kept(self):
        opener = FakeOpener()
        out = self.checker(opener).check('머랭롤')
        self.assertEqual((out['results']['news']['total'], out['results']['blog']['total'], out['stored']), (1234, 5678, False))
        self.assertEqual(out['results']['news']['items'][0]['title'], '머랭롤 인기 & 품절')     # only the match markup removed
        self.assertEqual(len(out['results']['blog']['items']), 3)
        self.assertEqual(len(opener.urls), 3)
        cafe = out['results']['cafearticle']
        self.assertEqual((cafe['total'], cafe['items'][0]['source'], cafe['items'][0]['date']), (91, '디저트 카페', None))  # cafe has no date field
        self.assertIn('where=article', cafe['search_url'])
        files = list(Path(self.tmp.name).iterdir())
        self.assertEqual(set(json.loads(files[0].read_text(encoding='utf-8'))), {'day', 'count'})   # no result kept

    def test_budget_and_errors_stop_requests(self):
        opener = FakeOpener()
        checker = self.checker(opener, limit=5)
        checker.check('머랭롤')
        with self.assertRaises(NaverSearchError) as spent:
            checker.check('모찌')
        self.assertEqual((spent.exception.kind, len(opener.urls)), ('budget', 3))
        with self.assertRaises(NaverSearchError) as denied:
            self.checker(FakeOpener(401), limit=10).check('모찌')
        self.assertEqual(denied.exception.kind, 'authentication')
        bare = NaverSearchCheck(NaverConfig(client_id='', client_secret='', enabled=True), Path(self.tmp.name) / 'b.json', opener=opener)
        with self.assertRaises(NaverSearchError) as missing:
            bare.check('모찌')
        self.assertEqual(missing.exception.kind, 'not_configured')


if __name__ == '__main__':
    unittest.main()
