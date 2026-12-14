"""TREND-UPGRADE Trend worker: its own process (its own container on the VM), writing only tr_* tables.

    python -m food_trends.trend_worker --store oracle-production     (the VM; deploy/app/trend_entry.py prepares it)
    python -m food_trends.trend_worker --store oracle-production --once --no-collect   (one cycle, no external request)

Schedule (one loop, a 60 s tick, every step isolated so one failure never stops the others or the core services):
  press RSS        each feed when due (source_policy interval and daily budget); only with TREND_COLLECT_ENABLED=true
  pipeline         every TREND_PIPELINE_MINUTES (30): ingestion, rule judgement, LLM check (LLM_ENABLED), quantitative gates
  scores + ranks   every TREND_SCORE_HOURS (6): food scores, candidate rows, lifecycle, one ranking snapshot
  v2               hourly (trend-v2.0, trend_v2.py): each approved food's completed KST days once grace has passed, its
                   lifecycle (ACTIVE / COOLING / DORMANT) and public status, the public TOP snapshot
  retention        daily: press titles past 30 days cleared, Instagram-derived evidence past its caption window expired
  status           data/run/trend-worker.json (Operational Monitor: last run, errors and counts per step; no secret)
The worker never writes a core table: approvals and tracking go through tr_decisions to the admin runtime (trend_bridge).
Collection happens only where TREND_COLLECT_ENABLED=true (the GCP compose sets it); a local run collects nothing.
"""
import argparse
import json
import logging
import os
import signal
import threading
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import source_policy
from .paths import PROJECT_ROOT

STEPS = ('press', 'pipeline', 'scores', 'v2', 'retention', 'explore')


def _truthy(v):
    return str(v or '').strip().lower() == 'true'


class TrendWorker:
    def __init__(self, db, environ=None, clock=None, status_path=None, fetch=None, use_kiwi=True, analytics=None, supply=None):
        from .discovery_engine import DiscoveryEngine
        from .press_rss import PressCollector, http_get
        from .term_extract import Extractor
        from .trend_pipeline import TrendPipeline
        from .trend_store import TrendStore
        self.env = dict(os.environ if environ is None else environ)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.store = TrendStore(db, self.clock)
        self.db = db
        self.status_path = Path(status_path) if status_path else None
        self.collect_enabled = _truthy(self.env.get('TREND_COLLECT_ENABLED'))
        self.press = PressCollector(self.store, fetch or http_get, self.env)
        report_dir = self.env.get('TREND_REPORT_DIR') or str(PROJECT_ROOT / 'data' / 'foodsafety' / 'trend_reports')
        self.engine = DiscoveryEngine(self.store, Extractor([], use_kiwi=use_kiwi), environ=self.env, report_dir=report_dir)
        self.pipeline = TrendPipeline(self.store, self.engine, environ=self.env)
        self.analytics, self.supply = analytics, supply
        # the admin's Google Trends Explore CSV imports (trends_explore.FileTrendsExploreStore, same data volume)
        from .trends_explore import RECORD_DIR as EXPLORE_DIR
        self.explore_dir = self.env.get('TRENDS_EXPLORE_IMPORT_DIR') or str(EXPLORE_DIR)
        self.pipeline_every = timedelta(minutes=int(self.env.get('TREND_PIPELINE_MINUTES') or 30))
        self.score_every = timedelta(hours=int(self.env.get('TREND_SCORE_HOURS') or 6))
        # GT-PIPELINE (mz-cf): Google Trends Explore jobs; a no-op without GT_JOBS_ENABLED=true (no read, no write, no migration)
        self.explore_every = timedelta(minutes=int(self.env.get('GT_JOBS_MINUTES') or 60))
        self.state = {s: {'last_at': None, 'last_ok_at': None, 'errors': 0, 'last_error': None, 'last_result': None} for s in STEPS}
        self.started_at = self.clock()
        self.stop_event = threading.Event()

    def setup(self):
        self.store.migrate()  # additive, tr_* only (trend_schema); the core schema is never touched
        return self.store.schema_version()

    # steps -------------------------------------------------------------------------------------------------------

    def _due(self, step, every, now):
        last = self.state[step]['last_at']
        return last is None or now - last >= every

    def _run(self, step, fn):
        now = self.clock()
        st = self.state[step]
        st['last_at'] = now
        try:
            st['last_result'] = fn(now)
            st['last_ok_at'] = now
            st['last_error'] = None
        except Exception as exc:  # one failing step is recorded and the others go on
            st['errors'] += 1
            st['last_error'] = '%s: %s' % (type(exc).__name__, str(exc)[:200])
            logging.error('trend step %s failed: %s', step, traceback.format_exc(limit=3))

    def step_press(self, now):
        if not self.collect_enabled:
            return {'skipped': 'TREND_COLLECT_ENABLED is not true (only the GCP worker collects)'}
        out = []
        for source, feed in self.press.due(now):
            out.append(dict(self.press.collect(source, feed, now), source=source, feed=feed))
            if self.stop_event.wait(source_policy.SOURCES[source].get('min_gap_seconds', 10)):  # the policy's gap between requests
                break
        return {'runs': [{k: r.get(k) for k in ('source', 'feed', 'status', 'new_docs', 'items', 'error_kind')} for r in out]}

    def step_pipeline(self, now):
        report = self.pipeline.run(now)
        return {'discovery': {k: report['discovery'].get(k) for k in ('documents', 'google_trends_rss', 'instagram', 'probes', 'reports', 'terms',
                                                                     'transitions')},
                'pre_llm': report['pre_llm'], 'llm': report['llm'], 'decisions': report['decisions']}

    def step_scores(self, now):
        from .trend_ranking import snapshot
        from .trend_scoring import FoodScorer, save_scores, term_rows
        s = self.pipeline.settings.load()
        foods = []
        if self.analytics is not None:
            foods = FoodScorer(self.store, self.analytics, s, manual_dir=self.explore_dir, supply=self.supply, environ=self.env).score_all(now)
        terms = term_rows(self.store, now, self.env)
        saved = save_scores(self.store, foods, terms, now, s)
        ranks = snapshot(self.store, foods, terms, now, s, self.env)
        return {'foods': len(foods), 'terms': len(terms), 'saved': saved, 'ranks': ranks}

    def step_v2(self, now):
        from .trend_v2 import TrendV2
        return TrendV2(self.store, self.analytics, self.pipeline.settings).run(now)

    def step_retention(self, now):
        purged = self.press.purge_titles(now)
        with self.store.tx() as t:
            expired = t.execute("UPDATE tr_evidence SET status='EXPIRED' WHERE status='ACTIVE' AND expires_at IS NOT NULL AND expires_at<=:b_n",
                                {'b_n': now}).rowcount
            old_calls = t.execute('DELETE FROM tr_llm_calls WHERE started_at<:b_c', {'b_c': now - timedelta(days=180)}).rowcount
        return {'titles_purged': purged, 'instagram_evidence_expired': expired, 'llm_call_rows_deleted': old_calls}

    def step_explore(self, now):
        from .gt_jobs import explore_step
        return explore_step(self.db, self.env, self.analytics, now, csv_dir=self.explore_dir)

    def cycle(self, force=False):
        now = self.clock()
        if self.collect_enabled:
            self._run('press', self.step_press)
        if force or self._due('pipeline', self.pipeline_every, now):
            self._run('pipeline', self.step_pipeline)
        if force or self._due('scores', self.score_every, now):
            self._run('scores', self.step_scores)
        if force or self._due('v2', timedelta(hours=1), now):
            self._run('v2', self.step_v2)
        if force or self._due('retention', timedelta(hours=24), now):
            self._run('retention', self.step_retention)
        if force or self._due('explore', self.explore_every, now):
            self._run('explore', self.step_explore)
        self.write_status()

    def status(self):
        def iso(v):
            return v.isoformat() if isinstance(v, datetime) else v
        llm = self.pipeline.client
        try:
            usage = llm.usage(self.clock())
        except Exception:
            usage = None
        return {'worker': 'trend', 'started_at': iso(self.started_at), 'at': iso(self.clock()), 'collect_enabled': self.collect_enabled,
                'llm': dict(llm.config.public(), usage=usage),
                'steps': {k: {kk: iso(vv) if not isinstance(vv, dict) else json.loads(json.dumps(vv, default=str)) for kk, vv in v.items()}
                          for k, v in self.state.items()}}

    def write_status(self):
        if self.status_path is None:
            return
        tmp = self.status_path.with_suffix('.tmp')
        self.status_path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(self.status(), ensure_ascii=False, default=str, indent=1), encoding='utf-8')
        os.replace(tmp, self.status_path)

    def run_forever(self, tick=60):
        while not self.stop_event.is_set():
            self.cycle()
            self.stop_event.wait(tick)


