# 식품안전나라 데이터 인계서 — 데이터 시각화 담당 세션용

작성 2026-12-07–08 (UTC). 기준은 운영 서버(GCP `mzfoodtraker`, Oracle `MZ_APP`)입니다.
- 수치는 2026-12-08 KST 자동 실행(15:36 UTC) 뒤 값입니다.
- 식품안전나라 코드는 `main` 5299ce0 이후 바뀌지 않았습니다(운영 백엔드 555e0de, 2026-12-07 15:40 UTC 기준).
이 문서만 읽고 작업을 시작할 수 있도록 썼습니다.
- 열 전체 목록: [DATA_CATALOG.md](DATA_CATALOG.md)
- 수집·검증 경위: [REPORT.md](REPORT.md)
- 실제 API 응답 예시: [handover/api-examples/](handover/api-examples/)

## 0. 먼저 지켜야 할 해석 규칙

화면 문구, 축 이름, 툴팁에 아래 내용이 어긋나게 들어가지 않게 해 주세요.

| 데이터 | 뜻하는 것 | 뜻하지 않는 것 |
| --- | --- | --- |
| 품목제조보고 건수 (`products`, `core_products`) | 그 음식 이름이 들어간 제품을 제조사가 **신고한 건수** | **판매량·소비량·매출이 아닙니다.** 신고하고 팔지 않을 수도, 한 번 신고하고 몇 년 동안 팔 수도 있습니다 |
| 제조업체 수 (`makers`, `new_makers`, `cumulative_makers`, `makers.distinct`) | 그런 제품을 **신고한 업체 수** | **시장 점유율·생산량·판매 규모가 아닙니다** |
| 원재료 사용 제품 수 (`products`, `share` of an ingredient) | 그 원재료를 **라벨에 적은 제품 수와 비율** | **함량·배합비·사용량·소비량이 아닙니다.** 원천에 배합비가 없고 우리도 추정하지 않습니다 |
| 보고일 (`reported_on`, `permitted_on`, `month`) | 품목제조 **보고(허가·신고) 일자** | **출시일이 아닙니다** |
| 음식–제품 연결 (`match`: core / derived) | **제품명 규칙으로 추정**한 분류 | 사람이 확인한 정답이 아닙니다. 사람 검토 결과는 아직 없습니다 (§9) |
| 과거 연도 값 | **지금 남아 있는 보고**를 보고 연도별로 센 값 | 그 해의 실제 상태가 아닙니다. 이름·식품유형·원재료는 모두 **현재 값**입니다 |

수집 범위도 화면에 드러나야 합니다. 이 데이터는 **승인된 유행 음식의 이름·별칭으로 제품명을 검색한 결과**입니다.
- 전국 식품 전체가 아닙니다. 원천 전체는 약 109만 건이고, 우리가 가진 것은 1,703건입니다.
- 그 음식의 전체 제품도 아닙니다. 이름에 음식명이 없는 제품(예: '한과'로 신고한 약과)은 빠집니다.

API 응답의 `provider.notes`(공개 데이터 API)와 `notes`(public-supply)에 이 문구가 들어 있으니 그대로 써도 됩니다.

## 1. 데이터 흐름

```text
식품안전나라 OpenAPI (식약처)
  I1250 품목제조보고 ─┐  제품명 검색, 1회 1,000행, 모든 페이지
  C002  원재료        ─┘  하루 최대 50요청 (서버 원장으로 강제)
        │  서버 자동 루프: KST 날짜마다 1회 (정시 점검, 첫 점검 때)
        ▼
Oracle MZ_APP  fs_* 10개 테이블 (원문 보존 + 정제 + 연결 + 음식별 기록)
        │  읽기 전용
        ▼
앱 API (같은 서버, 공개 HTTPS)
  /api/v1/public-data/*                  ← 표·필터·시계열 (Oracle 직접 조회)
  /api/v1/foods/{food_id}/public-supply  ← 음식 화면 요약 (fs_food_sync.record_json)
        │
        ▼
프런트엔드 (frontend/public/data-core.js, live-menus.js)
```

- 프런트엔드는 식품안전나라를 **직접 부르지 않습니다**. 키는 서버에만 있습니다.
- 시각화 작업에 DB 접속은 필요 없습니다. 위 API만 쓰면 됩니다.
- 갱신 주기:
  - 각 음식은 KST 하루 1회 갱신됩니다. 보통은 증분(INCREMENTAL, 마지막 성공 1일 전부터 바뀐 행)입니다.
  - 7일마다, 또는 검색어(이름·별칭)가 바뀌면 전체 재검색(FULL)을 합니다.
  - 새로 승인된 음식은 다음 정시 점검 때 FULL로 수집됩니다 (§10).

