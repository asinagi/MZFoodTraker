"""deploy/vm/trends_explore_guide.py: the operator's helper uploads the CSVs the operator downloaded, row by row, to the real
admin import route. It opens the planned Explore link in the operator's browser and never requests anything from Google."""
import contextlib
import io
import os
import tempfile
import threading
import time
import unittest
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from deploy.vm import trends_explore_guide as guide
from food_trends import trends_explore as tx
from food_trends.api import make_server
from food_trends.service import CollectionService
from food_trends.storage import Storage
from test_trends_explore import TOKEN, StubFoods, series_csv

SITE = 'https://mz.example.invalid'


class Pure(unittest.TestCase):
    def test_decode_follows_the_admin_page_order(self):
        text = 'Week,탕후루: (대한민국)\n2026-11-29,40\n'
        self.assertEqual(guide.decode(b'\xef\xbb\xbf' + text.encode('utf-8')), (text, 'utf-8'))      # Explore's BOM is dropped
        self.assertEqual(guide.decode(text.encode('euc-kr')), (text, 'euc-kr'))                     # re-saved by a spreadsheet app
        self.assertEqual(guide.decode(b'\xff\xfe' + text.encode('utf-16-le')), (text, 'utf-16le'))
        broken, encoding = guide.decode(b'Week,\xff\xfa\n')
        self.assertEqual(encoding, 'unknown')
        self.assertIn('�', broken)                                                              # the server refuses it as 'encoding'

    def test_only_new_or_changed_csv_files_count(self):
        before = {'a.csv': (10, 100.0), 'b.csv': (5, 100.0)}
        now = {'a.csv': (10, 100.0), 'b.csv': (7, 150.0), 'c.csv': (3, 160.0)}
        self.assertEqual(guide.new_files(before, now, clock=lambda: 160.2), ['b.csv'])               # c.csv was written 0.2 s ago
        self.assertEqual(guide.new_files(before, now, clock=lambda: 161.0), ['b.csv', 'c.csv'])
        self.assertEqual(guide.new_files(now, now, clock=lambda: 999.0), [])

    def test_missing_kinds_follow_the_recommended_files(self):
        row = {'accepts': ['TIME_SERIES', 'GEO'], 'recommended': ['TIME_SERIES'], 'imported': {'TIME_SERIES': None, 'GEO': None}}
        self.assertEqual(guide.missing_kinds(row), (['TIME_SERIES'], ['GEO']))
        row['imported']['TIME_SERIES'] = {'retrieved_on': '2026-12-07'}
        self.assertEqual(guide.missing_kinds(row), ([], ['GEO']))


class AgainstTheAdminRoutes(unittest.TestCase):
    """The helper against the real admin server; the opener stands in for the gateway (strips /admin, same-origin POST)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        service = CollectionService(Storage.create(root / 'admin.sqlite3'), fetcher=lambda _: ('', 200))
        self.store = tx.FileTrendsExploreStore(root / 'explore')
        self.server = make_server(service, port=0, foods=StubFoods(), admin_token=TOKEN, trends_explore=self.store)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = 'http://127.0.0.1:%d' % self.server.server_port
        self.downloads = root / 'Downloads'
        self.downloads.mkdir()
        self.env = root / 'app.env'
        self.env.write_text("MZ_ADMIN_USER='operator'\nMZ_ADMIN_PASSWORD='not-a-real-password'\n", encoding='utf-8')
        self.sent, self.opened = [], []

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def opener(self, request, timeout):
        parts = urlsplit(request.full_url)
        headers = dict(request.header_items())
        self.sent.append((request.get_method(), parts.netloc, parts.path, headers))
        assert parts.netloc == urlsplit(SITE).netloc and parts.path.startswith('/admin'), request.full_url
        forwarded = {k: v for k, v in headers.items() if k.lower() not in ('origin', 'authorization')}
        if request.data is not None:
            forwarded['Origin'] = self.base
        path = parts.path[len('/admin'):] or '/'
        return urlopen(Request(self.base + path + ('?' + parts.query if parts.query else ''), data=request.data, headers=forwarded,
                               method=request.get_method()), timeout=timeout)

    def run_guide(self, argv, answers, polls, on_open=None):
        answers, polls, out = list(answers), list(polls), io.StringIO()

        def open_url(url):
            self.opened.append(url)
            if on_open:
                on_open(url)
            return True
        with contextlib.redirect_stdout(out):
            code = guide.main(['--site', SITE, '--env', str(self.env), '--downloads', str(self.downloads)] + argv,
                              ask=lambda prompt: answers.pop(0), poll=lambda: polls.pop(0) if polls else '', opener=self.opener,
                              open_url=open_url, sleep=lambda s: None)
        return code, out.getvalue()

    def download(self, name, text, encoding='utf-8-sig'):
        path = self.downloads / name
        path.write_bytes(text.encode(encoding))
        old = time.time() - 5
        os.utime(path, (old, old))
        return path

    def test_a_row_opens_its_link_and_the_downloaded_files_go_to_that_row(self):
        good = series_csv(['탕후루'], date(2026, 9, 8), 89, 1, lambda i, c: str(10 + i % 50))
        wrong_period = series_csv(['탕후루'], date(2026, 11, 7), 29, 1, lambda i, c: str(5 + i % 7))
        self.download('multiTimeline.csv', good)                     # an older download: already there, never uploaded

        def user_downloads(url):
            self.download('multiTimeline (1).csv', good)
            self.download('multiTimeline (2).csv', wrong_period)
            (self.downloads / 'geoMap.csv.crdownload').write_text('in progress', encoding='utf-8')
        code, out = self.run_guide(['--rows', 'solo-tanghulu-90d'], answers=[''], polls=[None, ''], on_open=user_downloads)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.opened), 1)
        self.assertTrue(self.opened[0].startswith('https://trends.google.com/trends/explore?'))
        self.assertIn('date=today%203-m', self.opened[0])
        records = self.store.all()
        self.assertEqual([(r['query']['plan_id'], r['file']['name']) for r in records], [('solo-tanghulu-90d', 'multiTimeline (1).csv')])
        today = datetime.now(guide.KST).strftime('%Y%m%d')
        self.assertEqual(records[0]['file']['normalized_name'], 'GT_solo-tanghulu-90d_KR_TS_%s.csv' % today)
        self.assertIn('✓ multiTimeline (1).csv', out)
        self.assertIn('✗ multiTimeline (2).csv: 거절(period_mismatch)', out)
        self.assertIn('필수 파일 완료', out)
        self.assertEqual({netloc for _, netloc, _, _ in self.sent}, {urlsplit(SITE).netloc}, 'only the admin site is called')
        posts = [h for method, _, _, h in self.sent if method == 'POST']
        self.assertEqual(len(posts), 2)
        for headers in posts:
            self.assertEqual((headers['X-mz-admin-token'], headers['Origin']), (TOKEN, SITE))
            self.assertTrue(headers['Authorization'].startswith('Basic '))
        self.assertNotIn('not-a-real-password', out)

    def test_list_only_reads_and_skip_or_quit_upload_nothing(self):
        code, out = self.run_guide(['--list'], answers=[], polls=[])
        self.assertEqual(code, 0)
        self.assertIn('조회 계획 22행', out)
        self.assertEqual({method for method, *_ in self.sent}, {'GET'})
        self.sent.clear()
        code, out = self.run_guide([], answers=['s', 'q'], polls=[])
        self.assertEqual((code, self.opened, self.store.all()), (0, [], []))
        self.assertNotIn('POST', {method for method, *_ in self.sent})


if __name__ == '__main__':
    unittest.main()