def _analytics(repo):
    from .analytics_reader import TargetAnalyticsStore
    from .analytics_service import FoodAnalytics
    return FoodAnalytics(TargetAnalyticsStore(repo))


def _supply(db=None):
    """The food's 식품안전나라 record: Oracle (feat/foodsafety-oracle's OraclePublicSupply, files as its fallback) when that
    module is present, otherwise the by_food files. Read only; a failure means no market score, never a failed step."""
    from .public_supply import RECORD_DIR, FilePublicSupply
    source = FilePublicSupply(RECORD_DIR)
    if db is not None:
        try:
            from .public_data import OraclePublicSupply
        except ImportError:
            pass
        else:
            source = OraclePublicSupply(db, fallback=source)

    def get(food_id):
        try:
            return source.get(food_id)
        except Exception:
            return None
    return get


def worker_env(store, no_collect=False, environ=None):
    """The worker's environment. The deployment kind comes from the store, never from the environment: a worker on the
    production store is always 'production', where automatic approval needs an LLM provider whose terms permit public use
    (trend_pipeline.mode)."""
    env = dict(os.environ if environ is None else environ)
    env['TREND_ENVIRONMENT'] = 'production' if store == 'oracle-production' else 'isolated-test'
    if no_collect:
        env['TREND_COLLECT_ENABLED'] = 'false'
    return env


def main(argv=None):
    parser = argparse.ArgumentParser(description='TREND-UPGRADE trend worker (tr_* tables only)')
    parser.add_argument('--store', choices=('oracle-production', 'oracle-test'), required=True)
    parser.add_argument('--once', action='store_true', help='one forced cycle, then exit')
    parser.add_argument('--no-collect', action='store_true', help='no press request even when TREND_COLLECT_ENABLED=true')
    parser.add_argument('--status-file', default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s trend-worker %(levelname)s %(message)s')
    from .runtime_storage import select
    env = worker_env(args.store, args.no_collect)
    repo = select(args.store, env)
    status = args.status_file or str(Path(env.get('MZ_DATA_DIR') or PROJECT_ROOT / 'data') / 'run' / 'trend-worker.json')
    worker = TrendWorker(repo.db, env, status_path=status, analytics=_analytics(repo), supply=_supply(repo.db))
    version = worker.setup()
    logging.info('trend schema version %s; collect=%s llm=%s', version, worker.collect_enabled, worker.pipeline.client.config.enabled)
    if args.once:
        worker.cycle(force=True)
        print(json.dumps(worker.status(), ensure_ascii=False, default=str))
        return 0

    def stop(*_):
        worker.stop_event.set()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    worker.run_forever()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
