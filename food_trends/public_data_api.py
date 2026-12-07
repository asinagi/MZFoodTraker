"""FS-ORACLE-1: the app API's /api/v1/public-data routes over the fs_* tables (식품안전나라 I1250·C002 in Oracle).

Read-only: every request runs in a READ ONLY transaction and never calls the provider (the server's automatic loop and an
operator's explicit command are the only writers, food_trends.public_data). Mixed into app_api.AppApi, whose parameter,
cursor and error conventions these routes follow; paging happens in the database (OFFSET/FETCH) with the same opaque
cursor format as the other list routes.
"""
import base64
import json
import re
from contextlib import contextmanager

from .public_data import PublicDataReader, PublicDataStore
from .target_db import TargetError

PREFIX = '/api/v1/public-data'
ROUTES = (
    (re.compile(PREFIX + r'/products'), 'pd_products',
     ('q', 'food_id', 'match', 'food_type_id', 'maker_id', 'ingredient_id', 'reported_from', 'reported_to', 'production', 'sort',
      'limit', 'cursor')),
    (re.compile(PREFIX + r'/products/([^/]+)'), 'pd_product', ()),
    (re.compile(PREFIX + r'/ingredients'), 'pd_ingredients', ('q', 'kind', 'food_id', 'limit', 'cursor')),
    (re.compile(PREFIX + r'/makers'), 'pd_makers', ('q', 'food_id', 'limit', 'cursor')),
    (re.compile(PREFIX + r'/food-types'), 'pd_food_types', ('food_id',)),
    (re.compile(PREFIX + r'/status'), 'pd_status', ()),
    (re.compile(PREFIX + r'/foods/([^/]+)/analysis'), 'pd_analysis', ('match',)),
)
MATCHES = ('core', 'derived', 'other')
ANALYSIS_BASES = {'core': ('core',), 'core_and_derived': ('core', 'derived')}
INGREDIENT_KINDS = ('INGREDIENT', 'ADDITIVE', 'WATER', 'COMPOSITE_LABEL')
REPORT_NO = re.compile(r'[0-9]{1,20}')
IDS = {'food_type_id': re.compile(r'FT_[0-9a-f]{24}'), 'maker_id': re.compile(r'LCNS_[0-9A-Za-z-]{1,40}'),
       'ingredient_id': re.compile(r'ING_[0-9a-f]{24}')}
DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
PROVIDER = {
    'name': '식품의약품안전처 식품안전나라',
    'datasets': ['I1250', 'C002'],
    'scope': 'APPROVED_FOOD_NAMES',
    'notes': ['승인된 음식의 이름·별칭으로 제품명을 검색한 결과만 저장합니다(식품안전나라 전체 데이터가 아님).',
              '품목제조보고 건수는 판매량·소비량이 아닙니다. 보고일은 실제 출시일과 다를 수 있습니다.',
              '음식과 제품의 연결은 제품명 규칙으로 추정한 것입니다(core: 음식 자체·변형, derived: 그 맛·스타일의 다른 제품).'],
}


class PublicDataSource:
    """Read sessions over one target's fs_* tables. The schema check is cached once it passes (it cannot go back)."""

    def __init__(self, db):
        self.db = db
        self._ready = False

    @property
    def storage(self):
        return 'oracle' if self.db.dialect == 'oracle' else 'sqlite_stand_in'

    @contextmanager
    def read(self):
        from .analytics_reader import AnalyticsUnavailable
        try:
            with self.db.transaction() as tx:
                if self.db.dialect == 'oracle':
                    tx.execute('SET TRANSACTION READ ONLY')
                if not self._ready:
                    self._ready = PublicDataStore(self.db).ready(tx)
                if not self._ready:
                    raise AnalyticsUnavailable('public_data_not_ready')
                yield PublicDataReader(tx, self.db.dialect)
        except TargetError:
            raise AnalyticsUnavailable('storage_unavailable') from None


