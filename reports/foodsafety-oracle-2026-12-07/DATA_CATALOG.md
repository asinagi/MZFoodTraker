# 식품안전나라 I1250·C002 데이터 카탈로그 (2026-12-07 실측, 2차 갱신: Oracle 구현 열 명세 추가)

두 부분입니다. ① 원천 API 열 프로파일: 승인 음식 5개 이름 검색 결과 전 페이지(서비스별 1,637행). 변경일 표본은 그 끝 두 줄에 있습니다. 해석은 REPORT.md §4. ② Oracle 구현: 실제로 만든 `fs_*` 테이블의 열·형식·키·출처·운영 채움 수(스키마 코드에서 생성). 날짜·범위 해석은 REPORT.md §21, §24.

## 원천 API 열 프로파일 (1차 실측, 2026-12-07)

### I1250 — food-scoped rows 1637 (5 foods, every page)

| column | blank | distinct | max len | example |
|---|---:|---:|---:|---|
| BSSH_NM | 0 | 414 | 42 | 꼬랑지마카롱 |
| CHILD_CRTFC_YN | 1637 | 0 | 0 |  |
| DISPOS | 38 | 613 | 80 | 이미 이취가 없으며 특유의 풍미와 식감을 가지고 있다. |
| ETQTY_XPORT_PRDLST_YN | 43 | 2 | 1 | O |
| FRMLC_MTRQLT | 66 | 487 | 51 | 종이, pet |
| HIENG_LNTRT_DVS_NM | 0 | 3 | 4 | 해당없음 |
| INDUTY_CD_NM | 0 | 3 | 11 | 식품제조가공업 |
| LAST_UPDT_DTM | 0 | 607 | 8 | 20260627 |
| LCNS_NO | 0 | 414 | 11 | 20200280351 |
| POG_DAYCNT | 19 | 234 | 47 | 제조일로부터 12개월까지 |
| PRDLST_DCNM | 0 | 23 | 12 | 과자 |
| PRDLST_NM | 0 | 1288 | 38 | 꼬랑지 두쫀쿠 |
| PRDLST_REPORT_NO | 0 | 1637 | 16 | 20200280351531 |
| PRMS_DT | 0 | 882 | 8 | 20260113 |
| PRODUCTION | 0 | 1 | 3 | 아니오 |
| PRPOS | 1637 | 0 | 0 |  |
| QLITY_MNTNC_TMLMT_DAYCNT | 1314 | 64 | 56 | 제조일로부터 12개월 |
| USAGE | 55 | 379 | 1164 | 디저트 |

report_no: 1637 rows, 1637 distinct, lengths {14: 594, 13: 714, 15: 67, 12: 260, 16: 2}, LCNS_NO prefix 1637/1637
report_no shared by two foods (same product found by two names): 0

### C002 — food-scoped rows 1637 (5 foods, every page)

| column | blank | distinct | max len | example |
|---|---:|---:|---:|---|
| BSSH_NM | 0 | 414 | 42 | 꼬랑지마카롱 |
| CHNG_DT | 0 | 607 | 8 | 20260627 |
| ETQTY_XPORT_PRDLST_YN | 43 | 2 | 1 | O |
| LCNS_NO | 0 | 414 | 11 | 20200280351 |
| PRDLST_DCNM | 0 | 23 | 12 | 과자 |
| PRDLST_NM | 0 | 1288 | 38 | 꼬랑지 두쫀쿠 |
| PRDLST_REPORT_NO | 0 | 1637 | 16 | 20200280351531 |
| PRMS_DT | 0 | 882 | 8 | 20260113 |
| RAWMTRL_NM | 0 | 1492 | 503 | 땅콩 또는 견과류가공품, 백설탕, 건면, 물엿, 화이트 |
| RAWMTRL_ORDNO | 0 | 762 | 91 | 1,2,3,4,5,6,7,8,9,10,11 |

report_no: 1637 rows, 1637 distinct, lengths {14: 594, 13: 714, 15: 67, 12: 260, 16: 2}, LCNS_NO prefix 1637/1637
report_no shared by two foods (same product found by two names): 0

