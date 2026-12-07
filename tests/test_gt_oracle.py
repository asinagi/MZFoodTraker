"""GT-PIPELINE-1 on a real Oracle test schema (ORACLE_TEST_*, under the machine-wide test-schema lock).

What the SQLite stand-in cannot show: the gt_* DDL and its migration record on Oracle (twice: idempotent), loads and
dedup under Oracle's types (DATE, CLOB JSON, NUMBER, '' as NULL), the readers giving the same analysis as SQLite, the job
scheduler's queries, the stitch store and the suggestions. Synthetic files only; no request leaves the machine. At the end
the gt_* and trend tables are dropped, so the shared test schema again owns only target tables.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from oracle_support import ORACLE_READY, SKIP_REASON, drop_trend_tables, oracle_target, reset_target_schema
import test_gt_pipeline as gp  # fixtures only; importing its TestCase classes here would run them twice

from food_trends import gt_adapters, gt_api, gt_jobs, gt_model, gt_stitch
from food_trends.gt_store import GtStore
from food_trends.target_db import SQLiteTarget
from food_trends.target_repository import TargetRepository

FOODS, NAMES, NOW, TERM, START = gp.FOODS, gp.NAMES, gp.NOW, gp.TERM, gp.StitchTest.START
records, truth, weekly_reference, windows = gp.records, gp.truth, gp.weekly_reference, gp.windows
IDS = {'batch_id', 'compared_batch_id', 'stitch_id', 'reference_batch_id'}


def without_ids(value):
    if isinstance(value, dict):
        return {k: without_ids(v) for k, v in value.items() if k not in IDS}
    if isinstance(value, list):
        return [without_ids(v) for v in value]
    return value


def analysis(store):
    out = {}
    for food in FOODS:
        out[food['food_id']] = without_ids(gt_api.search_trends(food, gt_api.from_store(store, [food['food_id']]),
                                                                store.stitches(food['food_id']), FOODS))
    return json.loads(json.dumps(out, sort_keys=True, default=str))


@unittest.skipUnless(ORACLE_READY, SKIP_REASON)
class GtOnOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = oracle_target()

    @classmethod
    def tearDownClass(cls):
        try:
            drop_trend_tables(cls.db)
        finally:
            cls.db.close()

    def test_schema_loads_readers_jobs_and_stitch(self):
        reset_target_schema(self.db)          # takes the machine-wide lock first
        TargetRepository(self.db).migrate()
        store = GtStore(self.db, lambda: NOW, environ={})
        first = store.migrate()
        self.assertTrue(store.ready(), first)
        store.migrate()                       # a restart: nothing to do, no error
        self.assertEqual(store.schema_version(), 1)
        with store.tx() as t:
            present = {r['table_name'].lower() for r in t.rows("SELECT table_name FROM user_tables WHERE table_name LIKE 'GT\\_%' ESCAPE '\\'")}
        from food_trends.gt_schema import TABLES
        self.assertEqual({t.name for t in TABLES} - present, set())

        recs = records()
        loaded = store.sync_csv(recs, NAMES)
        self.assertEqual((loaded['NEW'], loaded['rejected']), (4, []))
        again = store.sync_csv(recs, NAMES)
        self.assertEqual((again['NEW'], again['ALREADY_LOADED']), (0, 4))
        batch = gt_model.from_csv_record(recs[0], food_names=NAMES)
        dup = store.load(dict(batch, acquisition_method='OFFICIAL_API', origin_ref='official-1'))
        self.assertEqual(dup['outcome'], 'DUPLICATE')

        # the same analysis as the SQLite stand-in, field for field (IDs aside)
        with tempfile.TemporaryDirectory() as folder:
            lite = SQLiteTarget(Path(folder) / 't.sqlite3')
            TargetRepository(lite).migrate()
            ref = GtStore(lite, lambda: NOW, environ={})
            ref.migrate()
            ref.sync_csv(recs, NAMES)
            ref.load(dict(batch, acquisition_method='OFFICIAL_API', origin_ref='official-1'))
            expected = analysis(ref)
        self.assertEqual(analysis(store), expected)
        related = store.related('2026-11-01')
        self.assertIn('흑임자 라떼', {r['text'] for r in related})

        # jobs: plan (no provider), CSV fulfilment, a fake ACTIVE adapter stopping on 429
        env = {'GT_JOBS_ENABLED': 'true'}
        self.assertGreater(gt_jobs.plan(store, FOODS, NOW, env)['planned'], 0)
        self.assertEqual(gt_jobs.plan(store, FOODS, NOW, env)['planned'], 0)
        gt_jobs.fulfil(store, NOW)
        self.assertTrue(gt_jobs.enqueue(store, 'TERM', 'T1', ['새 디저트'], ['TS_90D'], environ=env, now=NOW))
        with store.tx() as t:
            t.execute("UPDATE gt_jobs SET status='QUEUED', provider='DIRECT_HTTP', next_attempt_at=:b_n WHERE subject_kind='TERM'", {'b_n': NOW})
        run_env = {'GT_ADAPTER_DIRECT_HTTP': 'true', 'GT_DAILY_REQUESTS': '5'}
        with mock.patch.dict(gt_adapters.ADAPTERS['direct_http'], implemented=True), \
                mock.patch('food_trends.gt_adapters._policy', return_value=('ACTIVE', 'test')):
            report = gt_jobs.run_due(store, NOW, run_env, fetchers={'direct_http': lambda job: ('RATE_LIMITED', {'status': 429})},
                                     robots={'trends.google.com': ''})
        self.assertEqual((report['stopped'], report['ran']), ('RATE_LIMITED', 1))
        self.assertEqual(store.adapter_state('direct_http')['circuit'], 'OPEN')
        self.assertEqual(store.adapter_state('direct_http')['requests_today'], 1)
        cov = {c['food_id']: c for c in gt_jobs.coverage(store, FOODS)}
        self.assertEqual(cov['FOOD_A']['points_by_resolution']['WEEK'], 106)

        # stitch runs: stored once, read back with their points
        series = truth(210)
        result = gt_stitch.stitch(windows(series, START), weekly_reference(series, START))
        sid, new = store.save_stitch('FOOD_A', TERM, 'KR', ['W0', 'W60', 'W120'], 'REF', result, ('2025-01-06', '2025-08-04'))
        self.assertEqual(store.save_stitch('FOOD_A', TERM, 'KR', ['W0', 'W60', 'W120'], 'REF', result, ('2025-01-06', '2025-08-04')), (sid, False))
        self.assertTrue(new)
        est = gt_api.estimate(store.stitches('FOOD_A'))
        self.assertEqual(len(est['points']), 210)

        # suggestions and withdrawal
        gt_jobs.suggest_due(store, FOODS, NOW)
        key = store.suggestions()[0]['suggestion_key']
        self.assertTrue(store.mark_suggestion(key, 'DISMISSED', 'test'))
        gone = store.sync_csv(recs[1:], NAMES)
        self.assertEqual(gone['withdrawn'], 1)
        self.assertTrue(store.load_summary()['counts'])
        self.assertGreater(store.counts()['gt_events'], 0)


if __name__ == '__main__':
    unittest.main()
