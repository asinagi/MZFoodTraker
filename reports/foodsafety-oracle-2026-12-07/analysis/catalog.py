"""DATA_CATALOG and ERD of the fs_* tables as implemented (FS-ORACLE-2): generated from food_trends.public_data_schema, with
the production fill of every column from the read-only export (gcp/fs16_export.py).

    python -X utf8 reports/foodsafety-oracle-2026-12-07/analysis/catalog.py <fs-export.json>

Prints two markdown blocks to stdout: '## Oracle 구현' (catalog tables) and the mermaid ERD.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from food_trends.public_data_schema import TABLES  # noqa: E402
from food_trends.target_schema import KINDS as TYPES  # noqa: E402

MEANING = {
    'fs_collection_runs': {
        'run_id': '회차 ID (FSRUN_시각_난수)', 'run_kind': 'LEGACY_IMPORT·SYNC·REBUILD', 'trigger_kind': 'AUTOMATIC(서버 자동 루프)·MANUAL(운영자 명령)',
        'started_at': '시작 시각(UTC)', 'finished_at': '끝난 시각, 중단되면 6시간 뒤 다음 실행이 채움', 'status': 'RUNNING·SUCCEEDED·PARTIAL·FAILED',
        'requests': '제공처 요청 수(재시도 포함)', 'rows_fetched': '받은 행 수(두 서비스 합)', 'products_new': '새 제품', 'products_changed': '내용이 바뀐 제품',
        'products_unchanged': '해시가 같아 쓰지 않은 제품', 'error_kind': '실패 코드(키·URL 없음). interrupted = 서버 재시작으로 끊김',
        'details_json': '음식별 모드·기간·요청·행·실패·예산 부족'},
    'fs_source_rows': {
        'service': 'I1250·C002·LEGACY(이전 파일 캐시)', 'report_no': '품목제조보고번호 PRDLST_REPORT_NO', 'payload_json': '제공처 응답 행 원문(정렬 JSON)',
        'payload_hash': '원문 SHA-256', 'origin': 'live_api·legacy_cache·mock', 'source_changed_on': 'I1250 LAST_UPDT_DTM / C002 CHNG_DT (YYYYMMDD)',
        'version_no': '이 행의 몇 번째 버전인지', 'first_seen_at': '처음 받은 시각', 'last_seen_at': '마지막으로 받은 시각', 'changed_at': '원문이 마지막으로 바뀐 시각',
        'first_run_id': '처음 받은 회차', 'last_run_id': '마지막 회차'},
    'fs_source_row_history': {
        'service': '서비스', 'report_no': '품목제조보고번호', 'version_no': '바뀌기 전 버전', 'payload_json': '바뀌기 전 원문', 'payload_hash': '그 해시',
        'origin': '출처', 'valid_from': '그 버전이 처음 저장된 시각', 'replaced_at': '대체된 시각', 'replaced_by_run': '대체한 회차'},
    'fs_makers': {'maker_id': "'LCNS_'+인허가번호", 'license_no': 'LCNS_NO', 'maker_name': 'BSSH_NM', 'industry': 'INDUTY_CD_NM',
                  'first_seen_at': '처음 본 시각', 'updated_at': '이름·업종이 바뀐 시각'},
    'fs_food_types': {'food_type_id': "'FT_'+해시", 'type_name': 'PRDLST_DCNM (식품유형)', 'first_seen_at': '처음 본 시각'},
    'fs_products': {
        'report_no': 'PRDLST_REPORT_NO (12–16자리, 텍스트)', 'product_name': 'PRDLST_NM', 'maker_id': '→ fs_makers', 'maker_name': 'BSSH_NM',
        'license_no': 'LCNS_NO', 'food_type_id': '→ fs_food_types', 'reported_on': 'PRMS_DT → YYYY-MM-DD (허가·신고일, 출시일 아님)',
        'reported_month': 'reported_on의 YYYY-MM', 'last_updated_on': 'LAST_UPDT_DTM(I1250) 또는 CHNG_DT(C002) → YYYY-MM-DD',
        'production_ended': "PRODUCTION '예'→Y, '아니오'→N (등록부 값)", 'industry': 'INDUTY_CD_NM', 'shelf_life': 'POG_DAYCNT',
        'quality_keep_days': 'QLITY_MNTNC_TMLMT_DAYCNT', 'usage_text': 'USAGE', 'purpose_text': 'PRPOS', 'product_form': 'DISPOS (성상)',
        'packaging': 'FRMLC_MTRQLT (포장재질)', 'high_cal_low_nutrition': 'HIENG_LNTRT_DVS_NM', 'child_certified': 'CHILD_CRTFC_YN',
        'domestic_export': 'ETQTY_XPORT_PRDLST_YN', 'raw_materials_text': 'C002 RAWMTRL_NM 원문 그대로', 'raw_materials_order': 'C002 RAWMTRL_ORDNO',
        'has_i1250': 'I1250 행 있음 0/1', 'has_c002': 'C002 행 있음 0/1', 'origin': 'live_api·legacy_cache·mock',
        'source_status': 'ACTIVE·NOT_SEEN(FULL 검색에서 더 보이지 않음)', 'content_hash': '이 행 값의 해시(변경 판단)',
        'first_seen_at': '처음 본 시각', 'last_seen_at': '마지막으로 본 시각', 'updated_at': '값이 바뀐 시각', 'last_run_id': '마지막 회차'},
    'fs_ingredients': {
        'ingredient_id': "'ING_'+해시", 'normalized_name': '표기 단위: NFC + 공백 제거만 (UNIQUE)', 'display_name': '처음 본 원문 표기',
        'base_name': '괄호 밖 이름', 'detail_text': '괄호 안 내용(원산지·하위 원재료 등)', 'kind': 'INGREDIENT·ADDITIVE·WATER·COMPOSITE_LABEL (규칙 라벨)',
        'rule_group': '묶음 라벨(예: 중력분→밀가루). 표기를 합치지 않음', 'rule_version': 'kind·rule_group을 만든 규칙 버전', 'first_seen_at': '처음 본 시각'},
    'fs_product_ingredients': {
        'report_no': '→ fs_products', 'position': '라벨 표시 순서(1부터)', 'ingredient_id': '→ fs_ingredients', 'raw_segment': '원문 조각(공백 포함 그대로)',
        'order_no': 'RAWMTRL_ORDNO의 같은 자리 값(개수가 맞을 때만)', 'parse_version': '분할 규칙 버전'},
    'fs_food_links': {
        'food_id': '→ food_entities (승인 음식)', 'report_no': '→ fs_products', 'matched_name': '이 제품을 찾은 검색어(이름·별칭)',
        'match_kind': 'core·derived·other (이름 규칙 추정)', 'match_version': '분류 규칙 버전(fs-match-v2)', 'status': 'ACTIVE·REVOKED(FULL에서 더 안 보임)',
        'first_linked_at': '처음 연결', 'last_confirmed_at': '마지막 확인', 'revoked_at': '철회 시각'},
    'fs_food_sync': {
        'food_id': '→ food_entities', 'canonical_name': '음식 이름', 'searched_names_json': '마지막 검색어 목록(이름+별칭)', 'last_mode': 'FULL·INCREMENTAL·LEGACY',
        'last_attempt_at': '마지막 시도', 'last_success_at': '마지막 성공(하루 한 번 판단 기준)', 'last_full_success_at': '마지막 FULL 성공(주 1회 판단 기준)',
        'last_run_id': '→ fs_collection_runs', 'last_error_kind': '마지막 실패 코드', 'source_totals_json': '검색어 × 서비스별 제공처 총건수',
        'record_json': '앱이 읽는 음식 기록(record_version 2)', 'record_version': '기록 형식 버전', 'record_computed_at': '기록 계산 시각'},
}


def filled(rows, name):
    return sum(1 for r in rows if r.get(name) not in (None, '', [], {}))


def main():
    export = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    out = ['## Oracle 구현 (fs_* 스키마 v1, 운영 MZ_APP 실측 %s)' % export['as_of'], '',
           '`food_trends/public_data_schema.py`에서 생성했습니다. "채움"은 운영 행 중 값이 있는 행 수입니다.', '']
    for t in TABLES:
        rows = export.get(t.name, [])
        pk = set(t.pk)
        fk = {c: parent for cols, parent, _ in t.fks for c in cols}
        uq = {c for cols in t.unique for c in cols}
        out += ['### %s — %d행' % (t.name, len(rows)), '', '| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |', '|---|---|---|---|---:|---|']
        for c in t.columns:
            keys = ', '.join(k for k, on in (('PK', c.name in pk), ('FK→' + fk.get(c.name, ''), c.name in fk), ('UQ', c.name in uq)) if on)
            out.append('| %s | %s | %s | %s | %d | %s |' % (c.name, TYPES[c.kind][0], '가능' if c.null else '불가', keys, filled(rows, c.name),
                                                         MEANING.get(t.name, {}).get(c.name, '')))
        if t.checks:
            out.append('')
            out.append('CHECK: ' + '; '.join('`%s`' % x for x in t.checks))
        out.append('')
    erd = ['```mermaid', 'erDiagram',
           '  FOOD_ENTITIES ||--o{ FOOD_ALIASES : "food_id (핵심 스키마, 검색어 출처)"']
    for t in TABLES:
        for cols, parent, _ in t.fks:
            erd.append('  %s ||--o{ %s : "%s"' % (parent.upper(), t.name.upper(), ', '.join(cols)))
    for t in TABLES:
        pk = set(t.pk)
        fk = {c for cols, _, _ in t.fks for c in cols}
        uq = {c for cols in t.unique for c in cols}
        erd.append('  %s {' % t.name.upper())
        for c in t.columns:
            mark = ','.join(k for k, on in (('PK', c.name in pk), ('FK', c.name in fk), ('UK', c.name in uq)) if on)
            erd.append('    %s %s%s' % (c.kind, c.name, (' ' + mark) if mark else ''))
        erd.append('  }')
    erd.append('```')
    print('\n'.join(out))
    print('<!-- ERD -->')
    print('\n'.join(erd))


if __name__ == '__main__':
    main()