## 2. 테이블 (시각화에 필요한 열만)

| 테이블 | 한 행 = | 시각화에 쓰는 열 | 비고 |
| --- | --- | --- | --- |
| `FOOD_ENTITIES` (핵심 스키마) | 승인 음식 | `food_id`, `canonical_name`, `entity_kind`, `status`(ACTIVE·RETIRED·MERGED), `merged_into` | 음식 ID의 출처. `FOOD_` + 32자리 hex |
| `FOOD_ALIASES` (핵심 스키마) | 음식 별칭 | `food_id`, `surface_form`, `scope`, `status` | ACTIVE 별칭은 모든 범위가 검색어가 됨 (예: 두쫀쿠 ← '두바이쫀득쿠키', match:ko) |
| `fs_products` | 품목제조보고번호 1개 = 제품 1개 | `report_no`, `product_name`, `maker_id`, `food_type_id`, `reported_on`, `reported_month`, `last_updated_on`, `production_ended`, `industry`, `raw_materials_text` | I1250과 C002를 보고번호로 합친 정제 행. 현재 1,703행 |
| `fs_makers` | 제조업체 (인허가번호) | `maker_id`(`LCNS_`+번호), `maker_name`, `industry` | 434행 |
| `fs_food_types` | 식품유형 | `food_type_id`(`FT_`+해시), `type_name` | 24행 (과자, 빵류, 떡류…) |
| `fs_ingredients` | 원재료 표기 (정규화 이름 하나) | `ingredient_id`(`ING_`+해시), `normalized_name`, `base_name`, `detail_text`, `kind`, `rule_group`, `rule_version` | 786행. `rule_group` = 묶음 라벨 (중력분 → 밀가루). 표기는 합치지 않음 |
| `fs_product_ingredients` | 제품 × 표시 순서 | `report_no`, `position`(1부터), `ingredient_id`, `raw_segment`(원문 조각), `order_no` | 15,499행. 한 제품에 같은 원재료가 두 번 적힌 경우 있음(240개 제품) → 제품 수는 `DISTINCT report_no`로 셈 |
| `fs_food_links` | 음식 × 제품 연결 | `food_id`, `report_no`, `matched_name`, `match_kind`(core·derived·other), `match_version`, `status`(ACTIVE·REVOKED) | 1,703행. **집계는 `status='ACTIVE'`만** |
| `fs_food_sync` | 음식별 수집 상태 + 화면 기록 | `last_mode`, `last_success_at`, `last_full_success_at`, `searched_names_json`, `source_totals_json`, `record_json` | `record_json`이 public-supply 응답의 원본 |
| `fs_collection_runs` | 수집 회차 | `run_kind`, `trigger_kind`(AUTOMATIC·MANUAL), `status`, `requests`, `rows_fetched`, `products_new/changed/unchanged`, `details_json` | 운영 상태 표시용 |
| `fs_source_rows` / `fs_source_row_history` | 원천 행 원문 (서비스 × 보고번호) / 바뀌기 전 버전 | `payload_json`, `version_no`, `first_seen_at`, `changed_at` | 시각화 대상이 아님. 이력은 2026-12-07 수집 시작부터 쌓임 (현재 0행) |

`kind` 값:
- `INGREDIENT` 원재료 647
- `ADDITIVE` 첨가물 115
- `WATER` 정제수·먹는물 2
- `COMPOSITE_LABEL` 22: '과자', '곡류가공품' 같은 식품유형 이름의 묶음 표기. 하위 원재료는 괄호 안에 있거나 아예 없습니다.

원재료 차트는 보통 `kind='INGREDIENT'`의 `rule_group`을 씁니다.

## 3. ERD와 조인

```mermaid
erDiagram
    FOOD_ENTITIES ||--o{ FOOD_ALIASES : "food_id"
    FOOD_ENTITIES ||--o{ fs_food_links : "food_id"
    FOOD_ENTITIES ||--o| fs_food_sync : "food_id"
    fs_products ||--o{ fs_food_links : "report_no"
    fs_makers ||--o{ fs_products : "maker_id"
    fs_food_types ||--o{ fs_products : "food_type_id"
    fs_products ||--o{ fs_product_ingredients : "report_no"
    fs_ingredients ||--o{ fs_product_ingredients : "ingredient_id"
    fs_products ||--o{ fs_source_rows : "report_no (I1250·C002·LEGACY)"
    fs_collection_runs ||--o{ fs_food_sync : "last_run_id"
```

