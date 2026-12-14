"""TREND-UPGRADE-2 admin routes (/api/trend-admin/*) of the admin server. GET reads; POST needs the admin token (api.py).

GET  /api/trend-admin/overview              mode, gates, state counts, LLM usage/budget/errors per model, recent decisions
GET  /api/trend-admin/candidates?state=     candidate list with LLM verdict, gates, next review
GET  /api/trend-admin/terms/<term_id>       one candidate: judgements, decisions, events, evidence (admin only), jobs
GET  /api/trend-admin/worker                the trend worker's status file (Operational Monitor)
GET  /api/trend-admin/policy                source policy and LLM transfer levels
GET  /api/trend-admin/labels                admin decisions as evaluation labels (name + label only)
GET  /api/trend-admin/v2                    trend-v2.0: every food's scores, lifecycle, public status, the TOP snapshot, transitions,
                                            the v2 settings and their history (2026-12-14, F08)
GET  /api/trend-admin/v2/foods/<food_id>    one food's evaluated days, episodes and events
GET  /api/trend-admin/candidate-lists?type= the candidate lists (admin-only since 2026-12-14) and the legacy food lists
GET  /api/trend-admin/candidate/<term_id>   one candidate's detail (formerly the public /trends/candidates/<id>)
POST /api/trend-admin/<approve|reject|revoke|undo_merge|override|requeue|setting|setting_rollback|v2_lifecycle>
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from .food_service import FoodError
from .paths import PROJECT_ROOT

PREFIX = '/api/trend-admin/'


def _admin(controller):
    from .trend_admin import TrendAdmin
    from .trend_store import TrendStore
    execution = getattr(controller, 'execution', None)
    db = getattr(execution, 'db', None)
    if db is None or not hasattr(db, 'transaction'):
        raise FoodError('유행 탐지 관리는 Oracle 런타임에서만 씁니다.', 503)
    store = TrendStore(db, getattr(execution, 'now', None))
    if not store.ready():
        raise FoodError('유행 탐지 스키마가 아직 없습니다(trend 워커가 처음 시작할 때 만듭니다).', 503)
    bridge = SimpleNamespace(run=controller.trend_bridge) if hasattr(controller, 'trend_bridge') else None
    return TrendAdmin(store, clock=getattr(execution, 'now', None), bridge=bridge)


def _worker_status():
    path = Path(os.environ.get('MZ_DATA_DIR') or PROJECT_ROOT / 'data') / 'run' / 'trend-worker.json'
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'worker': 'trend', 'status': 'NO_STATUS_FILE'}


def _clean(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def get(handler, controller, path, params):
    try:
        name = path[len(PREFIX):]
        if name == 'worker':
            return handler.send(200, _worker_status())
        admin = _admin(controller)
        if name == 'overview':
            result = admin.overview()
        elif name == 'candidates':
            result = {'items': admin.candidates(params.get('state', [None])[0])}
        elif name.startswith('terms/'):
            result = admin.term(name.split('/', 1)[1])
        elif name == 'policy':
            result = admin.policy()
        elif name == 'labels':
            result = {'items': admin.export_labels()}
        elif name == 'v2':
            result = admin.v2()
        elif name.startswith('v2/foods/'):
            result = admin.v2_food(name.split('/', 2)[2])
        elif name == 'candidate-lists':
            result = admin.candidate_lists(params.get('type', ['new_candidates'])[0], params.get('limit', ['30'])[0])
        elif name.startswith('candidate/'):
            result = admin.candidate_detail(name.split('/', 1)[1])
        else:
            raise FoodError('경로를 찾을 수 없습니다.', 404)
        return handler.send(200, _clean(result))
    except FoodError as exc:
        return handler.send(exc.status, {'error': str(exc)})


def post(handler, controller):
    try:
        if urlsplit('http://' + handler.headers.get('Host', '')).hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise FoodError('로컬 주소에서 요청하세요.', 403)
        size = int(handler.headers.get('Content-Length', '0'))
        if not 1 <= size <= 16384:
            raise FoodError('요청 크기를 확인하세요.', 413)
        if handler.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            raise FoodError('JSON을 사용하세요.', 415)
        body = json.loads(handler.rfile.read(size))
        action = handler.path[len(PREFIX):]
        result = _admin(controller).act(action, body)
        return handler.send(200, _clean(result))
    except FoodError as exc:
        return handler.send(exc.status, {'error': str(exc)})
    except (ValueError, TypeError):
        return handler.send(400, {'error': '요청 형식을 확인하세요.'})
