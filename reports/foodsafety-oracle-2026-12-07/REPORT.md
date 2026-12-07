# 식품안전나라 I1250·C002 Oracle 연동 — 종합 감사와 파이프라인 통합 보고서

- 작성: 2026-12-07 (작업 코드 FS-ORACLE-1)
- 범위: 식품안전나라 품목제조보고(I1250)·원재료(C002) 데이터의 기존 작업 감사, Oracle 운영 스키마(MZ_APP) 적재, 증분 자동 수집, 앱 API, 유행 음식 연결, 화면, GCP 운영 반영
- 서비스 ID: 요청서의 "C0002"는 존재하지 않습니다. 실제 서비스는 **C002**(식품(첨가물)품목제조보고(원재료))이며, 제공처 응답과 기존 코드 모두 C002를 씁니다.
- 증거 파일: 이 폴더의 `gcp/`(운영 배포·검증 출력), `matching/`(연결 정확도 표본·평가 스크립트), `DATA_CATALOG.md`(열별 프로파일)

## 0. 판정: **PARTIAL PASS**

식품안전나라 I1250·C002 데이터는 이제 운영 Oracle(MZ_APP)에 들어 있습니다. 운영 서버의 API와 화면도 이 데이터를 읽습니다.
운영 화면 숫자와 Oracle 숫자는 음식 5개 모두에서 같습니다(37/37). 다른 세션(mz-cf)이 따로 SQL로 다시 계산한 결과도 17항목 × 5개 음식에서 모두 같았습니다.
다음 세 가지가 남아 PASS가 아닌 PARTIAL PASS로 판정합니다.

1. **자동 증분 수집이 운영 서버에서 아직 한 번도 돌지 않았습니다.** 같은 코드로 운영자 명령 FULL 1회·INCREMENTAL 1회는 성공했고, 테스트 스키마와 오프라인 테스트도 통과했습니다.
   서버의 자동 루프가 Oracle에 저장하는 첫 실행은 2026-12-08 00:40 KST 무렵 예정입니다.
   `fs_collection_runs`에 `trigger=AUTOMATIC`, `status=SUCCEEDED`가 기록되고 `by_food` 파일이 다시 쓰여야 이 항목이 완료됩니다.
2. **연결 정확도의 정답표를 사람이 아니라 Claude 1명이 만들었습니다.** 기준은 표본 150건(설계 표본과 분리)입니다. 사람 검수자가 표본을 다시 판정하기 전까지는 추정치입니다.
3. **마지막 운영 수정 커밋(99041fd)은 Oracle 테스트 스키마 회귀를 다시 돌리지 못했습니다.** 다른 세션이 테스트 스키마 잠금을 쓰고 있었습니다.
   바뀐 것은 Python 모듈 이동뿐입니다. 전체 오프라인 회귀와 운영 검증은 이 커밋에서 통과했습니다(§13).

## 1. 감사 전 / 개선 후

감사 전 기준은 운영 서버(GCP, ced0390)를 2026-12-07 06:34 UTC에 읽기 전용으로 감사한 결과입니다. 개선 후 기준은 운영 서버 99041fd입니다.

| 항목 | 감사 전 | 개선 후 |
| --- | --- | --- |
| Oracle 저장 | MZ_APP에 식품안전나라 테이블 **0개** | `fs_*` 테이블 10개 + 버전 테이블 1개 (스키마 v1, PK 11·FK 12·UNIQUE 3·인덱스 28) |
| 원본 위치 | `/data/foodsafety` JSON 캐시 5개 + `by_food` 기록 5개 (파일) | Oracle이 원본. `by_food` 파일은 Oracle 기록의 복사본(롤백·대체용) |
| 저장 항목 | 제품당 7개 항목만 남긴 요약 (인허가번호·변경일자·원재료 순번·포장재질·소비기한 등 유실) | 제공처 응답 행 원문 JSON 전체 + SHA-256 해시 + 버전, 바뀐 행은 이력 테이블에 보존 |
| 수집 범위 | 약과 1,000/1,205건(205건, 17.0% 누락), 피자설기 79/81건 | 5개 음식 전 페이지: **1,637건**, 제공처 총건수와 일치 (두쫀쿠 42, 버터떡 168, 약과 1,205, 탕후루 141, 피자설기 81) |
| I1250·C002 결합 | 결합 결과만 파일에 저장 | 1,637건 모두 두 데이터셋 보유(`products_with_both_datasets` 1,637), 결합 키 PRDLST_REPORT_NO |
| 증분 수집 | 없음 (매일 음식 이름 검색 첫 1,000행을 다시 받음) | `CHNG_DT` 변경일 조건(최대 7일 창) 증분 + 7일마다/검색어 변경 시 전체 재검색(FULL) |
| 재실행 | 파일 덮어쓰기 | 해시가 같으면 쓰지 않음. 운영 재실행: 10요청·8행, **쓰기 0건** |
| 수집 이력 | 일일 원장(day, requests)뿐 | `fs_collection_runs`(회차·요청 수·신규/변경/유지·상태·오류), `fs_food_sync`(마지막 시도·성공·FULL 성공·오류) |
| 앱 API | `/foods/{id}/public-supply` 1개 (파일 읽기) | 위 경로는 Oracle 기록을 읽음 + `/public-data/*` 7개 경로 (목록·상세·원재료·제조사·식품유형·현황·음식별 분석) |
| 화면 | 제품 시트: "제품별 원재료 원문은 현재 앱 API에서 제공하지 않아요" | 제품 시트에 C002 원재료 원문(표시 순서·개수). 운영 화면 개수 = API 개수 (약과 8, 두쫀쿠 9) |
| 연결 정확도 | 평가 없음 (두쫀쿠 108건에 맞춘 이름 규칙) | 분리 표본 150건 평가: core 정밀도 0.883 → **0.955**, derived 0.974, 핵심 제품 재현율 106/106 |
| 원재료 통합 | 동의어 사전으로 다른 표기를 합쳐서 계산 (중력분·박력분 → 밀가루 등) | 저장은 표기 단위(공백·유니코드 정규화만). 묶음은 별도 `rule_group` 라벨로만 표시 |
| 운영 오류 응답 | — | 배포 직후 발견한 500 오류(없는 제품번호)를 수정해 재배포, 404·400으로 정상 응답 |

