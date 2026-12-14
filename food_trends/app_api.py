"""B8 mobile app API: read-only /api/v1 over FoodAnalytics (docs/app-api/openapi.yaml).

Separate from the admin server (api.py): GET/HEAD/OPTIONS only, no admin token (a request that carries
one is refused), no writes and no outbound calls. AppApi.handle() is the whole request contract
(host check, method, route, strict parameters, envelope, errors), so the HTTP adapter, the mock server,
the example generator and the tests all exercise the same code. The database server binds to loopback.
"""
import argparse
import base64
import hashlib
import ipaddress
import json
import logging
import os
import re
import sys
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from . import app_contract as contract
from .analytics_reader import AnalyticsUnavailable, SQLiteAnalyticsStore, TargetAnalyticsStore
from .analytics_service import B8_SOURCES, FoodAnalytics, FoodNotFound, SourceNotRankable, parse_day, stamp
from .api import LOOPBACK, TOKEN_HEADER
from .app_errors import ApiError, detail  # one class whether this module is imported or run as __main__
from .classifier import normalize
from .public_data_api import ROUTES as PUBLIC_DATA_ROUTES, PublicDataRoutes

ALLOW = 'GET, HEAD, OPTIONS'
MIN_DAY = date(2000, 1, 1)
FOOD_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
PUBLIC_SUPPLY_DIR = Path(__file__).resolve().parent.parent / 'data' / 'foodsafety' / 'by_food'
ROUTES = ((re.compile(r'/api/v1/health'), 'health', ()),
          (re.compile(r'/api/v1/foods'), 'foods', ('q', 'kind', 'sort', 'limit', 'cursor')),
          (re.compile(r'/api/v1/foods/([^/]+)'), 'food', ()),
          (re.compile(r'/api/v1/foods/([^/]+)/timeline'), 'timeline', ('period', 'end_date', 'granularity', 'source')),
          (re.compile(r'/api/v1/foods/([^/]+)/metrics'), 'metrics', ('period', 'end_date', 'source')),
          (re.compile(r'/api/v1/foods/([^/]+)/public-supply'), 'public_supply', ()),
          (re.compile(r'/api/v1/foods/([^/]+)/videos'), 'videos', ('limit',)),
          (re.compile(r'/api/v1/foods/([^/]+)/search-interest'), 'search_interest', ('period', 'device', 'gender', 'age')),
          (re.compile(r'/api/v1/foods/([^/]+)/instagram-insights'), 'instagram_insights', ()),
          (re.compile(r'/api/v1/foods/([^/]+)/trends-explore'), 'trends_explore', ()),
          (re.compile(r'/api/v1/foods/([^/]+)/search-trends'), 'search_trends', ()),  # GT-PIPELINE-1 (gt_api over gt_*)
          (re.compile(r'/api/v1/foods/([^/]+)/trend'), 'food_trend', ()),  # TREND-UPGRADE (trend_public)
          (re.compile(r'/api/v1/trends/top'), 'trend_top', ('limit',)),  # trend-v2.0 public lists (2026-12-14, F06)
          (re.compile(r'/api/v1/trends/lists'), 'trend_lists', ('type', 'limit')),  # legacy, approved-food types only
          # /trends/candidates/{id} (2026-12-10) is admin-only since 2026-12-14 (F06): unverified names are not public
          (re.compile(r'/api/v1/trends/rankings'), 'rankings', ('source', 'metric', 'period', 'end_date', 'kind', 'include_zero', 'limit', 'cursor')),
          (re.compile(r'/api/v1/sources/status'), 'status', ('period',))) + PUBLIC_DATA_ROUTES  # /api/v1/public-data/* (fs_* tables)
MOCK_NOTICE = '가상 데이터입니다. 실제 유행 분석 결과가 아닙니다.'
TEST_NOTICE = 'Mock 수집 회차로 만든 테스트 데이터입니다. 실제 유행 분석 결과가 아닙니다.'


def host_allowed(host):
    """Loopback names or IP literals only: a DNS-rebinding page cannot present an IP literal as Host."""
    if host is None:
        return True
    try:
        name = urlsplit('http://' + host).hostname
    except ValueError:
        return False
    if name in LOOPBACK:
        return True
    try:
        ipaddress.ip_address(name or '')
        return True
    except ValueError:
        return False


