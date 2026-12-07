"""B8 mobile app API contract: one OpenAPI 3.0.3 document shared by the server, the mock server and the docs.

The contract is read-only and framework neutral. Values that the analytics layer and the HTTP layer
must agree on (periods, enums, error codes, source labels) live here so the published document and
the implementation cannot drift. A small schema checker validates responses and examples against
the document without third-party packages. `python -m food_trends.app_contract --docs docs/app-api`
regenerates openapi.yaml/openapi.json (with examples from docs/app-api/examples); --check verifies them.
"""
import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

API_VERSION = '1.0.0'
BASE_PATH = '/api/v1'
TIMEZONE = 'Asia/Seoul'
PERIODS = {'7d': 7, '30d': 30, '90d': 90}
ENTITY_KINDS = ('DISH', 'PRODUCT', 'INGREDIENT', 'FOOD_CONCEPT')
SOURCE_CODES = ('google_trends_rss', 'instagram_graph', 'youtube', 'naver_datalab')
SOURCE_NAMES = {'google_trends_rss': 'Google 트렌드 RSS', 'instagram_graph': 'Instagram', 'youtube': 'YouTube',
                'naver_datalab': 'NAVER 데이터랩'}
ITEM_LABELS = {'google_trends_rss': '트렌드 항목', 'instagram_graph': '게시물'}
AVAILABILITY = ('INCLUDED', 'POLICY_BLOCKED', 'NOT_STORED')
METRIC_CODE, METRIC_UNIT = 'confirmed_items', 'distinct_items'
DAY_STATES = ('OBSERVED', 'NOT_OBSERVED', 'EVIDENCE_EXPIRED')
VALUE_STATES = ('OBSERVED', 'NOT_OBSERVED', 'INSUFFICIENT_COVERAGE', 'EVIDENCE_EXPIRED')
PERIOD_STATES = ('OBSERVED', 'NOT_OBSERVED', 'INSUFFICIENT_COVERAGE')
COVERAGES = ('COMPLETE', 'LIMITED', 'PARTIAL', 'NONE')
CHANGE_REASONS = ('CURRENT_PERIOD_INSUFFICIENT', 'PREVIOUS_PERIOD_INSUFFICIENT', 'COVERAGE_LIMITED', 'PREVIOUS_ZERO')
SORTS = ('relevance', 'name', '-last_observed_at')
PD_KINDS = ('INGREDIENT', 'ADDITIVE', 'WATER', 'COMPOSITE_LABEL')
PD_MATCHES = ('core', 'derived', 'other')
PD_BASES = ('core', 'core_and_derived')
PD_ORIGINS = ('live_api', 'legacy_cache', 'mock')
ERRORS = {
    'INVALID_PARAMETER': (400, '요청 파라미터를 확인하세요.'),
    'INVALID_CURSOR': (400, '페이지 커서가 올바르지 않거나 다른 조건의 커서입니다. 첫 페이지부터 다시 요청하세요.'),
    'ADMIN_TOKEN_NOT_ACCEPTED': (400, '앱 API는 관리 토큰을 받지 않습니다. 관리 토큰을 앱에 넣지 마세요.'),
    'FORBIDDEN_HOST': (403, '허용되지 않은 Host로 요청했습니다. IP 주소 또는 localhost로 접속하세요.'),
    'FOOD_NOT_FOUND': (404, '음식을 찾을 수 없습니다.'),
    'PRODUCT_NOT_FOUND': (404, '제품(품목제조보고번호)을 찾을 수 없습니다.'),
    'ROUTE_NOT_FOUND': (404, '지원하지 않는 경로입니다.'),
    'METHOD_NOT_ALLOWED': (405, '앱 API는 GET 요청만 지원합니다.'),
    'SOURCE_NOT_RANKABLE': (422, '이 출처는 정책상 순위를 제공하지 않습니다.'),
    'INTERNAL_ERROR': (500, '서버 내부 오류입니다. 잠시 후 다시 시도하세요.'),
    'DATA_UNAVAILABLE': (503, '데이터 저장소를 사용할 수 없습니다. 잠시 후 다시 시도하세요.'),
}
DETAIL_REASONS = ('unknown_parameter', 'repeated_parameter', 'required', 'unsupported_value', 'invalid_format', 'out_of_range',
                  'requires_parameter', 'malformed', 'mismatched_query', 'forbidden_header', 'not_ip_or_localhost', 'not_found',
                  'unknown_route', 'method_not_allowed', 'policy_blocked', 'not_stored', 'schema_not_ready', 'storage_unavailable',
                  'internal', 'mock_simulated', 'not_available_in_mock', 'naver_not_configured', 'naver_daily_budget', 'naver_debounced',
                  'naver_authentication', 'naver_rate_limited', 'naver_upstream', 'public_supply_record_unreadable',
                  'public_supply_record_version', 'public_supply_record_food_mismatch', 'public_data_not_ready',
                  'public_data_not_configured')
DATE_TIME = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z')


# Schema builders keep the document compact and every schema in the OpenAPI 3.0 subset the checker understands.

def ref(name):
    return {'$ref': '#/components/schemas/' + name}


def obj(properties, description=None, nullable=False):
    schema = {'type': 'object', 'required': sorted(properties), 'properties': properties}
    if description:
        schema['description'] = description
    if nullable:
        schema['nullable'] = True
    return schema


def scalar(kind, description=None, nullable=False, **extra):
    schema = {'type': kind, **extra}
    if description:
        schema['description'] = description
    if nullable:
        schema['nullable'] = True
    return schema


def enum(values, description=None, nullable=False):
    values = list(values) + ([None] if nullable else [])
    return scalar('string', description, nullable, enum=values)


def text(description=None, nullable=False, **extra):
    return scalar('string', description, nullable, **extra)


def count(description=None, nullable=False):
    return scalar('integer', description, nullable, minimum=0)


def day(description=None, nullable=False):
    return scalar('string', description, nullable, format='date')


def moment(description=None, nullable=False):
    note = 'UTC, 초 단위 RFC 3339 (예: 2026-11-02T03:00:00Z).'
    return scalar('string', (description + ' ' + note) if description else note, nullable, format='date-time')


def array(items, description=None):
    schema = {'type': 'array', 'items': items}
    if description:
        schema['description'] = description
    return schema