## 2. 기존 작업 감사 (팀원 작업과 이후 운영 작업)

팀원(100justin)의 커밋은 두 개입니다.
- `ee2b01b`(2026-11-10): `foodsafety.py` 617줄과 테스트 13개.
- `f3c4c79`(2026-11-23): `public_supply.py`, `/public-supply` API, 계약·Mock, 테스트 11개.

그 뒤 운영 세션이 다음 작업을 더했습니다.
- `3720e21`: 파일 일일 갱신
- `aed8518`: KST 날짜 수정
- `cfd6812`: 신규 제품 탐색
- `344377e`: 화면 연결

| 항목 | 판정 | 근거 |
| --- | --- | --- |
| I1250·C002 호출, PRDLST_REPORT_NO 결합 | **완료** | 실측 1,637/1,637건 결합, 공통 항목(LCNS_NO·BSSH_NM·PRMS_DT·PRDLST_NM·PRDLST_DCNM) 1,637/1,637 일치 |
| 결과 없음(INFO-200)·키 누락 처리 | **완료** | 0건과 미수집을 구분 (`NOT_COLLECTED`) |
| 음식 이름 검색과 core/derived 분류 | **부분 완료** | 규칙은 있었으나 평가가 없었음. 분리 표본에서 core 정밀도 0.883 (120건 중 14건 오분류) |
| 월별 신고 건수·원재료 빈도 분석 | **완료** | "허가일 ≠ 출시일", "share는 함량이 아님"을 문서에 명시 |
| 원재료 동의어 통합 | **결함** | 근거 없는 통합: 중력분·박력분·소맥분 → 밀가루, 채종유·대두유·해바라기유 → 식물성 기름, 건면·숙면 → "면류(카다이프 추정)". 원문 표기를 저장하지 않아 되돌릴 수 없었음 |
| 파일 캐시 | **부분 완료** | 7개 항목 요약만 저장 (인허가번호·변경일자·원재료 순번 유실) |
| FOOD_ID 연결과 `/public-supply` API | **완료** | 승인 음식·별칭 기준, 병합 ID 처리, 미수집 구분 |
| Oracle 적재 | **미구현** | 문서에 "다음 단계 후보 1. 파일 기록 대신 Oracle 테이블로 저장"으로 남아 있었음. 감사 시 MZ_APP 관련 테이블 0개 |
| 증분 수집 | **미구현** | `CHNG_DT` 미사용 |
| 자동 수집 | **미구현 (팀원 범위)** | 이후 `3720e21`에서 파일 일일 갱신만 추가 |
| 일일 갱신 상한 | **결함 (이후 운영 작업)** | `daily_refresh`의 `max_rows=1000` 때문에 약과 205건 누락 |
| 수집 이력·실패 기록 | **미구현** | 원장 외 기록 없음 |
| 테스트 | **부분 완료** | 오프라인 24개(외부 접속 없음), Oracle 테스트 없음 |

**팀원이 한 것**: API 호출과 결합, 이름 기반 연결 규칙, 공급 추이·원재료 분석, FOOD_ID 연결, 앱 API 1개, Mock·계약 문서, 오프라인 테스트.

**팀원이 하지 않은 것**: Oracle 저장, 증분 수집, 자동 수집, 수집 이력, 원문 보존, 연결 정확도 평가, Oracle 테스트.

API 연결과 화면 표시는 되어 있었지만 데이터가 Oracle에 들어간 적은 없었습니다. 그래서 이번 감사에서는 기존 작업을 "완료"로 보지 않았습니다.

## 3. 결함과 근본 원인