- 음식 → 제품: `FOOD_ENTITIES.food_id = fs_food_links.food_id` (`status='ACTIVE'`, 필요하면 `match_kind`) → `fs_products.report_no`.
- 제품 → 업체·유형: `fs_products.maker_id → fs_makers`, `fs_products.food_type_id → fs_food_types`.
- 제품 → 원재료: `fs_product_ingredients.report_no` (`position` 순) → `fs_ingredients.ingredient_id`.
- 한 제품을 여러 음식이 공유할 수 있습니다(연결 PK가 `(food_id, report_no)`). 현재 운영에는 0건이지만, 음식을 합산하는 차트는 보고번호 중복을 제거해야 합니다.
- 시각화 세션은 SQL이 아니라 아래 API를 쓰면 됩니다. 조인 결과는 이미 API에 들어 있습니다.

## 4. 백엔드 API

공개 HTTPS, 로그인 없음, GET만 있습니다. 운영 주소는 `https://34-64-236-178.sslip.io`입니다.

**공통 규칙**
- 모든 응답에 `meta`(`api_version` 1.0.0, `data_mode`, `generated_at`, `timezone` Asia/Seoul)가 붙습니다.
- 오류 형식은 `{"error": {"code", "message", "details": [{"parameter", "reason", "allowed"}]}, "meta"}`입니다.
- 목록 응답의 페이지 정보: `page = {limit, total_items, has_more, next_cursor}`.
  - `limit`은 1–100이고 기본값은 20입니다.
  - 다음 페이지는 같은 조건에 `cursor=<next_cursor>`를 붙여 요청합니다. 조건이 바뀐 커서는 400 `INVALID_CURSOR`(`mismatched_query`)입니다.
- `food_id`:
  - 승인 음식 ID만 받습니다. 모르는 ID는 404 `FOOD_NOT_FOUND`입니다.
  - 병합된(MERGED) ID는 병합 대상 음식으로 풀립니다.
- 음식 목록은 `GET /api/v1/foods?limit=100`의 `data.items[].food_id`, `canonical_name`에서 얻습니다.
- Oracle을 읽을 수 없으면 503 `DATA_UNAVAILABLE`(`public_data_not_ready`)입니다.

| 경로 | 매개변수 | 응답 `data` | 정렬·집계 |
| --- | --- | --- | --- |
| `/api/v1/public-data/status` | 없음 | `counts`(전체 건수), `foods[]`(음식별 `linked_products`, `provider_i1250_total_for_names`, `last_mode`, `last_success_at`, `last_full_success_at`, `last_error`), `last_successful_sync_at`, `runs[]`(최근 10회차) | 데이터 최신성·수집 상태 표시용 |
| `/api/v1/public-data/products` | `q`(제품명 부분 일치, 1–100자), `food_id`, `match`(core·derived·other, **`food_id` 필요**), `food_type_id`, `maker_id`, `ingredient_id`, `reported_from`·`reported_to`(YYYY-MM-DD, 포함), `production`(active·ended), `sort`(recent 기본·name), `limit`, `cursor` | `items[]`: `report_no`, `name`, `maker{maker_id,name}`, `food_type{food_type_id,name}`, `reported_on`, `last_updated_on`, `production`, `datasets`, `origin` · `query` · `provider` | recent = 보고일 내림차순(날짜 없는 제품은 끝). `page.total_items` = 조건에 맞는 제품 수 |
| `/api/v1/public-data/products/{report_no}` | 없음 | 목록 필드 + `license_no`, `industry`, `shelf_life`, `usage`, `product_form`, `packaging`, `domestic_export`, `raw_materials_text`(원문), `ingredients[]`(`position`, `label`=원문 조각, `ingredient_id`, `normalized_name`, `base_name`, `detail`, `kind`, `rule_group`), `foods[]`(`food_id`, `match`, `matched_name`), `provenance[]`(서비스별 `version`, `source_changed_on`, `first_seen_at`, `changed_at`) | 형식 오류 400, 없는 번호 404 `PRODUCT_NOT_FOUND` |
| `/api/v1/public-data/ingredients` | `q`, `kind`(INGREDIENT·ADDITIVE·WATER·COMPOSITE_LABEL), `food_id`, `limit`, `cursor` | `items[]`: `ingredient_id`, `name`(정규화 표기), `base_name`, `detail`, `kind`, `rule_group`, `products` | `products` = 그 **표기**(ingredient_id)를 라벨에 적은 서로 다른 제품 수. `food_id`를 주면 그 음식의 ACTIVE 연결 전체(core+derived)가 대상. 제품 수 내림차순 |
| `/api/v1/public-data/makers` | `q`, `food_id`, `limit`, `cursor` | `items[]`: `maker_id`, `name`, `industry`, `products`, `first_reported_on`, `latest_reported_on` | 연결 전체 기준. 제품 수 내림차순 |
| `/api/v1/public-data/food-types` | `food_id` | `items[]`: `food_type_id`, `name`, `products` | 페이지 없음. 연결 전체 기준 |
| `/api/v1/public-data/foods/{food_id}/analysis` | `match`(core 기본·core_and_derived) | `state`(COLLECTED·NOT_COLLECTED), `last_success_at`, `monthly[]`, `food_types_by_year[]`, `ingredients_by_year[]` | 시계열 전용. §7 |
| `/api/v1/foods/{food_id}/public-supply` | 없음 | `state`(AVAILABLE·NOT_COLLECTED), `fetched_at`, `searched_names`, `counts`, `first_permitted_on`, `latest_permitted_on`, `monthly_permits[]`, `top_ingredients[]`, `recent_products[]`(5건), `market{…}`, `notes` | 음식 화면 요약. 매 수집 뒤 미리 계산한 `record_json` (§7) |

