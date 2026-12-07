"""GT-PIPELINE-1: the Google Trends Explore pipeline (food_trends/gt_*) on the SQLite stand-in, with synthetic files only.

Covers the common model (states, hashes, normalization, quality), the ported widget parsers, the strict stitch (every
failure code; nothing filled), the store (dedup by content and by origin, withdrawal, readers), the adapter gate (policy,
switch, implementation, circuit, budget, robots.txt; never "connected" without permission), the job scheduler (plan,
enqueue, fulfil by CSV, run with a fake ACTIVE adapter, stop on 429), the analysis API, the admin routes and the app route.
No test opens a network connection.
"""
import io
import json
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from food_trends import gt_adapters, gt_api, gt_jobs, gt_model, gt_parsers, gt_stitch
from food_trends.gt_store import GtStore, food_names
from food_trends.target_db import SQLiteTarget
from food_trends.target_repository import TargetRepository
from food_trends.trends_explore import FileTrendsExploreStore, build_record

NOW = datetime(2026, 12, 7, 3, tzinfo=timezone.utc)
NL = chr(10)
TERM = '두쫀쿠 + 두바이쫀득쿠키'
NAMES = {'FOOD_A': ['두쫀쿠', '두바이쫀득쿠키'], 'FOOD_B': ['버터떡'], 'FOOD_C': ['약과']}
FOODS = [{'food_id': 'FOOD_A', 'canonical_name': '두쫀쿠', 'aliases': ['두바이쫀득쿠키'], 'entity_kind': 'PRODUCT'},
         {'food_id': 'FOOD_B', 'canonical_name': '버터떡', 'aliases': [], 'entity_kind': 'PRODUCT'},
         {'food_id': 'FOOD_C', 'canonical_name': '약과', 'aliases': [], 'entity_kind': 'DISH'}]
ROBOTS = (Path(__file__).parent / 'fixtures' / 'google_trends_robots.txt')


def weekly_csv(values, start=date(2025, 12, 7), terms=(TERM,), extra=None):
    head = 'Week,' + ','.join('%s: (South Korea)' % t for t in terms)
    rows = []
    for i, v in enumerate(values):
        cells = [str(v)] + [str(x[i]) for x in (extra or [])]
        rows.append((start + timedelta(days=7 * i)).isoformat() + ',' + ','.join(cells))
    return head + NL + NL.join(rows) + NL


def daily_csv(values, start, term=TERM):
    return 'Day,%s: (South Korea)' % term + NL + NL.join('%s,%s' % ((start + timedelta(days=i)).isoformat(), v) for i, v in enumerate(values)) + NL


def record(text, name='multiTimeline.csv', plan=None, foods=('FOOD_A',), retrieved_on='2026-12-06', label='지난 12개월', terms=None):
    rec = build_record(text, file_name=name, retrieved_on=retrieved_on, geo='KR', period_label=label, food_ids=list(foods), now=NOW)
    if plan:
        rec['query']['plan_id'] = plan
    if terms:
        rec['query']['terms'] = list(terms)
    return rec


SHAPE = [4, 5, 6, 9, 14, 22, 35, 52, 71, 88, 100, 93, 80, 66, 52, 41, 33, 27, 22, 19, 16, 14, 13, 12, 11, 10, 10, 9, 9, 9,
         10, 12, 16, 22, 30, 37, 41, 39, 34, 29, 25, 22, 20, 19, 18, 17, 17, 16, 16, 15, 15, 16, 14]


def records():
    """One-term 12-month weekly, one-term related queries, regions, and a 3-food comparison (all synthetic)."""
    related = NL.join(('TOP', '두바이쫀득쿠키 만들기,100', '버터떡,22', '', 'RISING', '흑임자 라떼,+120%', '두쫀쿠 키링,Breakout')) + NL
    geo = NL.join(('Region,%s: (25. 12. 7.~26. 12. 6.)' % TERM, '서울특별시,100', '경기도,86', '제주특별자치도,')) + NL
    b = ['<1' if i < 30 else max(1, (i - 28) * 2) for i in range(53)]
    c = [6 + i % 3 for i in range(53)]
    return [record(weekly_csv(SHAPE), plan='solo-a-12m'),
            record(related, name='relatedQueries.csv', plan='solo-a-90d', label='지난 90일', terms=[TERM]),
            record(geo, name='geoMap.csv', plan='solo-a-12m', terms=[TERM]),
            record(weekly_csv(SHAPE, terms=(TERM, '버터떡', '약과'), extra=[b, c]), plan='group-abc-12m', foods=('FOOD_A', 'FOOD_B', 'FOOD_C'))]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.db = SQLiteTarget(self.dir / 'target.sqlite3')
        TargetRepository(self.db).migrate()
        self.clock = lambda: NOW
        self.store = GtStore(self.db, self.clock, environ={})
        self.store.migrate()