chng_I1250 since 20261201 total 7053 fetched 6000 distinct 6000 dups 0
chng_C002 since 20261201 total 7053 fetched 6000 distinct 6000 dups 0
totals I1250 1091148 C002 1091032

## Oracle 구현 (fs_* 스키마 v1, 운영 MZ_APP 실측 2026-12-07T15:38:47Z)

2026-12-08 KST 자동 실행 뒤 값입니다. 10:44:59Z 대비 두쫀쿠 별칭 FULL 검색으로 제품·연결 +66, 업체 +20, 식품유형 +1, 원재료 표기 +14, 원재료 행 +568이 늘었습니다(REPORT §20).

`food_trends/public_data_schema.py`에서 생성했습니다. "채움"은 운영 행 중 값이 있는 행 수입니다.

### fs_collection_runs — 5행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| run_id | VARCHAR2(128 CHAR) | 불가 | PK | 5 | 회차 ID (FSRUN_시각_난수) |
| run_kind | VARCHAR2(64 CHAR) | 불가 |  | 5 | LEGACY_IMPORT·SYNC·REBUILD |
| trigger_kind | VARCHAR2(64 CHAR) | 불가 |  | 5 | AUTOMATIC(서버 자동 루프)·MANUAL(운영자 명령) |
| started_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 5 | 시작 시각(UTC) |
| finished_at | TIMESTAMP(6) WITH TIME ZONE | 가능 |  | 5 | 끝난 시각, 중단되면 6시간 뒤 다음 실행이 채움 |
| status | VARCHAR2(64 CHAR) | 불가 |  | 5 | RUNNING·SUCCEEDED·PARTIAL·FAILED |
| requests | NUMBER(19) | 불가 |  | 5 | 제공처 요청 수(재시도 포함) |
| rows_fetched | NUMBER(19) | 불가 |  | 5 | 받은 행 수(두 서비스 합) |
| products_new | NUMBER(19) | 불가 |  | 5 | 새 제품 |
| products_changed | NUMBER(19) | 불가 |  | 5 | 내용이 바뀐 제품 |
| products_unchanged | NUMBER(19) | 불가 |  | 5 | 해시가 같아 쓰지 않은 제품 |
| error_kind | VARCHAR2(64 CHAR) | 가능 |  | 0 | 실패 코드(키·URL 없음). interrupted = 서버 재시작으로 끊김 |
| details_json | CLOB | 불가 |  | 5 | 음식별 모드·기간·요청·행·실패·예산 부족 |

CHECK: `run_kind IN ('LEGACY_IMPORT','SYNC','REBUILD')`; `trigger_kind IN ('AUTOMATIC','MANUAL')`; `status IN ('RUNNING','SUCCEEDED','PARTIAL','FAILED')`; `requests>=0`; `rows_fetched>=0`

### fs_source_rows — 4836행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| service | VARCHAR2(64 CHAR) | 불가 | PK | 4836 | I1250·C002·LEGACY(이전 파일 캐시) |
| report_no | VARCHAR2(64 CHAR) | 불가 | PK | 4836 | 품목제조보고번호 PRDLST_REPORT_NO |
| payload_json | CLOB | 불가 |  | 4836 | 제공처 응답 행 원문(정렬 JSON) |
| payload_hash | VARCHAR2(64 CHAR) | 불가 |  | 4836 | 원문 SHA-256 |
| origin | VARCHAR2(64 CHAR) | 불가 |  | 4836 | live_api·legacy_cache·mock |
| source_changed_on | VARCHAR2(64 CHAR) | 가능 |  | 3406 | I1250 LAST_UPDT_DTM / C002 CHNG_DT (YYYYMMDD) |
| version_no | NUMBER(19) | 불가 |  | 4836 | 이 행의 몇 번째 버전인지 |
| first_seen_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 4836 | 처음 받은 시각 |
| last_seen_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 4836 | 마지막으로 받은 시각 |
| changed_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 4836 | 원문이 마지막으로 바뀐 시각 |
| first_run_id | VARCHAR2(128 CHAR) | 불가 | FK→fs_collection_runs | 4836 | 처음 받은 회차 |
| last_run_id | VARCHAR2(128 CHAR) | 불가 | FK→fs_collection_runs | 4836 | 마지막 회차 |

