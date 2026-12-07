"""식품안전나라 공공데이터를 승인된 음식(FOOD_ID)에 연결하는 모듈.

foodsafety.py가 '음식 이름 하나'를 조회했다면, 이 모듈은 기존 B8 분석 계층이 보는 승인 음식과 활성 별칭을
그대로 가져와 음식 ID 단위로 조회하고, 앱 API(GET /api/v1/foods/{food_id}/public-supply)가 읽을 기록을 만든다.

- 기존 DB는 읽기만 한다. 음식 목록은 app_api.open_store()가 여는 읽기 전용 저장소(SQLite, Oracle 테스트·운영)에서
  FoodAnalytics.foods()로 가져온다. 스키마·마이그레이션·Oracle 테이블은 바꾸지 않는다.
- 결과는 음식 ID별 JSON 파일(data/foodsafety/by_food/<FOOD_ID>.json)에만 저장한다(data/는 git 제외 대상).
  Oracle 저장은 팀 합의 후 별도 작업으로 남긴다.
- 실제 외부 호출은 sync를 명시적으로 실행할 때만 한다. 앱 API 서버는 파일을 읽기만 하고 외부 호출을 하지 않는다.

    python -m food_trends.public_supply --store sqlite --database data/trends.sqlite3            # 승인 음식 전체
    python -m food_trends.public_supply --store oracle-production --food FOOD_...                 # 한 음식만
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import foodsafety
from .paths import PROJECT_ROOT

RECORD_DIR = PROJECT_ROOT / 'data' / 'foodsafety' / 'by_food'
RECORD_VERSION = 2          # 2: 'market' 요약 추가. 1로 저장된 기록도 읽는다(market=null)
READABLE_VERSIONS = (1, 2)
TOP_MAKERS = 10
TOP_PAIRS = 15
PAIR_POOL = 12              # 원재료 동시 기재는 빈도 상위 12개 재료 사이에서만 센다
FOOD_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
PROVIDER = '식품안전나라 (식품의약품안전처)'
DATASETS = ('I1250', 'C002')
TOP_INGREDIENTS = 10
RECENT_PRODUCTS = 5
NOTES = (
    '품목제조보고 대상 제품만 포함합니다. 매장에서 직접 만들어 파는 메뉴(즉석판매)는 대부분 없습니다.',
    '이름 포함 검색이라 다른 음식이 섞일 수 있어 derived(파생)로 구분합니다(이름 규칙 기반 추정).',
    'share는 그 재료를 쓴 제품의 비율이며 함량이 아닙니다. estimated=true는 식품유형 표기로 미루어 본 해석입니다.',
    'permitted_on은 품목제조보고 허가(신고)일이며 실제 출시일과 다를 수 있습니다.',
)


def _day(yyyymmdd):
    s = re.sub(r'\D', '', str(yyyymmdd or ''))
    return f'{s[:4]}-{s[4:6]}-{s[6:8]}' if len(s) >= 8 else None


def _share(n, total):
    return round(n / total, 3) if total else None


def _ranked(counter):
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))


def market_summary(report):
    """관련 신고 제품(core·derived, 품목보고번호 기준 중복 제거)으로 본 시장 제품화 요약. 판매량·생산량이 아니다.

    - makers: 업소명별 신고 제품 수, 상위 3곳 비율, HHI(신고 제품 수 기준 제조업체 집중도, 0~1, 1에 가까울수록 소수 업체에 집중)
    - food_types / industries: 식품유형·업종 분포(업종은 이 필드를 보관하기 시작한 갱신분부터 채워진다)
    - production: 생산종료여부(I1250 PRODUCTION) 표시값 집계. active='아니오'(종료 표시 없음, 현재 생산 확인 아님). 보관 전 기록·미기재는 unknown
    - ingredient_pairs: 원재료 기재 제품에서 상위 재료 두 개가 함께 기재된 제품 수(재료 관계망의 선)
    - main_ingredients: 표시 순서상 첫 재료(물·첨가물 등 제외 후). 원재료명은 많이 쓴 순서로 적는다는 표시기준에 따른 해석
    - truncated: 검색어별 제공자 total_count가 받은 행보다 많아 일부만 받은 경우 True, 확인할 수 없으면 None
    """
    from collections import Counter
    from itertools import combinations
    related = [p for p in report['products'] if p.get('match') in ('core', 'derived')]
    n = len(related)
    if not n:
        return None
    basis = 'core' if report.get('top_ingredients_basis') == 'core' else 'all'
    makers = Counter((p.get('maker') or '').strip() or '(업소명 미기재)' for p in related)
    types = Counter((p.get('food_type') or '').strip() or '(유형 미기재)' for p in related)
    industries = Counter(p['industry'] for p in related if p.get('industry'))
    production = Counter({True: 'ended', False: 'active'}.get(p.get('production_ended'), 'unknown') for p in related)
    sets, first = [], Counter()
    for p in related:
        if not p.get('raw_materials') or (basis == 'core' and p['match'] != 'core'):
            continue
        names = [x for x in (foodsafety.canonical_ingredient(r) for r in foodsafety.split_ingredients(p['raw_materials'])) if x]
        sets.append(set(names))
        if names:
            first[names[0]] += 1
    freq = Counter(i for s in sets for i in s)
    pool = {i for i, _ in _ranked(freq)[:PAIR_POOL]}
    pairs = Counter()
    for s in sets:
        pairs.update(combinations(sorted(s & pool), 2))
    totals = report.get('source_totals')
    fetched_rows = len(report['products'])
    truncated = any((t or 0) > fetched_rows for per in totals.values() for t in per.values()) if totals else None
    return {
        'basis': 'related_products',
        'products': n,
        'makers': {'distinct': len(makers),
                   'top': [{'name': m, 'products': c, 'share': _share(c, n)} for m, c in _ranked(makers)[:TOP_MAKERS]],
                   'top3_share': _share(sum(c for _, c in _ranked(makers)[:3]), n),
                   'hhi': round(sum((c / n) ** 2 for c in makers.values()), 4)},
        'food_types': [{'name': t, 'products': c, 'share': _share(c, n)} for t, c in _ranked(types)],
        'industries': [{'name': t, 'products': c, 'share': _share(c, n)} for t, c in _ranked(industries)],
        'production': {'active': production['active'], 'ended': production['ended'], 'unknown': production['unknown']},
        'ingredient_basis': basis,
        'ingredient_products': len(sets),
        'ingredient_pairs': [{'a': a, 'b': b, 'products': c, 'share': _share(c, len(sets))} for (a, b), c in _ranked(pairs)[:TOP_PAIRS]],
        'main_ingredients': [{'name': i, 'products': c, 'share': _share(c, len(sets))} for i, c in _ranked(first)[:TOP_INGREDIENTS]],
        'source_totals': [{'name': name, 'products_in_source': per.get(foodsafety.SERVICE_PRODUCTS),
                           'materials_in_source': per.get(foodsafety.SERVICE_MATERIALS)} for name, per in (totals or {}).items()],
        'truncated': truncated,
    }


def record_from_report(food_ref, report):
    """foodsafety.build_report() 결과를 앱 API용 기록으로 줄인다. food_ref: {food_id, canonical_name, entity_kind}."""
    months = sorted(set(report['monthly_permits']) | set(report['monthly_permits_core']))
    core = [p for p in report['products'] if p['match'] == 'core']
    return {
        'record_version': RECORD_VERSION,
        'food_id': food_ref['food_id'],
        'canonical_name': food_ref['canonical_name'],
        'searched_names': list(report['aliases_searched']),
        'fetched_at': report['fetched_at'],
        'counts': {
            'products': report['counts']['products'],
            'core_products': report['counts']['core'],
            'derived_products': report['counts']['derived'],
            'with_raw_materials': report['counts']['with_raw_materials'],
        },
        'first_permitted_on': _day(report['first_permitted_on']),
        'latest_permitted_on': _day(report['latest_permitted_on']),
        'monthly_permits': [{'month': m, 'products': report['monthly_permits'].get(m, 0),
                             'core_products': report['monthly_permits_core'].get(m, 0)} for m in months],
        'ingredient_basis': 'core' if report['top_ingredients_basis'] == 'core' else 'all',
        'top_ingredients': [{'ingredient': i['ingredient'], 'products': i['products'], 'share': i['share'],
                             'estimated': '추정' in i['ingredient']} for i in report['top_ingredients'][:TOP_INGREDIENTS]],
        'recent_products': [{'report_no': p.get('report_no') or None, 'name': p['name'] or '', 'maker': p['maker'] or '',
                             'food_type': p['food_type'] or '', 'permitted_on': _day(p['permitted_on']), 'match': p['match']}
                            for p in (core or report['products'])[:RECENT_PRODUCTS]],
        'market': market_summary(report),
    }


def api_data(food_ref, record, origin='live_api'):
    """앱 API 응답의 data. record가 없으면 NOT_COLLECTED (0건과 다름: 아직 조회하지 않았다는 뜻)."""
    ref = {'food_id': food_ref['food_id'], 'canonical_name': food_ref['canonical_name'], 'entity_kind': food_ref['entity_kind']}
    provider = {'name': PROVIDER, 'datasets': list(DATASETS), 'origin': origin}
    if record is None:
        return {'food': ref, 'state': 'NOT_COLLECTED', 'provider': provider, 'fetched_at': None, 'searched_names': [],
                'counts': None, 'first_permitted_on': None, 'latest_permitted_on': None, 'monthly_permits': [],
                'ingredient_basis': None, 'top_ingredients': [], 'recent_products': [], 'market': None, 'notes': list(NOTES)}
    data = {k: record[k] for k in ('fetched_at', 'searched_names', 'counts', 'first_permitted_on', 'latest_permitted_on',
                                   'monthly_permits', 'ingredient_basis', 'top_ingredients')}
    # report_no(품목보고번호)는 제품 식별자이며 FOOD_ID와 다르다. 이 필드 이전에 저장한 기록은 null로 둔다.
    data['recent_products'] = [dict(p, report_no=p.get('report_no') or None) for p in record['recent_products']]
    data['market'] = record.get('market')  # 버전 1 기록에는 없다(null: 다음 일일 갱신 때 채워짐)
    return dict(data, food=ref, state='AVAILABLE', provider=provider, notes=list(NOTES))


class RecordUnreadable(Exception):
    """기록 파일은 있지만 읽을 수 없음(깨짐·다른 버전·다른 음식). '미수집'과 다르므로 API는 503으로 알린다."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class FilePublicSupply:
    """음식 ID별 JSON 파일 저장소. 앱 API는 get()만 쓴다(읽기 전용)."""

    def __init__(self, directory=RECORD_DIR):
        self.directory = Path(directory)

    def _path(self, food_id):
        if not FOOD_ID.fullmatch(food_id or ''):
            raise ValueError('invalid food_id')
        return self.directory / (food_id + '.json')

    def get(self, food_id):
        path = self._path(food_id)
        if not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise RecordUnreadable('public_supply_record_unreadable') from None  # 다시 sync하면 put()이 덮어쓴다
        if not isinstance(record, dict) or record.get('record_version') not in READABLE_VERSIONS:
            raise RecordUnreadable('public_supply_record_version')
        if record.get('food_id') != food_id:
            raise RecordUnreadable('public_supply_record_food_mismatch')
        return record

    def put(self, record):
        path = self._path(record['food_id'])
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(path)