class ModelTest(unittest.TestCase):
    def test_states_and_analysis_values(self):
        self.assertEqual([gt_model.state_of(v, t) for v, t in ((5, '5'), (0, '0'), (None, '<1'), (None, None))],
                         ['OBSERVED', 'ZERO', 'BELOW_ONE', 'NO_DATA'])
        self.assertEqual(gt_model.analysis_value({'state': 'BELOW_ONE', 'value': None}), 0.5)
        self.assertIsNone(gt_model.analysis_value({'state': 'NO_DATA', 'value': None}), 'an empty cell is never 0')

    def test_hash_ignores_who_and_when_but_not_values(self):
        a = gt_model.from_csv_record(records()[0], food_names=NAMES)
        rec = records()[0]
        rec['import_id'] = 'GTX_' + 'f' * 32
        b = gt_model.from_csv_record(rec, food_names=NAMES)
        self.assertEqual(a['payload_hash'], b['payload_hash'])
        self.assertEqual(a['normalization_group'], 'GTN_' + a['payload_hash'][:32])
        changed = record(weekly_csv([v if v != 100 else 99 for v in SHAPE[:-1]] + [100]), plan='solo-a-12m')
        self.assertNotEqual(gt_model.from_csv_record(changed, food_names=NAMES)['payload_hash'], a['payload_hash'])

    def test_period_partial_and_terms(self):
        batch = gt_model.from_csv_record(records()[0], food_names=NAMES)
        self.assertEqual((batch['period_code'], batch['resolution'], batch['normalization']), ('12m', 'WEEK', 'MAX_POINT_IN_REQUEST_100'))
        self.assertEqual([p['partial'] for p in batch['points']][-2:], [False, True], 'the week holding the collection day is partial')
        self.assertEqual(batch['term_foods'], [['FOOD_A']])
        self.assertEqual(gt_model.term_names('두쫀쿠 + 두바이쫀득쿠키'), {'두쫀쿠', '두바이쫀득쿠키'})

    def test_group_quality_marks_low_volume_terms(self):
        group = gt_model.from_csv_record(records()[3], food_names=NAMES)
        self.assertEqual(group['term_foods'], [['FOOD_A'], ['FOOD_B'], ['FOOD_C']])
        low = {q['term']: q['low_volume'] for q in group['quality']['terms']}
        self.assertEqual(low, {TERM: False, '버터떡': True, '약과': True})
        self.assertEqual(group['quality']['state'], 'LOW_VOLUME')

    def test_geo_and_related_normalizations(self):
        rel, geo = (gt_model.from_csv_record(r, food_names=NAMES) for r in records()[1:3])
        self.assertEqual(rel['normalization'], 'TOP_RELATIVE_100_RISING_GROWTH_TEXT')
        self.assertEqual([r['breakout'] for r in rel['related'] if r['section'] == 'RISING'], [False, True])
        self.assertEqual(geo['normalization'], 'TOP_REGION_100')
        self.assertEqual([r['state'] for r in geo['regions']], ['OBSERVED', 'OBSERVED', 'NO_DATA'])


def widget(rows, **kw):
    return ")]}'," + NL + json.dumps({'default': dict(rows, **kw)})