CHECK: `service IN ('I1250','C002','LEGACY')`; `origin IN ('live_api','legacy_cache','mock')`; `version_no>=1`

### fs_source_row_history — 0행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| service | VARCHAR2(64 CHAR) | 불가 | PK | 0 | 서비스 |
| report_no | VARCHAR2(64 CHAR) | 불가 | PK | 0 | 품목제조보고번호 |
| version_no | NUMBER(19) | 불가 | PK | 0 | 바뀌기 전 버전 |
| payload_json | CLOB | 불가 |  | 0 | 바뀌기 전 원문 |
| payload_hash | VARCHAR2(64 CHAR) | 불가 |  | 0 | 그 해시 |
| origin | VARCHAR2(64 CHAR) | 불가 |  | 0 | 출처 |
| valid_from | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 0 | 그 버전이 처음 저장된 시각 |
| replaced_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 0 | 대체된 시각 |
| replaced_by_run | VARCHAR2(128 CHAR) | 불가 | FK→fs_collection_runs | 0 | 대체한 회차 |

CHECK: `service IN ('I1250','C002','LEGACY')`; `origin IN ('live_api','legacy_cache','mock')`

### fs_makers — 434행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| maker_id | VARCHAR2(128 CHAR) | 불가 | PK | 434 | 'LCNS_'+인허가번호 |
| license_no | VARCHAR2(64 CHAR) | 불가 | UQ | 434 | LCNS_NO |
| maker_name | VARCHAR2(1000 CHAR) | 불가 |  | 434 | BSSH_NM |
| industry | VARCHAR2(1000 CHAR) | 가능 |  | 434 | INDUTY_CD_NM |
| first_seen_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 434 | 처음 본 시각 |
| updated_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 434 | 이름·업종이 바뀐 시각 |

### fs_food_types — 24행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| food_type_id | VARCHAR2(128 CHAR) | 불가 | PK | 24 | 'FT_'+해시 |
| type_name | VARCHAR2(1000 CHAR) | 불가 | UQ | 24 | PRDLST_DCNM (식품유형) |
| first_seen_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 24 | 처음 본 시각 |