`docs/app-api/openapi.yaml`에 같은 경로의 스키마와 예시가 있습니다(`public-data-*` 예시 이름).

## 5. 실제 응답 예시

2026-12-07 11:37 UTC에 운영 서버에서 GET으로 받은 응답입니다([handover/api-examples/](handover/api-examples/)).
- 긴 배열은 앞부분만 남기고, 그 옆 `<필드>__trimmed`에 "n of N items shown"을 적었습니다. 나머지 값은 손대지 않았습니다.
- 대상 음식은 약과(`FOOD_49438d4a6bb0463b9f85a82080f599e2`)입니다.

| 파일 | 요청 | 상태 |
| --- | --- | --- |
| `01_public-data_status.json` | `/public-data/status` | 200 |
| `02_products_by_food.json` | `/public-data/products?food_id=…&match=core&limit=2` | 200, `total_items` 1,011 |
| `03_product_detail.json` | `/public-data/products/2024027951428` | 200 (원재료 9개, 연결 음식, 원천 이력 포함) |
| `04_ingredients_by_food.json` | `/public-data/ingredients?food_id=…&kind=INGREDIENT&limit=3` | 200, `total_items` 536 |
| `05_makers_by_food.json` | `/public-data/makers?food_id=…&limit=3` | 200, `total_items` 258 |
| `06_food_types_by_food.json` | `/public-data/food-types?food_id=…` | 200 |
| `07_food_analysis_core.json` | `/public-data/foods/…/analysis` | 200, 월 217개 |
| `08_food_public_supply.json` | `/foods/…/public-supply` | 200, 월 220개 |
| `09_products_date_filter.json` | `/public-data/products?food_id=…&reported_from=2025-01-01&reported_to=2025-12-31&limit=1` | 200 |
| `10_error_match_without_food.json` | `/public-data/products?match=core` | 400 `INVALID_PARAMETER` (`match` requires `food_id`) |
| `11_error_unknown_food.json` | `/public-data/foods/FOOD_doesnotexist/analysis` | 404 |
| `INDEX.json` | 위 목록과 음식 이름 → ID | — |

`analysis` 응답의 한 달 값(07, 약과, core):

```json
{"month": "2026-12", "products": 5, "makers": 2, "new_makers": 0, "cumulative_makers": 168}
```

`public-supply`의 `market` 필드 구성(08, 약과):

```text
basis "related_products"        products 1205        production {active 1205, ended 0, unknown 0}
makers {distinct 258, hhi 0.0175, top3_share, top[10]{name, products, share}}
food_types[]{name, products, share}       industries[]{name, products, share}
ingredient_basis "core"   ingredient_products 1011
main_ingredients[10]{name, products, share}       ingredient_pairs[15]{a, b, products, share}
source_totals[]{name, products_in_source, materials_in_source}       truncated false
```

## 6. 음식별 데이터 범위 (운영, 2026-12-08 KST 자동 실행 후)