def _schemas():
    source = enum(SOURCE_CODES, '출처 코드. google_trends_rss·instagram_graph만 B8 집계에 포함됩니다.')
    availability = enum(AVAILABILITY, 'INCLUDED=B8 집계 제공, POLICY_BLOCKED=정책상 음식 분석 비활성(YouTube), '
                                      'NOT_STORED=저장하지 않는 요청 범위 지수라 집계 제외(NAVER).')
    reason = text('availability가 INCLUDED가 아닐 때의 사유. INCLUDED이면 null.', nullable=True)
    coverage = enum(COVERAGES, '수집 범위. COMPLETE=요청 전체 수신, LIMITED=페이지 상한 도달, PARTIAL=일부 회차·페이지만 성공, '
                               'NONE=성공 관측 없음. LIMITED·PARTIAL 값은 하한값입니다.')
    day_counts = obj({'observed': count('관측된 일수'), 'not_observed': count('성공 관측이 없는 일수'),
                      'evidence_expired': count('근거 보존 기한이 지나 값을 다시 만들 수 없는 일수')},
                     '기간에 포함된 일자의 상태별 개수.')
    period_value = obj({
        'value': count('기간 전체 고유 콘텐츠 수. 기간 집합을 다시 계산하며 일별 값을 더하지 않습니다. '
                       'value_state가 OBSERVED일 때만 숫자이고 0은 정상 관측 0입니다.', nullable=True),
        'value_state': enum(PERIOD_STATES, 'OBSERVED=기간 모든 일자 관측, INSUFFICIENT_COVERAGE=일부 일자 미관측·근거 만료·진행 중 일자 포함, '
                                           'NOT_OBSERVED=관측 일자 없음.'),
        'coverage': coverage, 'day_counts': day_counts,
        'includes_incomplete_day': scalar('boolean', '기간에 오늘(KST, 수집 진행 중)이 포함되면 true.')},
        '한 기간의 값과 관측 상태.')
    change = obj({
        'state': enum(('COMPARABLE', 'NOT_COMPARABLE'), '두 기간이 모두 OBSERVED이고 COMPLETE일 때만 COMPARABLE.'),
        'reason': enum(CHANGE_REASONS, 'NOT_COMPARABLE 사유, 또는 COMPARABLE이지만 ratio가 null인 사유(PREVIOUS_ZERO).', nullable=True),
        'absolute': scalar('integer', 'current.value - previous.value. COMPARABLE일 때만 숫자.', nullable=True),
        'ratio': scalar('number', '(current - previous) / previous. 이전 값이 0이면 null.', nullable=True)},
        '이전 동일 길이 기간 대비 변화. 미관측 기간을 0으로 보지 않습니다.')
    metric = obj({
        'metric_code': enum((METRIC_CODE,), 'confirmed_items=승인된 정확 별칭이 확인된 고유 콘텐츠 수(FOOD_MENTION 기준). '
                                            '검색 결과 일치(ITEM_QUERY_MATCH)는 포함하지 않습니다.'),
        'unit': enum((METRIC_UNIT,), '고유 콘텐츠 개수. 같은 콘텐츠는 별칭이 여러 개여도 한 번만 셉니다.'),
        'item_label': text('화면 표시용 콘텐츠 단위 (트렌드 항목, 게시물).')}, '지표 정의.')
    food_ref = obj({'food_id': text('안정적인 음식 ID. 병합되어도 이전 ID는 상세 조회에서 대상 음식으로 안내됩니다.'),
                    'canonical_name': text('대표 음식명'), 'entity_kind': enum(ENTITY_KINDS, '음식 유형')}, '음식 요약 참조.')
    period = obj({'start_date': day('시작일(포함, KST)'), 'end_date': day('종료일(포함, KST)'), 'days': count('일수'),
                  'timezone': enum((TIMEZONE,), '일자 계산 기준 시간대 (UTC+09:00 고정)')}, '측정 기간.')
    legacy = obj({'value': count('출처 회차가 기록되지 않은 과거 이관 데이터에서 확인된 고유 콘텐츠 수. 본 값에 더하지 마세요.'),
                  'coverage': enum(('UNKNOWN',), '항상 UNKNOWN'), 'origin': enum(('legacy_unknown',), '항상 legacy_unknown')},
                 '출처 불명 과거 데이터. 관측 범위를 알 수 없어 별도로만 표시합니다. 없으면 null.', nullable=True)
    pd_kind = enum(PD_KINDS, 'INGREDIENT=원재료, ADDITIVE=식품첨가물로 분류, WATER=정제수 등 물, '
                             'COMPOSITE_LABEL=과자류·곡류가공품처럼 여러 원재료를 묶은 표기')
    pd_match = enum(PD_MATCHES, '음식과 제품의 연결 분류(제품명 규칙 추정). core=음식 자체·변형, derived=그 맛·스타일의 다른 제품, '
                                'other=제품명에 음식명이 없음')
    pd_product = {
        'report_no': text('품목제조보고번호(식품안전나라 PRDLST_REPORT_NO, 숫자 문자열)', pattern='^[0-9]{1,20}$'),
        'name': text('제품명', nullable=True),
        'maker': obj({'maker_id': text('제조사 ID (LCNS_ + 인허가번호)', nullable=True), 'name': text('제조사명', nullable=True)}, '제조사'),
        'food_type': obj({'food_type_id': text('식품유형 ID', nullable=True), 'name': text('식품유형(PRDLST_DCNM)', nullable=True)}, '식품유형'),
        'reported_on': day('품목제조 보고일(PRMS_DT). 실제 출시일과 다를 수 있습니다.', nullable=True),
        'last_updated_on': day('제공처 최종 수정일(I1250 LAST_UPDT_DTM, 없으면 C002 CHNG_DT)', nullable=True),
        'production': enum(('active', 'ended', 'unknown'), "생산종료여부 표시값(I1250 PRODUCTION): active='아니오'(종료 표시 없음, 현재 생산·판매 확인 아님), ended='예'. I1250 행이 없으면 unknown"),
        'datasets': array(enum(('I1250', 'C002')), '이 제품의 행이 있는 데이터셋'),
        'origin': enum(PD_ORIGINS, 'live_api=식품안전나라 응답 원본 행, legacy_cache=이전 파일 캐시의 요약만 있음, mock=Mock 서버 가상 행'),
    }
    pd_provider = obj({'name': text('제공 기관'), 'datasets': array(text(), 'I1250 품목제조보고, C002 원재료'),
                       'scope': enum(('APPROVED_FOOD_NAMES',), '승인 음식의 대표명·별칭으로 제품명을 검색한 결과만 저장(식품안전나라 전체 아님)'),
                       'notes': array(text(), '화면에 함께 보여 줄 해석 주의 문구'),
                       'storage': enum(('oracle', 'sqlite_stand_in'), '읽은 저장소(운영은 oracle)')}, '데이터 출처와 범위.')
    return {
        'Meta': obj({
            'api_version': text('계약 버전 (SemVer). 1.x 안에서는 필드 추가만 합니다.'),
            'data_mode': enum(('database', 'mock'), 'database=설정된 DB에서 계산, mock=가상 데이터 Mock 서버. mock은 실제 유행이 아닙니다.'),
            'observation_origin': enum(('live_api', 'mock'), '집계에 포함한 관측 회차의 origin. 운영 기본값은 live_api.'),
            'generated_at': moment('응답 생성 시각.'),
            'timezone': enum((TIMEZONE,), '일자 계산 시간대'),
            'notice': text('Mock·테스트 데이터일 때 화면에 함께 표시할 안내문. 실제 데이터면 null.', nullable=True)},
            '모든 응답의 공통 메타데이터.'),
        'ErrorDetail': obj({'parameter': text('문제가 된 파라미터 또는 헤더 이름', nullable=True),
                            'reason': text('기계 판독용 사유: ' + ', '.join(DETAIL_REASONS)),
                            'allowed': array(text(), '허용 값 목록이 있으면 제공') | {'nullable': True}}, '오류 세부 항목.'),
        'Error': obj({'code': enum(ERRORS, '오류 코드 (docs/app-api/ERRORS.md)'), 'message': text('사용자에게 보여도 되는 한국어 설명'),
                      'details': array(ref('ErrorDetail'))}, '오류 본문.'),
        'ErrorResponse': obj({'error': ref('Error'), 'meta': ref('Meta')}, '모든 오류 응답 형식.'),
        'Page': obj({'limit': scalar('integer', '이번 요청의 최대 항목 수', minimum=1, maximum=100), 'total_items': count('조건에 맞는 전체 항목 수'),
                     'has_more': scalar('boolean', '다음 페이지 존재 여부'),
                     'next_cursor': text('다음 페이지 요청에 그대로 넣을 불투명 커서. 마지막 페이지면 null.', nullable=True)},
                    '커서 기반 페이지 정보. 커서는 같은 조건의 요청에만 사용할 수 있습니다.'),
        'FoodRef': food_ref,
        'OptionalFoodRef': dict(food_ref, nullable=True, description='음식 요약 참조. 해당 음식이 없으면 null.'),
        'Period': period,
        'MetricDefinition': metric,
        'SeriesMetric': dict(metric, nullable=True, description='지표 정의. availability가 INCLUDED가 아니면 null.'),
        'PeriodValue': period_value,
        'Change': change,
        'LegacyUnknown': legacy,
        'Health': obj({'status': enum(('ok', 'unavailable'), 'ok=조회 가능, unavailable=저장소 준비 안 됨'),
                       'api_version': text('계약 버전'), 'data_mode': enum(('database', 'mock')),
                       'observation_origin': enum(('live_api', 'mock')), 'schema_ready': scalar('boolean', '저장소 스키마 준비 여부')},
                      '연결 확인용 상태.'),
        'HealthResponse': obj({'data': ref('Health'), 'meta': ref('Meta')}),
        'FoodMatch': obj({'field': enum(('canonical_name', 'alias'), '일치한 필드'), 'text': text('일치한 이름'),
                          'kind': enum(('exact', 'prefix', 'contains'), '일치 방식 (공백·대소문자 무시)')},
                         '검색어(q)가 있을 때 일치 정보. q가 없으면 null.', nullable=True),
        'FoodSummary': obj({
            'food_id': food_ref['properties']['food_id'], 'canonical_name': text('대표 음식명'), 'entity_kind': enum(ENTITY_KINDS, '음식 유형'),
            'aliases': array(text(), '승인된 별칭 표기(활성만). 대표 음식명도 포함될 수 있습니다.'),
            'last_observed_at': moment('포함 출처에서 이 음식의 확인된 콘텐츠를 마지막으로 관측한 시각. 없으면 null.', nullable=True),
            'match': ref('FoodMatch')}, '음식 목록 항목.'),
        'FoodList': obj({'items': array(ref('FoodSummary')),
                         'query': obj({'q': text('정규화된 검색어', nullable=True), 'kind': enum(ENTITY_KINDS, nullable=True),
                                       'sort': enum(SORTS)}, '적용된 조건.')}),
        'FoodListResponse': obj({'data': ref('FoodList'), 'page': ref('Page'), 'meta': ref('Meta')}),
        'Alias': obj({'text': text('별칭 표기'), 'scope': text('별칭 범위 (예: food:ko)')}, '승인된 별칭.'),
        'Relation': obj({'relation_type': enum(('VARIANT_OF', 'HAS_VARIANT', 'RELATED_TO'),
                                               'VARIANT_OF=이 음식이 food의 파생, HAS_VARIANT=food가 이 음식의 파생, RELATED_TO=연관(대칭)'),
                         'food': ref('FoodRef')}, '사람이 승인한 음식 관계. 관계 음식의 수치는 합산하지 않습니다.'),
        'Redirect': obj({'requested_food_id': text('요청한 이전 음식 ID'), 'reason': enum(('MERGED',), '병합으로 대상 음식에 통합됨')},
                        '요청 ID가 병합되어 대상 음식을 반환했을 때만 제공. 아니면 null.', nullable=True),
        'SourceAvailability': obj({'source_code': source, 'source_name': text('출처 표시명'), 'availability': availability,
                                   'availability_reason': reason,
                                   'last_observed_at': moment('이 출처에서 이 음식의 확인된 콘텐츠를 마지막으로 관측한 시각.', nullable=True)},
                                  '출처별 제공 여부.'),
        'Freshness': obj({'last_observed_at': moment('포함 출처 전체에서 마지막 관측 시각.', nullable=True),
                          'reprocessing_pending': scalar('boolean', '승인된 별칭·병합 변경이 아직 관측 재처리에 반영되지 않았으면 true. '
                                                                     '반영 후 수치가 바뀔 수 있습니다.')}, '데이터 갱신 상태.'),
        'FoodDetail': obj({
            'food_id': food_ref['properties']['food_id'], 'canonical_name': text('대표 음식명'), 'entity_kind': enum(ENTITY_KINDS, '음식 유형'),
            'status': enum(('ACTIVE', 'RETIRED'), '음식 상태'), 'aliases': array(ref('Alias'), '승인된 활성 별칭'),
            'relations': array(ref('Relation')), 'merged_food_ids': array(text(), '이 음식으로 병합된 이전 음식 ID'),
            'redirect': ref('Redirect'), 'created_at': moment('음식 등록 시각.'), 'updated_at': moment('음식 정보 변경 시각.'),
            'sources': array(ref('SourceAvailability')), 'freshness': ref('Freshness')}, '음식 상세.'),
        'FoodDetailResponse': obj({'data': ref('FoodDetail'), 'meta': ref('Meta')}),
        'PublicSupplyCounts': obj({
            'products': count('별칭 검색 결과를 품목보고번호로 중복 제거한 신고 제품 수'),
            'core_products': count('이름상 그 음식 자체(맛·포장 변형 포함)로 보이는 제품 수'),
            'derived_products': count('그 음식 맛·스타일의 다른 제품(케이크·스프레드 등) 수'),
            'with_raw_materials': count('원재료 정보가 있는 제품 수')},
            '신고 제품 수. state가 NOT_COLLECTED이면 null.', nullable=True),
        'PublicSupplyMonth': obj({'month': text('허가(신고) 월 (YYYY-MM, KST)', pattern='^[0-9]{4}-[0-9]{2}$'),
                                  'products': count('그 달 신고된 제품 수'), 'core_products': count('그중 음식 자체로 보이는 제품 수')},
                                 '월별 신고 건수 = 공급 추이. 신고가 없는 달은 항목이 없습니다.'),
        'PublicSupplyIngredient': obj({
            'ingredient': text('정제한 대표 재료명'), 'products': count('이 재료를 쓴 제품 수'),
            'share': scalar('number', '원재료 정보가 있는 제품 중 이 재료를 쓴 비율(0~1). 함량이 아닙니다.', minimum=0, maximum=1),
            'estimated': scalar('boolean', '식품유형 표기(예: 캔디류→마시멜로, 건면→카다이프)로 미루어 본 해석이면 true.')},
            '핵심 원재료.'),
        'PublicSupplyProduct': obj({
            'report_no': text('품목보고번호(PRDLST_REPORT_NO). 제품 식별자이며 FOOD_ID와 다릅니다. 이 필드 이전 기록은 null.', nullable=True),
            'name': text('신고 제품명'), 'maker': text('제조사(신고 업체)'), 'food_type': text('식품유형'),
            'permitted_on': day('허가(신고)일. 실제 출시일과 다를 수 있습니다.', nullable=True),
            'match': enum(('core', 'derived', 'other'), 'core=음식 자체·변형, derived=다른 제품(이름 규칙 기반 추정)')},
            '최근 신고 제품.'),
        'PublicSupplyShare': obj({'name': text('이름(업소명·식품유형·업종·재료)'), 'products': count('신고 제품 수'),
                                  'share': scalar('number', '비율(0~1). 기준 수가 0이면 null.', nullable=True, minimum=0, maximum=1)}, '분포 항목.'),
        'PublicSupplyPair': obj({'a': text('재료 1'), 'b': text('재료 2'), 'products': count('두 재료를 함께 기재한 제품 수'),
                                 'share': scalar('number', '비율(0~1). 기준 수가 0이면 null.', nullable=True, minimum=0, maximum=1)}, '원재료 동시 기재(관계망의 선).'),
        'PublicSupplySourceTotal': obj({'name': text('검색에 쓴 이름'),
                                        'products_in_source': count('제공자가 알려 준 I1250 전체 건수', nullable=True),
                                        'materials_in_source': count('제공자가 알려 준 C002 전체 건수', nullable=True)}, '검색어별 제공자 전체 건수.'),
        'PublicSupplyMarket': obj({
            'basis': enum(('related_products',), 'core·derived 신고 제품(이름이 같은 다른 음식 other 제외), 품목보고번호 기준 중복 제거'),
            'products': count('기준 제품 수'),
            'makers': obj({'distinct': count('업소 수'), 'top': array(ref('PublicSupplyShare'), '신고 제품이 많은 업소 최대 10곳'),
                           'top3_share': scalar('number', '비율(0~1). 기준 수가 0이면 null.', nullable=True, minimum=0, maximum=1),
                           'hhi': scalar('number', '신고 제품 수 기준 제조업체 집중도(허핀달 지수, 0~1). 1에 가까울수록 소수 업소에 신고가 집중. 매출·생산량 기준 아님', minimum=0, maximum=1)}, '신고 제품 수 기준 업소 집중도.'),
            'food_types': array(ref('PublicSupplyShare'), '식품유형 분포(많은 순)'),
            'industries': array(ref('PublicSupplyShare'), '업종 분포. 이 필드를 보관하기 시작한 갱신 이후 채워집니다.'),
            'production': obj({'active': count("생산종료여부 '아니오'(종료 표시 없음). 현재 생산·판매 중이라는 확인은 아님"), 'ended': count("생산종료여부 '예'"),
                               'unknown': count('미기재·보관 전 기록')}, '생산종료여부(I1250 PRODUCTION).'),
            'ingredient_basis': enum(('core', 'all'), '재료 분석 대상(core=음식 자체 제품)'),
            'ingredient_products': count('재료 분석에 쓴 원재료 기재 제품 수'),
            'ingredient_pairs': array(ref('PublicSupplyPair'), '상위 12개 재료 사이 동시 기재 최대 15쌍'),
            'main_ingredients': array(ref('PublicSupplyShare'), '표시 순서상 첫 재료(물·첨가물 제외) 최대 10개. 많이 쓴 순서로 적는 표시기준에 따른 해석'),
            'source_totals': array(ref('PublicSupplySourceTotal'), '검색어별 제공자 전체 건수(보관 전 기록은 빈 목록)'),
            'truncated': scalar('boolean', 'true=제공자 전체 건수가 받은 행보다 많아 일부만 반영(조회 상한). null=확인 불가', nullable=True)},
            '신고 제품으로 본 시장 제품화 요약. 판매량·생산량이 아닙니다. 아직 갱신 전 기록이거나 NOT_COLLECTED이면 null.', nullable=True),
        'PublicSupplyProvider': obj({'name': text('제공 기관'), 'datasets': array(text(), '사용한 공공데이터 서비스 ID (I1250 품목제조보고, C002 원재료)'),
                                     'origin': enum(('live_api', 'mock'), 'mock이면 가상 데이터입니다.')}, '데이터 출처.'),
        'PublicSupply': obj({
            'food': ref('FoodRef'),
            'state': enum(('AVAILABLE', 'NOT_COLLECTED'), 'AVAILABLE=조회 결과 있음(제품 0건 포함), NOT_COLLECTED=아직 조회하지 않음(0건과 다름).'),
            'provider': ref('PublicSupplyProvider'),
            'fetched_at': moment('공공데이터를 조회한 시각. NOT_COLLECTED이면 null.', nullable=True),
            'searched_names': array(text(), '조회에 사용한 대표명·승인 별칭'),
            'counts': ref('PublicSupplyCounts'),
            'first_permitted_on': day('가장 이른 허가(신고)일', nullable=True),
            'latest_permitted_on': day('가장 최근 허가(신고)일', nullable=True),
            'monthly_permits': array(ref('PublicSupplyMonth'), '월별 신고 건수(오름차순)'),
            'ingredient_basis': enum(('core', 'all'), 'top_ingredients 계산 대상. core=음식 자체 제품, all=전체 제품', nullable=True),
            'top_ingredients': array(ref('PublicSupplyIngredient'), '사용 제품 수가 많은 순 최대 10개'),
            'recent_products': array(ref('PublicSupplyProduct'), '최근 신고 제품 최대 5개(음식 자체 우선)'),
            'market': ref('PublicSupplyMarket'),
            'notes': array(text(), '화면에 함께 표시할 해석 주의사항')},
            '식품안전나라 공공데이터로 본 공급(업체 신고 제품)과 원재료. 관심도(관측) 수치와 합산하지 않습니다.'),
        'PublicSupplyResponse': obj({'data': ref('PublicSupply'), 'meta': ref('Meta')}),
        'FoodVideo': obj({'video_id': text('YouTube 영상 ID'), 'title': text('영상 제목(원문 그대로)'), 'channel_title': text('채널명'),
                          'published_at': moment('게시 시각', nullable=True), 'thumbnail_url': text('썸네일 URL', nullable=True),
                          'view_count': count('조회수(이 영상의 API 값 그대로, 숨김이면 null)', nullable=True),
                          'like_count': count('좋아요 수(이 영상의 API 값 그대로, 숨김이면 null)', nullable=True),
                          'video_url': text('YouTube 영상 링크'), 'refreshed_at': moment('이 값을 조회한 시각', nullable=True)}, 'YouTube 영상.'),
        'FoodVideoProvider': obj({'name': text('제공 플랫폼'), 'attribution': text('출처 표시 문구'), 'terms_url': text('YouTube 이용약관'),
                                  'privacy_url': text('Google 개인정보처리방침'),
                                  'origin': enum(('live_api', 'mock'), 'mock이면 Mock 서버의 가상 영상입니다.')}, '출처.'),
        'FoodVideos': obj({'food': ref('FoodRef'), 'state': enum(('AVAILABLE', 'NOT_COLLECTED'), 'NOT_COLLECTED=이 음식의 YouTube 검색 결과가 아직 없음'),
                           'fetched_at': moment('가장 최근 조회 시각', nullable=True), 'provider': ref('FoodVideoProvider'),
                           'retention_days': count('보관 일수'), 'total_held': count('보관 중인 영상 수(이 음식 검색 결과, 전체 영상 수 아님)'),
                           'items': array(ref('FoodVideo'), '최근 게시 순'), 'notes': array(text(), '해석 주의사항')},
                          '음식 이름으로 검색한 최근 YouTube 영상. 영상별 값만 제공하며 합산·순위·점수는 만들지 않습니다.'),
        'FoodVideosResponse': obj({'data': ref('FoodVideos'), 'meta': ref('Meta')}),
        'SearchInterestPoint': obj({'date': day('기간 시작일'), 'ratio': scalar('number', '상대 검색 관심도(이 조회의 최댓값=100)', minimum=0, maximum=100)},
                                   '상대 관심도 한 점.'),
        'SearchInterest': obj({'food': ref('FoodRef'), 'period': ref('Period'), 'keywords': array(text(), '함께 조회한 대표명·승인 별칭(최대 5개)'),
                               'queried_at': moment('NAVER에 실제로 조회한 시각'), 'scale': enum(('RELATIVE_0_100_WITHIN_REQUEST',), '상대값 기준'),
                               'time_unit': enum(('date', 'week'), 'date=일별(7·30·90일), week=월요일 시작 주별(180·365일)'),
                               'partial_last_point': scalar('boolean', 'week일 때 마지막 주가 아직 끝나지 않았으면 true'),
                               'filters': obj({'device': enum(('pc', 'mo'), nullable=True), 'gender': enum(('f', 'm'), nullable=True),
                                               'age': enum(('10s', '20s', '30s', '40s', '50s', '60s'), nullable=True),
                                               'age_codes': array(text(), 'NAVER 연령 코드'), 'label': text('화면 표시', nullable=True)},
                                              '조회 조건. 조건마다 별도 요청이라 기준(100)이 다릅니다.'),
                               'points': array(ref('SearchInterestPoint'), '날짜순'),
                               'budget': obj({'daily_limit': count('하루 최대 조회 수'), 'used_today': count('오늘 사용한 조회 수')}),
                               'provider': obj({'name': text('제공자'), 'stored': scalar('boolean', '저장 여부(항상 false)'),
                                                'origin': enum(('live_api', 'mock'), 'mock이면 Mock 서버의 가상 값입니다(외부 호출 없음).')}),
                               'notes': array(text(), '해석 주의사항')},
                              'NAVER 데이터랩 상대 검색 관심도. 검색량이 아니며, 따로 조회한 음식끼리 비교할 수 없습니다. 저장하지 않습니다.'),
        'SearchInterestResponse': obj({'data': ref('SearchInterest'), 'meta': ref('Meta')}),
        'InsightShare': obj({'media_type': enum(('IMAGE', 'VIDEO', 'CAROUSEL_ALBUM', 'OTHER'), '게시물 유형'), 'posts': count('게시물 수'),
                             'share': scalar('number', '비율(0~1)', minimum=0, maximum=1)}, '게시물 유형 분포.'),
        'InsightTag': obj({'tag': text('해시태그(정규화)'), 'posts': count('이 태그를 함께 쓴 게시물 수'),
                           'share': scalar('number', '태그가 남아 있는 게시물 중 비율', nullable=True, minimum=0, maximum=1),
                           'food': ref('OptionalFoodRef'),
                           'variants': array(text(), '이 항목으로 묶인 해시태그 표기(승인 음식이면 이름·별칭 표기들, 많이 쓰인 순). tag는 그 첫 번째')},
                          '함께 쓴 음식 해시태그. 승인 음식은 이름과 별칭을 한 항목으로 묶고, 게시물은 한 번만 셉니다.'),
        'InstagramInsights': obj({
            'food': ref('FoodRef'), 'state': enum(('AVAILABLE', 'NOT_COLLECTED'), 'NOT_COLLECTED=근거 창 안의 확인된 게시물 없음'),
            'provider': obj({'name': text('출처'), 'origin': enum(('live_api', 'mock'))}),
            'window': obj({'evidence_days': count('근거 창(캡션 보관 일수)'), 'posts': count('확인된 게시물 수'),
                           'first_published_on': day('가장 이른 작성일(KST)', nullable=True), 'last_published_on': day('가장 최근 작성일(KST)', nullable=True),
                           'generated_at': moment('계산 시각')}),
            'sampling': obj({'state': enum(('COMPLETE', 'LIMITED', 'NONE'), 'LIMITED=페이지 상한에 닿은 회차가 있어 표본 비율'),
                             'runs_complete': count(), 'runs_limited': count(), 'runs_failed': count()}, '최근 30일 이 음식 수집 회차.'),
            'media_types': array(ref('InsightShare')),
            'posting_time': obj({'timezone': enum((TIMEZONE,)), 'weekday_hour': array(obj({'weekday': scalar('integer', '요일(월=0 … 일=6)', minimum=0, maximum=6),
                                                             'hours': array(scalar('integer', minimum=0), '0~23시 게시물 수')}), '요일별 시간대 게시물 수(7행)'),
                                 'by_weekday': array(scalar('integer', minimum=0), '월~일'), 'by_hour': array(scalar('integer', minimum=0), '0~23시'),
                                 'posts_with_time': count('작성 시각이 있는 게시물 수')}, '작성 시각(KST) 분포. 노출·조회 수가 아닙니다.'),
            'co_tags': obj({'posts_with_tags': count('캡션 해시태그가 남아 있는 게시물 수'), 'min_posts': count('표시 최소 게시물 수'),
                            'items': array(ref('InsightTag'), '최대 15개'), 'excluded_tags': count('음식 태그가 아니어서 뺀 태그 종류 수')}),
            'co_foods': array(obj({'food': ref('FoodRef'), 'shared_posts': count('같은 게시물에 함께 확인된 수')}), '같은 게시물에 확인된 다른 승인 음식'),
            'notes': array(text())},
            'Instagram 확인 게시물(최근 30일 근거 창)의 유형·작성 시각·함께 쓴 음식 태그·함께 나온 음식. 요청 시 계산하며 저장하지 않습니다.'),
        'InstagramInsightsResponse': obj({'data': ref('InstagramInsights'), 'meta': ref('Meta')}),
        'ExploreValue': obj({'value': scalar('integer', '0~100. "<1"이나 빈 칸이면 null', nullable=True, minimum=0, maximum=100),
                             'value_text': text('파일에 적힌 그대로("<1" 등). 빈 칸이면 null', nullable=True)}, '셀 값.'),
        'ExplorePoint': obj({'at': text('기간 시작(YYYY-MM-DD 또는 YYYY-MM-DDTHH:00)'), 'value': scalar('integer', nullable=True, minimum=0, maximum=100),
                             'value_text': text(nullable=True)}, '시계열 한 점.'),
        'ExploreImport': obj({
            'import_id': text('가져오기 ID'), 'kind': enum(('TIME_SERIES', 'GEO', 'RELATED_QUERIES', 'RELATED_TOPICS')),
            'query': obj({'terms': array(text()), 'geo': text('지역 코드'), 'period_label': text('Explore 기간 표시'),
                          'category': text('카테고리', nullable=True), 'search_property': enum(('web', 'images', 'news', 'shopping', 'youtube')),
                          'retrieved_on': day('운영자가 내려받은 날'),
                          'plan_id': text('관리자 조회 계획의 행(예: solo-3007c29a-12m). 계획 없이 가져왔으면 null', nullable=True)},
                         '조회 조건(운영자 입력 + 파일 머리글).'),
            'normalization': enum(('RELATIVE_0_100_MAX_POINT_IN_FILE', 'RELATIVE_0_100_TOP_REGION_IN_FILE', 'TOP_RELATIVE_0_100_RISING_GROWTH_TEXT'),
                                  '이 파일 안의 정규화 기준. 다른 가져오기와 비교하지 않습니다.'),
            'imported_at': moment('가져온 시각'), 'note': text('메모', nullable=True),
            'quality': obj({'terms': array(obj({'term': text(), 'points': count('점(지역) 수'), 'zero': count('0인 점'),
                                                'below_one': count('"<1"인 점'), 'missing': count('빈 칸'),
                                                'peak': scalar('integer', '이 파일 안 최댓값', nullable=True, minimum=0, maximum=100),
                                                'low_resolution': scalar('boolean', '대부분 0·<1이거나 함께 조회한 검색어에 눌려 모양을 읽기 어려움')})),
                            'warnings': array(text())},
                           '검색어별 바닥값 비율. TIME_SERIES·GEO일 때만', nullable=True),
            'time_series': obj({'resolution': enum(('day', 'week', 'month', 'time')), 'start': day('시작'), 'end': day('끝'),
                                'max_value_in_file': scalar('integer', nullable=True),
                                'series': array(obj({'term': text(), 'header_label': text(nullable=True), 'points': array(ref('ExplorePoint'))}))},
                               'TIME_SERIES일 때만', nullable=True),
            'geo': obj({'geo_level': text('지역 단위 머리글'), 'terms': array(obj({'term': text(), 'header_label': text(nullable=True)})),
                        'regions': array(obj({'region': text(), 'values': array(ref('ExploreValue'), 'terms 순서')}))}, 'GEO일 때만', nullable=True),
            'related': array(obj({'section': enum(('TOP', 'RISING')), 'rank': scalar('integer', minimum=1), 'label': text(),
                                  'value': scalar('integer', 'TOP의 상대값(0~100). RISING은 null', nullable=True, minimum=0, maximum=100),
                                  'value_text': text('파일 표기(+250%, Breakout 등)', nullable=True), 'breakout': scalar('boolean'),
                                  'topic_type': text('연관 주제의 유형', nullable=True)}), 'RELATED_*일 때만')}, 'Explore CSV 가져오기 1건.'),
        'TrendsExplore': obj({'food': ref('FoodRef'), 'state': enum(('AVAILABLE', 'NOT_COLLECTED'), 'NOT_COLLECTED=이 음식에 연결된 가져오기 없음'),
                              'provider': obj({'name': text(), 'origin': enum(('manual_csv', 'mock'))}),
                              'items': array(ref('ExploreImport'), '조회일 최신순 최대 20건'), 'total_imports': count(),
                              'notes': array(text())},
                             '운영자가 Google 트렌드 Explore에서 내려받아 가져온 CSV. 가져오기마다 별도 0~100 기준이라 서로 잇거나 비교하지 않습니다.'),
        'TrendsExploreResponse': obj({'data': ref('TrendsExplore'), 'meta': ref('Meta')}),
        # GT-PIPELINE-1: Google Trends Explore batches (gt_*), analysed per request; estimates apart from raw values
        'GtBatchRef': obj({'batch_id': text('배치 ID(조회 1건)'), 'normalization_group': text('같은 값이면 같은 0~100 척도. 다른 그룹끼리는 비교하지 않음'),
                           'normalization': enum(('MAX_POINT_IN_REQUEST_100', 'TOP_REGION_100', 'SHARE_ACROSS_TERMS_PER_REGION',
                                                  'TOP_RELATIVE_100_RISING_GROWTH_TEXT')),
                           'method': enum(('MANUAL_CSV', 'OFFICIAL_API', 'TRENDSPYG_HTTP', 'DIRECT_HTTP', 'BROWSER'), '수집 방법'),
                           'collected_on': day('Google에서 받은 날'), 'resolution': enum(('DAY', 'WEEK', 'MONTH', 'HOUR'), nullable=True),
                           'period_code': enum(('30d', '90d', '12m', '5y', 'custom')), 'period_start': day(nullable=True),
                           'period_end': day('끝(포함하지 않는 날)', nullable=True), 'keywords': array(text()),
                           'quality_state': enum(('OK', 'LOW_VOLUME', 'EMPTY'))}, 'Explore 조회 1건의 식별·척도·품질.'),
        'GtPoint': obj({'date': text('구간 시작(YYYY-MM-DD 또는 YYYY-MM-DDTHH:00)'),
                        'value': scalar('integer', '0~100. "<1"이나 데이터 없음은 null', nullable=True, minimum=0, maximum=100),
                        'value_text': text('원본 표기', nullable=True), 'state': enum(('OBSERVED', 'ZERO', 'BELOW_ONE', 'NO_DATA')),
                        'partial': scalar('boolean', '수집 당시 끝나지 않은 구간(분석 제외)')}),
        'GtAnalysis': obj({'ma_window': count('이동평균 구간 수'),
                           'moving_average': array(obj({'date': text(), 'value': scalar('number', nullable=True)})),
                           'peak': obj({'date': text(), 'value': scalar('number')}, nullable=True),
                           'recent': obj({'window_points': count(), 'recent_mean': scalar('number', nullable=True),
                                          'previous_mean': scalar('number', nullable=True), 'change_pct': scalar('number', nullable=True)}, nullable=True),
                           'resurgences': array(obj({'trough_date': text(), 'trough_value': scalar('number'), 'peak_date': text(),
                                                     'peak_value': scalar('number')})),
                           'lifecycle': enum(('RISING', 'PEAK', 'RESURGING', 'REBOUNDING', 'DECLINING', 'FADED', 'STEADY', 'INSUFFICIENT', 'NO_SIGNAL')),
                           'lifecycle_label': text()}, '조회 1건 안에서 계산한 모양("<1"=0.5, 빈 칸 제외, 진행 중 구간 제외).'),
        'GtPanel': obj({'period_code': enum(('30d', '90d', '12m', '5y')), 'label': text(), 'batch': ref('GtBatchRef'),
                        'points': array(ref('GtPoint')), 'analysis': ref('GtAnalysis')}),
        'GtEstimate': obj({'stitch_id': text(), 'method': text(), 'period_start': day(nullable=True), 'period_end': day(nullable=True),
                           'reference_batch_id': text(nullable=True), 'chunk_count': count(),
                           'metrics': obj({'joins': count(), 'worst_dispersion': scalar('number', nullable=True),
                                           'calibration_corr': scalar('number', nullable=True), 'calibration_mape': scalar('number', nullable=True)}),
                           'points': array(obj({'date': day(), 'value': scalar('number', '추정값(주간 기준 조회의 척도)', nullable=True),
                                                'state': enum(('OBSERVED', 'ZERO', 'BELOW_ONE', 'NO_DATA'))})),
                           'note': text()}, '여러 일별 조회를 이어 붙인 추정치. 원본 값과 따로 보관하고 따로 표시합니다.', nullable=True),
        'GtRelatedItem': obj({'rank': scalar('integer', minimum=1), 'label': text(),
                              'value': scalar('integer', 'TOP의 상대값. RISING은 null', nullable=True, minimum=0, maximum=100),
                              'value_text': text('원본 표기(+250%, Breakout 등)', nullable=True), 'breakout': scalar('boolean'),
                              'topic_type': text(nullable=True),
                              'food': obj({'food_id': text(), 'canonical_name': text(), 'entity_kind': text()}, '이 이름과 같은 승인 음식', nullable=True)}),
        'GtRelatedList': obj({'batch': ref('GtBatchRef'), 'top': array(ref('GtRelatedItem')), 'rising': array(ref('GtRelatedItem')),
                              'changes': obj({'compared_batch_id': text(), 'compared_collected_on': day(),
                                              'new': array(obj({'section': enum(('TOP', 'RISING')), 'label': text(), 'rank': scalar('integer')})),
                                              'dropped': array(obj({'section': enum(('TOP', 'RISING')), 'label': text(), 'rank': scalar('integer')})),
                                              'moved': array(obj({'section': enum(('TOP', 'RISING')), 'label': text(), 'from': scalar('integer'),
                                                                  'to': scalar('integer')}))}, '같은 검색어의 직전 조회와 비교(순위만)', nullable=True)},
                             nullable=True),
        'GtComparisonMember': obj({'food': obj({'food_id': text(), 'canonical_name': text(), 'entity_kind': text()}, nullable=True), 'term': text(),
                                   'term_no': count(), 'mean_recent': scalar('number', nullable=True), 'mean_previous': scalar('number', nullable=True),
                                   'growth_pct': scalar('number', nullable=True), 'low_volume': scalar('boolean'),
                                   'peak': scalar('integer', nullable=True), 'rank': scalar('integer', nullable=True),
                                   'previous_rank': scalar('integer', nullable=True), 'rank_change': scalar('integer', '+면 순위 상승', nullable=True),
                                   'share_pct': scalar('number', '최근 평균 합 대비 비중(같은 조회 안)', nullable=True)}),
        'GtComparison': obj({'batch': ref('GtBatchRef'), 'period_code': text(), 'label': text(), 'window_points': count(),
                             'members': array(ref('GtComparisonMember')), 'note': text()}, '한 조회에 함께 넣은 음식끼리의 비교(같은 정규화 그룹).'),
        'GtRegionSet': obj({'batch': ref('GtBatchRef'), 'scope': enum(('SOLO', 'GROUP')), 'term': text(),
                            'normalization': enum(('TOP_REGION_100', 'SHARE_ACROSS_TERMS_PER_REGION')),
                            'regions': array(obj({'region': text(), 'value': scalar('integer', nullable=True, minimum=0, maximum=100),
                                                  'value_text': text(nullable=True), 'state': enum(('OBSERVED', 'ZERO', 'BELOW_ONE', 'NO_DATA'))}))}),
        'SearchTrends': obj({'food': ref('FoodRef'), 'state': enum(('AVAILABLE', 'NOT_COLLECTED')), 'origin': enum(('database', 'mock')),
                             'attribution': text('출처 표기'), 'long_term': array(ref('GtPanel'), '기간별 단독 조회(30일·90일·12개월·5년)'),
                             'estimate': ref('GtEstimate'),
                             'related': obj({'queries': ref('GtRelatedList'), 'topics': ref('GtRelatedList')}),
                             'network': array(obj({'food': obj({'food_id': text(), 'canonical_name': text(), 'entity_kind': text()}),
                                                   'via': array(text()), 'sections': array(enum(('TOP', 'RISING')))}), '연관 항목이 가리키는 다른 승인 음식'),
                             'regions': array(ref('GtRegionSet')), 'comparisons': array(ref('GtComparison')), 'notes': array(text())},
                            'Google 트렌드 Explore 조회를 조회 단위로 분석한 결과. 서로 다른 조회는 잇거나 비교하지 않습니다.'),
        'SearchTrendsResponse': obj({'data': ref('SearchTrends'), 'meta': ref('Meta')}),
        'RunCounts': obj({'successful': count('성공(관측) 회차 수'), 'failed': count('실패(미관측) 회차 수')}, '해당 구간의 관측 범위 회차.'),
        'TimelinePoint': obj({
            'start_date': day('구간 시작일(KST)'), 'end_date': day('구간 종료일(KST). 일 단위면 start_date와 같습니다.'),
            'days': count('구간 일수 (일=1, 주=1~7)'),
            'value': count('구간 고유 콘텐츠 수. value_state가 OBSERVED일 때만 숫자.', nullable=True),
            'value_state': enum(VALUE_STATES, '일: OBSERVED·NOT_OBSERVED·EVIDENCE_EXPIRED, 주: OBSERVED·NOT_OBSERVED·INSUFFICIENT_COVERAGE.'),
            'coverage': coverage, 'observed_days': count('구간 안에서 관측된 일수'),
            'complete': scalar('boolean', 'false=오늘(수집 진행 중) 포함 또는 기간 경계로 잘린 주.'),
            'runs': ref('RunCounts'),
            'legacy_unknown_value': count('출처 불명 과거 데이터의 고유 콘텐츠 수(본 값에 더하지 않음). 없으면 null.', nullable=True)},
            '추이 그래프의 한 점.'),
        'TimelineSeries': obj({'source_code': source, 'source_name': text('출처 표시명'), 'availability': availability,
                               'availability_reason': reason, 'metric': ref('SeriesMetric'),
                               'points': array(ref('TimelinePoint'), 'availability가 INCLUDED일 때만 채워집니다.')}, '출처별 추이.'),
        'Timeline': obj({'food': ref('FoodRef'), 'period': ref('Period'), 'granularity': enum(('day', 'week'), '집계 단위'),
                         'series': array(ref('TimelineSeries'))}),
        'TimelineResponse': obj({'data': ref('Timeline'), 'meta': ref('Meta')}),
        'PeriodMetric': obj({'metric_code': metric['properties']['metric_code'], 'unit': metric['properties']['unit'],
                             'item_label': text('콘텐츠 단위 표시명'), 'origin': enum(('live_api', 'mock'), '관측 회차 origin'),
                             'current': ref('PeriodValue'), 'previous': ref('PeriodValue'), 'change': ref('Change'),
                             'rankable': scalar('boolean', '순위 API에서 사용할 수 있는 지표인지')}, '기간 지표.'),
        'ProviderValue': obj({'metric_code': enum(('rss.approx_traffic',), 'Google 트렌드 RSS가 표시한 대략적 검색량 문구'),
                              'unit': enum(('approximate_search_traffic_text',)), 'raw_value': text('제공자 표시 문자열 (예: 1,000+). 숫자로 바꾸거나 합산하지 마세요.'),
                              'keyword': text('트렌드 검색어. 음식 별칭과 정확히 같은 항목만 제공합니다.'),
                              'observed_at': moment('마지막 관측 시각.'), 'aggregatable': scalar('boolean', '항상 false')},
                             '제공자 표시값. 기간 안에 관측된 항목별 최신 값 (최대 5개, 최근순).'),
        'MetricQuality': obj({'checked_items': count('기간 안 확인된 고유 콘텐츠 수'), 'warn_items': count('품질 경고(WARN)가 있는 콘텐츠 수'),
                              'failed_runs': count('기간 안 실패(미관측) 회차 수')}, '기간 품질 요약. availability가 INCLUDED가 아니면 null.', nullable=True),
        'SourceMetrics': obj({'source_code': source, 'source_name': text('출처 표시명'), 'availability': availability,
                              'availability_reason': reason, 'metrics': array(ref('PeriodMetric'), 'INCLUDED일 때만 채워집니다.'),
                              'provider_values': array(ref('ProviderValue'), 'Google 트렌드 RSS만 제공합니다.'),
                              'quality': ref('MetricQuality'),
                              'last_observed_at': moment('이 출처의 마지막 관측 시각.', nullable=True),
                              'legacy_unknown': ref('LegacyUnknown')}, '출처별 기간 통계. 출처끼리 합산하지 않습니다.'),
        'FoodMetrics': obj({'food': ref('FoodRef'), 'period': ref('Period'), 'previous_period': ref('Period'),
                            'sources': array(ref('SourceMetrics'))}),
        'FoodMetricsResponse': obj({'data': ref('FoodMetrics'), 'meta': ref('Meta')}),
        'RankingBasis': obj({'source_code': source, 'source_name': text('출처 표시명'), 'metric': ref('MetricDefinition'),
                             'period': ref('Period'), 'previous_period': ref('Period'),
                             'scope': enum(('SINGLE_SOURCE',), '한 출처·한 단위·한 기간만 비교합니다. 종합 점수는 제공하지 않습니다.'),
                             'observation_scope': enum(('SHARED_FEED', 'PER_FOOD_QUERY'), 'SHARED_FEED=모든 음식이 같은 피드로 관측(RSS), '
                                                       'PER_FOOD_QUERY=음식별 검색 회차가 있는 날만 관측(Instagram)'),
                             'notes': array(text(), '해석 주의 문구')}, '순위 기준.'),
        'RankingEntry': obj({'rank': scalar('integer', '순위 (동점은 같은 순위, 다음 순위는 건너뜀: 1,2,2,4)', minimum=1),
                             'food': ref('FoodRef'), 'current': ref('PeriodValue'), 'previous': ref('PeriodValue'),
                             'change': ref('Change')}, '순위 항목. current.value_state는 항상 OBSERVED.'),
        'RankingExclusions': obj({'insufficient_coverage': count('기간 일부만 관측되어 제외된 음식 수'),
                                  'not_observed': count('기간 관측이 없어 제외된 음식 수'),
                                  'zero_value': count('include_zero=false로 제외된 정상 관측 0 음식 수')}, '순위에서 제외된 음식 수.'),
        'Rankings': obj({'basis': ref('RankingBasis'), 'items': array(ref('RankingEntry')), 'excluded': ref('RankingExclusions')}),
        'RankingsResponse': obj({'data': ref('Rankings'), 'page': ref('Page'), 'meta': ref('Meta')}),
        'SourcePolicy': obj({'policy_version': text('출처 정책 버전'), 'retention_days': count('근거 보존 일수. 제한 없으면 null.', nullable=True),
                             'mention_extraction': enum(('ALLOWED', 'POLICY_BLOCKED', 'NOT_APPLICABLE'), '음식 언급 추출 허용 여부'),
                             'metric_storage': enum(('STORED', 'TRANSIENT_ONLY', 'NONE'), '지표 저장 정책')}, '출처 정책.'),
        'WindowStats': obj({'runs_total': count('조회 기간 회차 수'), 'runs_successful': count('성공(관측) 회차 수'),
                            'runs_failed': count('실패 회차 수'), 'observed_days': count('성공 회차가 있는 일수'),
                            'coverage_counts': obj({c: count() for c in COVERAGES}, 'coverage별 회차 수')},
                           '조회 기간 수집 통계. INCLUDED가 아니면 null.', nullable=True),
        'SourceQuality': obj({'fail_results': count('품질 FAIL 결과 수'), 'warn_results': count('품질 WARN 결과 수'),
                              'rejected_items': count('품질 FAIL로 적재하지 않은 레코드 수')}, '조회 기간 품질 요약. INCLUDED가 아니면 null.', nullable=True),
        'LegacyStatus': obj({'runs': count('출처 불명 논리 회차 수'), 'items': count('출처 불명 콘텐츠 수'), 'coverage': enum(('UNKNOWN',))},
                            '출처 불명 과거 데이터 존재 여부. 없으면 null.', nullable=True),
        'SourceStatus': obj({'source_code': source, 'source_name': text('출처 표시명'), 'availability': availability,
                             'availability_reason': reason, 'policy': ref('SourcePolicy'),
                             'observation_scope': enum(('SHARED_FEED', 'PER_FOOD_QUERY'), nullable=True),
                             'last_run_at': moment('마지막 회차 시각.', nullable=True),
                             'last_successful_run_at': moment('마지막 성공 회차 시각.', nullable=True),
                             'latest_coverage': enum(COVERAGES, '마지막 회차 coverage', nullable=True),
                             'window_stats': ref('WindowStats'), 'quality': ref('SourceQuality'), 'legacy_unknown': ref('LegacyStatus')},
                            '출처 수집 상태. YouTube·NAVER는 정책 정보만 제공합니다.'),
        'Aggregation': obj({'mode': enum(('read_time',), '요청 시 계산 (저장 집계 없음)'),
                            'materialized': scalar('boolean', '저장 집계 사용 여부 (현재 false)'),
                            'pending_entity_changes': count('관측 재처리 대기 중인 별칭·병합 변경 수')}, '집계 방식.'),
        'SourcesStatus': obj({'data_through': moment('포함 출처의 마지막 성공 관측 시각.', nullable=True),
                              'window': ref('Period'), 'sources': array(ref('SourceStatus')), 'aggregation': ref('Aggregation')}),
        'SourcesStatusResponse': obj({'data': ref('SourcesStatus'), 'meta': ref('Meta')}),
        'PublicDataProvider': pd_provider,
        'PublicDataProduct': obj(pd_product, '식품안전나라 품목제조보고 제품 한 건.'),
        'PublicDataProductQuery': obj({
            'q': text('제품명 검색어', nullable=True), 'food_id': text('연결된 음식 ID', nullable=True),
            'match': enum(PD_MATCHES, '연결 분류 필터', nullable=True), 'food_type_id': text(nullable=True), 'maker_id': text(nullable=True),
            'ingredient_id': text(nullable=True), 'reported_from': day(nullable=True), 'reported_to': day(nullable=True),
            'production': enum(('active', 'ended'), nullable=True), 'sort': enum(('recent', 'name'))}, '적용된 조건.'),
        'PublicDataProductList': obj({'items': array(ref('PublicDataProduct')), 'query': ref('PublicDataProductQuery'),
                                      'provider': ref('PublicDataProvider')}),
        'PublicDataProductListResponse': obj({'data': ref('PublicDataProductList'), 'page': ref('Page'), 'meta': ref('Meta')}),
        'PublicDataProductIngredient': obj({
            'position': scalar('integer', '원재료 표시 순서(1부터)', minimum=1), 'label': text('C002 원재료명 원문 조각'),
            'order_no': scalar('integer', 'C002 RAWMTRL_ORDNO(조각 수와 맞을 때만, 아니면 null)', nullable=True, minimum=0),
            'ingredient_id': text('원재료 표기 ID'), 'normalized_name': text('정규화 표기(공백 제거·NFC). 서로 다른 표기를 합치지 않습니다.'),
            'base_name': text('괄호 밖 이름'), 'detail': text('괄호 안 내용(원산지·하위 원재료)', nullable=True), 'kind': pd_kind,
            'rule_group': text('분석용 원재료 그룹(규칙 기반, 예: 코코아분말→카카오). 분류하지 않으면 null', nullable=True)}),
        'PublicDataProductFood': obj({'food_id': text('음식 ID'), 'canonical_name': text('대표 음식명'), 'match': pd_match,
                                      'matched_name': text('이 제품을 찾은 검색어(대표명·별칭)')}),
        'PublicDataProvenance': obj({'dataset': enum(('I1250', 'C002', 'LEGACY'), 'LEGACY=이전 파일 캐시'),
                                     'origin': enum(PD_ORIGINS, 'live_api=식품안전나라 응답, legacy_cache=이전 파일 캐시, mock=Mock 서버 가상 행'), 'version': scalar('integer', '원본 행 버전(내용이 바뀌면 증가)', minimum=1),
                                     'source_changed_on': day('제공처 변경일', nullable=True), 'first_seen_at': moment('처음 저장'),
                                     'last_seen_at': moment('마지막으로 다시 확인'), 'changed_at': moment('마지막 내용 변경')}),
        'PublicDataProductDetail': obj(dict(pd_product, **{
            'license_no': text('인허가번호(LCNS_NO)', nullable=True), 'industry': text('업종(INDUTY_CD_NM)', nullable=True),
            'shelf_life': text('소비기한(POG_DAYCNT 원문)', nullable=True), 'quality_keep_days': text('품질유지기한 원문', nullable=True),
            'usage': text('용도 원문', nullable=True), 'purpose': text('용법 원문', nullable=True),
            'product_form': text('성상 원문', nullable=True), 'packaging': text('포장재질 원문', nullable=True),
            'high_calorie_low_nutrition': text('고열량저영양 여부 원문', nullable=True), 'child_certified': text('어린이기호식품 품질인증 원문', nullable=True),
            'domestic_export': enum(('domestic', 'domestic_and_export'), '내수/수출 구분', nullable=True),
            'raw_materials_text': text('C002 원재료명 원문', nullable=True),
            'ingredients': array(ref('PublicDataProductIngredient'), '원재료를 표시 순서대로(괄호 안 쉼표로 나누지 않음). C002 행이 없으면 빈 목록'),
            'foods': array(ref('PublicDataProductFood'), '이 제품과 연결된 승인 음식'),
            'provenance': array(ref('PublicDataProvenance'), '데이터셋별 원본 행 이력'),
            'first_seen_at': moment('처음 저장'), 'last_seen_at': moment('마지막 확인'), 'updated_at': moment('마지막 변경'),
            'provider': ref('PublicDataProvider')}), '제품 상세(원재료·연결 음식·출처 이력).'),
        'PublicDataProductResponse': obj({'data': ref('PublicDataProductDetail'), 'meta': ref('Meta')}),
        'PublicDataIngredient': obj({'ingredient_id': text('원재료 표기 ID'), 'name': text('정규화 표기'), 'base_name': text('괄호 밖 이름'),
                                     'detail': text('괄호 안 내용', nullable=True), 'kind': pd_kind,
                                     'rule_group': text('분석용 원재료 그룹', nullable=True), 'products': count('이 표기를 쓴 제품 수')}),
        'PublicDataIngredientList': obj({'items': array(ref('PublicDataIngredient')),
                                         'query': obj({'q': text(nullable=True), 'kind': enum(PD_KINDS, nullable=True),
                                                       'food_id': text(nullable=True)}, '적용된 조건.'),
                                         'provider': ref('PublicDataProvider')}),
        'PublicDataIngredientListResponse': obj({'data': ref('PublicDataIngredientList'), 'page': ref('Page'), 'meta': ref('Meta')}),
        'PublicDataMaker': obj({'maker_id': text('LCNS_ + 인허가번호'), 'name': text('제조사명'), 'industry': text('업종', nullable=True),
                                'products': count('보고 제품 수'), 'first_reported_on': day('첫 보고일', nullable=True),
                                'latest_reported_on': day('최근 보고일', nullable=True)}),
        'PublicDataMakerList': obj({'items': array(ref('PublicDataMaker')),
                                    'query': obj({'q': text(nullable=True), 'food_id': text(nullable=True)}, '적용된 조건.'),
                                    'provider': ref('PublicDataProvider')}),
        'PublicDataMakerListResponse': obj({'data': ref('PublicDataMakerList'), 'page': ref('Page'), 'meta': ref('Meta')}),
        'PublicDataFoodType': obj({'food_type_id': text('식품유형 ID'), 'name': text('식품유형'), 'products': count('제품 수')}),
        'PublicDataFoodTypeList': obj({'items': array(ref('PublicDataFoodType')), 'query': obj({'food_id': text(nullable=True)}, '적용된 조건.'),
                                       'provider': ref('PublicDataProvider')}),
        'PublicDataFoodTypeListResponse': obj({'data': ref('PublicDataFoodTypeList'), 'meta': ref('Meta')}),
        'PublicDataStatusCounts': obj({
            'products': count('저장된 제품 수'), 'products_with_both_datasets': count('I1250·C002 행이 모두 있는 제품 수'),
            'products_from_legacy_cache_only': count('이전 캐시 요약만 있는 제품 수'), 'makers': count('제조사 수'),
            'food_types': count('식품유형 수'), 'ingredients': count('원재료 표기 수'), 'product_ingredient_links': count('제품-원재료 연결 수'),
            'food_product_links': count('활성 음식-제품 연결 수'),
            'source_rows': obj({'I1250': count(), 'C002': count(), 'LEGACY': count()}, '데이터셋별 원본 행 수'),
            'source_row_versions_replaced': count('내용이 바뀌어 이력으로 옮긴 원본 행 버전 수')}, '저장 건수.'),
        'PublicDataFoodCoverage': obj({'food_id': text('음식 ID'), 'canonical_name': text('대표 음식명'), 'linked_products': count('활성 연결 제품 수'),
                                       'provider_i1250_total_for_names': count('검색어별 제공처 I1250 total_count 합(마지막 전체 검색 기준). '
                                                                               '같은 제품이 여러 검색어에 잡히면 중복 포함', nullable=True),
                                       'last_mode': enum(('FULL', 'INCREMENTAL', 'LEGACY'), '마지막 성공 방식', nullable=True),
                                       'last_success_at': moment('마지막 성공', nullable=True),
                                       'last_full_success_at': moment('마지막 전체 검색 성공', nullable=True),
                                       'last_error': text('마지막 시도의 실패 코드(성공이면 null)', nullable=True)}),
        'PublicDataRun': obj({'run_id': text('회차 ID'), 'kind': enum(('LEGACY_IMPORT', 'SYNC', 'REBUILD')), 'trigger': enum(('AUTOMATIC', 'MANUAL')),
                              'status': enum(('RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED')), 'started_at': moment('시작'),
                              'finished_at': moment('종료', nullable=True), 'requests': count('제공처 요청 수(재시도 포함)'),
                              'rows_fetched': count('받은 행 수'), 'products_new': count('새 제품 수'), 'products_changed': count('내용이 바뀐 제품 수'),
                              'error_kind': text('실패 코드', nullable=True)}),
        'PublicDataStatus': obj({'counts': ref('PublicDataStatusCounts'), 'foods': array(ref('PublicDataFoodCoverage'), '음식별 수집 범위'),
                                 'last_successful_sync_at': moment('마지막 성공(또는 부분 성공) 수집 회차 종료', nullable=True),
                                 'runs': array(ref('PublicDataRun'), '최근 10회(최신순)'), 'provider': ref('PublicDataProvider')}),
        'PublicDataStatusResponse': obj({'data': ref('PublicDataStatus'), 'meta': ref('Meta')}),
        'PublicDataMonth': obj({'month': text('YYYY-MM', pattern='^[0-9]{4}-[0-9]{2}$'), 'products': count('그 달 보고 제품 수'),
                                'makers': count('그 달 보고한 제조사 수'), 'new_makers': count('그 달 처음 보고한 제조사 수'),
                                'cumulative_makers': count('누적 제조사 수')}),
        'PublicDataTypeYear': obj({'year': text('YYYY', pattern='^[0-9]{4}$'), 'food_type': text('식품유형', nullable=True), 'products': count()}),
        'PublicDataIngredientShare': obj({'ingredient': text('원재료 그룹'), 'products': count('이 그룹을 표시한 제품 수'),
                                          'share': scalar('number', '그 해 원재료가 기재된 제품 중 비율', nullable=True, minimum=0, maximum=1)}),
        'PublicDataIngredientYear': obj({'year': text('YYYY', pattern='^[0-9]{4}$'), 'products': count('그 해 보고 제품 수'),
                                         'products_with_materials': count('그 중 C002 원재료가 있는 제품 수'),
                                         'top': array(ref('PublicDataIngredientShare'), '최대 10개')}),
        'PublicDataAnalysis': obj({'food': ref('FoodRef'),
                                   'state': enum(('COLLECTED', 'NOT_COLLECTED'), 'NOT_COLLECTED=아직 수집 성공 없음(0건과 다름, 빈 시계열)'),
                                   'match': enum(tuple(PD_BASES), '분석에 넣은 연결 분류'), 'last_success_at': moment('마지막 수집 성공', nullable=True),
                                   'monthly': array(ref('PublicDataMonth'), '보고가 있는 달만(오름차순). 보고 건수는 판매량이 아닙니다.'),
                                   'food_types_by_year': array(ref('PublicDataTypeYear')), 'ingredients_by_year': array(ref('PublicDataIngredientYear')),
                                   'provider': ref('PublicDataProvider')}),
        'PublicDataAnalysisResponse': obj({'data': ref('PublicDataAnalysis'), 'meta': ref('Meta')}),
    }