### fs_products — 1703행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| report_no | VARCHAR2(64 CHAR) | 불가 | PK | 1703 | PRDLST_REPORT_NO (12–16자리, 텍스트) |
| product_name | VARCHAR2(1000 CHAR) | 가능 |  | 1703 | PRDLST_NM |
| maker_id | VARCHAR2(128 CHAR) | 가능 | FK→fs_makers | 1703 | → fs_makers |
| maker_name | VARCHAR2(1000 CHAR) | 가능 |  | 1703 | BSSH_NM |
| license_no | VARCHAR2(64 CHAR) | 가능 |  | 1703 | LCNS_NO |
| food_type_id | VARCHAR2(128 CHAR) | 가능 | FK→fs_food_types | 1703 | → fs_food_types |
| reported_on | VARCHAR2(64 CHAR) | 가능 |  | 1703 | PRMS_DT → YYYY-MM-DD (허가·신고일, 출시일 아님) |
| reported_month | VARCHAR2(64 CHAR) | 가능 |  | 1703 | reported_on의 YYYY-MM |
| last_updated_on | VARCHAR2(64 CHAR) | 가능 |  | 1703 | LAST_UPDT_DTM(I1250) 또는 CHNG_DT(C002) → YYYY-MM-DD |
| production_ended | VARCHAR2(64 CHAR) | 가능 |  | 1703 | PRODUCTION '예'→Y, '아니오'→N (등록부 값) |
| industry | VARCHAR2(1000 CHAR) | 가능 |  | 1703 | INDUTY_CD_NM |
| shelf_life | VARCHAR2(1000 CHAR) | 가능 |  | 1684 | POG_DAYCNT |
| quality_keep_days | VARCHAR2(1000 CHAR) | 가능 |  | 330 | QLITY_MNTNC_TMLMT_DAYCNT |
| usage_text | CLOB | 가능 |  | 1648 | USAGE |
| purpose_text | VARCHAR2(1000 CHAR) | 가능 |  | 0 | PRPOS |
| product_form | VARCHAR2(1000 CHAR) | 가능 |  | 1665 | DISPOS (성상) |
| packaging | VARCHAR2(1000 CHAR) | 가능 |  | 1637 | FRMLC_MTRQLT (포장재질) |
| high_cal_low_nutrition | VARCHAR2(64 CHAR) | 가능 |  | 1703 | HIENG_LNTRT_DVS_NM |
| child_certified | VARCHAR2(64 CHAR) | 가능 |  | 0 | CHILD_CRTFC_YN |
| domestic_export | VARCHAR2(64 CHAR) | 가능 |  | 1660 | ETQTY_XPORT_PRDLST_YN |
| raw_materials_text | CLOB | 가능 |  | 1703 | C002 RAWMTRL_NM 원문 그대로 |
| raw_materials_order | VARCHAR2(1000 CHAR) | 가능 |  | 1703 | C002 RAWMTRL_ORDNO |
| has_i1250 | NUMBER(19) | 불가 |  | 1703 | I1250 행 있음 0/1 |
| has_c002 | NUMBER(19) | 불가 |  | 1703 | C002 행 있음 0/1 |
| origin | VARCHAR2(64 CHAR) | 불가 |  | 1703 | live_api·legacy_cache·mock |
| source_status | VARCHAR2(64 CHAR) | 불가 |  | 1703 | ACTIVE·NOT_SEEN(FULL 검색에서 더 보이지 않음) |
| content_hash | VARCHAR2(64 CHAR) | 불가 |  | 1703 | 이 행 값의 해시(변경 판단) |
| first_seen_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 1703 | 처음 본 시각 |
| last_seen_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 1703 | 마지막으로 본 시각 |
| updated_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 1703 | 값이 바뀐 시각 |
| last_run_id | VARCHAR2(128 CHAR) | 불가 | FK→fs_collection_runs | 1703 | 마지막 회차 |

CHECK: `has_i1250 IN (0,1)`; `has_c002 IN (0,1)`; `origin IN ('live_api','legacy_cache','mock')`; `source_status IN ('ACTIVE','NOT_SEEN')`; `production_ended IS NULL OR production_ended IN ('Y','N')`

### fs_ingredients — 786행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| ingredient_id | VARCHAR2(128 CHAR) | 불가 | PK | 786 | 'ING_'+해시 |
| normalized_name | VARCHAR2(1000 CHAR) | 불가 | UQ | 786 | 표기 단위: NFC + 공백 제거만 (UNIQUE) |
| display_name | VARCHAR2(1000 CHAR) | 불가 |  | 786 | 처음 본 원문 표기 |
| base_name | VARCHAR2(1000 CHAR) | 불가 |  | 786 | 괄호 밖 이름 |
| detail_text | VARCHAR2(1000 CHAR) | 가능 |  | 58 | 괄호 안 내용(원산지·하위 원재료 등) |
| kind | VARCHAR2(64 CHAR) | 불가 |  | 786 | INGREDIENT·ADDITIVE·WATER·COMPOSITE_LABEL (규칙 라벨) |
| rule_group | VARCHAR2(1000 CHAR) | 가능 |  | 647 | 묶음 라벨(예: 중력분→밀가루). 표기를 합치지 않음 |
| rule_version | VARCHAR2(64 CHAR) | 불가 |  | 786 | kind·rule_group을 만든 규칙 버전 |
| first_seen_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 786 | 처음 본 시각 |

CHECK: `kind IN ('INGREDIENT','ADDITIVE','WATER','COMPOSITE_LABEL')`