| # | 결함 | 근본 원인 | 조치 |
| --- | --- | --- | --- |
| 1 | Oracle 미적재 | 2단계를 "기존 DB는 읽기만, 스키마 변경 없음" 범위로 설계. 스키마 버전·이관·대조 결정을 미룬 채 파일을 원본으로 씀 | `fs_*` 스키마를 별도 버전(`fs_schema_migrations`)으로 추가해 핵심 스키마 v10은 그대로 둠. 이전 캐시 이관 → 전체 검색 → 대조 |
| 2 | 약과 205건 누락 | 일일 갱신이 음식마다 `max_rows=1000`(1페이지)만 받음 | 전 페이지 수집 (`search`: 총건수까지, 음식당 상한 20,000) |
| 3 | 항목 유실 | 캐시가 화면에 필요한 7개 항목만 저장 | 응답 행 원문 JSON 전체 저장, 해시·버전·이력 |
| 4 | 증분 불가·요청 낭비 | `CHNG_DT` 미사용 | 제공처 조건 실측 후 7일 창 증분 + 주 1회 FULL |
| 5 | 연결 정확도 미검증 | 두쫀쿠 108건에 맞춘 규칙만 있었음 | 설계 표본 237건과 분리 표본 150건으로 평가하고 fs-match-v2로 개선 |
| 6 | 근거 없는 원재료 통합 | 분석용 동의어 사전이 저장 단계에도 적용될 수 있는 구조 | 원재료는 표기 단위로 저장. 묶음은 `rule_group`(버전 있는 라벨)으로 분리 |
| 7 | 화면 제품 원재료 없음 | 제품별 API가 없었음 | `/public-data/products/{report_no}`와 제품 시트 연결 |

이번 작업 중 발견해 고친 결함입니다. 모두 숨기지 않고 커밋 메시지에 남겼습니다.

| 결함 | 원인 | 수정 |
| --- | --- | --- |
| Oracle 테스트 스키마에서 16/16 흐름 실패 | `IS JSON` CLOB 열을 드라이버가 이미 파싱해서 돌려줌 | `122a55e` |
| 보고일 없는 제품이 Oracle에서 목록 맨 앞 | Oracle 기본 정렬은 NULL을 앞에 둠 | `NULLS LAST` 명시 (`ff2c98c`) |
| 운영자 `--sync`가 일일 한도 50을 넘을 수 있음 | 예산 = 사용량 + `--max-requests` | 일일 한도로 상한 (`7aea31d`, 테스트 추가) |
| 운영에서 없는 제품번호 → **500** (잘못된 파라미터도 500) | 서버는 `python -m food_trends.app_api`로 실행되어 이 모듈이 `__main__`이 됨. `public_data_api`가 다른 `ApiError` 클래스를 던짐 | `ApiError`를 `app_errors.py`로 분리 (`99041fd`). 운영 검증에서 발견해 15분 안에 재배포. 이전 코드에서 4/5 실패하는 회귀 테스트 추가 |
| 배포 스크립트를 root로 실행 | 내 실행 실수 (`sudo bash`) | `.git` 파일 9개와 체크아웃 파일이 root 소유가 됨. 적재 전에 소유자를 gjgjs로 되돌림(남은 root 파일 0). 수정 배포는 gjgjs로 실행 |

## 4. 데이터 카탈로그와 프로파일 (2026-12-07 실측)

| 항목 | 값 |
| --- | --- |
| 전체 행 수 | I1250 1,091,148 / C002 1,091,032 (I1250 116건은 C002 행 없음) |
| 요청 단위 | 1회 1,000행. 응답 시간 0.3–18초 (26요청 측정) |
| 변경일 조건 | `CHNG_DT` 지원. 7일을 넘는 기간은 ERROR-303으로 거부. `PRDLST_NM`+`CHNG_DT` 조합 가능 |
| 변경량 | 2026-12-01 이후 7일 동안 서비스별 7,053행 변경 (전체 데이터 기준 하루 약 1,000행) |
| 결합 키 | `PRDLST_REPORT_NO`: 12–16자리 숫자 문자열(앞 0 보존 위해 텍스트), 음식 범위 1,637행에서 중복 0, 두 서비스 결합 1,637/1,637, `LCNS_NO`가 앞자리 접두어 1,637/1,637 |
| 원재료 순번 | `RAWMTRL_ORDNO`와 괄호 인식 분할 결과 1,637/1,637 일치. `RAWMTRL_NM` 최대 503자 |
| 생산 상태 | `PRODUCTION` = '아니오'(생산 종료 아님) 1,637건 전부 + 표본 6,000행 전부. 등록부 값이며 실제 판매 여부가 아님 |
| 빈 항목 | `CHILD_CRTFC_YN`, `PRPOS` 음식 범위 1,637건 전부 빈 값 |

**전수/표본 구분**
- 전수: 승인 음식 5개의 이름 검색 결과 전 페이지(서비스별 1,637행)를 받았고, 이것이 운영 적재 범위입니다.
- 표본: `CHNG_DT` 7일 변경분은 서비스별 6,000행을 표본으로 봤습니다.
- 받지 않은 것: 109만 건 전체는 받지 않았습니다. 서비스 목적(유행 음식의 제품화 신호)과 일일 한도 50요청을 넘기 때문입니다.

열별 결측·고유값·최대 길이는 `DATA_CATALOG.md`에 있습니다.

## 5. 정제 전 / 후