class ParserTest(unittest.TestCase):
    REQ = {'keywords': ['두쫀쿠', '버터떡'], 'geo': 'KR', 'gprop': '', 'period_code': '90d', 'collected_on': '2026-12-06', 'origin_ref': 'test-1'}

    def test_multiline_keeps_no_data_below_one_and_partial(self):
        t0 = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
        rows = [{'time': str(t0 + 86400 * i), 'value': [v, 3], 'formattedValue': [f, '3'], 'hasData': [h, True], **({'isPartial': True} if i == 4 else {})}
                for i, (v, f, h) in enumerate(((10, '10', True), (0, '<1', True), (0, '0', False), (0, '0', True), (100, '100', True)))]
        batch = gt_parsers.parse_multiline(gt_parsers.strip_xssi(widget({'timelineData': rows})), self.REQ, 'DIRECT_HTTP', 'test')
        first = [p for p in batch['points'] if p['term_no'] == 0]
        self.assertEqual([p['state'] for p in first], ['OBSERVED', 'BELOW_ONE', 'NO_DATA', 'ZERO', 'OBSERVED'])
        self.assertEqual([p['value'] for p in first], [10, None, None, 0, 100], 'hasData false is NO_DATA, never 0 (trendspyg wrote 0)')
        self.assertTrue(first[-1]['partial'])
        self.assertEqual(batch['resolution'], 'DAY')
        self.assertEqual(batch['source_schema_version'], gt_model.WIDGET_SCHEMA)

    def test_strip_xssi(self):
        self.assertEqual(gt_parsers.strip_xssi(")]}',\n{\"a\": 1}"), {'a': 1})
        with self.assertRaises(gt_model.BatchRejected):
            gt_parsers.strip_xssi('<html>sorry</html>')

    def test_geo_keeps_regions_without_data(self):
        rows = [{'geoCode': 'KR-11', 'geoName': '서울특별시', 'value': [100, 40], 'formattedValue': ['100', '40'], 'hasData': [True, True]},
                {'geoCode': 'KR-49', 'geoName': '제주특별자치도', 'value': [0, 0], 'formattedValue': ['', ''], 'hasData': [False, False]}]
        batch = gt_parsers.parse_comparedgeo(gt_parsers.strip_xssi(widget({'geoMapData': rows})), self.REQ, 'DIRECT_HTTP', 'test')
        self.assertEqual(len(batch['regions']), 4, 'a region without data is kept (trendspyg dropped it)')
        self.assertEqual(batch['normalization'], 'SHARE_ACROSS_TERMS_PER_REGION')

    def test_related_topics(self):
        ranked = [{'rankedKeyword': [{'topic': {'mid': '/m/1', 'title': '쿠키', 'type': '음식'}, 'value': 100, 'formattedValue': '100'}]},
                  {'rankedKeyword': [{'topic': {'mid': '/m/2', 'title': '피스타치오', 'type': '견과'}, 'value': 5000, 'formattedValue': 'Breakout'}]}]
        req = dict(self.REQ, keywords=['두쫀쿠'])
        batch = gt_parsers.parse_relatedsearches({'default': {'rankedList': ranked}}, req, 'DIRECT_HTTP', 'test', topics=True)
        self.assertEqual(batch['kind'], 'RELATED_TOPICS')
        self.assertEqual([(r['section'], r['label'], r['topic_mid'], r['breakout'], r['value']) for r in batch['related']],
                         [('TOP', '쿠키', '/m/1', False, 100), ('RISING', '피스타치오', '/m/2', True, None)])
        with self.assertRaises(gt_model.BatchRejected):
            gt_parsers.parse_relatedsearches({'default': {'rankedList': ranked}}, self.REQ, 'DIRECT_HTTP', 'test')


def chunk(batch_id, start, values):
    return {'batch_id': batch_id, 'points': {(start + timedelta(days=i)).isoformat(): {'value': v, 'state': gt_model.state_of(v, None if v is not None else '<1')}
                                             for i, v in enumerate(values)}}