class StaticPublicSupply:
    """메모리 저장소 (Mock 서버·테스트용)."""

    def __init__(self, records=()):
        self.records = {r['food_id']: r for r in records}

    def get(self, food_id):
        return self.records.get(food_id)


def approved_foods(analytics, food_ids=None):
    """승인된 활성 음식 [{food_id, canonical_name, entity_kind, aliases}] (B8 목록과 같은 기준)."""
    foods = analytics.foods(None, None, 'name')
    if food_ids:
        wanted = set(food_ids)
        foods = [f for f in foods if f['food_id'] in wanted]
    return foods


def sync(analytics, store, client=None, food_ids=None, refresh=False, max_rows=foodsafety.DEFAULT_MAX_ROWS,
         cache_dir=foodsafety.CACHE_DIR):
    """승인 음식마다 대표명+별칭으로 식품안전나라를 조회해 store에 기록. 음식 하나가 실패해도 나머지는 계속한다."""
    results = []
    for food in approved_foods(analytics, food_ids):
        aliases = [a for a in food['aliases'] if a != food['canonical_name']]
        try:
            report, cached = foodsafety.lookup(food['canonical_name'], aliases, client=client, max_rows=max_rows,
                                               refresh=refresh, cache_dir=cache_dir)
        except foodsafety.FoodSafetyError as exc:
            results.append({'food_id': food['food_id'], 'canonical_name': food['canonical_name'], 'ok': False, 'error': str(exc)})
            continue
        store.put(record_from_report(food, report))
        results.append({'food_id': food['food_id'], 'canonical_name': food['canonical_name'], 'ok': True, 'cached': cached,
                        'products': report['counts']['products']})
    return results