| 항목 | 정제 전 (파일 캐시) | 정제 후 (Oracle) |
| --- | --- | --- |
| 제품 수 | 1,430 (약과 1,000건에서 잘림) | 1,637 |
| 품목보고번호 | 문자열 | 숫자 문자열 검사, 텍스트 키(앞 0 보존) |
| 날짜 | `YYYYMMDD` | `YYYY-MM-DD`, 월(`reported_month`) 파생, 없는 날짜는 NULL로 두고 목록 맨 뒤 |
| 생산 여부 | 없음 | '예/아니오' → `production_ended` Y/N |
| 원재료 | 쉼표로 이은 원문 1개 | 괄호 인식 분할 → 제품 × 원재료 14,931행(제품당 평균 9.1), C002 순번 보존 |
| 원재료 표기 | 동의어 사전으로 합침 | 고유 표기 772개: INGREDIENT 638, ADDITIVE 111, WATER 2, COMPOSITE_LABEL 21. 공백 차이만 합침: '채종유(유채유 또는 카놀라유)' = '채종유(유채유또는카놀라유)' (204개 제품). 밀가루(903)·중력분(61)·박력분(35)은 따로 두고 `rule_group`='밀가루' 라벨만 공유 |
| 제조사 | 이름 문자열 | 인허가번호(`LCNS_NO`) 기준 414곳(UNIQUE) |
| 식품유형 | 이름 문자열 | 23종 (과자 1,118, 빵류 209, 과.채가공품 104 …) |
| 중복 | 음식별 파일 안에서만 제거 | (서비스, 보고번호) PK, 제품 1건 + 음식 연결 N건. 두 음식에 걸린 제품 0건 |

음식별로 화면에 보이는 값은 다음과 같습니다. 정제 전은 2026-12-06 15:42 UTC 파일 기록, 정제 후는 Oracle 기록입니다.

| 음식 | 제품 (전 → 후) | core | derived | 비고 |
| --- | --- | --- | --- | --- |
| 두쫀쿠 | 42 → 42 | 29 → 29 | 13 → 13 | 변화 없음 |
| 버터떡 | 168 → 168 | 158 → 152 | 10 → 16 | fs-match-v2 재분류 6건 |
| 약과 | 1,000 → **1,205** | 842 → 1,011 | 146 → 194 | 누락 205건 복구 + 재분류 32건 |
| 탕후루 | 141 → 141 | 131 → 114 | 10 → 27 | 재분류 17건 |
| 피자설기 | 79 → **81** | 79 → 81 | 0 → 0 | 신규 신고 2건 |

## 6. ERD

`FOOD_ENTITIES`는 기존 핵심 스키마 테이블이고, 나머지는 이번에 추가했습니다. 모든 관계는 실제 FK이며, 운영 스키마에서 12개를 확인했습니다.

```mermaid
erDiagram
  FOOD_ENTITIES ||--o{ FS_FOOD_LINKS : "food_id"
  FOOD_ENTITIES ||--o{ FS_FOOD_SYNC : "food_id"
  FS_PRODUCTS ||--o{ FS_FOOD_LINKS : "report_no"
  FS_PRODUCTS ||--o{ FS_PRODUCT_INGREDIENTS : "report_no"
  FS_INGREDIENTS ||--o{ FS_PRODUCT_INGREDIENTS : "ingredient_id"
  FS_MAKERS ||--o{ FS_PRODUCTS : "maker_id"
  FS_FOOD_TYPES ||--o{ FS_PRODUCTS : "food_type_id"
  FS_COLLECTION_RUNS ||--o{ FS_PRODUCTS : "last_run_id"
  FS_COLLECTION_RUNS ||--o{ FS_SOURCE_ROWS : "first_run_id, last_run_id"
  FS_COLLECTION_RUNS ||--o{ FS_SOURCE_ROW_HISTORY : "replaced_by_run"
  FS_COLLECTION_RUNS ||--o{ FS_FOOD_SYNC : "last_run_id"
  FS_PRODUCTS {
    code report_no PK
    text product_name
    id maker_id FK
    id food_type_id FK
    code reported_on
    code production_ended
    clob raw_materials_text
    int has_i1250
    int has_c002
    hash content_hash
  }
  FS_SOURCE_ROWS {
    code service PK
    code report_no PK
    json payload_json
    hash payload_hash
    int version_no
  }
  FS_SOURCE_ROW_HISTORY {
    code service PK
    code report_no PK
    int version_no PK
    json payload_json
  }
  FS_INGREDIENTS {
    id ingredient_id PK
    text normalized_name UK
    code kind
    text rule_group
  }
  FS_PRODUCT_INGREDIENTS {
    code report_no PK
    int position PK
    id ingredient_id FK
    text raw_segment
  }
  FS_MAKERS {
    id maker_id PK
    code license_no UK
  }
  FS_FOOD_TYPES {
    id food_type_id PK
    text type_name UK
  }
  FS_FOOD_LINKS {
    id food_id PK
    code report_no PK
    code match_kind
    code match_version
    code status
  }
  FS_FOOD_SYNC {
    id food_id PK
    code last_mode
    ts last_success_at
    ts last_full_success_at
    json record_json
  }
  FS_COLLECTION_RUNS {
    id run_id PK
    code run_kind
    code trigger_kind
    code status
    int requests
  }
```

## 7. 테이블 명세