| 음식 | `food_id` | 연결 제품 (core / derived) | 첫 보고일 | 마지막 보고일 | 보고가 있는 달 (core) | 업체 (core / 연결 전체) | 연도별 core 보고 수 | 검색어 |
| --- | --- | --- | --- | --- | ---: | --- | --- | --- |
| 약과 | `FOOD_49438d4a6bb0463b9f85a82080f599e2` | 1,205 (1,011 / 194) | 1976-02-25 | 2026-12-04 | 217 | 168 / 258 | 2019 33 · 2020 28 · 2021 43 · 2022 53 · 2023 147 · 2024 167 · 2025 129 · 2026 173 (2018년까지 238) | 약과 |
| 버터떡 | `FOOD_713c8ca555e84a759e240c6866869064` | 168 (152 / 16) | 2019-10-04 | 2026-11-23 | 14 | 80 / 90 | 2019 1 · 2023 1 · 2024 2 · 2025 1 · 2026 147 | 버터떡 |
| 탕후루 | `FOOD_fb8431149850473d9a3f81c1508c25a6` | 141 (114 / 27) | 2019-07-22 | 2026-08-26 | 33 | 23 / 36 | 2019 1 · 2021 2 · 2022 3 · 2023 54 · 2024 25 · 2025 17 · 2026 12 | 탕후루 |
| 피자설기 | `FOOD_8a50b4db087f4f6bb4240bbec77852c9` | 81 (81 / 0) | 2020-07-20 | 2026-12-05 | 9 | 42 / 42 | 2020 1 · 2026 80 | 피자설기 |
| 두쫀쿠 | `FOOD_3007c29a43654e0fb9571c2a2c8c1c86` | 108 (95 / 13) | 2023-03-24 | 2026-11-20 | 13 | 50 / 61 | 2023 1 · 2025 9 · 2026 85 | 두쫀쿠, 두바이쫀득쿠키 |
| **합계** | | **1,703 (1,453 / 250)** | 1976-02-25 | 2026-12-05 | | 434 (전체 업체) | | |

**데이터 범위**
- 모든 제품에 I1250·C002가 둘 다 있습니다(1,703/1,703).
- 모든 제품에 원재료 원문이 있습니다(1,703/1,703).
- 첫·마지막 보고일은 연결 전체(core+derived) 기준입니다.
- 위 수치는 2026-12-08 KST 자동 실행 뒤 값입니다. 매일 증분으로 늘어날 수 있으니, 화면은 숫자를 고정하지 말고 API에서 읽어야 합니다.
- 약과·버터떡·탕후루·피자설기는 12-07과 같고, 두쫀쿠만 달라졌습니다.

**두쫀쿠 별칭**
- 두쫀쿠는 별칭 '두바이쫀득쿠키'가 2026-12-07 09:35 UTC에 승인되었습니다.
- 그래서 2026-12-08 KST 자동 실행에서 두 이름으로 FULL 검색했고, 제품이 42 → 108이 되었습니다.
  - 새 66건은 모두 '두바이쫀득쿠키'로 찾았고, 규칙상 core입니다.
  - 두 이름의 결과는 겹치지 않았습니다.
- 새 66건의 매칭은 사람 검토 표본에 없습니다([REPORT.md](REPORT.md) §20).
- 보고일이 2023-03-24인 '두바이쫀득쿠키 호두맛'처럼 제품명이 나중에 바뀌었을 수 있습니다. 이름은 현재 값입니다.

**과거 범위**
- FULL 검색에는 보고일 제한이 없어 1976년 신고까지 들어옵니다.
- 다만 약과 외의 음식은 사실상 2023년(탕후루)이나 2026년(버터떡·피자설기·두쫀쿠)에 몰려 있습니다. 긴 시간축은 약과에서만 의미가 있습니다.

## 7. 시계열과 집계 지표

### 7.1 `GET /api/v1/public-data/foods/{food_id}/analysis`

기준(basis): 기본은 `core`이고, `match=core_and_derived`이면 core와 derived를 합칩니다. 보고일이 없는 제품은 빠집니다(현재 0건).

| 필드 | 단위 | 집계 방법 |
| --- | --- | --- |
| `monthly[].month` | `YYYY-MM` (보고일 `PRMS_DT`의 월) | **보고가 있는 달만** 들어 있습니다(희소). 빈 달은 0으로 채워야 축이 고릅니다. 현재 프런트엔드가 이렇게 채웁니다(`live-menus.js` 553행, 66dcd61) |
| `monthly[].products` | 건 (보고번호 수) | 그 달 보고일인 연결 제품 수 |
| `monthly[].makers` | 곳 | 그 달 보고한 서로 다른 업체 수 |
| `monthly[].new_makers` | 곳 | 이 음식 안에서 **처음 보고한 달**이 그 달인 업체 수 |
| `monthly[].cumulative_makers` | 곳 | `new_makers` 누적 |
| `food_types_by_year[]` `{year, food_type, products}` | 건 | 보고 연도 × 식품유형별 제품 수 |
| `ingredients_by_year[]` `{year, products, products_with_materials, top[≤10]{ingredient, products, share}}` | 건, 비율 | `ingredient` = `rule_group` (`kind='INGREDIENT'`만). `products` = 그 해 보고 제품 중 그 재료를 적은 제품 수. `share = products / products_with_materials` (소수 3자리) |