class PublicDataRoutes:
    """Route handlers for AppApi (self: an AppApi with .public_data, a PublicDataSource or None)."""

    def _pd(self):
        from .analytics_reader import AnalyticsUnavailable
        if getattr(self, 'public_data', None) is None:
            if getattr(self, 'data_mode', None) == 'mock':   # every mock-mode server serves the same synthetic rows ([MOCK])
                from .app_mock import shared_mock_public_data
                self.public_data = shared_mock_public_data()
                return self.public_data
            raise AnalyticsUnavailable('public_data_not_configured')
        return self.public_data

    @staticmethod
    def _pd_error(name, reason, values=None):
        from .app_errors import ApiError, detail   # not .app_api: the server runs that module as __main__
        return ApiError('INVALID_PARAMETER', [detail(name, reason, values)] if values else [detail(name, reason)])

    def _pd_text(self, params, name):
        if name not in params:
            return None
        value = ' '.join(params[name].split())
        if any(ord(c) < 32 for c in params[name]):
            raise self._pd_error(name, 'invalid_format')
        if not 1 <= len(value) <= 100:
            raise self._pd_error(name, 'out_of_range')
        return value

    def _pd_id(self, params, name):
        if name not in params:
            return None
        if not IDS[name].fullmatch(params[name]):
            raise self._pd_error(name, 'invalid_format')
        return params[name]

    def _pd_food(self, params, name='food_id'):
        """An approved food's ID (a merged ID resolves to its target; unknown -> 404 FOOD_NOT_FOUND) or None."""
        if name not in params:
            return None
        return self.analytics.food(self._food_id(params[name]))['food_id']

    def _pd_day(self, params, name):
        from .analytics_service import parse_day
        if name not in params:
            return None
        if not DAY.fullmatch(params[name]):
            raise self._pd_error(name, 'invalid_format')
        try:
            return parse_day(params[name]).isoformat()
        except ValueError:
            raise self._pd_error(name, 'invalid_format') from None

    def _pd_page(self, route, params, offset, limit, total):
        more = offset + limit < total
        state = {'v': 1, 'o': offset + limit, 'f': self._fingerprint(route, params), 'e': None}
        cursor = base64.urlsafe_b64encode(json.dumps(state, separators=(',', ':')).encode()).rstrip(b'=').decode() if more else None
        return {'limit': limit, 'total_items': total, 'has_more': more, 'next_cursor': cursor}

    def _pd_provider(self):
        return dict(PROVIDER, storage=self._pd().storage)

    # routes -------------------------------------------------------

    def _pd_products(self, params):
        source = self._pd()
        filters = {'q': self._pd_text(params, 'q'), 'food_id': self._pd_food(params),
                   'match': self._choice(params, 'match', list(MATCHES)),
                   'food_type_id': self._pd_id(params, 'food_type_id'), 'maker_id': self._pd_id(params, 'maker_id'),
                   'ingredient_id': self._pd_id(params, 'ingredient_id'),
                   'reported_from': self._pd_day(params, 'reported_from'), 'reported_to': self._pd_day(params, 'reported_to'),
                   'production': self._choice(params, 'production', ['active', 'ended'])}
        if filters['match'] and not filters['food_id']:
            raise self._pd_error('match', 'requires_parameter', ['food_id'])
        if filters['reported_from'] and filters['reported_to'] and filters['reported_from'] > filters['reported_to']:
            raise self._pd_error('reported_to', 'out_of_range')
        sort = self._choice(params, 'sort', ['recent', 'name'], 'recent')
        limit, (offset, _) = self._limit(params), self._cursor('pd_products', params)
        with source.read() as reader:
            items, total = reader.products(filters, offset, limit, sort)
        query = dict(filters, sort=sort)
        return {'data': {'items': items, 'query': query, 'provider': self._pd_provider()},
                'page': self._pd_page('pd_products', params, offset, limit, total)}

    def _pd_product(self, report_no, params):
        from .app_errors import ApiError, detail
        if not REPORT_NO.fullmatch(report_no):
            raise ApiError('INVALID_PARAMETER', [detail('report_no', 'invalid_format')])
        with self._pd().read() as reader:
            item = reader.product(report_no)
        if item is None:
            raise ApiError('PRODUCT_NOT_FOUND', [detail('report_no', 'not_found')])
        return {'data': dict(item, provider=self._pd_provider())}

    def _pd_ingredients(self, params):
        source = self._pd()
        q, food_id = self._pd_text(params, 'q'), self._pd_food(params)
        kind = self._choice(params, 'kind', list(INGREDIENT_KINDS))
        limit, (offset, _) = self._limit(params), self._cursor('pd_ingredients', params)
        with source.read() as reader:
            items, total = reader.ingredients(q, kind, food_id, offset, limit)
        query = {'q': q, 'kind': kind, 'food_id': food_id}
        return {'data': {'items': items, 'query': query, 'provider': self._pd_provider()},
                'page': self._pd_page('pd_ingredients', params, offset, limit, total)}

    def _pd_makers(self, params):
        source = self._pd()
        q, food_id = self._pd_text(params, 'q'), self._pd_food(params)
        limit, (offset, _) = self._limit(params), self._cursor('pd_makers', params)
        with source.read() as reader:
            items, total = reader.makers(q, food_id, offset, limit)
        query = {'q': q, 'food_id': food_id}
        return {'data': {'items': items, 'query': query, 'provider': self._pd_provider()},
                'page': self._pd_page('pd_makers', params, offset, limit, total)}

    def _pd_food_types(self, params):
        source = self._pd()
        food_id = self._pd_food(params)
        with source.read() as reader:
            items = reader.food_types(food_id)
        return {'data': {'items': items, 'query': {'food_id': food_id}, 'provider': self._pd_provider()}}

    def _pd_status(self, params):
        with self._pd().read() as reader:
            stats = reader.stats()
        stats.pop('storage', None)
        return {'data': dict(stats, provider=self._pd_provider())}

    def _pd_analysis(self, food_id, params):
        """Per-month and per-year series of one food's linked products. NOT_COLLECTED (empty series) until the food's
        first successful sync: no number is made up for a food that was never searched."""
        source = self._pd()
        food = self.analytics.food(self._food_id(food_id))
        basis = self._choice(params, 'match', list(ANALYSIS_BASES), 'core')
        ref = {k: food[k] for k in ('food_id', 'canonical_name', 'entity_kind')}
        with source.read() as reader:
            synced = reader.synced(food['food_id'])
            series = reader.food_analysis(food['food_id'], ANALYSIS_BASES[basis]) if synced else None
        data = {'food': ref, 'state': 'COLLECTED' if synced else 'NOT_COLLECTED', 'match': basis,
                'last_success_at': (synced or {}).get('last_success_at'), 'monthly': [], 'food_types_by_year': [], 'ingredients_by_year': []}
        if series:
            data.update({k: series[k] for k in ('monthly', 'food_types_by_year', 'ingredients_by_year')})
        return {'data': dict(data, provider=self._pd_provider())}