| 테이블 | PK | UNIQUE·FK | 주요 CHECK·인덱스 | 운영 행 수 |
| --- | --- | --- | --- | ---: |
| `fs_schema_migrations` | version | — | 체크섬 | 1 |
| `fs_collection_runs` | run_id | — | run_kind ∈ LEGACY_IMPORT·SYNC·REBUILD, trigger ∈ AUTOMATIC·MANUAL, status ∈ RUNNING·SUCCEEDED·PARTIAL·FAILED, 요청·행 ≥ 0; idx started_at | 3 |
| `fs_source_rows` | (service, report_no) | FK first_run_id·last_run_id → runs | service ∈ I1250·C002·LEGACY, origin ∈ live_api·legacy_cache·mock, version ≥ 1; idx report_no | 4,704 |
| `fs_source_row_history` | (service, report_no, version_no) | FK replaced_by_run → runs | 추가만 (덮어쓰지 않음) | 0 |
| `fs_makers` | maker_id (`LCNS_`+인허가번호) | UNIQUE license_no | — | 414 |
| `fs_food_types` | food_type_id | UNIQUE type_name | — | 23 |
| `fs_products` | report_no | FK maker_id, food_type_id, last_run_id | has_i1250·has_c002 ∈ 0/1, source_status ∈ ACTIVE·NOT_SEEN, production_ended ∈ Y·N·NULL; idx reported_month, license_no | 1,637 |
| `fs_ingredients` | ingredient_id | UNIQUE normalized_name | kind ∈ INGREDIENT·ADDITIVE·WATER·COMPOSITE_LABEL; idx base_name | 772 |
| `fs_product_ingredients` | (report_no, position) | FK report_no → products, ingredient_id → ingredients | position ≥ 1 | 14,931 |
| `fs_food_links` | (food_id, report_no) | FK food_id → food_entities, report_no → products | match_kind ∈ core·derived·other, status ∈ ACTIVE·REVOKED | 1,637 |
| `fs_food_sync` | food_id | FK food_id → food_entities, last_run_id → runs | last_mode ∈ FULL·INCREMENTAL·LEGACY | 5 |

`fs_source_rows` 4,704행 = I1250 1,637 + C002 1,637 + 이전 캐시(LEGACY) 1,430. 캐시 행도 지우지 않았습니다.

용량: 테이블 10.8 MB + LOB 2.75 MB + 인덱스 6.88 MB = **20.4 MB**. MZ_APP 전체는 549.7 MB로 할당량 4,096 MB의 13.4%입니다.

## 8. 파이프라인 (요청 순서대로, 운영 실행 결과)

| 단계 | 방법 | 운영 결과 (2026-12-07 UTC) |
| --- | --- | --- |
| 1. 백업 | `deploy/vm/backup.sh`: Data Pump(SCN 고정) + 무결성 스냅샷 + 앱 데이터 tgz | 09:15:42, SCN 4477637, MZ_APP 70테이블·380,045행·객체 246, 덤프 193.8 MB |
| 2. 무결성 | 이전 캐시와 새 응답 대조(읽기 전용 감사) | 캐시 행 100%가 새 응답에 있음, 원재료 1,430행 동일, 제품명 동일 |
| 3. 정규화 | §5 규칙 (`public_data.py`, `foodsafety.split_ingredients`) | — |
| 4. 중복 제거 | (서비스, 보고번호) PK + 내용 해시 | 두 음식에 걸린 제품 0건 |
| 5. 스키마 | `public_data.sh --migrate` (명시적, 재실행 안전, 체크섬) | v1, 객체 24개 생성 |
| 6. 일괄 적재 | ① 이전 캐시 이관(API 호출 0) ② FULL 검색 | ① `FSRUN_20261207T092019Z_d32a0397`: 1,430건, 요청 0 ② `FSRUN_20261207T092033Z_c87279cb`: 요청 12, 3,274행, 신규 207, 원문으로 교체 1,430, 47초 |
| 7. 건수 검증 | `--verify-records`, `--status`, 화면 대 Oracle 검사 | 음식별 연결 수 = 제공처 총건수 (5/5). 화면 = Oracle 37/37 |
| 8. 누락분만 수집 | INCREMENTAL (`CHNG_DT` ≥ 마지막 성공 − 1일) | `FSRUN_20261207T092125Z_20429e6c`: since 20261206, 요청 10, 8행 |
| 9. 재실행 안전 | 해시 비교 | 위 8행 모두 해시 같음 → **쓰기 0건**. 변경 0, 신규 0 |

일일 요청 원장은 KST 2026-12-07 기준 18 → 30 → 40/50입니다. 신규 제품 탐색과 같은 원장을 씁니다.

`--verify-records`의 차이는 모두 설명 가능한 차이입니다. 근거는 `gcp/load.txt`에 있습니다.
- 모든 음식: `record_version` 1 → 2, `market` 추가.
- 버터떡·약과·탕후루: v2 재분류로 core/derived와 그에 따른 월별·원재료 값이 바뀜.
- 약과·피자설기: 누락분 복구.
- 탕후루: 같은 날짜 제품의 나열 순서.

## 9. 백엔드 API (Oracle 읽기 전용)

모든 경로는 읽기 전용 트랜잭션(`SET TRANSACTION READ ONLY`)을 쓰고, 페이징은 DB에서 합니다(`OFFSET … FETCH`).
계약 문서는 `docs/app-api/openapi.*`와 README이고, 오류 목록은 ERRORS.md입니다(`PRODUCT_NOT_FOUND` 추가).

