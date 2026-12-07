"""GT-PIPELINE-1 admin routes (/api/gt/*) of the admin server. GET reads; POST needs the admin token (api.py). Nothing here
sends a request to Google: the actions only load files already imported, plan jobs, or change admin states.

GET  /api/gt/status                 schema, switch, adapters (policy, switch, circuit, connected), table counts, loads
GET  /api/gt/coverage               per food: stored kinds/periods, points by resolution, last success, missing, jobs, stitches
GET  /api/gt/jobs?status=&type=     jobs (newest 300) and counts by type and status
GET  /api/gt/events?scope=          adapter refusals, blocks, 429s, imports, circuit changes (newest 200)
GET  /api/gt/batches/<batch_id>     one batch: identity, provenance, quality and its raw values; related estimates if any
GET  /api/gt/suggestions            related queries that name no known food
POST /api/gt/sync                   load the CSV imports now, then plan and fulfil jobs
POST /api/gt/circuit                {adapter, reason}: close an adapter's circuit after the block was checked
POST /api/gt/suggestions/submit     {suggestion_key, entity_kind}: register it as a food candidate (the existing review)
POST /api/gt/suggestions/dismiss    {suggestion_key}
"""
import json
import os

from .food_service import FoodError

PREFIX = '/api/gt/'


def _store(controller):
    from .gt_store import GtStore
    execution = getattr(controller, 'execution', None)
    db = getattr(execution, 'db', None)
    if db is None or not hasattr(db, 'transaction'):
        raise FoodError('Google 트렌드 파이프라인은 Oracle 런타임에서만 씁니다.', 503)
    return GtStore(db, getattr(execution, 'now', None))


def _ready(store):
    if not store.ready():
        raise FoodError('gt_* 스키마가 아직 없습니다(python -m food_trends.gt_store --migrate).', 503)
    return store


def _foods(foods):
    if foods is None:
        return []
    out = []
    for f in foods.foods():
        if f.get('status') == 'ACTIVE':
            out.append({'food_id': f['food_id'], 'canonical_name': f['canonical_name'],
                        'aliases': [a['surface_form'] for a in f.get('approved_aliases') or [] if a.get('surface_form')]})
    return out