class AppApi(PublicDataRoutes):
    def __init__(self, analytics, data_mode='database', public_supply=None, naver=None, trends_explore=None, trends=None,
                 public_data=None, gt=None):
        """public_supply: get(food_id) -> 식품안전나라 기록 또는 None (public_supply.FilePublicSupply). 없으면 모두 NOT_COLLECTED."""
        if data_mode not in ('database', 'mock'):
            raise ValueError('data_mode must be database or mock')
        self.analytics, self.data_mode, self.public_supply = analytics, data_mode, public_supply
        self.naver = naver  # naver_ondemand.NaverOnDemand: the only route that calls an external API, on a user's request
        self.trends_explore = trends_explore  # trends_explore.FileTrendsExploreStore: operator-imported Google Trends CSV (read only)
        self.trends = trends  # trend_public.TrendPublic: stored trend lists and scores (read-only); None = not configured
        self.public_data = public_data  # public_data_api.PublicDataSource: the fs_* tables (식품안전나라 I1250·C002) on the target
        self.gt = gt  # gt_store.GtStore: Google Trends Explore batches (gt_*, read only); None or no schema = NOT_COLLECTED

    def meta(self):
        notice = None
        if self.data_mode == 'mock':
            notice = MOCK_NOTICE
        elif self.analytics.origin == 'mock':
            notice = TEST_NOTICE
        return {'api_version': contract.API_VERSION, 'data_mode': self.data_mode, 'observation_origin': self.analytics.origin,
                'generated_at': stamp(self.analytics.now()), 'timezone': contract.TIMEZONE, 'notice': notice}

    def handle(self, method, target, headers=None):
        """(status, body, extra headers) for one request. headers: mapping of request header names to values."""
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        try:
            if not host_allowed(headers.get('host')):
                raise ApiError('FORBIDDEN_HOST', [detail('Host', 'not_ip_or_localhost')])
            if TOKEN_HEADER.lower() in headers:
                raise ApiError('ADMIN_TOKEN_NOT_ACCEPTED', [detail(TOKEN_HEADER, 'forbidden_header')])  # the value is never read
            if method not in ('GET', 'HEAD'):
                raise ApiError('METHOD_NOT_ALLOWED', [detail(None, 'method_not_allowed', ALLOW.split(', '))], {'Allow': ALLOW})
            simulated = headers.get('x-mock-error') if self.data_mode == 'mock' else None
            if simulated in ('500', '503'):
                code = 'INTERNAL_ERROR' if simulated == '500' else 'DATA_UNAVAILABLE'
                raise ApiError(code, [detail('X-Mock-Error', 'mock_simulated')])
            url = urlsplit(target)
            for pattern, route, allowed in ROUTES:
                match = pattern.fullmatch(url.path)
                if match:
                    params = self._params(url.query, allowed)
                    body = getattr(self, '_' + route)(*match.groups(), params)
                    return 200, dict(body, meta=self.meta()), {}
            raise ApiError('ROUTE_NOT_FOUND', [detail(None, 'unknown_route')])
        except ApiError as error:
            return error.status, self._error(error.code, error.details, error.message), error.headers
        except FoodNotFound:
            return 404, self._error('FOOD_NOT_FOUND', [detail('food_id', 'not_found')]), {}
        except SourceNotRankable as error:
            return 422, self._error('SOURCE_NOT_RANKABLE', [detail('source', error.reason, B8_SOURCES)]), {}
        except AnalyticsUnavailable as error:
            return 503, self._error('DATA_UNAVAILABLE', [detail(None, error.reason)]), {}
        except Exception:
            logging.exception('app API request failed')  # details stay in the server log, never in the response
            return 500, self._error('INTERNAL_ERROR', [detail(None, 'internal')]), {}

    def _error(self, code, details, message=None):
        return {'error': {'code': code, 'message': message or contract.ERRORS[code][1], 'details': details}, 'meta': self.meta()}

    # Parameters: unknown, repeated or malformed values are refused instead of silently ignored.

    @staticmethod
    def _params(query, allowed):
        params = {}
        for key, value in parse_qsl(query, keep_blank_values=True):
            if key not in allowed:
                raise ApiError('INVALID_PARAMETER', [detail(key, 'unknown_parameter', allowed)])
            if key in params:
                raise ApiError('INVALID_PARAMETER', [detail(key, 'repeated_parameter')])
            params[key] = value
        return params

    @staticmethod
    def _choice(params, name, values, default=None, required=False):
        if name not in params:
            if required:
                raise ApiError('INVALID_PARAMETER', [detail(name, 'required', values)])
            return default
        if params[name] not in values:
            raise ApiError('INVALID_PARAMETER', [detail(name, 'unsupported_value', values)])
        return params[name]

    def _period(self, params, default):
        return contract.PERIODS[self._choice(params, 'period', list(contract.PERIODS), default)]

    def _end(self, params, default=None):
        if 'end_date' not in params:
            return default or self.analytics.default_end()
        try:
            end = parse_day(params['end_date'])
        except ValueError:
            raise ApiError('INVALID_PARAMETER', [detail('end_date', 'invalid_format')]) from None
        if not MIN_DAY <= end <= self.analytics.today():
            raise ApiError('INVALID_PARAMETER', [detail('end_date', 'out_of_range')])
        return end

    @staticmethod
    def _food_id(food_id):
        if not FOOD_ID.fullmatch(food_id):
            raise ApiError('INVALID_PARAMETER', [detail('food_id', 'invalid_format')])
        return food_id

    @staticmethod
    def _limit(params):
        raw = params.get('limit', '20')
        if not re.fullmatch(r'\d{1,4}', raw):
            raise ApiError('INVALID_PARAMETER', [detail('limit', 'invalid_format')])
        if not 1 <= int(raw) <= 100:
            raise ApiError('INVALID_PARAMETER', [detail('limit', 'out_of_range')])
        return int(raw)

    @staticmethod
    def _fingerprint(route, params):
        fixed = {k: v for k, v in params.items() if k not in ('cursor', 'limit')}
        return hashlib.sha256(json.dumps([route, sorted(fixed.items())], ensure_ascii=False).encode()).hexdigest()[:16]

    def _cursor(self, route, params):
        """(offset, end_date carried from the first page or None). Cursors are opaque and bound to their query."""
        if 'cursor' not in params:
            return 0, None
        try:
            raw = params['cursor']
            state = json.loads(base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)))
            offset, end = state['o'], state.get('e')
            if state.get('v') != 1 or type(offset) is not int or offset < 0 or not (end is None or isinstance(end, str)):
                raise ValueError()
            end = parse_day(end) if end else None
        except (ValueError, KeyError, TypeError, AttributeError):  # binascii and JSON errors are ValueErrors
            raise ApiError('INVALID_CURSOR', [detail('cursor', 'malformed')]) from None
        if state.get('f') != self._fingerprint(route, params):
            raise ApiError('INVALID_CURSOR', [detail('cursor', 'mismatched_query')])
        return offset, end

    def _page(self, route, params, items, offset, limit, end=None):
        more = offset + limit < len(items)
        state = {'v': 1, 'o': offset + limit, 'f': self._fingerprint(route, params), 'e': end.isoformat() if end else None}
        cursor = base64.urlsafe_b64encode(json.dumps(state, separators=(',', ':')).encode()).rstrip(b'=').decode() if more else None
        return items[offset:offset + limit], {'limit': limit, 'total_items': len(items), 'has_more': more, 'next_cursor': cursor}

    # Routes

    def _health(self, params):
        ready = self.analytics.health()['schema_ready']
        return {'data': {'status': 'ok' if ready else 'unavailable', 'api_version': contract.API_VERSION, 'data_mode': self.data_mode,
                         'observation_origin': self.analytics.origin, 'schema_ready': ready}}

    def _foods(self, params):
        q = None
        if 'q' in params:
            if any(ord(c) < 32 for c in params['q']):
                raise ApiError('INVALID_PARAMETER', [detail('q', 'invalid_format')])
            q = normalize(params['q'])
            if not 1 <= len(q) <= 100:
                raise ApiError('INVALID_PARAMETER', [detail('q', 'out_of_range')])
        kind = self._choice(params, 'kind', list(contract.ENTITY_KINDS))
        sort = self._choice(params, 'sort', list(contract.SORTS), 'relevance' if q else 'name')
        if sort == 'relevance' and not q:
            raise ApiError('INVALID_PARAMETER', [detail('sort', 'requires_parameter', ['q'])])
        limit, (offset, _) = self._limit(params), self._cursor('foods', params)
        items, page = self._page('foods', params, self.analytics.foods(q, kind, sort), offset, limit)
        return {'data': {'items': items, 'query': {'q': q, 'kind': kind, 'sort': sort}}, 'page': page}

    def _food(self, food_id, params):
        return {'data': self.analytics.food(self._food_id(food_id))}

    def _timeline(self, food_id, params):
        food_id = self._food_id(food_id)
        days, end = self._period(params, '30d'), self._end(params)
        granularity = self._choice(params, 'granularity', ['day', 'week'], 'day')
        source = self._choice(params, 'source', list(contract.SOURCE_CODES))
        return {'data': self.analytics.timeline(food_id, days, end, granularity, source)}

    def _metrics(self, food_id, params):
        food_id = self._food_id(food_id)
        days, end = self._period(params, '7d'), self._end(params)
        return {'data': self.analytics.metrics(food_id, days, end, self._choice(params, 'source', list(contract.SOURCE_CODES)))}

    def _search_interest(self, food_id, params):
        """One NAVER DataLab request for this food, made because the user asked (detail screen). Nothing is stored."""
        from .naver_datalab import NaverError
        from .naver_ondemand import AGES, DEVICES, GENDERS, PERIODS as NAVER_PERIODS
        period = self._choice(params, 'period', list(NAVER_PERIODS), '30d')
        device = self._choice(params, 'device', list(DEVICES))
        gender = self._choice(params, 'gender', list(GENDERS))
        age = self._choice(params, 'age', list(AGES))
        detail_food = self.analytics.food(self._food_id(food_id))
        ref = {k: detail_food[k] for k in ('food_id', 'canonical_name', 'entity_kind')}
        if self.data_mode == 'mock':  # synthetic, marked origin=mock; the mock server never calls NAVER
            from .app_mock import mock_search_interest
            return {'data': mock_search_interest(ref, period, device, gender, age)}
        if self.naver is None:
            raise AnalyticsUnavailable('naver_not_configured')
        try:
            return {'data': self.naver.trend(ref, [a['text'] for a in detail_food['aliases']], period, device, gender, age)}
        except NaverError as error:
            reasons = {'not_configured': 'naver_not_configured', 'budget': 'naver_daily_budget', 'duplicate': 'naver_debounced', 'authentication': 'naver_authentication', 'rate_limit': 'naver_rate_limited'}
            raise AnalyticsUnavailable(reasons.get(error.kind, 'naver_upstream')) from None

    def _instagram_insights(self, food_id, params):
        """Post types, posting time, food hashtags used together and foods sharing posts (confirmed links, 30-day window)."""
        if self.data_mode == 'mock':  # synthetic, marked origin=mock
            from .app_mock import mock_instagram_insights
            detail_food = self.analytics.food(self._food_id(food_id))
            return {'data': mock_instagram_insights({k: detail_food[k] for k in ('food_id', 'canonical_name', 'entity_kind')})}
        return {'data': self.analytics.instagram_insights(self._food_id(food_id))}

    def _trends_explore(self, food_id, params):
        """Google Trends Explore CSV files an operator imported for this food. Each import stands alone (own 0-100 scale)."""
        from .trends_explore import NOTES, api_item
        food = self.analytics.food(self._food_id(food_id))  # a merged ID resolves to its target
        ids = [food['food_id']] + list(food.get('merged_food_ids') or [])
        store = self.trends_explore
        if store is None and self.data_mode == 'mock':
            from .app_mock import MockTrendsExplore
            store = MockTrendsExplore()
        records = store.for_food(ids) if store else []
        ref = {k: food[k] for k in ('food_id', 'canonical_name', 'entity_kind')}
        return {'data': {'food': ref, 'state': 'AVAILABLE' if records else 'NOT_COLLECTED',
                         'provider': {'name': 'Google 트렌드 Explore (운영자가 내려받은 CSV)',
                                      'origin': 'mock' if self.data_mode == 'mock' else 'manual_csv'},
                         'items': [api_item(r) for r in records[:20]], 'total_imports': len(records), 'notes': list(NOTES)}}

    def _search_trends(self, food_id, params):
        """Google Trends Explore, analysed per request (one batch = one scale): long-term panels, the stitched estimate,
        related queries/topics with their changes and the foods they name, regions, same-request comparisons."""
        from . import gt_api
        food = self.analytics.food(self._food_id(food_id))  # a merged ID resolves to its target
        ids = [food['food_id']] + list(food.get('merged_food_ids') or [])
        foods = self.analytics.foods()
        if self.data_mode == 'mock':
            from .app_mock import mock_search_trend_batches
            return {'data': gt_api.search_trends(food, mock_search_trend_batches(ids[0]), [], foods, origin='mock')}
        batches, stitches = [], []
        if self.gt is not None and self.gt.ready():
            batches = gt_api.from_store(self.gt, ids)
            stitches = [s for fid in ids for s in self.gt.stitches(fid)]
        return {'data': gt_api.search_trends(food, batches, stitches, foods)}

    def _videos(self, food_id, params):
        limit = self._limit(params) if 'limit' in params else 10
        if self.data_mode == 'mock':  # synthetic, marked origin=mock
            from .app_mock import mock_videos
            detail_food = self.analytics.food(self._food_id(food_id))
            return {'data': mock_videos({k: detail_food[k] for k in ('food_id', 'canonical_name', 'entity_kind')}, limit)}
        return {'data': self.analytics.videos(self._food_id(food_id), limit)}

    def _public_supply(self, food_id, params):
        from .public_supply import RecordUnreadable, api_data
        food = self.analytics.food(self._food_id(food_id))  # FoodNotFound -> 404; a merged ID resolves to its target
        supply = self.public_supply
        if supply is None and self.data_mode == 'mock':  # every mock-mode server (SQLite or target) serves the same synthetic records
            from .app_mock import MOCK_SUPPLY
            from .public_supply import StaticPublicSupply
            supply = StaticPublicSupply(MOCK_SUPPLY)
        try:
            record = supply.get(food['food_id']) if supply else None
        except RecordUnreadable as error:  # a broken record is an error, not NOT_COLLECTED
            raise AnalyticsUnavailable(error.reason) from None
        return {'data': api_data(food, record, origin='mock' if self.data_mode == 'mock' else 'live_api')}

    def _rankings(self, params):
        source = self._choice(params, 'source', list(contract.SOURCE_CODES), required=True)
        self._choice(params, 'metric', [contract.METRIC_CODE], contract.METRIC_CODE)
        days, kind = self._period(params, '7d'), self._choice(params, 'kind', list(contract.ENTITY_KINDS))
        include_zero = self._choice(params, 'include_zero', ['true', 'false'], 'false') == 'true'
        limit, (offset, carried) = self._limit(params), self._cursor('rankings', params)
        end = self._end(params, carried)  # a cursor keeps its first page's default end date across midnight
        data = self.analytics.rankings(source, days, end, kind, include_zero)
        data['items'], page = self._page('rankings', params, data['items'], offset, limit, end)
        return {'data': data, 'page': page}

    # TREND-UPGRADE: the trend worker's stored lists and scores (trend_public). No synthetic scores: mock mode answers 503.

    def _trend_reader(self):
        if self.data_mode == 'mock':
            raise AnalyticsUnavailable('not_available_in_mock')
        if self.trends is None:
            raise AnalyticsUnavailable('schema_not_ready')
        return self.trends

    def _trend_top(self, params):
        raw = params.get('limit', '10')
        if not re.fullmatch(r'\d{1,2}', raw):
            raise ApiError('INVALID_PARAMETER', [detail('limit', 'invalid_format')])
        if not 1 <= int(raw) <= 10:
            raise ApiError('INVALID_PARAMETER', [detail('limit', 'out_of_range')])
        return {'data': self._trend_reader().top(int(raw))}

    def _trend_lists(self, params):
        from .trend_public import PUBLIC_TYPES
        rank_type = self._choice(params, 'type', list(PUBLIC_TYPES), required=True)
        raw = params.get('limit', '10')
        if not re.fullmatch(r'\d{1,3}', raw):
            raise ApiError('INVALID_PARAMETER', [detail('limit', 'invalid_format')])
        if not 1 <= int(raw) <= 30:
            raise ApiError('INVALID_PARAMETER', [detail('limit', 'out_of_range')])
        return {'data': self._trend_reader().lists(rank_type, int(raw))}

    def _food_trend(self, food_id, params):
        reader = self._trend_reader()
        food = self.analytics.food(self._food_id(food_id))  # FoodNotFound -> 404; a merged ID resolves to its target
        return {'data': reader.food({k: food[k] for k in ('food_id', 'canonical_name', 'entity_kind')})}

    def _status(self, params):
        return {'data': self.analytics.sources_status(self._period(params, '7d'))}


class AppServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR can let two processes bind one port; fail instead (as api.LocalServer does).
    allow_reuse_address = os.name != 'nt'
    daemon_threads = True


def make_app_server(api, host='127.0.0.1', port=8020, cors_origins=(), any_origin=False, allow_lan=False, quiet=False):
    """HTTP adapter for AppApi. Non-loopback binding is only for the synthetic mock server (allow_lan)."""
    if host not in LOOPBACK and not allow_lan:
        raise ValueError('실제 데이터 앱 API는 루프백 주소에만 바인딩합니다.')
    allowed_origins = frozenset(cors_origins)

    class Handler(BaseHTTPRequestHandler):
        def version_string(self):
            return 'MZFoodTraker-AppAPI/1'  # no Python or OS version in responses

        def log_message(self, fmt, *args):
            if not quiet:
                super().log_message(fmt, *args)

        def _cors(self):
            origin = self.headers.get('Origin')
            if any_origin:
                return {'Access-Control-Allow-Origin': '*'}
            if origin in allowed_origins:
                return {'Access-Control-Allow-Origin': origin, 'Vary': 'Origin'}
            return {}

        def _respond(self, method):
            status, body, extra = api.handle(method, self.path, dict(self.headers.items()))
            payload = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            for name, value in {'Content-Type': 'application/json; charset=utf-8', 'Content-Length': str(len(payload)),
                                'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', **self._cors(), **extra}.items():
                self.send_header(name, value)
            self.end_headers()
            if method != 'HEAD':
                self.wfile.write(payload)

        def do_GET(self):
            self._respond('GET')

        def do_HEAD(self):
            self._respond('HEAD')

        def do_OPTIONS(self):
            if not host_allowed(self.headers.get('Host')):
                return self._respond('GET')  # same FORBIDDEN_HOST answer as any other request
            self.send_response(204)
            headers = {'Allow': ALLOW, 'Content-Length': '0', **self._cors()}
            if 'Access-Control-Allow-Origin' in headers:
                headers.update({'Access-Control-Allow-Methods': ALLOW, 'Access-Control-Allow-Headers': 'Accept, Content-Type',
                                'Access-Control-Max-Age': '600'})
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()

        def do_POST(self):
            length = self.headers.get('Content-Length', '0')
            self.rfile.read(min(int(length), 65536) if length.isdigit() else 0)  # drain a small body before refusing
            self._respond(self.command)

        do_PUT = do_PATCH = do_DELETE = do_POST

    return AppServer((host, port), Handler)