| 요구 | 경로 |
| --- | --- |
| 제품 목록·검색·페이지 | `GET /api/v1/public-data/products?q=&food_id=&match=&food_type_id=&maker_id=&ingredient_id=&reported_from=&reported_to=&production=&sort=&limit=&cursor=` |
| 제품 상세·제품별 원재료 | `GET /api/v1/public-data/products/{report_no}` (원재료 표시 순서, 연결 음식, 원본 이력) |
| 원재료 목록·원재료별 제품 | `GET /api/v1/public-data/ingredients`, 제품 목록의 `ingredient_id` |
| 제조사별 | `GET /api/v1/public-data/makers`, 제품 목록의 `maker_id` |
| 식품유형별 | `GET /api/v1/public-data/food-types`, 제품 목록의 `food_type_id` |
| 통계·수집 현황 | `GET /api/v1/public-data/status` (건수, 음식별 마지막 성공·FULL, 최근 회차 10개) |
| 음식별 분석 | `GET /api/v1/public-data/foods/{food_id}/analysis` (월별 신고·제조사 진입, 연도별 유형·원재료) |
| 기존 화면 기록 | `GET /api/v1/foods/{id}/public-supply`: 이제 `fs_food_sync.record_json`을 읽음 (마이그레이션 전에는 파일) |

마이그레이션 전이나 저장소가 없으면 503 `public_data_not_ready`/`public_data_not_configured`를 돌려줍니다. 임의의 값을 만들지 않습니다.
운영 응답 시간은 이 PC에서 HTTPS로 43요청을 보내 측정했습니다: 중앙값 200 ms, p95 281 ms, 최대 404 ms.

## 10. 자동 수집

- **실행 위치**:
  - 운영 서버의 자동 루프(`oracle_rss.refresh_supply`, live-automatic 모드)만 수집합니다.
  - 로컬 PC는 2026-12-01부터 표지 파일 `data/ops-prod/run/collection-moved-to-cloud`로 수집이 막혀 있습니다(`scripts/ops/start-backend.ps1 -Collect` → 종료 코드 3).
  - 운영자 명령도 운영 승인 파일이 있는 서버 컨테이너 안에서만 운영 스키마를 엽니다.
- **주기**: 음식마다 KST 하루 한 번(`sync_due`). 같은 날 이미 성공한 음식은 건너뜁니다.
- **모드 결정**:
  - FULL 검색은 7일마다, 검색어(별칭)가 바뀔 때, 증분 기간이 6일을 넘을 때 합니다. 마지막 성공이 5일보다 오래되면 7일 창 제한을 지킬 수 없기 때문입니다.
  - 그 밖에는 INCREMENTAL입니다.
  - 삭제·이름 변경은 FULL에서만 알 수 있습니다. FULL에서 보이지 않은 연결은 지우지 않고 REVOKED로 바꿉니다.
- **예산**:
  - 하루 50요청(`FOODSAFETY_DAILY_LIMIT`)을 신규 제품 탐색과 같은 원장 파일에서 나눠 씁니다.
  - 예산이 모자라면 음식 단위로 건너뛰고(`skipped_for_budget`) 다음 날 다시 합니다.
  - 운영자 명령도 같은 한도를 지킵니다(`7aea31d`).
- **재시도**:
  - 네트워크 오류·HTTP 5xx·ERROR-500은 2회 재시도합니다(3초, 10초 대기). 재시도도 요청 수에 포함됩니다.
  - 제공처 한도 코드(INFO-300, ERROR-503, INFO-320)를 받으면 그 회차를 멈춥니다.
- **실패 격리**: 음식 하나가 한 트랜잭션이라, 실패한 음식은 이전 데이터를 유지하고 `last_error_kind`를 남깁니다.
- **이력**: 회차별 `fs_collection_runs`, 음식별 마지막 시도·성공·FULL 성공 시각.
- **파일 복사본**: 자동 실행 후 Oracle 기록으로 `by_food/*.json`을 다시 씁니다. 롤백한 이전 버전도 읽을 수 있게 하기 위해서입니다.
- **정직한 증분**:
  - 제공처의 증분 조건은 `CHNG_DT` 하나뿐이고, 7일 창 제한이 있습니다.
  - 삭제 통보는 없습니다. 그래서 "증분만으로 완전 동기화"라고 주장하지 않습니다.
  - 마지막 성공 하루 전부터 다시 덮습니다. 같은 날 변경분은 19:00 KST 이후에 나타나기 때문입니다.

## 11. 유행 음식 연결과 정확도

- 방식: 승인 음식의 이름·별칭으로 제품명을 검색합니다. 그다음 규칙 `match_kind(제품명, 검색어, 식품유형)`로 분류합니다.
  - core: 그 음식 자체·변형
  - derived: 그 음식 맛의 다른 제품
  - other: 무관
- 단순히 이름에 키워드가 들어 있다고 모두 연결하지 않습니다. 연결마다 분류·규칙 버전(`match_version`)·찾은 검색어가 남습니다.
- 평가: 표본 두 개를 서로 겹치지 않게 뽑았고, 판정자는 Claude 1명입니다. 파일은 `matching/`에 있습니다.
  - 설계 표본 237건 (seed 20261207, 음식 × v1 분류 층화)
  - 분리 표본 150건 (seed 424242). 규칙 수정 후 한 번만 채점했습니다.

| 분리 표본 150건 | v1 | v2 |
| --- | --- | --- |
| core 정밀도 | 106/120 = 0.883 | **106/111 = 0.955** |
| derived 정밀도 | 30/30 | 38/39 = 0.974 |
| 핵심 제품 재현율 | 106/106 | 106/106 |
| 무관 제품이 연결된 수 | 3 | 3 |