### fs_product_ingredients — 15499행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| report_no | VARCHAR2(64 CHAR) | 불가 | PK, FK→fs_products | 15499 | → fs_products |
| position | NUMBER(19) | 불가 | PK | 15499 | 라벨 표시 순서(1부터) |
| ingredient_id | VARCHAR2(128 CHAR) | 불가 | FK→fs_ingredients | 15499 | → fs_ingredients |
| raw_segment | VARCHAR2(1000 CHAR) | 불가 |  | 15499 | 원문 조각(공백 포함 그대로) |
| order_no | NUMBER(19) | 가능 |  | 15499 | RAWMTRL_ORDNO의 같은 자리 값(개수가 맞을 때만) |
| parse_version | VARCHAR2(64 CHAR) | 불가 |  | 15499 | 분할 규칙 버전 |

CHECK: `position>=1`

### fs_food_links — 1703행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| food_id | VARCHAR2(128 CHAR) | 불가 | PK, FK→food_entities | 1703 | → food_entities (승인 음식) |
| report_no | VARCHAR2(64 CHAR) | 불가 | PK, FK→fs_products | 1703 | → fs_products |
| matched_name | VARCHAR2(1000 CHAR) | 불가 |  | 1703 | 이 제품을 찾은 검색어(이름·별칭) |
| match_kind | VARCHAR2(64 CHAR) | 불가 |  | 1703 | core·derived·other (이름 규칙 추정) |
| match_version | VARCHAR2(64 CHAR) | 불가 |  | 1703 | 분류 규칙 버전(fs-match-v2) |
| status | VARCHAR2(64 CHAR) | 불가 |  | 1703 | ACTIVE·REVOKED(FULL에서 더 안 보임) |
| first_linked_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 1703 | 처음 연결 |
| last_confirmed_at | TIMESTAMP(6) WITH TIME ZONE | 불가 |  | 1703 | 마지막 확인 |
| revoked_at | TIMESTAMP(6) WITH TIME ZONE | 가능 |  | 0 | 철회 시각 |

CHECK: `match_kind IN ('core','derived','other')`; `status IN ('ACTIVE','REVOKED')`

### fs_food_sync — 5행

| 열 | Oracle 형식 | NULL | 키 | 채움 | 출처·의미 |
|---|---|---|---|---:|---|
| food_id | VARCHAR2(128 CHAR) | 불가 | PK, FK→food_entities | 5 | → food_entities |
| canonical_name | VARCHAR2(1000 CHAR) | 불가 |  | 5 | 음식 이름 |
| searched_names_json | CLOB | 불가 |  | 5 | 마지막 검색어 목록(이름+별칭) |
| last_mode | VARCHAR2(64 CHAR) | 가능 |  | 5 | FULL·INCREMENTAL·LEGACY |
| last_attempt_at | TIMESTAMP(6) WITH TIME ZONE | 가능 |  | 5 | 마지막 시도 |
| last_success_at | TIMESTAMP(6) WITH TIME ZONE | 가능 |  | 5 | 마지막 성공(하루 한 번 판단 기준) |
| last_full_success_at | TIMESTAMP(6) WITH TIME ZONE | 가능 |  | 5 | 마지막 FULL 성공(주 1회 판단 기준) |
| last_run_id | VARCHAR2(128 CHAR) | 가능 | FK→fs_collection_runs | 5 | → fs_collection_runs |
| last_error_kind | VARCHAR2(64 CHAR) | 가능 |  | 0 | 마지막 실패 코드 |
| source_totals_json | CLOB | 가능 |  | 5 | 검색어 × 서비스별 제공처 총건수 |
| record_json | CLOB | 가능 |  | 5 | 앱이 읽는 음식 기록(record_version 2) |
| record_version | NUMBER(19) | 가능 |  | 5 | 기록 형식 버전 |
| record_computed_at | TIMESTAMP(6) WITH TIME ZONE | 가능 |  | 5 | 기록 계산 시각 |

CHECK: `last_mode IS NULL OR last_mode IN ('FULL','INCREMENTAL','LEGACY')`
