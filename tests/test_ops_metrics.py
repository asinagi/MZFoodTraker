"""OPS-METRICS-1: the daily metrics arithmetic and the evidence report, without a database (a fake cursor answers the queries)."""
import json
import tempfile
import unittest
from pathlib import Path

from deploy.vm import daily_metrics, metrics_report

ROOT = Path(__file__).resolve().parents[1]


class FakeCursor:
    def __init__(self, answers):
        self.answers = answers

    def rows(self, sql, **_):
        for name, query in daily_metrics.QUERIES.items():
            if sql == query:
                return self.answers.get(name, [])
        raise AssertionError('unexpected query')


ANSWERS = {
    'requests': [{'d': '2026-12-02', 'src': 'instagram_graph', 'k': 'SUCCEEDED', 'n': 98}, {'d': '2026-12-02', 'src': 'instagram_graph', 'k': 'FAILED', 'n': 2}],
    'rss_requests': [{'d': '2026-12-02', 'src': 'google_trends_rss', 'k': 'SUCCEEDED', 'n': 48}],
    'jobs': [{'d': '2026-12-02', 'src': 'instagram_graph', 'k': 'SUCCEEDED', 'n': 6}, {'d': '2026-12-02', 'src': 'instagram_graph', 'k': 'LIMITED', 'n': 3},
             {'d': '2026-12-02', 'src': 'instagram_graph', 'k': 'FAILED', 'n': 1}],
    'raw': [{'d': '2026-12-02', 'src': 'instagram_graph', 'returned': 1000, 'accepted': 990, 'runs': 10}],
    'rss_raw': [{'d': '2026-12-02', 'returned': 480, 'new_items': 60, 'food': 3, 'review': 5, 'runs': 48}],
    'cleaning': [{'d': '2026-12-02', 'src': 'instagram_graph', 'returned': 1000, 'staged': 990, 'rejected': 10, 'runs': 10}],
    'quality': [{'d': '2026-12-02', 'k': 'PASS', 'n': 900}, {'d': '2026-12-02', 'k': 'WARN', 'n': 90}],
    'occurrences': [{'d': '2026-12-02', 'src': 'instagram_graph', 'occ': 990, 'distinct_in_runs': 990}],
    'new_items': [{'d': '2026-12-02', 'src': 'instagram_graph', 'n': 99}],
    'candidates': [{'d': '2026-12-02', 'src': 'instagram_cotag', 'k': 'NEEDS_REVIEW', 'n': 4}],
    'reviews': [{'d': '2026-12-02', 'src': 'candidate', 'k': 'RESOLVED', 'n': 1}, {'d': '2026-12-02', 'src': 'candidate', 'k': 'REJECTED', 'n': 2}],
    'mentions': [{'d': '2026-12-02', 'src': 'instagram_graph', 'k': 'EXACT_ALIAS_HASHTAG', 'n': 40}],
    'aliases': [{'d': '2026-12-02', 'k': 'ACTIVE', 'n': 3, 'normalized': 1}],
    'observations': [{'d': '2026-12-02', 'food': '두쫀쿠', 'src': 'instagram_graph', 'n': 2, 'total': 60}],
}


class DailyMetricsTests(unittest.TestCase):
    def test_derived_numbers_are_arithmetic_over_measured_ones(self):
        days = daily_metrics.collect(FakeCursor(ANSWERS))
        d = days['2026-12-02']
        self.assertEqual(d['provider_requests']['instagram_graph'], {'SUCCEEDED': 98, 'FAILED': 2})
        self.assertEqual(d['jobs']['instagram_graph']['derived_success_rate'], 0.9)  # (6 SUCCEEDED + 3 LIMITED) / 10
        self.assertEqual(d['dedup']['instagram_graph']['derived_duplicates'], 891)    # 990 occurrences - 99 new unique
        self.assertEqual(d['dedup']['instagram_graph']['derived_duplicate_rate'], 0.9)
        self.assertEqual(d['raw']['google_trends_rss']['provider_returned'], 480)
        self.assertEqual(d['cleaning']['instagram_graph'], {'provider_returned': 1000, 'db_staged': 990, 'db_rejected': 10, 'runs': 10})
        self.assertEqual(d['linking']['aliases_normalized'], 1)
        self.assertEqual(d['observations']['두쫀쿠']['instagram_graph'], {'rows': 2, 'count_total': 60})

    def test_every_day_is_a_korean_calendar_day_and_nothing_writes(self):
        for name, sql in daily_metrics.QUERIES.items():
            self.assertTrue(sql.lstrip().upper().startswith('SELECT'), name)
            self.assertIn("AT TIME ZONE 'Asia/Seoul'", sql, name)
            for word in ('INSERT', 'UPDATE', 'DELETE', 'MERGE', 'DROP', 'ALTER', 'TRUNCATE'):
                self.assertNotIn(word + ' ', sql.upper(), name)

    def test_ledgers_but_not_secret_files_are_read(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp) / 'run'
            run.mkdir()
            (run / 'foodsafety-daily.json').write_text('{"day": "2026-12-02", "requests": 4}', encoding='utf-8')
            (run / 'production-approval.json').write_text('{"schema": "MZ_APP"}', encoding='utf-8')
            (run / 'registry.json').write_text('[]', encoding='utf-8')
            out = daily_metrics.files_snapshot(temp)
            self.assertEqual(out['ledgers'], {'foodsafety-daily': {'day': '2026-12-02', 'requests': 4}})


class ReportTests(unittest.TestCase):
    def test_report_labels_measured_and_derived_numbers(self):
        data = {'generated_at': '2026-12-02T14:55:00+00:00', 'timezone': 'Asia/Seoul', 'definitions': daily_metrics.DEFINITIONS,
                'days': daily_metrics.collect(FakeCursor(ANSWERS)),
                'db_snapshot': {'rows_total': 70000, 'schema_bytes': 120 * 1048576, 'tables_rows': {'QUALITY_RESULTS': 40000}, 'segment_bytes': {}},
                'files_snapshot': {'ledgers': {}, 'foodsafety_records': 5}}
        text = metrics_report.report(data, since='2026-12-01')
        for label in ('[실측·원천]', '[실측·DB]', '[계산]'):
            self.assertIn(label, text)
        self.assertIn('| Instagram Graph API | 100 | 98 (98.0%) | 1000 | 990 | 99 | 891 (90.0%) |', text)
        self.assertIn('추정치는 쓰지 않습니다', text)
        self.assertIn('| 2026-12-02 | 두쫀쿠 | instagram_graph | 2 | 60 |', text)


class ScriptsTests(unittest.TestCase):
    def test_metrics_and_backup_scripts_read_only_and_one_scn(self):
        metrics = (ROOT / 'deploy' / 'vm' / 'metrics.sh').read_text(encoding='utf-8')
        self.assertIn('daily_metrics.py', metrics)
        self.assertNotIn('\r', metrics)
        backup = (ROOT / 'deploy' / 'vm' / 'backup.sh').read_text(encoding='utf-8')
        self.assertIn('flashback_scn=$SCN', backup)
        self.assertIn('--as-of-scn $SCN', backup)
        self.assertNotIn('flashback_time', backup)


if __name__ == '__main__':
    unittest.main()