v2가 놓친 예:
- core인데 R(관련)로 판정: 약과 통밀 크리스피, 약과도나스, 버터떡 먼치킨
- core인데 U(무관)로 판정: 곤약과…쫀드기, 탕후루소녀 디카페인콜드브루
- derived인데 U: 달콤버터떡볶이분말

해석 제한은 화면과 API `notes`에 표시합니다.
- 품목제조보고 건수는 **판매량·소비량이 아닙니다**.
- 보고일(허가·신고일)은 **출시일이 아닙니다**. 화면 문구: "허가·신고일, 출시일과 다를 수 있음".
- 원재료 비율은 그 재료를 쓴 제품의 비율이지 함량이 아닙니다.
- 생산 여부는 등록부 값입니다.

## 12. 프론트엔드

- 제품 시트의 원재료: 제품을 누르면 `/public-data/products/{report_no}`에서 C002 원재료를 받아 표시 순서와 개수로 보여줍니다.
  - DB에 없는 제품: "아직 없어요"
  - 마이그레이션 전: "준비되지 않아…"
  - 받은 결과는 캐시합니다.
- 숫자 일치: 화면 제품 목록·건수는 `/public-supply`(Oracle 기록)를 읽습니다. 음식 5개 모두 다음 값이 Oracle 집계와 같습니다(37/37).
  - 제품 수
  - core·derived 수
  - 월별 core 합계
  - 최신 제품 상세
- Mock 데이터:
  - Mock 서버의 제품·제조사·음식은 `[MOCK]`과 `origin=mock`으로 표시합니다. 보고번호는 9999…로 시작합니다.
  - 운영 화면에는 Mock 음식이 0건입니다(check_public "no mock food shown").
  - 디자인 시안 페이지(`developer.html`)는 운영에서 404입니다.
- 데이터 부족:
  - 미수집 음식은 `NOT_COLLECTED`와 빈 시계열로 표시하고, 0건과 구분합니다.
  - C002 행이 없는 제품은 원재료를 빈 목록으로 표시합니다.

## 13. 테스트와 검증 증거

| 구분 | 대상 | 결과 |
| --- | --- | --- |
| 전체 오프라인 회귀 | 99041fd | **724건, 실패 0, 오류 0** (외부 의존 241건 건너뜀, 외부 접속 시도 0) |
| 전체 오프라인 회귀 | 7aea31d | 723건, 실패 0, 오류 0 (외부 의존 241건 건너뜀) |
| Oracle 테스트 스키마(MZ_TEST) | 7aea31d: `test_public_data.OraclePublicData` 21건 + `test_oracle_backend` + `test_app_oracle` | **86/86** |
| 앱 API 관련 모듈 14개 | 99041fd 수정 후 | 186건, 실패 0 (외부 의존 84 건너뜀) |
| 회귀 테스트가 결함을 잡는지 | 수정 전 코드 | 운영 500 재현 4/5 실패 → 수정 후 통과 |
| 변이 검사 | FULL 철회·해시 비교·KST 기준일 | 3/3 검출 |
| 프론트엔드 | test_server 19, data-core 41/41, live-dom 12항목, product-dom, product-flow, browser-check(Mock) 53/53 | 통과 (rebase 후 프론트 파일 변경 없음) |
| 운영 공개 점검 `check_public.py` | 99041fd | **43/43** (표준 점검 항목으로 NAVER 즉시 조회 1회 포함: 사용자 기능, 별도 일일 한도) |
| 운영 화면 = Oracle | 99041fd, GET만 | **37/37** |
| 운영 브라우저 `browser-check` real | 99041fd | **44/44**, 페이지 오류 0 |
| 운영 제품 시트 | 약과·두쫀쿠 | 화면 원재료 수 = API (8, 9), GET 외 요청 0, NAVER 호출 0 |
| 운영 `responsive-check` real | 99041fd | 21/26. 실패 5건은 홈 화면 문구 "검색 관심"이 금지어 규칙에 걸린 것. 이 문구는 트렌드 작업(`b0c94fc`, 이번 배포 전부터 운영)에 있었고 이번 변경과 무관. 담당 세션이 `24351a0`에서 "검색어 트렌드"로 수정, 다음 배포에 반영 예정 |
| 독립 대조 (mz-cf, 읽기 전용 컨테이너 3회) | 운영 Oracle | 고아 행·결합 키 오류 0, 이중 집계 0, 캐시에만 있는 행 0, `record_json` = SQL 재계산 = 운영 API 17항목 × 5개 음식 일치 (`/srv/mzfoodtraker/audit/dx-fs-*-20261207T09*`) |

## 14. 지표

| 지표 | 값 |
| --- | --- |
| 적재 제품 | 1,637 (I1250·C002 모두) |
| 제조사 / 식품유형 / 원재료 표기 | 414 / 23 / 772 |
| 제품 × 원재료 | 14,931 |
| 복구한 누락 제품 | 207 (약과 205, 피자설기 2) |
| FULL 1회 비용 | 요청 12, 47초 |
| INCREMENTAL 1회 비용 | 요청 10, 4초, 쓰기 0 |
| 이전 캐시 이관 비용 | 요청 0 |
| 저장 용량 | fs_* 20.4 MB, 스키마 549.7 / 4,096 MB |
| 운영 API 응답 | 중앙값 200 ms, p95 281 ms |
| 서버 자원 (배포 후) | 디스크 22% (21/96 GB), 가용 메모리 4.1 GB, 컨테이너 4개 정상 |

