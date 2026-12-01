"""An owner-approved MANUAL collection round for several foods on the production Oracle schema, with hard request caps.

Generalises live_pilot.py (one food, cutover) to a repeatable round: nothing is transferred or imported here; the round
refuses to start unless every source's writer is already the Oracle runtime and the live readiness check is `ready`.
In order, through the admin API of the live assembly: RSS once; each named food is taken as it is (already approved),
approved from its pending candidate, or submitted and approved; tracking is registered and activated on the chosen
sources where it is missing; planning; then every due job is run until none is left. The B8 app API then reads the same
schema. A counting opener below the existing clients records host and status only and refuses, before sending, any
request beyond the cap of its source. Nothing schedules further requests afterwards (no automatic collection).

    python -B scripts/ops/live_round.py --registry data/ops-prod/registry.json --approved-by "<승인자>" \
        --foods "두쫀쿠,버터떡" --output data/ops-prod/round-<날짜>.json

Output: counts, statuses, codes and food ids only (no credential, no provider payload).
"""
import argparse
import json
import os
import sys
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_pilot  # noqa: E402  (Wire, SqliteCounter, call)

SOURCES = live_pilot.SOURCES
TRACKABLE = ('instagram_graph', 'youtube', 'naver_datalab')
REASON = '승인된 수동 수집 라운드(소유자 승인)'


def caps(food_count, max_pages):
    """Hard request caps of one round. Instagram per food: recently-searched check 1 + hashtag lookup 1 + media pages."""
    return {'google_trends_rss': 1, 'instagram_graph': food_count * (2 + max_pages), 'youtube': 2 * food_count, 'naver_datalab': food_count}


def round_env(food_count, max_pages):
    return {'B3_LIVE_ENABLED': 'true', 'B3_EXCLUSIVE_SOURCES': ','.join(SOURCES), 'B3_AUTOMATIC_ENABLED': 'false',
            'INSTAGRAM_COLLECTION_ENABLED': 'false', 'YOUTUBE_COLLECTION_ENABLED': 'false', 'NAVER_DATALAB_ENABLED': 'false',
            'INSTAGRAM_MAX_PAGES': str(max_pages), 'YOUTUBE_MAX_PAGES': '1'}


