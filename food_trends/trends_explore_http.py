"""Admin routes for Google Trends Explore CSV imports (manual files only; nothing is fetched from Google).

GET  /api/trends-explore            imports (summary rows, newest retrieval first) and the number of unreadable files
GET  /api/trends-explore/plan       the downloads that cover every approved food (Explore URLs, file names, what is imported)
POST /api/trends-explore/import     {csv_text, file_name, retrieved_on, plan_id, encoding, note}
                                    or, without a plan row: {csv_text, file_name, retrieved_on, geo, period_label,
                                    search_property, food_ids[], note}
POST /api/trends-explore/delete     {import_id}

With an Oracle runtime whose gt_* schema exists (GT-PIPELINE-1), an import is also loaded into gt_* right away and a
delete withdraws it there; a failure there never fails the import (the trend worker's explore step syncs again).
"""
import json
import logging

from .trends_explore import PLAN_PERIODS, FileTrendsExploreStore, ImportRejected, build_plan, build_record, summary


def plan_foods(foods):
    """ACTIVE foods with every ACTIVE alias (all scopes: a matching-only alias is still a name people search)."""
    out = []
    for food in foods.foods():
        if food.get('status') != 'ACTIVE':
            continue
        aliases = [a['surface_form'] for a in food.get('approved_aliases') or [] if a.get('surface_form')]
        out.append({'food_id': food['food_id'], 'canonical_name': food['canonical_name'], 'aliases': aliases})
    return out


def get(handler, store, path, params, foods=None):
    if path == '/api/trends-explore/plan':
        if foods is None:
            return handler.send(503, {'error': '음식 서비스 미연결'})
        rows = build_plan(plan_foods(foods), store.all())
        return handler.send(200, {'rows': rows, 'periods': {k: v['label'] for k, v in PLAN_PERIODS.items()},
                                  'done': sum(1 for r in rows if r['done']), 'total': len(rows)})
    if path != '/api/trends-explore':
        return handler.send(404, {'error': '경로 없음'})
    return handler.send(200, {'items': [summary(r) for r in store.all()], 'unreadable_files': store.broken()})


def _active_food(foods, food_id):
    try:
        food = foods.food(food_id)
    except Exception:
        return False
    return bool(food) and food.get('status') == 'ACTIVE'


def _gt(execution):
    """The gt store of the admin server's Oracle runtime, or None (SQLite runtime, schema not migrated)."""
    db = getattr(getattr(execution, 'execution', None), 'db', None)
    if db is None or not hasattr(db, 'transaction'):
        return None
    from .gt_store import GtStore
    gt = GtStore(db)
    return gt if gt.ready() else None


def _gt_load(execution, record, foods):
    try:
        gt = _gt(execution)
        if gt is None:
            return None
        from .gt_model import from_csv_record
        from .gt_store import food_names
        return gt.load(from_csv_record(record, food_names=food_names(foods.foods())), details={'source': 'admin_import'})['outcome']
    except Exception as exc:  # the file import stands; the next sync retries
        logging.getLogger(__name__).warning('gt load after import failed: %s', type(exc).__name__)
        return 'DEFERRED'


def _gt_withdraw(execution, import_id):
    try:
        gt = _gt(execution)
        return gt.withdraw('MANUAL_CSV', import_id) if gt is not None else None
    except Exception as exc:
        logging.getLogger(__name__).warning('gt withdraw failed: %s', type(exc).__name__)
        return None


def post(handler, store, foods, execution=None):
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if not 0 < size <= 1 << 20:
            return handler.send(413, {'error': '요청이 너무 큽니다(최대 1MB).'})
        body = json.loads(handler.rfile.read(size))
        if not isinstance(body, dict):
            raise ValueError()
    except (ValueError, UnicodeDecodeError):
        return handler.send(400, {'error': 'JSON 본문이 필요합니다.'})
    if handler.path == '/api/trends-explore/import':
        try:
            food_ids = body.get('food_ids') or []
            if not isinstance(food_ids, list):
                raise ImportRejected('invalid_food', '연결할 음식 ID 목록이 올바르지 않습니다.')
            plan = None
            if body.get('plan_id') is not None:
                plan = next((r for r in build_plan(plan_foods(foods), store.all()) if r['plan_id'] == body.get('plan_id')), None)
                if plan is None:
                    raise ImportRejected('unknown_plan', '조회 계획에 없는 행입니다. 계획을 새로 불러오세요.')
            record = build_record(body.get('csv_text'), file_name=body.get('file_name') or '', retrieved_on=body.get('retrieved_on'),
                                  geo=body.get('geo') or '', period_label=body.get('period_label') or '',
                                  search_property=body.get('search_property') or 'web', food_ids=food_ids, note=body.get('note'),
                                  plan=plan, encoding=str(body.get('encoding') or 'utf-8'))
            missing = [f for f in record['food_ids'] if not _active_food(foods, f)]
            if missing:
                raise ImportRejected('unknown_food', '승인된 활성 음식이 아닌 ID가 있습니다: ' + ', '.join(missing))
            store.put(record)
        except ImportRejected as error:
            return handler.send(409 if error.reason in ('duplicate', 'already_imported') else 400, {'error': str(error), 'reason': error.reason})
        return handler.send(200, {'imported': summary(record), 'gt_load': _gt_load(execution, record, foods)})
    if handler.path == '/api/trends-explore/delete':
        try:
            deleted = store.delete(body.get('import_id') or '')
        except ValueError:
            return handler.send(400, {'error': '가져오기 ID 형식이 올바르지 않습니다.'})
        if deleted:
            _gt_withdraw(execution, body.get('import_id'))
        return handler.send(200 if deleted else 404, {'deleted': deleted})
    return handler.send(404, {'error': '경로 없음'})


def default_store():
    return FileTrendsExploreStore()