## 15. 한계

1. 서버 자동 루프의 첫 Oracle 동기화는 2026-12-08 00:40 KST 무렵 예정이며 아직 확인 전입니다(§0).
2. 적재 범위는 승인 음식 5개의 이름 검색 결과뿐입니다. 109만 건 전체 등록부가 아닙니다. 음식·별칭이 늘면 요청 수가 늘어납니다.
   - 약과는 FULL 1회에 4요청을 씁니다.
   - 하루 50요청 안에서 음식 단위로 미뤄집니다.
3. 별칭이 추가되면 그 음식은 다음 실행에서 FULL로 다시 검색됩니다. 2026-12-07 09:35 UTC에 다른 세션(mz-dx)이 두쫀쿠 별칭 '두바이쫀득쿠키'를 등록했습니다. 그래서 12-08 자동 실행에서 두쫀쿠는 이름 2개로 FULL 검색합니다(일일 한도 안).
4. 삭제·이름 변경은 주 1회 FULL에서만 반영됩니다. 증분은 추가·변경만 압니다.
5. 연결 분류는 이름 규칙 추정입니다. 정확도 판정자가 사람이 아닙니다(§0).
6. 화면의 "핵심 원재료"는 `rule_group` 묶음 기준입니다. 이전 팀원 사전을 버전 라벨로 유지했습니다. 표기 단위 원자료는 API `ingredients`에서 따로 볼 수 있습니다.
7. `PRODUCTION` 값은 전부 '아니오'입니다. 실제 판매 상태를 뜻하지 않습니다.
8. `by_food` 파일은 다음 자동 실행 때까지 2026-12-06 기록으로 남아 있습니다. 앱은 Oracle을 읽으므로 화면에는 영향이 없습니다.
9. 99041fd는 Oracle 테스트 스키마 회귀를 다시 돌리지 않았습니다(§0).

## 16. 변경 파일 (ec3cb46 → 99041fd, 41개)

| 분류 | 파일 |
| --- | --- |
| 신규 | `food_trends/public_data.py`(1,324줄: 스키마 적용·적재·동기화·읽기·CLI), `public_data_schema.py`, `public_data_api.py`, `app_errors.py`, `deploy/vm/public_data.sh`, `tests/test_public_data.py`(976줄), `reports/…/matching/*`, 예시 JSON 11개 |
| 수정 | `food_trends/app_api.py`, `app_contract.py`, `app_mock.py`, `foodsafety.py`(fs-match-v2), `oracle_rss.py`(자동 루프), `deploy/vm/check_public.py`, `frontend/public/live-menus.js`·`data-core.js`, `frontend/serve.py`, `docs/FOODSAFETY.md`·`docs/app-api/*`, `tests/oracle_support.py`·`test_app_contract.py`·`test_oracle_backend.py`, 프론트 테스트 3개 |

## 17. 커밋·Push·SHA

| 위치 | SHA | 내용 |
| --- | --- | --- |
| 작업 브랜치 `feat/foodsafety-oracle-int` | ec3cb46 위 15커밋 (`6436d95` … `99041fd`) + 이 보고서 커밋 | rebase 후 fast-forward |
| origin/main | 이 보고서 커밋 (코드는 99041fd와 같음) | `git push origin HEAD:main` fast-forward. 다른 세션 커밋을 덮어쓰지 않음 |
| GCP 운영 서버 | **99041fd** (2026-12-07 09:29 UTC, `update.sh` healthy) | 이 보고서 커밋은 문서만 바꿈. 다음 배포(mz-dx)에 함께 반영 |
| 이전 운영 | c944972 → 7aea31d (09:18 UTC) → 99041fd (09:29 UTC) | 롤백 대상 7aea31d, c944972 |

주요 커밋:
- `6436d95` fs_* 스키마·적재·동기화
- `122a55e` IS JSON 수정
- `00b909d` API 경로
- `abceb4f` 운영 래퍼
- `40c94e4` fs-match-v2
- `f5eb150` API·자동 루프 연결
- `97342ae` 제품 시트
- `7aea31d` 예산 상한·Mock 예시
- `99041fd` 운영 500 수정

이전 브랜치 `origin/feat/foodsafety-oracle`(a07d848, rebase 전)는 남겨 두었습니다. 강제 push는 하지 않았습니다.

## 18. 운영 기록 위치

- 서버: `/srv/mzfoodtraker/audit/fs-oracle-20261207T091529Z/`
  - 배포 전후 상태, 백업 출력, `pd-*.json`, `fs-size.json`, `host.txt`
- 백업: `/srv/mzfoodtraker/backup/mz_app_20261207T091542Z.dmp`
- 저장소: 이 폴더의 `gcp/`
  - `deploy.txt`, `load.txt`, `hotfix.txt`
  - `check_public.txt`, `verify_pd_prod.*`, `browser-check.txt`, `responsive-check.txt`
  - `fs-size.json`, `before_files.txt`
  - 제품 시트 화면 2장
- 롤백:
  - `deploy/vm/update.sh 7aea31d`, 또는 `c944972`. c944972는 파일을 읽는 이전 버전으로, `fs_*` 테이블을 무시합니다.
  - 테이블은 지우지 않아도 됩니다.