### 7.2 `GET /api/v1/foods/{food_id}/public-supply`

이 응답은 수집 직후 계산해 둔 `fs_food_sync.record_json`입니다(형식 `record_version` 2).

| 필드 | 기준 | 집계 방법 |
| --- | --- | --- |
| `counts` `{products, core_products, derived_products, with_raw_materials}` | 연결 전체 | 건 |
| `first_permitted_on`, `latest_permitted_on` | 연결 전체 | 보고일 최솟값·최댓값 |
| `monthly_permits[]` `{month, products, core_products}` | 연결 전체 (+core 따로) | 보고가 있는 달만(희소). 약과 220개월 |
| `top_ingredients[≤10]` `{ingredient, products, share, estimated}` | `ingredient_basis` (core) | `rule_group`별 사용 제품 수. `share` = 그 재료를 적은 제품 / 원재료가 있는 core 제품. `estimated=true`는 식품유형 표기로 미루어 본 해석 |
| `market.food_types[]`, `market.industries[]` | 연결 전체 (`basis: related_products`) | 건과 비율 |
| `market.makers` `{distinct, hhi, top3_share, top[10]}` | 연결 전체 | `hhi` = Σ(업체별 제품 비율²). **신고 건수 기준 집중도**이며 시장 점유율이 아닙니다 |
| `market.main_ingredients[10]` | core | 물·첨가물을 뺀 뒤 **첫 번째로 표시된 원재료**별 제품 수 |
| `market.ingredient_pairs[15]` `{a, b, products, share}` | core | 빈도 상위 12개 재료 중 두 재료가 한 라벨에 함께 적힌 제품 수 (재료 관계망) |
| `market.source_totals[]`, `market.truncated` | 검색어별 | 제공처 총건수와 받은 행. `truncated=false`면 빠진 페이지가 없음 |
| `recent_products[5]` | 연결 전체 | 보고일 최신 5개 (`report_no`, `name`, `maker`, `food_type`, `match`, `permitted_on`) |

`main_ingredients`의 '첫 번째 표시'는 "원재료명은 많이 쓴 순서로 적는다"는 표시기준에 따른 해석입니다. 함량 값이 아니므로 "주원료 추정" 수준으로만 표기해 주세요.

### 7.3 같은 이름의 숫자가 서로 다른 이유 (약과 실측)

| 화면에 보일 수 있는 값 | 값 | 출처 | 기준 |
| --- | ---: | --- | --- |
| '밀가루' 사용 제품 | 898 | `/public-data/ingredients?food_id=` | 표기 `밀가루` 하나(`ingredient_id`), 연결 전체 |
| '밀가루' 사용 제품 | 812 | `/public-data/products?food_id=&match=core&ingredient_id=` | 표기 `밀가루` 하나, core |
| '밀가루' 사용 제품 | 903 | `public-supply.top_ingredients` | 묶음 `rule_group` 밀가루(통밀가루·밀가루중력·중력밀가루·가공밀가루 포함), core |
| 첫 원재료가 밀가루 | 344 | `public-supply.market.main_ingredients` | core, 첫 표시 원재료 |
| 업체 수 | 258 | `/public-data/makers` `total_items`, `market.makers.distinct` | 연결 전체 |
| 업체 수 | 168 | `analysis.monthly[-1].cumulative_makers` | core |
| 보고가 있는 달 | 220 / 217 | `public-supply.monthly_permits` / `analysis.monthly` | 연결 전체 / core |

화면마다 **기준(core 또는 연결 전체)과 묶음 방식(표기 또는 rule_group)을 라벨로 밝히면** 값이 달라도 모순이 아닙니다.

## 8. 시각화에 쓸 수 있는 데이터