def run_round(ok, foods, sources, approved_by, accounts):
    """The round itself. ok(method, path, body=None) -> (status, json). Returns counts and ids only."""
    steps = {}

    def must(method, path, body=None):
        status, data = ok(method, path, body)
        if status != 200:
            raise RuntimeError('%s %s -> %s %s' % (method, path, status, json.dumps(data, ensure_ascii=False)[:300]))
        return data
    signed = lambda body: dict(body, request_key=uuid.uuid4().hex, actor_ref=approved_by, reason=REASON)
    status, rss = ok('POST', '/api/collect')
    steps['rss'] = {'http': status, 'success': rss.get('success'), 'item_count': rss.get('item_count'), 'new_count': rss.get('new_count'),
                    'candidates': (rss.get('entity_resolution') or {}).get('candidates'), 'error': rss.get('error')}
    steps['foods'], steps['tracking'] = {}, {}
    for name in foods:
        existing = [f for f in must('GET', '/api/foods')['items'] if f.get('canonical_name') == name and f.get('status') == 'ACTIVE']
        if existing:
            food_id, how = existing[0]['food_id'], 'already_approved'
        else:
            pending = [c for c in must('GET', '/api/food-candidates')['items'] if c.get('surface_form') == name and c.get('status') == 'NEEDS_REVIEW']
            candidate, how = (pending[0], 'approved_pending_candidate') if pending else \
                (must('POST', '/api/foods/submit', dict(request_key=uuid.uuid4().hex, name=name, aliases=[])), 'submitted_and_approved')
            if candidate.get('status') not in (None, 'NEEDS_REVIEW'):
                raise RuntimeError('candidate for %s is %s; review it in the admin screen first' % (name, candidate.get('status')))
            reviewed = must('POST', '/api/foods/review', signed(dict(candidate_id=candidate['candidate_id'], expected_revision=candidate['revision'],
                                                                     action='create', canonical_name=name, approved=True)))
            food_id = reviewed['resolution']['food_id']
        steps['foods'][name] = {'food_id': food_id, 'how': how}
        have = {t['source_id']: t for t in must('GET', '/api/tracking/targets?food_id=' + quote(food_id))['items']}
        tracked = {}
        for source in sources:
            target = have.get(source)
            if target is None:
                target = must('POST', '/api/tracking/register', signed(dict(food_id=food_id, source_id=source, account_scope=accounts[source])))
            if target.get('status') != 'ACTIVE':
                target = must('POST', '/api/tracking/activate', signed(dict(target_id=target['target_id'], expected_revision=target['revision'], approved=True)))
            tracked[source] = target.get('effective_status') or target.get('status')
        steps['tracking'][name] = tracked
    steps['plans'] = len(must('POST', '/api/planner/commit', {'request_key': uuid.uuid4().hex}).get('plans') or [])
    results = []
    for _ in range(50):  # tick schedules what is due, then runs it; an empty batch ends the round
        batch = must('POST', '/api/execution/tick', {'mode': 'live', 'max_jobs': 50})['results']
        if not batch:
            break
        results += batch
    steps['job_results'] = dict(Counter('%s:%s:%s' % (r['source_id'], r['status'], r.get('error_kind')) for r in results))
    return steps


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--registry', required=True)
    parser.add_argument('--foods', required=True, help='comma-separated canonical food names')
    parser.add_argument('--sources', default='instagram_graph', help='sources to start tracking on for these foods (comma-separated)')
    parser.add_argument('--max-pages', type=int, default=3, help='Instagram recent-media pages per food (each page is one request)')
    parser.add_argument('--approved-by', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    foods = [f.strip() for f in args.foods.split(',') if f.strip()]
    sources = [s.strip() for s in args.sources.split(',') if s.strip()]
    if not foods or len(foods) > 10 or len(set(foods)) != len(foods):
        parser.error('--foods: 1 to 10 distinct names')
    if not set(sources) <= set(TRACKABLE) or not 1 <= args.max_pages <= 10:
        parser.error('--sources must be among %s; --max-pages 1..10' % (TRACKABLE,))
    sys.path.insert(0, str(ROOT))
    from food_trends import app_contract as contract
    from food_trends.__main__ import oracle_admin_server
    from food_trends.analytics_reader import TargetAnalyticsStore
    from food_trends.analytics_service import FoodAnalytics
    from food_trends.app_api import AppApi, make_app_server
    from food_trends.config import load_env
    from food_trends.oracle_live import oracle_live_backend, oracle_live_readiness, writer_status
    from food_trends.runtime_storage import oracle_maintenance, select
    load_env()  # the real credentials (process variables first); never printed
    environment = round_env(len(foods), args.max_pages)
    os.environ.update(environment)
    live_pilot.CAPS = caps(len(foods), args.max_pages)
    report = {'task': 'approved manual collection round', 'started_at': datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
              'foods_requested': foods, 'new_tracking_sources': sources, 'caps': live_pilot.CAPS, 'round_settings': environment}
    repo = select('oracle-production')  # the approved production schema or a refusal
    report['schema'] = repo.db.settings.user.upper()
    writers = {s: v.get('writer') for s, v in writer_status(repo)['sources'].items()}
    readiness = oracle_live_readiness(repo, args.registry)
    report['writers_before'] = writers
    report['readiness'] = {'ready': readiness['ready'], 'blockers': readiness['blockers'], 'sources': {s: v['blockers'] for s, v in readiness['sources'].items()}}
    if not readiness['ready'] or any(w != 'ORACLE' for w in writers.values()):
        repo.db.close()
        raise SystemExit(json.dumps(report, ensure_ascii=False))
    wire = live_pilot.Wire()
    patches = wire.install()
    token = uuid.uuid4().hex
    backend = oracle_live_backend(repo, args.registry)
    server, backend = oracle_admin_server(repo, 0, token, backend=backend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    admin = 'http://127.0.0.1:%d' % server.server_address[1]
    reader = select('oracle-production')
    b8 = make_app_server(AppApi(FoodAnalytics(TargetAnalyticsStore(reader), origin='live_api'), data_mode='database'), port=0, quiet=True)
    threading.Thread(target=b8.serve_forever, daemon=True).start()
    b8_base, doc = 'http://127.0.0.1:%d' % b8.server_address[1], contract.openapi()
    steps = {}
    try:
        with live_pilot.SqliteCounter() as opened:
            accounts = {a.source_id: a.account_scope for a in backend.tracking.accounts.values() if a.mode == 'live'}
            steps = run_round(lambda m, p, b=None: live_pilot.call(admin, m, p, b, token), foods, sources, args.approved_by, accounts)
            steps['maintenance'] = {k: v for k, v in oracle_maintenance(backend).items() if k in ('entity_changes_reprocessed', 'api_requests')}
            today, reads = datetime.now(timezone.utc).astimezone().date().isoformat(), {}
            for name, food in steps['foods'].items():
                path = '/api/v1/foods/%s/timeline?period=7d&source=instagram_graph' % food['food_id']
                status, body = live_pilot.call(b8_base, 'GET', path)
                schema = contract.response_schema(doc, contract.operation_for(doc, urlsplit(path).path)[1], status)
                points = ((body.get('data') or {}).get('series') or [{}])[0].get('points') or []
                reads[name] = {'http': status, 'contract_errors': len(contract.check(doc, body, schema)),
                               'observed_days': sum(p['value_state'] == 'OBSERVED' for p in points)}
            steps['b8_timeline_7d'] = reads
        steps['sqlite_connections_in_round'] = opened.count
    finally:
        backend.execution.release()
        for s in (server, b8):
            s.shutdown()
            s.server_close()
        for p in patches:
            p.stop()
        report['steps'] = steps
        report['provider_requests'] = {'sent': {s: wire.sent[s] for s in SOURCES}, 'total': sum(wire.sent.values()),
                                       'by_status': dict(wire.statuses), 'refused_by_cap': dict(wire.refused)}
        report['writers_after'] = {s: v.get('writer') for s, v in writer_status(repo)['sources'].items()}
        report['finished_at'] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        repo.db.close()
        reader.db.close()
        Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    print(json.dumps({'provider_requests': report['provider_requests'], 'foods': steps.get('foods'), 'jobs': steps.get('job_results'),
                      'b8': steps.get('b8_timeline_7d')}, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