def daily_refresh(analytics, store, ledger_path, *, client=None, now=None, daily_limit=50, max_rows=1000, cache_dir=foodsafety.CACHE_DIR):
    """The automatic loop's 식품안전나라 refresh: every approved food once a day, within a daily request budget.

    Each food costs at least two requests (I1250 + C002) per approved name, one page each at max_rows=1000. Foods are
    refreshed oldest record first; the run stops before a food whose requests could pass the day's budget. Only the
    date and the request count are kept in the ledger (no response): the records themselves go to the usual files.
    Returns {'refreshed': [...], 'skipped_for_budget': [...], 'requests': n} or None when the key is missing."""
    from datetime import timedelta, timezone as tz
    now = now or datetime.now(timezone.utc)
    keys = foodsafety.load_keys()
    if client is None and not all(keys.values()):
        return None
    ledger = Path(ledger_path)
    day = (now.astimezone(tz(timedelta(hours=9)))).date().isoformat()
    try:
        state = json.loads(ledger.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        state = {}
    used = state.get('requests', 0) if state.get('day') == day else 0
    foods = approved_foods(analytics)
    def age(food):
        record = None
        try:
            record = store.get(food['food_id'])
        except RecordUnreadable:
            pass
        return record['fetched_at'] if record else ''
    def fetched_day(food):  # the Korean day a record was fetched on; the run is stamped and skipped by that same KST day
        stamp = age(food)
        try:
            return datetime.fromisoformat(stamp.replace('Z', '+00:00')).astimezone(tz(timedelta(hours=9))).date().isoformat()
        except ValueError:
            return ''
    due = [f for f in sorted(foods, key=age) if fetched_day(f) != day]  # a record fetched today (KST) is fresh
    report = {'refreshed': [], 'skipped_for_budget': [], 'failed': [], 'requests': 0, 'day': day}
    client = client or foodsafety.FoodSafetyClient(keys)
    counting = _Counting(client)
    for food in due:
        names = 1 + len([a for a in food['aliases'] if a != food['canonical_name']])
        if used + counting.count + 2 * names > daily_limit:
            report['skipped_for_budget'].append(food['food_id'])
            continue
        result = sync(analytics, store, client=counting, food_ids=[food['food_id']], refresh=True, max_rows=max_rows, cache_dir=cache_dir)
        (report['refreshed'] if result and result[0]['ok'] else report['failed']).append(food['food_id'])
    report['requests'] = counting.count
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps({'day': day, 'requests': used + counting.count}), encoding='utf-8')
    return report