| 표현 | 데이터 | 엔드포인트 | 주의 |
| --- | --- | --- | --- |
| 월별 신고 막대·선 | `monthly[].products` | analysis 또는 `monthly_permits` | 빈 달 0 채우기. **이번 달은 진행 중**(약과 2026-12 = 5건, 12월 7일까지) → 다르게 표시. 축 이름은 "품목제조보고 건수" |
| 누적 신고 곡선 | `monthly[].products` 누적 | analysis | "지금 남아 있는 보고의 누적" (§9 생존 편향) |
| 신규·누적 업체 | `new_makers`, `cumulative_makers` | analysis | 업체가 그 음식으로 **처음 신고한 달** |
| 연도 × 식품유형 누적 막대 | `food_types_by_year` | analysis | 식품유형은 현재 값 |
| 원재료 순위 막대 | `top_ingredients` 또는 `/ingredients?food_id=&kind=INGREDIENT` | public-supply / public-data | 비율 = 사용 제품 비율. 함량 아님 |
| 연도별 원재료 비율 | `ingredients_by_year[].top` | analysis | 원재료는 **현재 라벨**이라 "그 해에 쓴 재료"가 아님. "그 해 보고된 제품의 현재 원재료"로 표기 |
| 원재료 관계망 | `market.ingredient_pairs` | public-supply | 동시 기재 제품 수 |
| 업체 분포·집중도 | `market.makers.top`, `hhi`, `/makers?food_id=` | 둘 다 | 신고 건수 기준 |
| 식품유형·업종 비율 | `market.food_types`, `market.industries`, `/food-types?food_id=` | 둘 다 | |
| 제품 목록·상세 | `/products`, `/products/{report_no}` | public-data | 원문 라벨(`raw_materials_text`)과 분해 결과를 나란히 보여 줄 수 있음 |
| 데이터 최신성 배지 | `last_success_at`, `status.runs[]` | status / analysis | "식품안전나라 기준 YYYY-MM-DD 갱신" |
| core / derived 구분 | `match` | products, public-supply | "이름 규칙 추정" 표기 |

## 9. 해석 주의사항

1. **판매량·소비량이 아님**: 품목제조보고 건수, 제조업체 수, 원재료 사용 품목 수는 판매량·소비량·생산량·시장 점유율이 아닙니다. 인기·수요를 직접 보여 주는 지표로 쓰지 마세요.
2. **보고일 ≠ 출시일**: 보고일보다 늦게 출시하거나 출시하지 않을 수 있습니다.
3. **원재료 = 라벨 기재 여부**: 배합비·함량이 없습니다. 비율은 "그 재료를 적은 제품의 비율"입니다.
4. **현재 상태 데이터**:
   - 제공처는 보고번호마다 최신 행 하나만 줍니다.
   - 과거 연도의 이름·유형·원재료는 지금 값입니다.
   - 변경 이력은 2026-12-07부터만 쌓입니다(`fs_source_row_history`).
5. **생존 편향**:
   - `PRODUCTION`(생산 종료)이 1,703건 모두 '아니오'입니다(2026-12-08 KST 실행 후). 취소·삭제된 보고는 보이지 않습니다.
   - 과거로 갈수록 적게 셉니다. 2023년 이전의 낮은 값은 "그때 적었다"의 근거가 아닙니다.
6. **수정일은 쓰지 않음**: `last_updated_on`(`LAST_UPDT_DTM`·`CHNG_DT`)에는 일괄 행정 수정이 섞여 있습니다(2026-07-01 132건 등). 제품 변경 시점으로 시각화하지 마세요.
7. **이름 검색 범위**: 이름에 음식명이 없는 제품은 없습니다. 음식 사이의 절대 건수 비교는 이름의 흔함(예: '약과'는 일반 명사)에 영향을 받습니다.
8. **연결은 추정**:
   - core 정밀도는 Claude 1인 판정과의 일치도 0.955(분리 표본 150건, 95% CI 0.899–0.981)입니다. 모집단 가중 추정은 0.936입니다.
   - **사람이 검증한 정확도는 아직 없습니다.** 검토표는 `matching/review_holdout.csv`입니다.
   - 알려진 오분류 6건이 core·derived에 남아 있습니다(예: '곤약과 …쫀드기'가 약과 core).
9. **이번 달은 미완성**:
   - 이번 달 값은 오늘까지의 값입니다.
   - 신고가 원천에 반영되기까지 시차가 있을 수 있습니다. 2026-12-07 수집에서 가장 늦은 보고일은 2026-12-05였습니다.
   - 마지막 달은 잠정치로 보여 주세요.
10. **검색 관심 지표와 같은 축 금지**:
    - NAVER 검색 지수는 상대값이고 화면 요청 때만 조회합니다(저장 안 함).
    - 월 신고 건수와 한 축에 겹치거나 상관을 주장하지 마세요.

## 10. 제공하지 않는 지표와 이유