STORES = ('sqlite', 'oracle-test', 'oracle-production')


class StartRefused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def open_store(mode, database=None, environ=None):
    """(analytics store, close) for a server storage mode, chosen explicitly and never inferred.

    sqlite reads the given SQLite database; oracle-test reads the isolated Oracle test schema (ORACLE_TEST_*,
    environment test) through read-only transactions; oracle-production reads the approved production schema the same way
    (runtime_storage.oracle_production_repository) and is refused before any query without it. Nothing here runs DDL or migrations: a store whose schema is not current is refused.
    """
    if mode == 'sqlite':
        from .migrations import MigrationRequired
        from .storage import Storage
        try:
            return SQLiteAnalyticsStore(Storage(database)), lambda: None
        except MigrationRequired as exc:
            raise StartRefused(str(exc)) from None
    from .runtime_storage import select
    from .target_db import TargetError
    try:
        repo = select(mode, environ)
    except TargetError as exc:  # production refused, test schema not configured, driver missing
        raise StartRefused(exc.code) from None
    store = TargetAnalyticsStore(repo)
    if not store.ready():
        repo.db.close()
        raise StartRefused('target_schema_not_ready')
    return store, repo.db.close


def main(argv=None):
    parser = argparse.ArgumentParser(description='읽기 전용 앱 데이터 API (/api/v1). DB를 읽기 전용으로 열고 외부 API를 호출하지 않습니다.')
    parser.add_argument('--store', choices=STORES, default='sqlite',
                        help='저장소. sqlite(기본, --database 필요) | oracle-test(ORACLE_TEST_* 격리 테스트 스키마, 읽기 전용 트랜잭션) | '
                             'oracle-production(승인된 운영 스키마만, 읽기 전용)')
    parser.add_argument('--database', help='sqlite 저장소에서 읽을 SQLite DB 경로 (스키마가 최신이어야 함, 변경하지 않음)')
    parser.add_argument('--port', type=int, default=8020)
    parser.add_argument('--observation-origin', choices=('live_api', 'mock'), default='live_api',
                        help='집계에 넣을 관측 회차 origin. 운영은 live_api, Mock 수집 테스트 DB는 mock')
    parser.add_argument('--cors-origin', action='append', default=[], help='브라우저 웹앱 개발 Origin 허용 (여러 번 지정 가능)')
    parser.add_argument('--public-supply-dir', default=str(PUBLIC_SUPPLY_DIR),
                        help='식품안전나라 기록 폴더 (python -m food_trends.public_supply가 만든 파일, 읽기만 함)')
    parser.add_argument('--trends-explore-dir', default=None,
                        help='Google 트렌드 Explore CSV 가져오기 폴더 (관리자 화면이 쓴 파일, 읽기만 함). 기본 data/google_trends/explore')
    parser.add_argument('--naver-ondemand', action='store_true',
                        help='상세 화면의 NAVER 검색 관심도 조회 허용(사용자 요청 시 1회 외부 호출, 응답 저장 안 함, 일일 한도)')
    parser.add_argument('--naver-ledger', default=str(PUBLIC_SUPPLY_DIR.parents[1] / 'ops-prod' / 'run' / 'naver-ondemand.json'),
                        help='NAVER 일일 호출 수만 기록하는 파일(날짜와 횟수, 응답 없음)')
    args = parser.parse_args(argv)
    from pathlib import Path
    if args.store == 'sqlite':
        if not args.database:
            parser.error('sqlite 저장소에는 --database가 필요합니다')
        if not Path(args.database).is_file():
            parser.error('DB 파일이 없습니다: %s' % args.database)
    elif args.database:
        parser.error('--database는 sqlite 저장소에서만 사용합니다')
    try:
        store, close = open_store(args.store, args.database)
    except StartRefused as exc:
        print(json.dumps({'started': False, 'store': args.store, 'error': exc.reason}, ensure_ascii=False))
        return 2
    try:
        from .public_supply import FilePublicSupply
        naver = None
        if args.naver_ondemand:
            from .config import load_env
            from .naver_ondemand import from_env
            load_env()  # NAVER_DATALAB_* from .env (process variables first); never printed
            naver = from_env(args.naver_ledger)
        from .trends_explore import RECORD_DIR as TRENDS_EXPLORE_DIR, FileTrendsExploreStore
        trends = None
        if args.store != 'sqlite':
            from .trend_public import TrendPublic
            trends = TrendPublic(store.repo.db)
        supply, public_data = FilePublicSupply(args.public_supply_dir), None
        db = getattr(getattr(store, 'repo', None), 'db', None)
        if db is not None:  # a target store: 식품안전나라 from its fs_* tables (the files only until they are migrated)
            from .public_data import OraclePublicSupply
            from .public_data_api import PublicDataSource
            supply, public_data = OraclePublicSupply(db, fallback=supply), PublicDataSource(db)
        gt = None
        if db is not None:  # Google Trends Explore batches (gt_*); read only, absent schema = NOT_COLLECTED
            from .gt_store import GtStore
            gt = GtStore(db)
        api = AppApi(FoodAnalytics(store, origin=args.observation_origin), public_supply=supply, naver=naver,
                     trends_explore=FileTrendsExploreStore(args.trends_explore_dir or TRENDS_EXPLORE_DIR), trends=trends,
                     public_data=public_data, gt=gt)
        server = make_app_server(api, port=args.port, cors_origins=args.cors_origin)
        print('App API (read-only, %s): http://127.0.0.1:%d/api/v1/health' % (args.store, server.server_port), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    finally:
        close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