def _json(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def get(handler, controller, foods, path, params):
    from . import gt_adapters, gt_jobs
    from .gt_store import active_methods
    try:
        store = _store(controller)
        if path == PREFIX + 'status':
            ready = store.ready()
            body = {'schema_ready': ready, 'schema_version': store.schema_version(), 'jobs_enabled': gt_jobs.enabled(),
                    'adapters': gt_adapters.statuses(store if ready else None), 'counts': store.counts() if ready else None,
                    'loads': store.load_summary() if ready else None, 'active_methods': list(active_methods())}
            return handler.send(200, _json(body))
        _ready(store)
        if path == PREFIX + 'coverage':
            return handler.send(200, _json({'items': gt_jobs.coverage(store, _foods(foods))}))
        if path == PREFIX + 'jobs':
            status, kind = params.get('status', [''])[0], params.get('type', [''])[0]
            with store.tx() as t:
                rows = t.rows('SELECT * FROM gt_jobs ORDER BY updated_at DESC', table='gt_jobs')
            counts = {}
            for r in rows:
                counts.setdefault(r['job_type'], {}).setdefault(r['status'], 0)
                counts[r['job_type']][r['status']] += 1
            rows = [r for r in rows if (not status or r['status'] == status) and (not kind or r['job_type'] == kind)][:300]
            return handler.send(200, _json({'items': rows, 'counts': counts}))
        if path == PREFIX + 'events':
            scope = params.get('scope', [''])[0]
            return handler.send(200, _json({'items': store.events(200, [scope] if scope else None)}))
        if path == PREFIX + 'suggestions':
            status = params.get('status', ['SUGGESTED'])[0]
            return handler.send(200, _json({'items': store.suggestions(status if status in ('SUGGESTED', 'SUBMITTED', 'DISMISSED') else 'SUGGESTED')}))
        if path.startswith(PREFIX + 'batches/'):
            batch_id = path.rsplit('/', 1)[-1]
            from .gt_model import METHODS
            rows = store.batches(batch_ids=[batch_id], methods=METHODS)
            if not rows:
                return handler.send(404, {'error': '배치 없음'})
            batch = rows[0]
            body = {'batch': batch, 'values': store.values(batch), 'note': '원본 값입니다(0~100 상대값, "<1"·빈 칸은 값 없이 상태로만 보관).'}
            stitched = []
            for food in {s['subject_id'] for s in batch['subjects'] if s['subject_kind'] == 'FOOD'}:
                for run in store.stitches(food):
                    if batch_id in (run['chunk_batch_ids_json'] or []) or run['reference_batch_id'] == batch_id:
                        stitched.append(run)
            body['estimates'] = stitched
            return handler.send(200, _json(body))
        return handler.send(404, {'error': '경로 없음'})
    except FoodError as exc:
        return handler.send(exc.status, {'error': str(exc)})


def post(handler, controller, foods):
    from . import gt_jobs
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        body = json.loads(handler.rfile.read(size) or b'{}') if 0 <= size <= 65536 else None
        if not isinstance(body, dict):
            raise ValueError()
    except (ValueError, UnicodeDecodeError):
        return handler.send(400, {'error': 'JSON 본문이 필요합니다.'})
    try:
        store = _ready(_store(controller))
        actor = 'admin'
        if handler.path == PREFIX + 'sync':
            from .gt_store import food_names
            from .trends_explore import RECORD_DIR, FileTrendsExploreStore
            listed = _foods(foods)
            now = store.now()
            report = {'sync_csv': store.sync_csv(FileTrendsExploreStore(os.environ.get('TRENDS_EXPLORE_IMPORT_DIR') or RECORD_DIR).all(),
                                                 food_names(listed))}
            if gt_jobs.enabled():
                report['plan'] = gt_jobs.plan(store, listed, now)
                report['fulfilled'] = gt_jobs.fulfil(store, now)
            report['suggested'] = gt_jobs.suggest_due(store, listed, now)
            return handler.send(200, _json(report))
        if handler.path == PREFIX + 'circuit':
            from .gt_adapters import ADAPTERS
            adapter, reason = body.get('adapter'), str(body.get('reason') or '').strip()
            if adapter not in ADAPTERS or not reason:
                return handler.send(400, {'error': '어댑터와 확인 내용(사유)을 입력하세요.'})
            store.set_circuit(adapter, 'CLOSED', reason, actor)
            return handler.send(200, {'closed': adapter})
        if handler.path in (PREFIX + 'suggestions/submit', PREFIX + 'suggestions/dismiss'):
            key = str(body.get('suggestion_key') or '')
            rows = [s for s in store.suggestions('SUGGESTED', 1000) if s['suggestion_key'] == key]
            if not rows:
                return handler.send(404, {'error': '제안이 없거나 이미 처리되었습니다.'})
            if handler.path.endswith('/dismiss'):
                store.mark_suggestion(key, 'DISMISSED', actor)
                return handler.send(200, {'dismissed': key})
            if foods is None:
                return handler.send(503, {'error': '음식 서비스 미연결'})
            s = rows[0]
            kind = body.get('entity_kind') or 'DISH'
            cand = foods.command('submit', {'request_key': 'gt-suggestion:' + key[:100], 'name': s['label'],
                                            'entity_kind': kind, 'aliases': [],
                                            'description': 'Google 트렌드 연관 %s(%s, 기준 검색어 "%s", %s 수집). 검색어라는 이유만으로 승인하지 않음.'
                                                           % ('급상승 검색어' if s['section'] == 'RISING' else '인기 검색어', s['label'],
                                                              s['source_keyword'], s['last_seen_on'])})
            store.mark_suggestion(key, 'SUBMITTED', actor, cand.get('candidate_id'))
            return handler.send(200, {'submitted': key, 'candidate_id': cand.get('candidate_id')})
        return handler.send(404, {'error': '경로 없음'})
    except FoodError as exc:
        return handler.send(exc.status, {'error': str(exc)})