| 지표 | 이유 |
| --- | --- |
| 판매량·매출·소비량·시장 점유율 | 원천에 없음. 신고 건수로 대신할 수 없음 |
| 배합비·함량·원재료 사용량 | C002는 원재료 이름과 순서만 제공. 추정하지 않음 |
| 실제 출시일·단종일 | 보고일만 있음. 생산 종료 값은 모두 '아니오'라 쓸 수 없음 |
| 과거 시점의 원재료 구성 변화 | 제공처가 현재 행만 줌. 2026-12-07 이전 이력 없음 |
| 그 음식의 진짜 전체 제품 수(재현율) | 이름에 음식명이 없는 제품은 검색되지 않음. 109만 건 전체에 라벨이 필요 |
| 사람 검증 매칭 정확도 | 사람 판정이 아직 없음(검토표만 준비) |
| 검색 관심 대비 제품화 시차 | 검색 시계열이 저장되지 않음(`tr_series_points` 운영 0행) |
| 전국 기준선(식품유형별 전체 신고 추이) | 전체를 수집하지 않음(요청 한도·저장 용량). 필요하면 별도 집계 설계가 필요 |

## 11. 새 음식이 승인된 뒤 데이터가 보이기까지

```text
발견(다른 세션) → 승인(관리자 화면, 또는 트렌드 브리지 LLM 자동 승인 — 운영은 현재 SHADOW·자동 승인 꺼짐)
  → FOOD_ENTITIES ACTIVE (+ 별칭)
  → [즉시] /api/v1/foods 목록에 나타남
           public-supply: state "NOT_COLLECTED", counts null, 배열 비어 있음
           analysis:      state "NOT_COLLECTED", 시계열 비어 있음
           products?food_id=…: 200, total_items 0
  → [다음 정시 점검, 최대 약 1시간] 그날 수집이 이미 끝났으면 새 음식만 FULL 수집
        (남은 일일 요청 수 안에서만. 모자라면 다음 KST 날짜의 첫 점검 때)
     또는 [다음 KST 날짜의 첫 점검] 일일 수집에 함께 포함
  → fs_products·fs_food_links·fs_food_sync 저장, record_json 계산
  → public-supply: "AVAILABLE" / analysis: "COLLECTED" (과거 보고 전체, 1976년까지 가능)
  → 이후 매일 INCREMENTAL, 7일마다 FULL
```

**화면 구현 요점**
- `NOT_COLLECTED`는 "0건"과 다릅니다. "아직 수집 전"으로 보여 주세요.
- `AVAILABLE`인데 `counts.products = 0`이면 "검색 결과 없음"입니다.
- 이미 저장된 제품을 새 음식이 찾으면 제품은 다시 저장하지 않고 연결만 추가됩니다. 한 제품이 여러 음식에 속할 수 있습니다.
- 추적을 끝낸 음식(RETIRED·MERGED)의 제품·연결·기록은 지워지지 않습니다. MERGED ID는 병합 대상으로 풀립니다.

**운영 검증 상태**
- 이 흐름은 SQLite와 Oracle 테스트 스키마(MZ_TEST)에서 테스트로 검증했습니다.
- 운영에서는 이번 감사 기간에 새로 승인된 음식이 없어 아직 실제로 일어나지 않았습니다. 운영에 가짜 음식을 넣지 않았습니다.

## 12. 시각화 세션이 하지 말 것

- 운영 Oracle에 쓰기, `fs_*` 테이블 구조 변경. 바꿔야 하면 수집 담당 쪽 마이그레이션으로 요청해 주세요.
- 프런트엔드나 브라우저에서 식품안전나라 OpenAPI 직접 호출 (키 노출, 일일 한도 공유).
- 검증 목적으로 운영에 가짜 음식·제품 넣기. 가짜 데이터는 `food_trends/app_mock.py`의 합성 데이터나 MZ_TEST를 쓰세요.
- §0의 해석 규칙과 다른 문구 (예: "판매 급증", "출시 n건", "밀가루 함량").

## 13. 참고 파일

| 파일 | 내용 |
| --- | --- |
| [DATA_CATALOG.md](DATA_CATALOG.md) | 원천 열 프로파일, fs_* 전체 열·형식·채움 수 |
| [REPORT.md](REPORT.md) | 수집·검증 보고서 (§21 범위, §22 연동, §23 매칭, §24 시계열, §25 원재료) |
| [analysis/timeseries.json](analysis/timeseries.json) | 음식별 연·월 분포, 날짜 열 결측, 원재료 연도별 |
| [analysis/scope.json](analysis/scope.json), [analysis/ingredients.json](analysis/ingredients.json) | 범위·정규화 실측 |
| [matching/review_holdout.csv](matching/review_holdout.csv) | 사람 검토용 150건 |
| `food_trends/public_data_api.py`, `food_trends/public_data.py` (`PublicDataReader`) | API와 SQL |
| `food_trends/public_supply.py` (`market_summary`, `api_data`) | public-supply 기록 계산 |
| `docs/app-api/openapi.yaml`, `docs/FOODSAFETY.md` | API 계약, 운영 절차 |