class _Counting:
    """Counts the requests a FoodSafetyClient sends (one search call may page)."""

    def __init__(self, client):
        self.client, self.count = client, 0

    def search(self, service, name, max_rows=foodsafety.DEFAULT_MAX_ROWS):
        fetch = self.client.fetch_json

        def counted(url, timeout):
            self.count += 1
            return fetch(url, timeout)
        self.client.fetch_json = counted
        try:
            return self.client.search(service, name, max_rows)
        finally:
            self.client.fetch_json = fetch


def main(argv=None):
    from .analytics_service import FoodAnalytics
    from .app_api import STORES, StartRefused, open_store
    parser = argparse.ArgumentParser(description='승인된 음식(FOOD_ID)별로 식품안전나라 공급·원재료 정보를 조회해 앱 API용 파일로 저장')
    parser.add_argument('--store', choices=STORES, default='sqlite', help='음식 목록을 읽을 저장소 (읽기 전용)')
    parser.add_argument('--database', help='sqlite 저장소의 DB 경로')
    parser.add_argument('--food', action='append', default=[], help='이 음식 ID만 조회 (여러 번 사용 가능)')
    parser.add_argument('--refresh', action='store_true', help='식품안전나라 캐시를 무시하고 다시 조회')
    parser.add_argument('--max-rows', type=int, default=foodsafety.DEFAULT_MAX_ROWS, help='검색어당 최대 조회 건수')
    parser.add_argument('--out', default=str(RECORD_DIR), help='기록 폴더 (기본 data/foodsafety/by_food)')
    args = parser.parse_args(argv)
    if args.store == 'sqlite' and not args.database:
        parser.error('sqlite 저장소에는 --database가 필요합니다')
    if not 1 <= args.max_rows <= 20000:
        parser.error('--max-rows는 1~20000')
    try:
        store, close = open_store(args.store, args.database)
    except StartRefused as exc:
        print(json.dumps({'synced': False, 'store': args.store, 'error': exc.reason}, ensure_ascii=False))
        return 2
    try:
        results = sync(FoodAnalytics(store), FilePublicSupply(args.out), food_ids=args.food, refresh=args.refresh,
                       max_rows=args.max_rows)
    finally:
        close()
    print(json.dumps({'synced': True, 'at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'foods': results},
                     ensure_ascii=False, indent=2))
    return 0 if all(r['ok'] for r in results) else 1


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
