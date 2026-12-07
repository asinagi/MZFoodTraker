"""Admin routes for Google Trends Explore CSV imports (manual files only; nothing is fetched from Google).

GET  /api/trends-explore            imports (summary rows, newest retrieval first) and the number of unreadable files
POST /api/trends-explore/import     {csv_text, file_name, retrieved_on, geo, period_label, search_property, food_ids[], note}
POST /api/trends-explore/delete     {import_id}
"""
import json

from .trends_explore import FileTrendsExploreStore, ImportRejected, build_record, summary


def get(handler, store, path, params):
    if path != '/api/trends-explore':
        return handler.send(404, {'error': '경로 없음'})
    return handler.send(200, {'items': [summary(r) for r in store.all()], 'unreadable_files': store.broken()})


def _active_food(foods, food_id):
    try:
        food = foods.food(food_id)
    except Exception:
        return False
    return bool(food) and food.get('status') == 'ACTIVE'


def post(handler, store, foods):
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
            record = build_record(body.get('csv_text'), file_name=body.get('file_name') or '', retrieved_on=body.get('retrieved_on'),
                                  geo=body.get('geo') or '', period_label=body.get('period_label') or '',
                                  search_property=body.get('search_property') or 'web', food_ids=food_ids, note=body.get('note'))
            missing = [f for f in record['food_ids'] if not _active_food(foods, f)]
            if missing:
                raise ImportRejected('unknown_food', '승인된 활성 음식이 아닌 ID가 있습니다: ' + ', '.join(missing))
            store.put(record)
        except ImportRejected as error:
            return handler.send(409 if error.reason == 'duplicate' else 400, {'error': str(error), 'reason': error.reason})
        return handler.send(200, {'imported': summary(record)})
    if handler.path == '/api/trends-explore/delete':
        try:
            deleted = store.delete(body.get('import_id') or '')
        except ValueError:
            return handler.send(400, {'error': '가져오기 ID 형식이 올바르지 않습니다.'})
        return handler.send(200 if deleted else 404, {'deleted': deleted})
    return handler.send(404, {'error': '경로 없음'})


def default_store():
    return FileTrendsExploreStore()