def _param(name, where, schema, description, required=False):
    return {'name': name, 'in': where, 'required': required, 'description': description, 'schema': schema}


PARAMETERS = {
    'FoodId': _param('food_id', 'path', {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,128}$'}, '음식 ID', True),
    'Period': _param('period', 'query', {'type': 'string', 'enum': list(PERIODS), 'default': '7d'}, '기간. end_date를 포함해 거슬러 올라간 일수.'),
    'TimelinePeriod': _param('period', 'query', {'type': 'string', 'enum': list(PERIODS), 'default': '30d'},
                             '기간. end_date를 포함해 거슬러 올라간 일수.'),
    'EndDate': _param('end_date', 'query', {'type': 'string', 'format': 'date'},
                      '기간 종료일(포함, KST). 기본값은 어제(마지막 완결 일자). 오늘까지 지정할 수 있습니다.'),
    'Granularity': _param('granularity', 'query', {'type': 'string', 'enum': ['day', 'week'], 'default': 'day'},
                          'day=일별, week=월요일 시작 주별(KST). 주별 값은 주 안의 콘텐츠 집합을 다시 계산합니다.'),
    'SourceFilter': _param('source', 'query', {'type': 'string', 'enum': list(SOURCE_CODES)}, '한 출처만 조회. 없으면 모든 출처.'),
    'RankingSource': _param('source', 'query', {'type': 'string', 'enum': list(SOURCE_CODES)},
                            '순위를 만들 출처. google_trends_rss·instagram_graph만 가능하며 나머지는 422.', True),
    'Metric': _param('metric', 'query', {'type': 'string', 'enum': [METRIC_CODE], 'default': METRIC_CODE}, '순위 지표'),
    'Kind': _param('kind', 'query', {'type': 'string', 'enum': list(ENTITY_KINDS)}, '음식 유형 필터'),
    'Query': _param('q', 'query', {'type': 'string', 'minLength': 1, 'maxLength': 100},
                    '대표 음식명·승인 별칭 검색어. 공백과 대소문자를 무시한 부분 일치.'),
    'Sort': _param('sort', 'query', {'type': 'string', 'enum': list(SORTS)},
                   '정렬. 기본값은 q가 있으면 relevance, 없으면 name. -last_observed_at=최근 관측순.'),
    'InterestPeriod': _param('period', 'query', {'type': 'string', 'enum': ['7d', '30d', '90d', '180d', '365d'], 'default': '30d'},
                             '조회 기간. 180d·365d는 주별(월요일 시작)'),
    'InterestDevice': _param('device', 'query', {'type': 'string', 'enum': ['pc', 'mo']}, '검색 기기(없으면 전체)'),
    'InterestGender': _param('gender', 'query', {'type': 'string', 'enum': ['f', 'm']}, '성별(없으면 전체)'),
    'InterestAge': _param('age', 'query', {'type': 'string', 'enum': ['10s', '20s', '30s', '40s', '50s', '60s']},
                          '연령대(10s=13~18세, 20s=19~29세, 60s=60세 이상; 없으면 전체)'),
    'Limit': _param('limit', 'query', {'type': 'integer', 'minimum': 1, 'maximum': 100, 'default': 20}, '페이지 크기'),
    'Cursor': _param('cursor', 'query', {'type': 'string', 'maxLength': 512}, '이전 응답의 page.next_cursor'),
    'ReportNo': _param('report_no', 'path', {'type': 'string', 'pattern': '^[0-9]{1,20}$'}, '품목제조보고번호', True),
    'PdQuery': _param('q', 'query', {'type': 'string', 'minLength': 1, 'maxLength': 100}, '이름 부분 일치(대소문자 무시)'),
    'PdFood': _param('food_id', 'query', {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,128}$'}, '이 음식과 연결된 항목만'),
    'PdMatch': _param('match', 'query', {'type': 'string', 'enum': list(PD_MATCHES)}, '연결 분류(food_id 필요)'),
    'PdFoodType': _param('food_type_id', 'query', {'type': 'string', 'pattern': '^FT_[0-9a-f]{24}$'}, '식품유형 ID'),
    'PdMaker': _param('maker_id', 'query', {'type': 'string', 'pattern': '^LCNS_[0-9A-Za-z-]{1,40}$'}, '제조사 ID'),
    'PdIngredient': _param('ingredient_id', 'query', {'type': 'string', 'pattern': '^ING_[0-9a-f]{24}$'}, '이 원재료 표기를 쓴 제품만'),
    'PdFrom': _param('reported_from', 'query', {'type': 'string', 'format': 'date'}, '보고일 시작(포함)'),
    'PdTo': _param('reported_to', 'query', {'type': 'string', 'format': 'date'}, '보고일 끝(포함)'),
    'PdProduction': _param('production', 'query', {'type': 'string', 'enum': ['active', 'ended']}, "생산종료여부 표시값(active='아니오', ended='예')"),
    'PdSort': _param('sort', 'query', {'type': 'string', 'enum': ['recent', 'name'], 'default': 'recent'},
                     'recent=보고일 최신순(보고일 없는 제품은 끝), name=제품명순'),
    'PdKind': _param('kind', 'query', {'type': 'string', 'enum': list(PD_KINDS)}, '원재료 표기 분류'),
    'PdBasis': _param('match', 'query', {'type': 'string', 'enum': list(PD_BASES), 'default': 'core'}, '분석에 넣을 연결 분류'),
    'IncludeZero': _param('include_zero', 'query', {'type': 'string', 'enum': ['true', 'false'], 'default': 'false'},
                          'true면 정상 관측 0인 음식도 순위에 포함'),
}


def _response(description, schema):
    return {'description': description, 'content': {'application/json': {'schema': ref(schema)}}}


RESPONSES = {
    'BadRequest': _response('잘못된 파라미터·커서 또는 관리 토큰 포함 (INVALID_PARAMETER, INVALID_CURSOR, ADMIN_TOKEN_NOT_ACCEPTED)', 'ErrorResponse'),
    'Forbidden': _response('허용되지 않은 Host (FORBIDDEN_HOST)', 'ErrorResponse'),
    'FoodNotFound': _response('음식 없음 (FOOD_NOT_FOUND)', 'ErrorResponse'),
    'ProductNotFound': _response('제품 없음 (PRODUCT_NOT_FOUND)', 'ErrorResponse'),
    'SourceNotRankable': _response('정책상 순위 미제공 출처 (SOURCE_NOT_RANKABLE)', 'ErrorResponse'),
    'InternalError': _response('서버 내부 오류 (INTERNAL_ERROR)', 'ErrorResponse'),
    'Unavailable': _response('저장소 사용 불가 (DATA_UNAVAILABLE)', 'ErrorResponse'),
}


def _operation(operation_id, tag, summary, description, parameters, schema, extra=()):
    responses = {'200': _response('성공', schema)}
    for status, name in (('400', 'BadRequest'), ('403', 'Forbidden')) + tuple(extra) + (('500', 'InternalError'), ('503', 'Unavailable')):
        responses[status] = {'$ref': '#/components/responses/' + name}
    return {'get': {'operationId': operation_id, 'tags': [tag], 'summary': summary, 'description': description,
                    'parameters': [{'$ref': '#/components/parameters/' + p} for p in parameters], 'responses': responses}}


OPERATIONS = {
    BASE_PATH + '/health': _operation(
        'getHealth', 'Health', '연결 확인', 'Base URL 설정 확인용. 데이터 모드(mock/database)와 계약 버전을 반환합니다.', (), 'HealthResponse'),
    BASE_PATH + '/foods': _operation(
        'listFoods', 'Foods', '음식 목록·검색',
        '승인된 활성 음식만 반환합니다(병합·검토 대기 후보 제외). q는 대표 음식명과 승인 별칭을 공백·대소문자 무시로 검색합니다.',
        ('Query', 'Kind', 'Sort', 'Limit', 'Cursor'), 'FoodListResponse'),
    BASE_PATH + '/foods/{food_id}': _operation(
        'getFood', 'Foods', '음식 상세',
        '병합된 이전 ID로 요청하면 대상 음식을 200으로 반환하고 redirect에 요청 ID를 넣습니다. 앱은 data.food_id를 저장하세요.',
        ('FoodId',), 'FoodDetailResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/foods/{food_id}/timeline': _operation(
        'getFoodTimeline', 'Analytics', '음식별 관측 추이',
        '출처별 일·주 단위 고유 콘텐츠 수. 관측이 없는 날은 value=null(NOT_OBSERVED)이며 0과 다릅니다. 출처끼리 합산하지 않습니다.',
        ('FoodId', 'TimelinePeriod', 'EndDate', 'Granularity', 'SourceFilter'), 'TimelineResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/foods/{food_id}/metrics': _operation(
        'getFoodMetrics', 'Analytics', '음식별 출처 관측 통계',
        '기간 전체 고유 콘텐츠 수(기간 집합 재계산), 이전 기간 대비 변화, coverage·품질·출처 불명 데이터. 기간 전체가 관측된 경우에만 값을 제공합니다.',
        ('FoodId', 'Period', 'EndDate', 'SourceFilter'), 'FoodMetricsResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/foods/{food_id}/public-supply': _operation(
        'getFoodPublicSupply', 'PublicData', '음식별 공공데이터 공급·원재료',
        '식품안전나라(식약처) 품목제조보고·원재료로 본 신고 제품 수, 월별 신고 건수, 핵심 원재료, 최근 신고 제품. '
        '서버는 미리 조회해 둔 기록만 읽으며(외부 호출 없음) 아직 조회하지 않은 음식은 state=NOT_COLLECTED입니다.',
        ('FoodId',), 'PublicSupplyResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/foods/{food_id}/search-interest': _operation(
        'getFoodSearchInterest', 'PublicData', '음식별 NAVER 검색 관심도(사용자 요청 시 조회)',
        '이 엔드포인트만 외부 API를 부릅니다: 사용자가 상세 화면에서 요청할 때 NAVER 데이터랩에 1회 조회하고 결과를 저장·캐시하지 않습니다. '
        '하루 조회 수 한도와 같은 요청의 연속 호출 차단이 있으며, 한도·설정 문제는 503 DATA_UNAVAILABLE의 details.reason으로 알립니다.',
        ('FoodId', 'InterestPeriod', 'InterestDevice', 'InterestGender', 'InterestAge'), 'SearchInterestResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/foods/{food_id}/instagram-insights': _operation(
        'getFoodInstagramInsights', 'Analytics', '음식별 Instagram 게시물 특성',
        '확인된 게시물(정확 별칭, 최근 30일 근거 창)의 유형 분포, 작성 요일·시간대(KST), 함께 쓴 음식 해시태그, 같은 게시물에 나온 다른 음식. '
        '요청 시 계산하며 저장하지 않습니다. 수집이 페이지 상한에 닿았으면 sampling.state=LIMITED(표본 비율)입니다.',
        ('FoodId',), 'InstagramInsightsResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/foods/{food_id}/trends-explore': _operation(
        'getFoodTrendsExplore', 'PublicData', '음식별 Google 트렌드 Explore 가져오기',
        '운영자가 trends.google.com Explore에서 직접 내려받아 관리자 화면으로 가져온 CSV(시간별·지역별·연관 검색어·연관 주제). '
        '서버는 Google에 요청하지 않습니다. 가져오기마다 정규화 기준이 달라 이어 붙이거나 비교하지 않습니다.',
        ('FoodId',), 'TrendsExploreResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/foods/{food_id}/search-trends': _operation(
        'getFoodSearchTrends', 'Analytics', '음식별 Google 트렌드 장기 추세·연관 검색어·비교·지역',
        '저장된 Google 트렌드 Explore 조회(gt_*)를 조회 1건 단위로 분석합니다: 기간별 단독 조회의 정점·최근 변화·이동평균·생애주기·재유행, '
        '여러 일별 조회를 이어 붙인 추정치(따로 표시), 연관 검색어·주제와 직전 조회 대비 변화, 다른 승인 음식으로 이어지는 연관 항목, '
        '지역, 한 조회에 함께 넣은 음식끼리의 비교. 서버는 Google에 요청하지 않습니다.',
        ('FoodId',), 'SearchTrendsResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/foods/{food_id}/videos': _operation(
        'getFoodVideos', 'PublicData', '음식별 최근 YouTube 영상',
        '이 음식의 YouTube 추적 검색이 반환한 공개 영상(29일 보관). 제목·채널·게시일·썸네일·영상별 조회수·좋아요·링크를 API 값 그대로 줍니다.',
        ('FoodId', 'Limit'), 'FoodVideosResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/trends/rankings': _operation(
        'listRankings', 'Rankings', '출처별 관측 기준 순위',
        '한 출처·한 지표·한 기간의 값으로만 순위를 만듭니다. 기간 전체가 관측된 음식만 포함하며 종합 유행 점수는 제공하지 않습니다.',
        ('RankingSource', 'Metric', 'Period', 'EndDate', 'Kind', 'IncludeZero', 'Limit', 'Cursor'), 'RankingsResponse',
        (('422', 'SourceNotRankable'),)),
    BASE_PATH + '/sources/status': _operation(
        'getSourcesStatus', 'Sources', '데이터 갱신·수집 범위',
        '출처별 마지막 회차·성공 시각, 조회 기간(오늘을 끝으로 하는 period 일수) 회차·coverage·품질, 정책상 제공 여부와 출처 불명 데이터.',
        ('Period',), 'SourcesStatusResponse'),
    BASE_PATH + '/public-data/products': _operation(
        'listPublicDataProducts', 'PublicData', '식품안전나라 제품 목록',
        '서버 DB(운영 Oracle)에 저장한 품목제조보고 제품(승인 음식의 이름·별칭으로 검색한 범위, 전체 데이터 아님). '
        '제품명·음식·연결 분류·식품유형·제조사·원재료·보고일·생산 여부로 거르고 페이지로 받습니다. 외부 호출 없음.',
        ('PdQuery', 'PdFood', 'PdMatch', 'PdFoodType', 'PdMaker', 'PdIngredient', 'PdFrom', 'PdTo', 'PdProduction', 'PdSort', 'Limit', 'Cursor'),
        'PublicDataProductListResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/public-data/products/{report_no}': _operation(
        'getPublicDataProduct', 'PublicData', '식품안전나라 제품 상세',
        '제품 정보, C002 원재료(표시 순서·괄호 보존), 연결된 음식과 연결 분류, 데이터셋별 원본 행 이력.', ('ReportNo',),
        'PublicDataProductResponse', (('404', 'ProductNotFound'),)),
    BASE_PATH + '/public-data/ingredients': _operation(
        'listPublicDataIngredients', 'PublicData', '원재료 표기 목록',
        '정규화한 원재료 표기별 사용 제품 수(많은 순). 서로 다른 표기를 근거 없이 합치지 않습니다.',
        ('PdQuery', 'PdKind', 'PdFood', 'Limit', 'Cursor'), 'PublicDataIngredientListResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/public-data/makers': _operation(
        'listPublicDataMakers', 'PublicData', '제조사 목록', '인허가번호 기준 제조사별 보고 제품 수와 첫·최근 보고일(많은 순).',
        ('PdQuery', 'PdFood', 'Limit', 'Cursor'), 'PublicDataMakerListResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/public-data/food-types': _operation(
        'listPublicDataFoodTypes', 'PublicData', '식품유형별 제품 수', '식품유형(PRDLST_DCNM)별 제품 수(많은 순).', ('PdFood',),
        'PublicDataFoodTypeListResponse', (('404', 'FoodNotFound'),)),
    BASE_PATH + '/public-data/status': _operation(
        'getPublicDataStatus', 'PublicData', '식품안전나라 저장 현황',
        '저장 건수, 음식별 수집 범위(제공처 총건수와 연결 제품 수), 마지막 성공 수집, 최근 수집 회차.', (), 'PublicDataStatusResponse'),
    BASE_PATH + '/public-data/foods/{food_id}/analysis': _operation(
        'getPublicDataFoodAnalysis', 'PublicData', '음식별 제품화 분석',
        '연결 제품의 월별 보고 제품·제조사·신규 제조사, 연도별 식품유형·원재료 그룹 비율. 수집 전 음식은 state=NOT_COLLECTED(빈 시계열). '
        '보고 건수는 판매량이 아니고 보고일은 출시일과 다를 수 있습니다.',
        ('FoodId', 'PdBasis'), 'PublicDataAnalysisResponse', (('404', 'FoodNotFound'),)),
}

DESCRIPTION = '''MZFoodTraker의 읽기 전용 앱 데이터 API입니다. 모바일·웹 프레임워크와 무관한 HTTP/JSON 계약입니다.

- 인증 없음(읽기 전용). 관리 토큰(X-MZ-Admin-Token)은 받지 않으며 앱에 넣으면 안 됩니다.
- 성공 응답은 data·meta(목록은 page 포함), 오류 응답은 error·meta 형식입니다.
- 시각은 UTC 초 단위 RFC 3339(Z), 일자는 Asia/Seoul(UTC+09:00) 달력일(YYYY-MM-DD)입니다.
- value=null은 관측되지 않았거나 계산할 수 없음을 뜻하며 0(정상 관측 0)과 다릅니다. 상태는 value_state로 확인하세요.
- 출처별 순위(/trends/rankings)와 통계는 출처끼리 합산하지 않습니다.
- 유행 분석(/trends/lists, /foods/{food_id}/trend)만 서버가 계산해 저장한 다출처 점수이며, 항목별 구성값·기준·알고리즘 버전을 함께 줍니다.
- 알 수 없는 필드와 enum 값은 무시하거나 "알 수 없음"으로 처리하세요(1.x에서는 필드·값이 추가될 수 있습니다).
- meta.data_mode가 mock이면 가상 데이터입니다. 실제 유행 분석 결과로 표시하지 마세요.'''


def openapi(examples=None):
    """The published document. examples: {(path, status): [(name, summary, body)]} embedded as response examples."""
    from .trend_public import contract_parts  # TREND-UPGRADE trend-score routes, kept apart from the single-source B8 routes
    trend_paths, trend_schemas, trend_parameters, trend_tag = contract_parts()
    paths = json.loads(json.dumps(dict(OPERATIONS, **trend_paths)))
    components_responses = json.loads(json.dumps(RESPONSES))
    for (path, status), entries in sorted((examples or {}).items()):
        target = paths[path]['get']['responses'][status]
        if '$ref' in target:  # shared error responses carry examples per operation
            target = paths[path]['get']['responses'][status] = json.loads(json.dumps(components_responses[target['$ref'].rsplit('/', 1)[1]]))
        target['content']['application/json']['examples'] = {name: {'summary': summary, 'value': body} for name, summary, body in entries}
    return {
        'openapi': '3.0.3',
        'info': {'title': 'MZFoodTraker 앱 데이터 API', 'version': API_VERSION, 'description': DESCRIPTION},
        'servers': [{'url': 'http://127.0.0.1:8030', 'description': 'Mock 서버 (가상 데이터, python -m food_trends.app_mock)'},
                    {'url': 'http://10.0.2.2:8030', 'description': 'Android 에뮬레이터에서 호스트의 Mock 서버'},
                    {'url': 'http://127.0.0.1:8020', 'description': '로컬 실제 데이터 서버 (읽기 전용, python -m food_trends.app_api)'}],
        'tags': [{'name': 'Health', 'description': '연결 확인'}, {'name': 'Foods', 'description': '음식 목록·검색·상세'},
                 {'name': 'Analytics', 'description': '음식별 추이·출처 통계'}, {'name': 'Rankings', 'description': '출처별 순위'},
                 {'name': 'Sources', 'description': '데이터 갱신·수집 범위'},
                 {'name': 'PublicData', 'description': '공공데이터 보강 (식품안전나라 공급·원재료)'}, trend_tag],
        'security': [],
        'paths': paths,
        'components': {'schemas': dict(_schemas(), **trend_schemas), 'parameters': dict(PARAMETERS, **trend_parameters),
                       'responses': components_responses},
    }


# Deterministic YAML: block style, every string double-quoted (JSON escapes are valid YAML 1.1/1.2 escapes),
# multi-line text as literal blocks only when that round-trips exactly.

_PLAIN_KEY = re.compile(r'[A-Za-z_$][A-Za-z0-9_$]*')
_YAML11_WORDS = {'y', 'n', 'yes', 'no', 'on', 'off', 'true', 'false', 'null', '~'}


def _yaml_key(key):
    return key if _PLAIN_KEY.fullmatch(key) and key.lower() not in _YAML11_WORDS else json.dumps(key, ensure_ascii=False)


_YAML11_BREAKS = ('\u0085', ' ', ' ')  # line breaks in YAML 1.1 even inside quotes


def _yaml_scalar(value):
    if value is None or isinstance(value, bool):
        return {None: 'null', True: 'true', False: 'false'}[value]
    if isinstance(value, dict):
        return '{}'
    if isinstance(value, list):
        return '[]'
    out = json.dumps(value, ensure_ascii=False)
    for char in _YAML11_BREAKS:
        out = out.replace(char, '\\u%04x' % ord(char))
    return out


def _block_safe(value):
    return (isinstance(value, str) and '\n' in value and not value.endswith('\n') and not value[:1].isspace()
            and all(line == line.rstrip() and all(ord(c) >= 32 and c not in _YAML11_BREAKS for c in line)
                    for line in value.split('\n')) and '﻿' not in value)


def _yaml_lines(value, indent):
    pad, lines = ' ' * indent, []
    if isinstance(value, dict):
        for key, child in value.items():
            head = pad + _yaml_key(key) + ':'
            if isinstance(child, (dict, list)) and child:
                lines.append(head)
                lines.extend(_yaml_lines(child, indent + 2))
            elif _block_safe(child):
                lines.append(head + ' |-')
                lines.extend((pad + '  ' + line) if line else '' for line in child.split('\n'))
            else:
                lines.append(head + ' ' + _yaml_scalar(child))
    else:
        for child in value:
            if isinstance(child, dict) and child:
                nested = _yaml_lines(child, indent + 2)
                lines.append(pad + '- ' + nested[0].lstrip())
                lines.extend(nested[1:])
            elif isinstance(child, list) and child:
                raise ValueError('nested sequences are not used by the contract')
            else:
                lines.append(pad + '- ' + _yaml_scalar(child))
    return lines


def to_yaml(document):
    return '\n'.join(_yaml_lines(document, 0)) + '\n'


_YAML_ENTRY = re.compile(r'("(?:[^"\\]|\\.)*"|[A-Za-z_$][A-Za-z0-9_$]*):(?: (.*))?$')


class _SubsetReader:
    """Strict reader for exactly what to_yaml() emits; proves the YAML file encodes the JSON document."""

    def __init__(self, text):
        self.lines = text[:-1].split('\n') if text.endswith('\n') else text.split('\n')
        self.pos = 0

    def at(self, indent, prefix=''):
        return self.pos < len(self.lines) and self.lines[self.pos].startswith(' ' * indent + prefix)

    @staticmethod
    def scalar(raw):
        return {'{}': {}, '[]': []}[raw] if raw in ('{}', '[]') else json.loads(raw)

    def literal(self, indent):
        out = []
        while self.pos < len(self.lines) and (not self.lines[self.pos] or self.at(indent)):
            out.append(self.lines[self.pos][indent:])
            self.pos += 1
        while out and not out[-1]:  # trailing blank lines belong to whatever follows
            out.pop()
            self.pos -= 1
        return '\n'.join(out)

    def entry(self, result, indent, line):
        match = _YAML_ENTRY.match(line)
        if not match:
            raise ValueError('unexpected YAML at line %d' % self.pos)
        key = json.loads(match.group(1)) if match.group(1).startswith('"') else match.group(1)
        raw = match.group(2)
        if raw is None:
            result[key] = self.node(indent + 2)  # to_yaml() nests mappings and sequences two spaces deeper
        elif raw == '|-':
            result[key] = self.literal(indent + 2)
        else:
            result[key] = self.scalar(raw)

    def mapping(self, indent, first=None):
        result = {}
        if first is not None:
            self.entry(result, indent, first)
        while self.at(indent) and self.lines[self.pos][indent:indent + 1] not in (' ', '-'):
            self.pos += 1
            self.entry(result, indent, self.lines[self.pos - 1][indent:])
        return result

    def sequence(self, indent):
        result = []
        while self.at(indent, '- '):
            rest = self.lines[self.pos][indent + 2:]
            self.pos += 1
            result.append(self.mapping(indent + 2, rest) if _YAML_ENTRY.match(rest) else self.scalar(rest))
        return result

    def node(self, indent):
        return self.sequence(indent) if self.at(indent, '- ') else self.mapping(indent)


def load_yaml_subset(text):
    reader = _SubsetReader(text)
    document = reader.node(0)
    if reader.pos != len(reader.lines):
        raise ValueError('unparsed YAML at line %d' % (reader.pos + 1))
    return document


# Response checking against the document (OpenAPI 3.0 subset: no oneOf/anyOf/allOf).

def _resolve(document, schema):
    while '$ref' in schema:
        schema = document['components']['schemas'][schema['$ref'].rsplit('/', 1)[1]]
    return schema


def _valid_date(value):
    try:
        return bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', value)) and date.fromisoformat(value) is not None
    except ValueError:
        return False


def _valid_moment(value):
    try:
        return bool(DATE_TIME.fullmatch(value)) and datetime.fromisoformat(value[:-1]) is not None
    except ValueError:
        return False


_PYTHON_TYPES = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'integer': int, 'number': (int, float)}


def _check_number(instance, schema, path):
    return (['%s: below minimum' % path] if 'minimum' in schema and instance < schema['minimum'] else []) + \
           (['%s: above maximum' % path] if 'maximum' in schema and instance > schema['maximum'] else [])


def _check_string(instance, schema, path):
    problems = {'date': not _valid_date(instance), 'date-time': not _valid_moment(instance)}
    errors = ['%s: invalid %s' % (path, schema['format'])] if problems.get(schema.get('format')) else []
    if 'pattern' in schema and not re.search(schema['pattern'], instance):
        errors.append('%s: pattern mismatch' % path)
    if not schema.get('minLength', 0) <= len(instance) <= schema.get('maxLength', len(instance)):
        errors.append('%s: length out of range' % path)
    return errors


def _check_object(document, instance, schema, path, strict):
    properties = schema.get('properties', {})
    errors = ['%s: missing %s' % (path, name) for name in schema.get('required', []) if name not in instance]
    for name, child in instance.items():
        if name in properties:
            errors.extend(check(document, child, properties[name], '%s.%s' % (path, name), strict))
        elif strict:
            errors.append('%s: undeclared property %s' % (path, name))
    return errors


def check(document, instance, schema, path='$', strict=True):
    """List of violations. strict additionally rejects properties the document does not declare."""
    schema = _resolve(document, schema)
    if instance is None:
        return [] if schema.get('nullable') else ['%s: null is not allowed' % path]
    kind = schema.get('type')
    if isinstance(instance, bool) and kind in ('integer', 'number') or not isinstance(instance, _PYTHON_TYPES.get(kind, object)):
        return ['%s: expected %s' % (path, kind)]
    errors = ['%s: %r not in enum' % (path, instance)] if 'enum' in schema and instance not in schema['enum'] else []
    if kind in ('integer', 'number'):
        errors.extend(_check_number(instance, schema, path))
    elif kind == 'string':
        errors.extend(_check_string(instance, schema, path))
    elif kind == 'object':
        errors.extend(_check_object(document, instance, schema, path, strict))
    elif kind == 'array':
        for index, child in enumerate(instance):
            errors.extend(check(document, child, schema['items'], '%s[%d]' % (path, index), strict))
    return errors


def operation_for(document, path):
    """(template, operation) for a concrete request path, or (None, None)."""
    for template, item in document['paths'].items():
        pattern = '^' + re.sub(r'\\\{[a-z_]+\\\}', '[^/]+', re.escape(template)) + '$'
        if re.match(pattern, path):
            return template, item['get']
    return None, None


def response_schema(document, operation, status):
    response = operation['responses'][str(status)]
    if '$ref' in response:
        response = document['components']['responses'][response['$ref'].rsplit('/', 1)[1]]
    return response['content']['application/json']['schema']


def load_examples(directory):
    """docs/app-api/examples/*.json -> {(template, status): [(name, summary, body)]}."""
    document, examples = openapi(), {}
    for file in sorted(Path(directory).glob('*.json')):
        example = json.loads(file.read_text(encoding='utf-8'))
        template, operation = operation_for(document, example['request']['path'])
        if (not example.get('in_spec', True) or template is None or example['request']['method'] != 'GET'
                or str(example['status']) not in operation['responses']):
            continue  # large series and transport-level errors stay in the example files and ERRORS.md
        examples.setdefault((template, str(example['status'])), []).append((file.stem, example['summary'], example['response']))
    return examples


def render(directory):
    """(yaml text, json text) of the document with the examples found under directory/examples."""
    examples = Path(directory) / 'examples'
    document = openapi(load_examples(examples) if examples.is_dir() else None)
    return to_yaml(document), json.dumps(document, ensure_ascii=False, indent=2) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description='앱 API OpenAPI 문서 생성·검사 (외부 호출·DB 접근 없음)')
    parser.add_argument('--docs', default='docs/app-api', help='openapi.yaml·openapi.json을 둘 디렉터리')
    parser.add_argument('--check', action='store_true', help='파일이 생성 결과와 같은지 검사만 합니다')
    args = parser.parse_args(argv)
    directory = Path(args.docs)
    yaml_text, json_text = render(directory)
    targets = {directory / 'openapi.yaml': yaml_text, directory / 'openapi.json': json_text}
    if args.check:
        stale = [str(p) for p, content in targets.items() if not p.is_file() or p.read_text(encoding='utf-8') != content]
        print(json.dumps({'up_to_date': not stale, 'stale': stale}, ensure_ascii=False))
        return 1 if stale else 0
    directory.mkdir(parents=True, exist_ok=True)
    for file, content in targets.items():
        file.write_text(content, encoding='utf-8', newline='\n')
    print(json.dumps({'written': [str(p) for p in targets]}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