def truth(n, start=date(2025, 1, 6)):
    return [20 + 15 * ((i // 7) % 5) + (i % 7 in (5, 6)) * 10 + (i % 11) for i in range(n)]


def windows(series, start, size=90, step=60):
    out, i = [], 0
    while True:
        part = series[i:i + size]
        top = max(part) or 1
        out.append(chunk('W%d' % i, start + timedelta(days=i), [round(100 * v / top) for v in part]))
        if i + size >= len(series):
            return out
        i += step


def weekly_reference(series, start):
    weeks = {}
    for w in range(len(series) // 7):
        weeks[(start + timedelta(days=7 * w)).isoformat()] = sum(series[7 * w:7 * w + 7]) / 7
    top = max(weeks.values())
    return {'batch_id': 'REF', 'points': {k: {'value': round(100 * v / top), 'state': 'OBSERVED'} for k, v in weeks.items()}}


class StitchTest(unittest.TestCase):
    START = date(2025, 1, 6)  # a Monday

    def test_success_matches_the_truth(self):
        series = truth(210)
        result = gt_stitch.stitch(windows(series, self.START), weekly_reference(series, self.START))
        self.assertEqual(result['status'], 'SUCCEEDED', result.get('reason'))
        est = [p['value'] for p in result['points']]
        scale = sum(est) / sum(series)
        wape = sum(abs(e - scale * t) for e, t in zip(est, series)) / sum(scale * t for t in series)
        self.assertLess(wape, 0.05)
        self.assertGreater(result['metrics']['calibration']['corr'], 0.9)

    def test_failures_are_reported_and_never_filled(self):
        series = truth(210)
        ref = weekly_reference(series, self.START)
        cases = {
            'NO_CHUNKS': ([], ref),
            'CHUNK_GAP': ([chunk('A', self.START, series[:90]), chunk('B', self.START + timedelta(days=100), series[100:190])], ref),
            'OVERLAP_TOO_SHORT': ([chunk('A', self.START, series[:90]), chunk('B', self.START + timedelta(days=85), series[85:175])], ref),
            'LOW_OVERLAP_SIGNAL': ([chunk('A', self.START, [0] * 60 + [None] * 30), chunk('B', self.START + timedelta(days=60), [None] * 30 + [5] * 60)], ref),
            'RATIO_UNSTABLE': ([chunk('A', self.START, series[:90]),
                                chunk('B', self.START + timedelta(days=60), [v * (3 if i % 2 else 1) for i, v in enumerate(series[60:150])])], ref),
            'NO_REFERENCE': (windows(series, self.START), None),
            'REFERENCE_SHORT': (windows(series, self.START), {'batch_id': 'R', 'points': dict(list(ref['points'].items())[:10])}),
            'REFERENCE_MISMATCH': (windows(series, self.START), {'batch_id': 'R', 'points': {k: {'value': 100 - v['value'] + 1, 'state': 'OBSERVED'}
                                                                                              for k, v in ref['points'].items()}}),
        }
        for code, (chunks, reference) in cases.items():
            with self.subTest(code=code):
                result = gt_stitch.stitch(chunks, reference)
                self.assertEqual((result['status'], result['reason']), ('FAILED', code))
                self.assertEqual(result['points'], [], 'a failed stitch returns no series at all')
                self.assertIn(code, gt_stitch.FAILURES)

    def test_no_calibration_window(self):
        series = truth(210)
        edges = {'batch_id': 'R', 'points': {(self.START - timedelta(days=7)).isoformat(): {'value': 50, 'state': 'OBSERVED'},
                                             (self.START + timedelta(days=210)).isoformat(): {'value': 50, 'state': 'OBSERVED'}}}
        result = gt_stitch.stitch(windows(series, self.START), edges)  # covers the range, but no complete week to calibrate on
        self.assertEqual(result['reason'], 'NO_CALIBRATION_WINDOW')

    def test_leading_zero_windows_are_zeros_not_ratios(self):
        series = [0] * 119 + truth(147)  # 38 complete weeks; the first 90-day window is all zero
        result = gt_stitch.stitch(windows(series, self.START), weekly_reference([max(v, 0.0001) for v in series], self.START))
        self.assertEqual(result['status'], 'SUCCEEDED', result.get('reason'))
        self.assertEqual(result['metrics']['zero_windows'], ['W0'])
        self.assertTrue(all(p['value'] == 0 for p in result['points'][:60]))

    def test_plan_chunks_cover_the_range_with_overlap(self):
        plan = [tuple(date.fromisoformat(x) for x in w) for w in gt_stitch.plan_chunks(date(2025, 1, 1), date(2025, 12, 31))]
        self.assertEqual(plan[0][0], date(2025, 1, 1))
        self.assertEqual(plan[-1][1], date(2025, 12, 31))
        for (a0, a1), (b0, b1) in zip(plan, plan[1:]):
            self.assertGreaterEqual((a1 - b0).days + 1, gt_stitch.OVERLAP_DAYS)
            self.assertEqual((b1 - b0).days + 1, gt_stitch.CHUNK_DAYS)


class StoreTest(Base):
    def test_migrate_is_idempotent_and_ready(self):
        self.assertTrue(self.store.ready())
        again = self.store.migrate()
        self.assertTrue(self.store.ready())
        self.assertEqual(self.store.schema_version(), 1, again)

    def test_load_dedups_by_origin_and_by_content(self):
        rec = records()[0]
        batch = gt_model.from_csv_record(rec, food_names=NAMES)
        first = self.store.load(batch)
        self.assertEqual(first['outcome'], 'NEW')
        self.assertEqual(self.store.load(batch)['outcome'], 'ALREADY_LOADED')
        other = dict(batch, origin_ref='GTX_' + 'e' * 32, acquisition_method='OFFICIAL_API')
        second = self.store.load(other)
        self.assertEqual((second['outcome'], second['batch_id']), ('DUPLICATE', first['batch_id']), 'same content from another method: one batch')
        counts = self.store.counts()
        self.assertEqual((counts['gt_batches'], counts['gt_loads'], counts['gt_points']), (1, 2, 53))

    def test_sync_csv_twice_and_withdraw(self):
        recs = records()
        first = self.store.sync_csv(recs, NAMES)
        self.assertEqual((first['NEW'], first['rejected']), (4, []))
        again = self.store.sync_csv(recs, NAMES)
        self.assertEqual((again['NEW'], again['ALREADY_LOADED']), (0, 4))
        self.assertEqual(self.store.sync_csv([], NAMES)['withdrawn'], 0, 'an empty folder withdraws nothing')
        gone = self.store.sync_csv(recs[1:], NAMES)
        self.assertEqual(gone['withdrawn'], 1)
        ids = {b['batch_id'] for b in self.store.batches('FOOD', 'FOOD_A')}
        self.assertEqual(len(ids), 3, 'the withdrawn batch is no longer read')

    def test_readers_follow_active_methods(self):
        self.store.sync_csv(records(), NAMES)
        self.assertEqual(len(self.store.batches('FOOD', 'FOOD_B')), 1)
        with mock.patch('food_trends.gt_store.active_methods', return_value=('OFFICIAL_API',)):
            self.assertEqual(GtStore(self.db, self.clock, environ={}).batches('FOOD', 'FOOD_A'), [])
        related = self.store.related(date(2026, 11, 1))
        self.assertIn('흑임자 라떼', {r['text'] for r in related})

    def test_stitch_runs_are_saved_once(self):
        series = truth(210)
        result = gt_stitch.stitch(windows(series, StitchTest.START), weekly_reference(series, StitchTest.START))
        sid, new = self.store.save_stitch('FOOD_A', TERM, 'KR', ['W0', 'W60', 'W120'], 'REF', result, ('2025-01-06', '2025-08-04'))
        sid2, new2 = self.store.save_stitch('FOOD_A', TERM, 'KR', ['W0', 'W60', 'W120'], 'REF', result, ('2025-01-06', '2025-08-04'))
        self.assertEqual((sid, new, new2), (sid2, True, False))
        run = self.store.stitches('FOOD_A')[0]
        self.assertEqual((run['status'], len(run['points'])), ('SUCCEEDED', 210))


class AdapterTest(Base):
    def test_robots_rules(self):
        text = ROBOTS.read_text(encoding='utf-8')
        self.assertFalse(gt_adapters.robots_allows(text, '/explore?q=x'))
        self.assertFalse(gt_adapters.robots_allows(text, '/trends/explore?q=x'))
        self.assertTrue(gt_adapters.robots_allows(text, '/trends/api/explore'), 'not listed: allowed by robots, still UNCLEAR by policy')
        self.assertTrue(gt_adapters.robots_allows('User-agent: *\nDisallow: /a\nAllow: /a/b', '/a/b/c'))
        self.assertFalse(gt_adapters.robots_allows('User-agent: *\nDisallow: /*.csv$', '/x/file.csv'))

    def test_classify_block_pages(self):
        self.assertEqual(gt_adapters.classify_response(429, ''), 'RATE_LIMITED')
        self.assertEqual(gt_adapters.classify_response(200, '<a href="https://www.google.com/sorry/index">'), 'CAPTCHA')
        self.assertEqual(gt_adapters.classify_response(403, ''), 'BLOCKED')
        self.assertEqual(gt_adapters.classify_response(200, 'https://accounts.google.com/signin'), 'AUTH_REQUIRED')
        self.assertEqual(gt_adapters.classify_response(200, '{}'), 'OK')

    def test_nothing_automated_is_authorized_by_default_even_with_switches(self):
        env = {'GT_ADAPTER_%s' % a.upper(): 'true' for a in gt_adapters.ADAPTERS}
        env['GT_DAILY_REQUESTS'] = '100'
        for code, entry in gt_adapters.ADAPTERS.items():
            with self.subTest(adapter=code):
                if entry['automated']:
                    with self.assertRaises(gt_adapters.AdapterRefused) as caught:
                        gt_adapters.authorize(self.store, code, env, robots_text='', now=NOW)
                    self.assertTrue(caught.exception.code.startswith('POLICY_'), caught.exception.code)
        statuses = {s['adapter']: s for s in gt_adapters.statuses(self.store, env, NOW)}
        self.assertFalse(any(s['connected'] for s in statuses.values()), 'never connected without permission')
        self.assertEqual(statuses['manual_csv']['policy_status'], 'ACTIVE')
        self.assertEqual(statuses['official_api']['policy_status'], 'NOT_CONFIGURED')
        self.assertEqual({statuses[a]['policy_status'] for a in ('trendspyg_http', 'direct_http', 'browser')}, {'BLOCKED_POLICY'})
        self.assertEqual(gt_adapters.usable_automated(self.store, env, robots={'trends.google.com': ''}, now=NOW), [])

    def test_gate_order_when_policy_is_active(self):
        with mock.patch.dict(gt_adapters.ADAPTERS['direct_http'], implemented=True), \
                mock.patch('food_trends.gt_adapters._policy', return_value=('ACTIVE', 'test')):
            def refuse(env, robots=''):
                with self.assertRaises(gt_adapters.AdapterRefused) as caught:
                    gt_adapters.authorize(self.store, 'direct_http', env, robots, NOW)
                return caught.exception.code
            self.assertEqual(refuse({}), 'DISABLED')
            on = {'GT_ADAPTER_DIRECT_HTTP': 'true'}
            self.assertEqual(refuse(on), 'BUDGET', 'no daily limit set: no request')
            on['GT_DAILY_REQUESTS'] = '2'
            self.assertEqual(refuse(on, None), 'ROBOTS_DISALLOWED', 'robots.txt not fetched: refused')
            self.assertEqual(refuse(on, 'User-agent: *\nDisallow: /trends/api'), 'ROBOTS_DISALLOWED')
            gt_adapters.authorize(self.store, 'direct_http', on, '', NOW)
            self.store.count_request('direct_http', NOW)
            self.store.count_request('direct_http', NOW)
            self.assertEqual(refuse(on), 'BUDGET')
            self.store.set_circuit('direct_http', 'OPEN', 'RATE_LIMITED', 'test')
            self.assertEqual(refuse(on), 'CIRCUIT_OPEN')


class JobsTest(Base):
    ENV = {'GT_JOBS_ENABLED': 'true'}

    def test_disabled_step_touches_nothing(self):
        db = mock.Mock()
        self.assertEqual(gt_jobs.explore_step(db, {}, None, NOW), {'enabled': False})
        db.transaction.assert_not_called()

    def test_plan_waits_for_a_provider_and_csv_fulfils(self):
        first = gt_jobs.plan(self.store, FOODS, NOW, self.ENV)
        self.assertGreater(first['planned'], 0)
        again = gt_jobs.plan(self.store, FOODS, NOW, self.ENV)
        self.assertEqual(again['planned'], 0, 'one job per key')
        with self.store.tx() as t:
            jobs = t.rows('SELECT job_type, status, provider FROM gt_jobs', table='gt_jobs')
        self.assertEqual({j['status'] for j in jobs}, {'WAITING_PROVIDER'})
        self.assertEqual({j['provider'] for j in jobs}, {None})
        self.store.sync_csv(records(), NAMES)
        done = gt_jobs.fulfil(self.store, NOW)
        self.assertGreaterEqual(done if isinstance(done, int) else done.get('fulfilled', 0), 1)
        with self.store.tx() as t:
            ok = t.rows("SELECT job_type, result_batch_id FROM gt_jobs WHERE status='SUCCEEDED'", table='gt_jobs')
        self.assertIn('COMPARISON', {j['job_type'] for j in ok})

    def test_enqueue_is_a_noop_while_disabled(self):
        self.assertFalse(gt_jobs.enqueue(self.store, 'TERM', 'T1', ['새 디저트'], ['TS_90D'], environ={}, now=NOW))
        made = gt_jobs.enqueue(self.store, 'TERM', 'T1', ['새 디저트'], ['TS_90D', 'RELATED'], environ=self.ENV, now=NOW)
        self.assertTrue(made)
        with self.store.tx() as t:
            rows = t.rows("SELECT job_type, priority FROM gt_jobs WHERE subject_kind='TERM'", table='gt_jobs')
        self.assertEqual({r['job_type'] for r in rows}, {'CANDIDATE_CHECK'})
        self.assertTrue(all(r['priority'] >= 8 for r in rows))

    def _queue(self, n=3):
        rows = []
        for i in range(n):
            rows.append(gt_jobs._job_row(NOW, 'INCREMENTAL', 'TIME_SERIES', 'FOOD', 'FOOD_A', ['FOOD_A'], [TERM], 'KR', '90d', 'DIRECT_HTTP', 5,
                                         'w%d' % i))
        gt_jobs._insert(self.store, rows)
        with self.store.tx() as t:
            t.execute("UPDATE gt_jobs SET status='QUEUED', next_attempt_at=:b_n", {'b_n': NOW})

    def _run(self, fetcher, env=None):
        env = dict({'GT_ADAPTER_DIRECT_HTTP': 'true', 'GT_DAILY_REQUESTS': '10', 'GT_MAX_JOBS_PER_RUN': '10'}, **(env or {}))
        with mock.patch.dict(gt_adapters.ADAPTERS['direct_http'], implemented=True), \
                mock.patch('food_trends.gt_adapters._policy', return_value=('ACTIVE', 'test')):
            return gt_jobs.run_due(self.store, NOW, env, fetchers={'direct_http': fetcher}, robots={'trends.google.com': ''})

    def test_run_stops_and_opens_the_circuit_on_429(self):
        self._queue(3)
        calls = []
        report = self._run(lambda job: calls.append(job['job_id']) or ('RATE_LIMITED', {'status': 429}))
        self.assertEqual((report['stopped'], report['ran'], len(calls)), ('RATE_LIMITED', 1, 1), 'one request, then stop')
        self.assertEqual(self.store.adapter_state('direct_http')['circuit'], 'OPEN')
        again = self._run(lambda job: calls.append(job['job_id']) or ('OK', None))
        self.assertEqual((again['ran'], len(calls)), (0, 1), 'an open circuit sends nothing more')
        with self.store.tx() as t:
            self.assertEqual(t.scalar("SELECT count(*) n FROM gt_jobs WHERE status='QUEUED' AND next_attempt_at IS NOT NULL"), 3)

    def test_run_loads_a_batch_and_retries_errors(self):
        self._queue(2)
        batch = gt_model.from_csv_record(records()[0], food_names=NAMES)
        batch = dict(batch, acquisition_method='DIRECT_HTTP', origin_ref='direct-1')
        answers = iter([('OK', batch), ('ERROR', {'error': 'timeout'})])
        report = self._run(lambda job: next(answers))
        self.assertEqual((report['succeeded'], report['retry']), (1, 1))
        with self.store.tx() as t:
            rows = {r['status']: r for r in t.rows('SELECT * FROM gt_jobs', table='gt_jobs')}
        self.assertEqual(rows['QUEUED']['last_error'], 'timeout')
        self.assertGreater(rows['QUEUED']['next_attempt_at'], NOW)
        self.assertTrue(rows['SUCCEEDED']['result_batch_id'])

    def test_suggestions_skip_known_foods_and_seed_variants(self):
        self.store.sync_csv(records(), NAMES)
        gt_jobs.suggest_due(self.store, FOODS, NOW)
        labels = {s['label'] for s in self.store.suggestions()}
        self.assertEqual(labels, {'흑임자 라떼'}, '버터떡 is a known food; "두쫀쿠 키링" and "두바이쫀득쿠키 만들기" contain the seed')

    def test_coverage_lists_what_is_missing(self):
        self.store.sync_csv(records(), NAMES)
        cov = {c['food_id']: c for c in gt_jobs.coverage(self.store, FOODS)}
        self.assertIn('TIME_SERIES:90d:SOLO', cov['FOOD_A']['insufficient'])
        self.assertNotIn('TIME_SERIES:12m:SOLO', cov['FOOD_A']['insufficient'])
        self.assertEqual(cov['FOOD_A']['points_by_resolution']['WEEK'], 53 + 53)


class ApiTest(Base):
    def data(self, food_id='FOOD_A'):
        self.store.sync_csv(records(), NAMES)
        food = next(f for f in FOODS if f['food_id'] == food_id)
        return gt_api.search_trends(food, gt_api.from_store(self.store, [food_id]), self.store.stitches(food_id), FOODS)

    def test_long_term_related_regions_and_comparison(self):
        d = self.data()
        self.assertEqual(d['state'], 'AVAILABLE')
        panel = d['long_term'][0]
        self.assertEqual((panel['period_code'], panel['analysis']['peak']['value'], panel['analysis']['ma_window']), ('12m', 100.0, 4))
        self.assertEqual(panel['analysis']['lifecycle'], 'FADED')
        self.assertEqual(len(panel['analysis']['resurgences']), 1)
        self.assertEqual([e['food']['food_id'] for e in d['network']], ['FOOD_B'])
        self.assertEqual(d['regions'][0]['regions'][-1]['value'], None)
        comp = d['comparisons'][0]
        self.assertEqual([m['food']['food_id'] for m in comp['members']], ['FOOD_A', 'FOOD_B', 'FOOD_C'])
        self.assertEqual({m['term']: m['low_volume'] for m in comp['members']}, {TERM: False, '버터떡': True, '약과': True})
        self.assertAlmostEqual(sum(m['share_pct'] for m in comp['members']), 100, delta=0.2)
        self.assertIsNone(d['estimate'])
        self.assertTrue(d['attribution'].startswith('Data source: Google Trends'))

    def test_a_food_only_in_a_group_has_no_long_term_panel(self):
        d = self.data('FOOD_B')
        self.assertEqual(d['long_term'], [], 'a several-term request is never shown as the food\'s own series')
        self.assertEqual(len(d['comparisons']), 1)

    def test_not_collected(self):
        d = gt_api.search_trends(FOODS[0], [], [], FOODS)
        self.assertEqual(d['state'], 'NOT_COLLECTED')

    def test_lifecycle_cases(self):
        pts = lambda vals: [{'date': (date(2026, 1, 5) + timedelta(days=7 * i)).isoformat(), 'value': v, 'value_text': str(v), 'state': 'OBSERVED' if v else 'ZERO',
                             'partial': False} for i, v in enumerate(vals)]
        self.assertEqual(gt_api.analyze(pts([10] * 10 + [80, 90, 95, 100]), 'WEEK')['lifecycle'], 'RISING')
        self.assertEqual(gt_api.analyze(pts([100, 90, 80, 60, 40, 30, 20, 15, 10, 8, 6, 5]), 'WEEK')['lifecycle'], 'FADED')
        self.assertEqual(gt_api.analyze(pts([50] * 12), 'WEEK')['lifecycle'], 'PEAK', 'a flat series sits at its own peak')
        self.assertEqual(gt_api.analyze(pts([100, 80, 60, 55, 50, 52, 50, 51, 49, 50, 50, 51]), 'WEEK')['lifecycle'], 'STEADY')
        self.assertEqual(gt_api.analyze(pts([0] * 12), 'WEEK')['lifecycle'], 'NO_SIGNAL')
        self.assertEqual(gt_api.analyze(pts([5, 6]), 'WEEK')['lifecycle'], 'INSUFFICIENT')


class Handler:
    def __init__(self, path='/', body=None):
        self.path = path
        raw = json.dumps(body or {}).encode()
        self.headers = {'Content-Length': str(len(raw))}
        self.rfile = io.BytesIO(raw)
        self.sent = None

    def send(self, status, body, *a):
        self.sent = (status, body)
        return self.sent


class AdminRoutesTest(Base):
    def controller(self):
        return mock.Mock(execution=mock.Mock(db=self.db, now=self.clock))

    def foods(self):
        f = mock.Mock()
        f.foods.return_value = [{'food_id': x['food_id'], 'canonical_name': x['canonical_name'], 'status': 'ACTIVE',
                                 'approved_aliases': [{'surface_form': a} for a in x['aliases']]} for x in FOODS]
        f.command.return_value = {'candidate_id': 'CAND_1'}
        return f

    def get(self, path, params=None):
        from food_trends import gt_admin_http
        h = Handler(path)
        return gt_admin_http.get(h, self.controller(), self.foods(), path, params or {})

    def post(self, path, body, foods=None):
        from food_trends import gt_admin_http
        h = Handler(path, body)
        return gt_admin_http.post(h, self.controller(), foods or self.foods())

    def test_status_and_reads(self):
        self.store.sync_csv(records(), NAMES)
        status, body = self.get('/api/gt/status')
        self.assertEqual(status, 200)
        self.assertTrue(body['schema_ready'])
        self.assertFalse(body['jobs_enabled'])
        self.assertFalse(any(a['connected'] for a in body['adapters']))
        self.assertEqual(self.get('/api/gt/coverage')[0], 200)
        self.assertEqual(self.get('/api/gt/jobs')[0], 200)
        self.assertEqual(self.get('/api/gt/events', {'scope': ['IMPORT']})[1]['items'][0]['scope'], 'IMPORT')
        batch_id = self.store.batches('FOOD', 'FOOD_A', kinds=('TIME_SERIES',))[0]['batch_id']
        status, body = self.get('/api/gt/batches/' + batch_id)
        self.assertEqual((status, len(body['values']['points']) > 0, body['estimates']), (200, True, []))
        self.assertEqual(self.get('/api/gt/batches/GTB_missing')[0], 404)

    def test_suggestion_submit_goes_to_the_review_queue(self):
        self.store.sync_csv(records(), NAMES)
        gt_jobs.suggest_due(self.store, FOODS, NOW)
        key = self.store.suggestions()[0]['suggestion_key']
        foods = self.foods()
        status, body = self.post('/api/gt/suggestions/submit', {'suggestion_key': key, 'entity_kind': 'BEVERAGE'}, foods)
        self.assertEqual((status, body['candidate_id']), (200, 'CAND_1'))
        verb, payload = foods.command.call_args[0]
        self.assertEqual((verb, payload['name'], payload['entity_kind']), ('submit', '흑임자 라떼', 'BEVERAGE'))
        self.assertIn('승인하지 않음', payload['description'])
        self.assertEqual(self.post('/api/gt/suggestions/submit', {'suggestion_key': key})[0], 404, 'already handled')

    def test_circuit_close_needs_a_reason(self):
        self.store.set_circuit('direct_http', 'OPEN', 'RATE_LIMITED', 'test')
        self.assertEqual(self.post('/api/gt/circuit', {'adapter': 'direct_http'})[0], 400)
        self.assertEqual(self.post('/api/gt/circuit', {'adapter': 'direct_http', 'reason': 'checked'})[0], 200)
        self.assertEqual(self.store.adapter_state('direct_http')['circuit'], 'CLOSED')

    def test_without_schema(self):
        from food_trends import gt_admin_http
        db = SQLiteTarget(self.dir / 'empty.sqlite3')
        h = Handler('/api/gt/coverage')
        status, body = gt_admin_http.get(h, mock.Mock(execution=mock.Mock(db=db, now=self.clock)), None, '/api/gt/coverage', {})
        self.assertEqual(status, 503)


class AppRouteTest(Base):
    def test_search_trends_route_in_database_mode(self):
        from food_trends.app_api import AppApi
        self.store.sync_csv(records(), NAMES)
        analytics = mock.Mock()
        analytics.food.return_value = dict(FOODS[0], merged_food_ids=[])
        analytics.foods.return_value = FOODS
        api = AppApi(analytics, data_mode='database', gt=self.store)
        with mock.patch.object(api, '_food_id', side_effect=lambda x: x):
            body = api._search_trends('FOOD_A', {})
        self.assertEqual(body['data']['state'], 'AVAILABLE')
        self.assertEqual(body['data']['origin'], 'database')
        api = AppApi(analytics, data_mode='database', gt=None)
        with mock.patch.object(api, '_food_id', side_effect=lambda x: x):
            self.assertEqual(api._search_trends('FOOD_A', {})['data']['state'], 'NOT_COLLECTED')

    def test_file_store_feeds_sync(self):
        folder = self.dir / 'explore'
        files = FileTrendsExploreStore(folder)
        for rec in records():
            files.put(rec)
        report = self.store.sync_csv(files.all(), food_names(FOODS))
        self.assertEqual(report['NEW'], 4)


if __name__ == '__main__':
    unittest.main()
