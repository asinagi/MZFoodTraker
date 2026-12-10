# 분석 API·데이터 인계서 — 프론트엔드(UI/UX·시각화) 담당자용

- 작성: 데이터 확장 세션(mz-cf), 2026-12-08. 기준 코드: 운영 배포 `0108221`, 저장소 `main` `11cca1e`.
- 운영 수치: 2026-12-08 13:55 KST(04:55Z)에 운영 공개 API를 GET으로만 읽은 값입니다. NAVER를 부르는 `search-interest`는 호출하지 않았습니다.
- 이 문서의 역할은 **길잡이**입니다. API 계약(필드, enum, 오류)의 기준 문서는 [docs/app-api/](../../docs/app-api/README.md)이고, 이 문서는 그 내용을 되풀이하지 않습니다. 대신 다음 내용을 한곳에 모았습니다: 화면을 만들 때 필요한 지표 정의, 현재 데이터 양, 차트별 API 대응, 정책 제한, 미완료 사항.
- API는 새로 만들지 않았습니다. 아래 차트는 모두 **기존 22개 GET 경로**만으로 그릴 수 있습니다.

## 0. 먼저 읽을 문서

| 문서 | 내용 |
| --- | --- |
| [docs/app-api/README.md](../../docs/app-api/README.md) | 앱 API 연동 가이드: 규칙, 화면별 요청, 파라미터, Mock 서버, Base URL |
| [docs/app-api/openapi.yaml](../../docs/app-api/openapi.yaml) / [openapi.json](../../docs/app-api/openapi.json) | OpenAPI 3.0.3 계약(`info.version` 1.0.0). 코드 생성기에 그대로 사용 |
| [docs/app-api/DATA_DICTIONARY.md](../../docs/app-api/DATA_DICTIONARY.md) | 필드 의미, `null`과 0의 차이, `value_state`, `coverage`, 기간, 변화율, 순위 규칙 |
| [docs/app-api/ERRORS.md](../../docs/app-api/ERRORS.md) | 오류 코드와 `details[].reason` |
| [docs/app-api/ACCESS.md](../../docs/app-api/ACCESS.md) | 인증, 접근 범위, 관리 API와의 분리 |
| [docs/app-api/examples/](../../docs/app-api/examples/) | 응답 예시 JSON 58개. 실제 API 코드가 Mock 데이터로 만든 응답입니다 |
| [reports/foodsafety-oracle-2026-12-07/HANDOVER_VISUALIZATION.md](../foodsafety-oracle-2026-12-07/HANDOVER_VISUALIZATION.md) | 식품안전나라(mz-16) 데이터 인계서: 테이블, ERD, 지표, 해석 주의, 차트 후보 |
| [reports/foodsafety-oracle-2026-12-07/handover/api-examples/](../foodsafety-oracle-2026-12-07/handover/api-examples/) | 식품안전나라 경로의 **운영 실제 응답** 11개(공공데이터) |
| [reports/trend-upgrade/SCORING_ALGORITHM.md](../trend-upgrade/SCORING_ALGORITHM.md) | 유행 점수 구성값, 순위, 생애주기(mz-6b) |
| [reports/final-audit-2026-12-03/DATA_CATALOG.md](../final-audit-2026-12-03/DATA_CATALOG.md) | 출처별 원천 필드, 저장 테이블, 보존 기간 |
| [reports/google-trends-automation/REPORT.md](../google-trends-automation/REPORT.md) | Google 트렌드 Explore 파이프라인의 구현, 수집 상태, 운영 이관 |

> README의 "실제 운영 서버" 절은 GCP 이전(2026-12-01 전)의 로컬 운영 PC 기준으로 쓰였습니다. 지금 운영 주소는 아래 1장을 보세요. 응답 계약은 그때와 같습니다.

## 1. 서버와 Base URL

| 서버 | Base URL | 데이터 | 브라우저 호출 |
| --- | --- | --- | --- |
| Mock | `http://127.0.0.1:8030/api/v1` (`python -m food_trends.app_mock`) | 가상 데이터(`[MOCK]`), 시계 2026-11-03 12:00 KST 고정 | 모든 Origin에 CORS 허용 |
| 운영(GCP) | `https://34-64-236-178.sslip.io/api/v1` | Oracle `MZ_APP` 실데이터, 읽기 전용 | **같은 출처만 허용** |
| 로컬 실데이터(개발용) | `http://127.0.0.1:8020/api/v1` (`python -m food_trends.app_api --database <v11 DB>`) | 개발 DB | `--cors-origin`으로 지정한 Origin만 |

- 운영 주소에서 `/api/v1`은 게이트웨이(`deploy/app/gateway.py`)를 거칩니다. 게이트웨이 뒤의 `frontend/serve.py`가 읽기 전용 GET만 앱 API로 넘깁니다.
- 다른 도메인의 `Origin` 헤더가 붙은 요청은 `403 {"error": {"message": "Same-origin requests only"}}`로 거부됩니다(2026-12-08 확인). 그래서 다른 도메인에 올린 화면은 운영 API를 브라우저에서 직접 부를 수 없습니다. 방법은 둘입니다.
  - 새 화면을 이 저장소의 `frontend/public/`처럼 같은 출처로 서비스합니다.
  - 개발 중에는 Mock 서버를 씁니다.
- Origin 헤더가 없는 서버 측 GET(curl, Node 스크립트)은 운영에서도 동작합니다. 운영 응답을 개발용 고정 데이터로 저장할 때 쓰세요. 단, 저장한 응답은 저장소에 커밋하지 마세요(11장).
- 관리 화면 `/admin/`과 관리 토큰은 앱 화면에 넣지 않습니다([ACCESS.md](../../docs/app-api/ACCESS.md) §2).

## 2. 전체 분석 API 목록 (22개, 모두 GET)

`*`는 필수 파라미터입니다. 허용 값과 형식의 기준은 OpenAPI입니다. 명세에 없는 파라미터, 반복된 파라미터, 빈 값은 `400 INVALID_PARAMETER`입니다(README 규칙 5).

| # | 경로 | 파라미터 | 핵심 응답 필드 | 외부 호출 | Mock | 예시 파일 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `/health` | – | `status`, `data_mode`, `observation_origin`, `schema_ready` | 없음 | 있음 | `health` |
| 2 | `/foods` | `q`, `kind`, `sort`, `limit`, `cursor` | `items[]`(`food_id`, `canonical_name`, `aliases`, `match`, `last_observed_at`), `page` | 없음 | 있음 | `foods-search`, `foods-search-empty`, `foods-list`, `foods-recent-page-1/2` |
| 3 | `/foods/{food_id}` | – | `aliases`, `relations`, `sources[].availability`, `freshness`, `redirect` | 없음 | 있음 | `food-detail`, `food-detail-merged-redirect` |
| 4 | `/foods/{id}/timeline` | `period`(7d·30d·90d, 기본 30d), `end_date`, `granularity`(day·week), `source` | `series[].points[]`(`value`, `value_state`, `coverage`, `complete`, `observed_days`, `legacy_unknown_value`) | 없음 | 있음 | `food-timeline-7d/30d/90d-week/today/partial/not-observed` |
| 5 | `/foods/{id}/metrics` | `period`(기본 7d), `end_date`, `source` | `sources[].metrics[]`(`current`, `previous`, `change`, `day_counts`), `provider_values`, `quality` | 없음 | 있음 | `food-metrics-7d/insufficient/legacy` |
| 6 | `/foods/{id}/public-supply` | – | `state`, `counts`, `monthly_permits[]`, `top_ingredients[]`, `recent_products[]`, `market`(제조사, HHI, 식품유형, 업종, 생산상태, 원재료 쌍, 첫 원재료) | 없음 | 있음 | `food-public-supply`, `-not-collected` |
| 7 | `/foods/{id}/search-interest` | `period`(7d~365d), `device`, `gender`, `age` | `points[]`(0~100), `queried_at`, `budget`, `filters`, `partial_last_point` | **NAVER 1회** | 가상값 | `food-search-interest`, `-365d-filtered` |
| 8 | `/foods/{id}/instagram-insights` | – | `window`, `sampling`, `media_types[]`, `posting_time.weekday_hour`, `co_tags`, `co_foods[]` | 없음 | 있음 | `food-instagram-insights`, `-not-collected` |
| 9 | `/foods/{id}/trends-explore` | – | 운영자가 올린 Explore CSV 원본 그대로: `items[]`(`kind`, `query`, `normalization`, `time_series`, `geo`, `related`) | 없음 | 있음 | `food-trends-explore`, `-not-collected` |
| 10 | `/foods/{id}/search-trends` | – | `long_term[]`, `estimate`, `related`, `network`, `regions[]`, `comparisons[]`, `attribution`, `state` | 없음 | 있음 | `food-search-trends`, `-not-collected` |
| 11 | `/foods/{id}/videos` | `limit` | `items[]`(영상별 조회수·좋아요, `video_url`), `total_held`, `retention_days`, `provider` | 없음 | 있음 | `food-videos`, `-not-collected` |
| 12 | `/foods/{id}/trend` | – | `state`(SCORED·NOT_SCORED), `components`, `missing_reasons`, `evidence_confidence`, `lifecycle`, `basis`, `history[]`, `search_backfill[]`, `press_links[]` | 없음 | **503** | (없음, 아래 8장 발췌) |
| 13 | `/trends/rankings` | `source`*, `metric`, `period`, `end_date`, `kind`, `include_zero`, `limit`, `cursor` | `items[]`(`rank`, `food`, `current`, `change`), `basis`(`period`, `previous_period`), `excluded` | 없음 | 있음 | `rankings-instagram-7d`, `rankings-rss-7d`, `rankings-rss-30d-zero` |
| 14 | `/trends/lists` | `type`*(popular·rising·trend·sustained·resurgent·market·new_candidates·early_candidates·candidate_rising·candidate_popular·candidate_tracked), `limit`(1~30) | `items[]`(`rank`, `previous_rank`, `rank_change`, `movement`, `subject`, `score`, `components`, `missing_reasons`, `lifecycle_state`, `candidate_type`, `links`, 후보 항목의 `candidate_id`·`timeline`·`active_tracking`), `basis`, `calculated_at`, `algorithm_version` | 없음 | **503** | (없음) |
| 15 | `/sources/status` | `period` | `data_through`, `window`, `sources[]`(`last_successful_run_at`, `window_stats`, `availability`), `aggregation` | 없음 | 있음 | `sources-status` |
| 16 | `/public-data/products` | `q`, `food_id`, `match`, `food_type_id`, `maker_id`, `ingredient_id`, `reported_from`, `reported_to`, `production`, `sort`, `limit`, `cursor` | `items[]`(`report_no`, `name`, `maker`, `food_type`, `reported_on`, `production`), `provider` | 없음 | 있음 | `public-data-products`, `-products-search` |
| 17 | `/public-data/products/{report_no}` | – | `ingredients[]`, `foods[]`, `provenance[]`, `raw_materials_text` | 없음 | 있음 | `public-data-product`, `-product-without-c002` |
| 18 | `/public-data/ingredients` | `q`, `kind`, `food_id`, `limit`, `cursor` | 원재료 표기별 제품 수 | 없음 | 있음 | `public-data-ingredients` |
| 19 | `/public-data/makers` | `q`, `food_id`, `limit`, `cursor` | 제조사별 제품 수 | 없음 | 있음 | `public-data-makers` |
| 20 | `/public-data/food-types` | `food_id` | 식품유형별 제품 수 | 없음 | 있음 | `public-data-food-types` |
| 21 | `/public-data/status` | – | `counts`, `foods[]`, `runs[]` | 없음 | 있음 | `public-data-status` |
| 22 | `/public-data/foods/{id}/analysis` | `match`(core·core_and_derived) | `state`, `monthly[]`, `food_types_by_year[]`, `ingredients_by_year[]` | 없음 | 있음 | `public-data-analysis`, `-not-collected` |
| 23 | `/trends/candidates/{candidate_id}` (2026-12-10 추가, 16장) | – | `name`, `lifecycle_state`, `timeline`, `interest`, `series[]`, `active_tracking`, `lists[]`, `links` | 없음 | **503** | (없음) |

- 모든 경로 앞에 `/api/v1`을 붙입니다. 예시 파일은 `docs/app-api/examples/<이름>.json`입니다. 식품안전나라 경로(16~22, 6)의 운영 실제 응답은 mz-16의 `handover/api-examples/`에 있습니다.
- **외부 호출은 7번 하나뿐입니다.** 화면을 열 때 자동으로 부르지 말고, 사용자가 '조회'를 눌렀을 때만 부르세요. 응답은 앱에도 저장하지 마세요.
- 12·14번은 Mock에서 `503 DATA_UNAVAILABLE`(`details[0].reason = not_available_in_mock`)입니다. 이 두 경로는 운영 GET 응답을 개발 PC에 저장해 고정 데이터로 쓰세요(1장).

## 3. 지표별 정의와 산출 공식

계산은 모두 서버가 요청 시점에 합니다(저장 집계 없음, `aggregation.mode = read_time`). 앱이 값을 더하거나 평균 내서 새 지표를 만들지 마세요.

### 3.1 관측 지표 `confirmed_items` (Google 트렌드 RSS, Instagram) — 4·5·13번

- **정의**: 승인된 정확 별칭이 확인된 고유 콘텐츠 수입니다. RSS는 트렌드 항목 수, Instagram은 게시물 수입니다. 자세한 규칙은 [DATA_DICTIONARY §5](../../docs/app-api/DATA_DICTIONARY.md)에 있습니다.
- **일 값**: 그날(KST) 관측한 회차들에서 확인된 콘텐츠의 집합 크기입니다.
- **기간·주 값**: 일 값을 더하지 않고 기간 안 콘텐츠 집합을 **다시 계산**합니다. 그래서 7일 값은 일 값의 합보다 작거나 같습니다. 예: 버터떡 Instagram 12-01~12-07은 일 값 합이 164인데 7일 값은 90입니다.
- **기간 값이 숫자가 되는 조건**: 기간의 모든 날이 `OBSERVED`이고 오늘이 포함되지 않아야 합니다. 그렇지 않으면 `value: null`, `INSUFFICIENT_COVERAGE`입니다.
- **변화**(`change`):
  - `ratio = (현재 − 이전) / 이전`, 소수 4자리.
  - 이전 값이 0이면 `PREVIOUS_ZERO`(`ratio: null`)입니다.
  - 두 기간 중 하나라도 `OBSERVED`가 아니거나 `coverage`가 `COMPLETE`가 아니면 `NOT_COMPARABLE`입니다.
- **순위**(13번): 한 출처, 한 지표, 한 기간의 값으로만 매깁니다. 값 내림차순이고, 동점은 같은 순위이며 다음 순위는 건너뜁니다(1, 2, 2, 4). 기간 값이 `OBSERVED`가 아닌 음식은 빠지고 그 수가 `excluded`에 나옵니다.

### 3.2 Instagram 게시물 특성 — 8번 (`analytics_service.instagram_insights`)

대상은 근거 보존 창(캡션 30일, `INSIGHT_DAYS=30`) 안에 있는 확인 게시물 `n`개입니다.

| 필드 | 공식 |
| --- | --- |
| `media_types[].share` | 유형별 게시물 수 / `n` (IMAGE·VIDEO·CAROUSEL_ALBUM, 나머지는 OTHER), 소수 3자리 |
| `posting_time.weekday_hour` | 게시 시각을 KST로 바꿔 요일(0=월)×시(0~23)별로 센 7×24 행렬 |
| `co_tags.items[]` | 함께 쓴 음식 해시태그. `share` = 그 태그를 쓴 게시물 수 / 태그가 남아 있는 게시물 수(`posts_with_tags`). 2개 이상(`min_posts`) 게시물에 나온 것만, 상위 15개. 승인 음식의 다른 표기는 한 항목(`variants`)으로 묶고, 그 음식 자신의 이름은 뺍니다. 음식 단어가 아닌 태그(인물·계정·광고 표시)는 이름을 보이지 않고 개수만 셉니다 |
| `co_foods[].shared_posts` | 같은 게시물에서 함께 확인된 다른 승인 음식의 게시물 수 |
| `sampling.state` | 창 안 검색 회차가 모두 `COMPLETE`면 COMPLETE, 하나라도 쪽수 상한이 있으면 LIMITED(비율은 그 표본 기준), 회차가 없으면 NONE |

### 3.3 Google 트렌드 분석 — 10번 (`food_trends/gt_api.py`)

모든 값은 **Explore 조회 1건 안에서만** 계산합니다. 조회마다 그 조회의 최고점을 100으로 따로 정규화하기 때문입니다(`normalization_group`). 서로 다른 조회는 잇지도, 평균 내지도 않습니다.

- **점 값**: 원값 `"<1"`은 0.5로, 빈 칸(`NO_DATA`)은 계산에서 빼고, 진행 중인 마지막 구간(`partial`)도 분석에서 뺍니다. 화면에는 `value_text`(원문)를 보여 주세요.

`long_term[]`는 한 음식만 넣은 조회(30d, 90d, 12m, 5y)마다 패널을 하나씩 만들고, 각 패널에 `analysis`가 붙습니다.

| 필드 | 공식 |
| --- | --- |
| 이동평균 `moving_average` | 창 k = DAY 7, WEEK 4, MONTH 3, HOUR 6. 창 안에 빈 값이 있으면 `null` |
| `peak` | 관측값 최댓값과 그 첫 날짜 |
| `recent.change_pct` | (최근 k개 평균 / 그 앞 k개 평균 − 1) × 100. 관측점이 2k개 이상일 때만 계산 |
| `lifecycle` | 관측점이 max(8, 2k)개 미만이면 `INSUFFICIENT`. 그 이상이면 위에서부터 처음 맞는 규칙을 씁니다(top = 정점, recent = 최근 평균). ① top = 0 → `NO_SIGNAL` ② recent ≥ 0.8·top이고 변화 > 10% → `RISING` ③ recent ≥ 0.8·top → `PEAK` ④ 최근 2k 구간에 재유행 정점이 있고 변화 > 0 → `RESURGING` ⑤ 변화 > 25% → `REBOUNDING` ⑥ recent < 0.3·top → `FADED` ⑦ 변화 < −10% → `DECLINING` ⑧ 그 밖 → `STEADY` |
| `resurgences[]` | 이동평균 위에서 셉니다. 한 물결은 값이 자기 정점의 절반 이하로 떨어지면 끝나고, 새 물결은 저점의 2배 이상이면서 전체 최댓값의 1/4 이상으로 오르면 시작합니다. 결과는 저점과 다시 오른 정점입니다 |

| 블록 | 공식 |
| --- | --- |
| `comparisons[].members[]` (여러 음식을 한 조회에 넣은 경우만) | `mean_recent` = 최근 k개 평균, `mean_previous` = 그 앞 k개 평균(주별이면 k=4), `growth_pct` = (recent/previous − 1)×100, `rank` / `previous_rank` = 각 평균의 내림차순 순위, `rank_change` = previous_rank − rank(양수 = 상승), `share_pct` = 100 × mean_recent / Σ mean_recent, `low_volume` = 점의 절반 이상이 0·"<1"·빈 칸이거나 최고값 ≤ 10 |
| `regions[]` | 지역 조회 1건의 지역별 값, 값 내림차순. 한 음식 조회(SOLO)는 최고 지역이 100, 여러 음식 조회(GROUP)는 지역마다 음식끼리 100%를 나눈 비율입니다(`normalization`) |
| `related.queries` / `topics` | 최신 조회의 `top`(상대값 0~100)과 `rising`(증가율 문구, 예: `+250%`, `Breakout` → `breakout: true`). `changes`는 같은 기간의 직전 조회와 비교한 신규, 사라짐, 순위 이동입니다 |
| `network[]` | 관련 검색어·주제의 이름이 등록 음식의 이름이나 별칭과 같을 때 그 음식과 잇는 선. 근거 검색어는 `via` |
| `estimate` | 겹치는 일별 조회를 비율로 이어 주별 기준 조회에 맞춘 **추정치**입니다. 원본과 따로 보관하고, `metrics`에 이음 품질(분산, 상관, MAPE)이 있습니다. 화면에서 원본과 구분해 표시하세요 |
| `state` | 위 블록 중 하나라도 있으면 `AVAILABLE`, 없으면 `NOT_COLLECTED` |

### 3.4 그 밖

| 지표 | 정의 | 기준 문서 |
| --- | --- | --- |
| 9번 `trends-explore` | 운영자가 올린 CSV의 원본 값. 분석하지 않고, 가져오기끼리 잇거나 비교하지 않습니다 | README "Google 트렌드 Explore 가져오기" |
| 7번 NAVER `points[].ratio` | **조회 1건**의 최댓값을 100으로 둔 상대값. 기기·성별·연령 조건마다 기준이 따로라 서로 비교할 수 없습니다. 180d·365d는 월요일에 시작하는 주별 값입니다 | README "NAVER 검색 관심도" |
| 6·16~22번 식품안전나라 | 품목제조보고 건수, 제조사 수, 원재료 사용 제품 비율, HHI·상위 3곳 비율(신고 건수 기준), 누적 제품화 | mz-16 인계서 §0, §7, §8 |
| 12·14번 유행 점수 | 구성값(인기도, 성장률, 가속도, 확산도, 최근성, 지속성, 시장 확장)을 각각 0~100으로 만든 뒤, 여섯 항목이 모두 있을 때만 `trend_score` = 가중합. 없는 항목은 `null`이고 이유가 `missing_reasons`에 있습니다(0이 아님) | [SCORING_ALGORITHM.md](../trend-upgrade/SCORING_ALGORITHM.md) |
| 11번 YouTube | 영상마다 API가 준 조회수·좋아요 그대로. 합산, 순위, 성장률은 만들지 않습니다 | README "최근 YouTube 영상" |

## 4. 원천 데이터와 저장 위치

운영 저장소는 GCP VM(`mzfoodtraker`, asia-northeast3-a)의 Oracle 26ai Free 컨테이너에 있는 스키마 `MZ_APP`입니다. 수집은 이 서버에서만 합니다. 테이블별 상세는 [DATA_CATALOG](../final-audit-2026-12-03/DATA_CATALOG.md)에 있습니다.

| 출처 | 수집기 | 저장 | 보존 | 읽는 API |
| --- | --- | --- | --- | --- |
| Google 트렌드 RSS(한국 급상승) | `food_trends/oracle_rss.py` | `rss_runs`, `rss_observations`, `source_items`, `metric_observations` 등 | 기한 없음 | 4, 5, 13, 15 |
| Instagram 해시태그 | `food_trends/instagram_graph.py` | `source_items`, `food_mentions`, `item_query_matches`, `metric_observations` 등 | 캡션 30일, 연결·지표는 근거 만료와 함께 EXPIRED | 4, 5, 8, 13, 15 |
| YouTube 검색 | `food_trends/youtube.py` | 영상 메타데이터 | 29일 뒤 삭제 | 11 |
| NAVER DataLab | 조회 때만(`naver_ondemand`) | **저장 안 함**(하루 호출 횟수만 원장에 기록) | – | 7 |
| 식품안전나라 I1250·C002 | mz-16 수집기 | `fs_*` 테이블, `fs_food_sync.record_json`(by_food JSON은 사본) | 기한 없음 | 6, 16~22 |
| Google 트렌드 Explore CSV | 관리자 화면 업로드 | 원본 파일 `/data/google_trends/explore` + `gt_*` 13개 테이블(`gt_batches`, `gt_points`, `gt_regions`, `gt_related` 등) | 기한 없음 | 9(파일), 10(`gt_*`) |
| 유행 점수·후보 | trend 워커(mz-6b) | `tr_*` 테이블 | – | 12, 14 |
| 음식 등록부 | 관리자 승인 | 음식·별칭·관계 테이블 | – | 2, 3 |

## 5. 음식별 데이터 확보 기간과 건수 (운영, 2026-12-08 13:55 KST)

운영에 승인된 음식은 5개입니다. `food_id`는 화면 코드에 고정하지 말고 `/foods` 응답에서 받으세요.

| 음식 | 등록(UTC) | RSS 관측일 | RSS 7일 값 | Instagram 관측일 | Instagram 7일 값 (coverage) | Instagram 30일 근거 게시물 | YouTube 보유 영상 | 식품안전나라 제품 (core / derived) | 보고 월 범위 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 두쫀쿠 | 11-07 | 8일 | 1 | 7일 (+11-08 근거 만료) | 390 (LIMITED) | 414 | 288 | 108 (95 / 13) | 2023-03 ~ 2026-11 |
| 버터떡 | 12-01 | 8일 | 1 | 7일 | 90 (LIMITED) | 94 | 81 | 168 (152 / 16) | 2019-10 ~ 2026-11 |
| 약과 | 12-01 | 8일 | 0 | 7일 | 47 (LIMITED) | 50 | 192 | 1,205 (1,011 / 194) | 1976-02 ~ 2026-12 |
| 탕후루 | 12-01 | 8일 | 0 | 7일 | 62 (LIMITED) | 64 | 457 | 141 (114 / 27) | 2019-07 ~ 2026-08 |
| 피자설기 | 12-01 | 8일 | 0 | 7일 | 196 (COMPLETE) | 204 | 91 | 81 (81 / 0) | 2020-07 ~ 2026-12 |

- **관측일**은 최근 90일 창(09-09~12-07) 안에서 `OBSERVED`인 날입니다. RSS는 11-08과 12-01~12-07, Instagram은 12-01~12-07입니다. 그 밖의 82~83일은 `NOT_OBSERVED`입니다.
  - 운영 수집은 GCP로 옮긴 12-01부터 매일 돌고 있습니다.
  - RSS는 한 피드를 모든 음식이 공유하므로, 12-01에 등록한 음식도 11-08이 관측일입니다.
- **7일 값**은 12-01~12-07입니다. 이전 7일(11-24~11-30)이 미관측이라 모든 변화가 `NOT_COMPARABLE`(`PREVIOUS_PERIOD_INSUFFICIENT`)입니다. 30일 순위는 5개 음식이 모두 `insufficient_coverage`로 빠집니다.
- **Instagram 근거 게시물**의 게시일은 11-30~12-08입니다. 표본 상태는 피자설기만 COMPLETE이고 나머지는 LIMITED(쪽수 상한)입니다.
- **YouTube**는 29일 보관 중인 영상 수(`total_held`)입니다. 목록 API는 한 번에 최대 `limit`개를 줍니다.
- **식품안전나라**: 전체 1,703개 제품, 제조사 434곳, 식품유형 24개, 원재료 표기 786개. 마지막 성공 수집은 12-07 15:36Z입니다. 월별, 원재료, 유형별 상세는 mz-16 인계서 §6에 있습니다.
- **Google 트렌드 Explore**(5개 음식 공통, 수동 CSV 2개, 12-07 조회):
  - 한 조회에 5개 음식을 함께 넣은 **12개월 주별** 시계열입니다. 기간은 2025-12-07~2026-12-13, 음식당 53점, 품질은 `LOW_VOLUME`입니다.
  - 같은 조회의 **지역**(16개 시도)이 있습니다.
  - 그래서 `/search-trends`는 5개 음식 모두 `AVAILABLE`이지만, 채워진 것은 `comparisons` 1개(12m)와 `regions` 1개(GROUP)뿐입니다.
  - `long_term`(한 음식 조회), `related`, `network`, `estimate`는 비어 있습니다. 일별(90일)과 5년 자료는 0건입니다.
  - 실제 값은 저장소에 넣지 않습니다(11장).
- **유행 점수**(`/trends/lists`, 계산 2026-12-07 22:59Z, `trend-score-v2`):
  - `popular`와 `market`에 5개 음식이 있습니다. `early_candidates`에는 승인 전 후보(`subject: CANDIDATE`) 30개가 있습니다.
  - `rising`, `trend`, `sustained`, `resurgent`, `new_candidates`는 0건입니다.
  - **2026-12-08 변경(mz-6b, simple-v1):** `new_candidates`가 이제 채워집니다. 언급이 늘고 있는 음식 관련 이름(승인 전)이 `candidate_score` 순으로 나오고, `algorithm_version`은 `simple-v1`입니다. 일상 음식명, 재료, 식품 브랜드가 들어올 수 있습니다(음식점·카페는 기본으로 빠짐). 응답은 필드를 추가만 했습니다: 항목 `candidate_type`, 구성값 `candidate_score`·`mention_popularity`·`mention_momentum`. 화면 표시 권고와 필드 설명은 [SIMPLE_ALGORITHM.md §5](../trend-upgrade/SIMPLE_ALGORITHM.md#5-api-변경과-프론트엔드-인계)에 있습니다.
  - **2026-12-09 연동 확인(mz-6b).** 백엔드 쪽에서 프론트엔드 코드는 바꾸지 않았습니다. 12-09의 메모리 수정은 API 응답을 바꾸지 않습니다. 화면 담당이 확인할 것은 다음과 같습니다([SIMPLE_ALGORITHM.md §11.7](../trend-upgrade/SIMPLE_ALGORITHM.md#117-프론트엔드-인계)).
    1. `new_candidates`의 항목은 `subject: CANDIDATE`이고 `food_id`가 null입니다. 음식 상세 화면(`/foods/{id}`)으로 연결하지 않습니다.
    2. 목록의 뜻은 "언급이 늘고 있는 음식 관련 이름(승인 전)"입니다. 유행 판정도, 새 음식이라는 판정도 아닙니다. 12-08 13:20Z 목록 17개는 일상 음식명 7, 재료 4, 요리 4, 식품 브랜드 2입니다. 제목 "새로 발견된 음식명"보다 `basis` 문구나 "언급이 늘고 있는 후보"가 맞습니다. `candidate_type`이 GENERIC_DISH, INGREDIENT, BRAND이면 작은 표시를 붙이기를 권합니다.
    3. 6시간마다 바뀝니다(`calculated_at`). 항목 수는 0~30개 사이에서 바뀌고, 이름이 빠졌다 다시 들어오면 `movement`가 RETURNING입니다. 0개일 때의 빈 상태 문구가 필요합니다.
    4. 승인 음식 목록 6종은 관리자 승인 음식만 담습니다(지금 5개). `rising`, `trend`, `sustained`, `resurgent`는 관측일이 쌓이기 전까지 0건입니다. 승인 음식의 성장값은 12-14~22 무렵부터 생깁니다. 빈 상태 문구가 필요합니다.
    5. 12-15 무렵부터 7일 창이 계산됩니다. 그러면 72시간 창의 언급이 적은 이름도 7일 창 기준으로 모멘텀을 얻어, 목록이 늘거나 순서가 바뀔 수 있습니다. 필드는 그대로입니다.
    6. 언론 링크의 `outlet`은 매체명입니다(12-08 수정).
  - 5개 음식 모두 `trend_score: null`이고, `growth`·`acceleration`·`persistence`의 이유는 `NOT_ENOUGH_OBSERVED_DAYS`입니다. 생애주기는 `INSUFFICIENT_DATA`, 근거 신뢰도는 LOW입니다.
- **NAVER**: 저장 0건(정책).

## 6. 데이터 갱신 주기

| 데이터 | 주기 | 설정 |
| --- | --- | --- |
| Google 트렌드 RSS | 30분마다 1회 | `COLLECT_INTERVAL_SECONDS=1800` (`deploy/app/supervisor.py` 승인 예산) |
| Instagram | 음식 해시태그마다 1시간, 최대 3쪽 | `INSTAGRAM_MAX_PAGES=3`. 3쪽을 넘으면 LIMITED(하한값). 7일 동안 고유 해시태그 28개(제공자 한도 30) |
| YouTube | 6시간마다, 하루 검색 40회, 1쪽 | `YOUTUBE_INTERVAL_SECONDS=21600`, `YOUTUBE_DAILY_SEARCH_LIMIT=40` |
| 식품안전나라 | 하루 1회 자동: 00:00 KST(15:00Z) 뒤 첫 매시 실행. 앱 재시작 위상에 따라 0~61분 뒤 | 하루 50회는 수집과 보고서 검색이 함께 쓰는 요청 상한입니다(12-08 사용 14회). mz-16 인계서 §11 |
| NAVER 검색 관심도 | 사용자가 누를 때만 실시간, 하루 100회 | 저장 없음 |
| 유행 점수·순위 | 6시간마다 계산, 후보 파이프라인 30분 | `TREND_SCORE_HOURS=6`, `TREND_PIPELINE_MINUTES=30` |
| Google 트렌드 Explore | 운영자가 CSV를 올릴 때 즉시 `gt_*`에 적재(자동 수집 없음) | 13장 |
| API 집계 | 요청할 때 계산(캐시 없음) | 수집이 끝나면 바로 반영 |

화면의 "기준 시각"은 기기 시계로 만들지 말고 응답의 값을 쓰세요: `meta.generated_at`, `data.data_through`, 추이·통계의 `data.period`, 순위의 `basis.period`, 점수의 `calculated_at`.

## 7. 비교와 정규화 기준

| 규칙 | 내용 |
| --- | --- |
| 출처를 합치지 않음 | RSS 항목 수, Instagram 게시물 수, YouTube 영상 값, NAVER 지수, Explore 지수, 신고 제품 수는 단위가 달라 더하거나 평균 내지 않습니다. 출처를 합친 점수는 서버의 `/trends/lists`·`/trend` 값만 씁니다 |
| 순위는 출처별 | `/trends/rankings`는 `source` 필수, `basis.scope = SINGLE_SOURCE` |
| 상대지수는 요청 안에서만 | Explore와 NAVER는 요청마다 최댓값 = 100입니다. 다른 요청, 다른 기간, 다른 필터의 값은 같은 축에 겹치지 않습니다. 여러 음식 비교는 한 조회에 함께 넣은 `comparisons`만 씁니다 |
| 하한값 | `coverage`가 LIMITED·PARTIAL이면 실제보다 작을 수 있습니다. "이상", 점선 같은 표식을 쓰세요 |
| 0과 미관측 | `value: 0` + `OBSERVED`는 정상 0입니다. `value: null`은 미관측이니 0으로 그리지 말고 선을 끊으세요 |
| 진행 중 구간 | `complete: false`(오늘, 잘린 주)와 Explore의 `partial` 점은 다른 점과 높이를 직접 비교하지 않습니다 |
| 공급 지표 | 신고 건수와 제조사 수는 판매량, 점유율, 생산량이 아닙니다(mz-16 인계서 §0) |
| 음식 범위 | 병합된 음식의 관측은 대상 음식에 들어갑니다. 파생(`VARIANT_OF`)은 따로 셉니다 |

## 8. 데이터 부족·결측·부분 집계 응답 형식

| 상황 | 응답 | 예시 |
| --- | --- | --- |
| 수집 실패, 추적 전 | `value: null`, `value_state: NOT_OBSERVED`, `coverage: NONE` | `food-timeline-not-observed` |
| 근거 보존 기간 경과(Instagram 30일) | 일 점 `value_state: EVIDENCE_EXPIRED` | `food-timeline-partial` |
| 기간 일부만 관측 | 기간 값 `INSUFFICIENT_COVERAGE` + `day_counts`(`observed`, `not_observed`, `evidence_expired`) | `food-metrics-insufficient` |
| 쪽수 상한, 일부 질의 실패 | `OBSERVED`이지만 `coverage: LIMITED` / `PARTIAL` | `food-timeline-partial` |
| 오늘 포함, 잘린 주 | 점 `complete: false` | `food-timeline-today`, `food-timeline-90d-week` |
| 출처 불명 과거 데이터 | `legacy_unknown`, `legacy_unknown_value`(본 값과 따로) | `food-metrics-legacy` |
| 비교 불가 | `change.state: NOT_COMPARABLE` + `reason`(`CURRENT_PERIOD_INSUFFICIENT`, `PREVIOUS_PERIOD_INSUFFICIENT`, `COVERAGE_LIMITED`), 이전 0이면 `PREVIOUS_ZERO` | 아래 운영 발췌 |
| 순위에서 빠진 음식 | `excluded`(`insufficient_coverage`, `not_observed`, `zero_value`) | `rankings-rss-30d-zero` |
| 아직 자료 없음 | `state: NOT_COLLECTED`(0건과 다름) | `food-instagram-insights-not-collected`, `food-public-supply-not-collected`, `food-search-trends-not-collected`, `food-trends-explore-not-collected`, `food-videos-not-collected`, `public-data-analysis-not-collected` |
| 원재료 미제공 제품 | `ingredients: []`(원재료 없음이 아니라 C002 미제공) | `public-data-product-without-c002` |
| 점수 일부 결측 | 구성값 `null` + `missing_reasons`, `trend_score: null`, 미산출이면 `state: NOT_SCORED` | 아래 운영 발췌 |
| Explore 점 | `state`: `OBSERVED`, `ZERO`, `BELOW_ONE`(`value_text: "<1"`), `NO_DATA`(빈 칸). `partial: true` = 진행 중. 조회 품질 `quality_state`: `OK`, `LOW_VOLUME`, `EMPTY`. 비교 구성원 `low_volume` | `food-search-trends` |
| 저장소·준비 안 됨 | `503 STORAGE_UNAVAILABLE` / `DATA_UNAVAILABLE`(`details[0].reason`, 예: `not_available_in_mock`, `naver_*`, `public_data_not_ready`) | `error-unavailable-mock`, [ERRORS.md](../../docs/app-api/ERRORS.md) |

운영 발췌(버터떡, 12-08). `/foods/{id}/metrics?period=7d`의 Instagram 항목:

```json
{"current": {"value": 90, "value_state": "OBSERVED", "coverage": "LIMITED", "day_counts": {"observed": 7, "not_observed": 0, "evidence_expired": 0}},
 "previous": {"value": null, "value_state": "NOT_OBSERVED", "coverage": "NONE", "day_counts": {"observed": 0, "not_observed": 7, "evidence_expired": 0}},
 "change": {"state": "NOT_COMPARABLE", "reason": "PREVIOUS_PERIOD_INSUFFICIENT", "absolute": null, "ratio": null}}
```

`/foods/{id}/trend`의 일부:

```json
{"state": "SCORED", "calculated_at": "2026-12-07T22:59:22Z", "algorithm_version": "trend-score-v2", "evidence_confidence": "LOW",
 "lifecycle": {"state": "INSUFFICIENT_DATA", "since": "2026-12-07T08:49:31Z", "previous_state": null},
 "components": {"trend_score": null, "popularity": 69.9, "growth": null, "diffusion": 55.1, "recency": 99.5, "persistence": null, "market_expansion": 49.1},
 "missing_reasons": {"trend_score": "MISSING_COMPONENTS:growth,acceleration,persistence", "growth": "NOT_ENOUGH_OBSERVED_DAYS", "persistence": "NOT_ENOUGH_OBSERVED_DAYS"},
 "basis": {"diffusion_sources": ["instagram_graph", "google_trends_rss"], "missing_components": ["growth", "acceleration", "persistence"]}}
```

## 9. 차트별 API 대응

시각화 설계 PDF는 이 세션에 전달되지 않았습니다. 그래서 요청서에 나열된 차트 종류를 기준으로, 기존 API와 현재 화면 코드의 참고 구현을 대응시켰습니다. 참고 구현은 `frontend/public/live-menus.js`(줄 번호, `0108221` 기준)와 차트 함수 `frontend/public/live-insights.js`(`MZViz`)입니다. 새 화면에서 재사용할 필요는 없고, 응답을 어떻게 다루는지 볼 때 참고하세요.

| 차트 | API와 필드 | 참고 구현 | 운영 실데이터(12-08) | 주의 |
| --- | --- | --- | --- | --- |
| **KPI 카드·스파크라인** | `/sources/status`(`last_successful_run_at`, `window_stats`), `/metrics?period=7d`(`current`, `change`), `/trend`(`components`), `/public-supply`(`counts`, `market.makers.top3_share`) | 홈 수집 KPI :254, 상세 출처별 7일 :439, 시장 제품화 :589~592, 유행 점수 :1028 | 가능 | `null`은 "—", 하한값은 "이상" |
| **영역 차트(시계열)** | `/timeline`(`series[].points`), `/public-data/foods/{id}/analysis`(`monthly`, 누적), `/search-trends`(`long_term[].points`, `estimate.points`, `comparisons`), `/trends-explore`(`items[].time_series`), `/search-interest`(NAVER, 누를 때만) | 누적 제품화 :577, Explore 가져오기 :699, Explore 기간 패널 :773, 추정 :788 | 관측 추이는 7~8일만(나머지는 끊어 그리기). 누적 제품화 가능. Explore는 12개월 주별 비교(5개 음식) 1건만 | 서로 다른 조회는 같은 축에 그리지 않기. 진행 중 점 구분 |
| **히트맵** | `/instagram-insights` `posting_time.weekday_hour`(7×24, KST) | :658 | 가능(5개 음식, 50~414개 게시물) | LIMITED면 표본 기준 |
| **트리맵** | `/public-supply` `market.makers`(`top[]`, `share`, `hhi`) 또는 `/public-data/makers?food_id=`, `/search-trends` `comparisons[].members[].share_pct` | 제조사 :596, Explore 비중 :836 | 둘 다 가능 | 제조사는 신고 건수 기준. `market.makers.top[]`은 상위 10곳뿐이라 비율 합이 1이 아닙니다(운영 0.33~0.72). "기타 = 1 − Σshare" 칸을 더하거나 `/public-data/makers?food_id=`(전체 제조사, 페이지)를 쓰세요. `distinct`, `hhi`, `top3_share`는 연결 제품 전체(core+derived) 기준이고, `analysis.monthly[].cumulative_makers`는 core만 셉니다(약과 258곳 vs 168곳). 기준을 화면에 적으세요. Explore 비중은 한 조회 안의 상대 관심 비중이며 시장 점유율이 아닙니다 |
| **순위 변화(기울기)** | `/trends/rankings` 현재 기간과 `end_date = basis.previous_period.end_date`의 이전 순위, `/trends/lists`(`previous_rank`, `rank_change`, `movement`), `/search-trends` `comparisons[]`(`rank`, `previous_rank`, `rank_change`) | Instagram 7일 :176, Explore 비교 :842 | 출처별 순위 변화는 **아직 없음**(이전 7일 미관측). 점수 목록 이동(6시간 스냅숏)과 Explore 비교 순위는 가능 | 두 기간에 모두 순위가 있는 음식만 잇기 |
| **사분면(버블)** | x = `/trends/rankings?source=instagram_graph&period=7d` `current.value`, y = `/public-supply` `counts.products`(현재 구현). Explore는 x = `mean_recent`, y = `growth_pct` | 관심×제품화 :211, Explore :840 | 가능(5개 음식) | 기준선은 중앙값. 두 축을 합산하지 않기. 라벨 겹침 처리는 `quadrantLabels`. y의 `counts.products`는 core+derived입니다. "이 음식 자체의 제품화"를 뜻하려면 `counts.core_products`를 쓰세요 |
| **네트워크** | `/instagram-insights` `co_foods[]`(음식–음식, `shared_posts`), `/public-supply` `market.ingredient_pairs`(원재료 동시 기재), `/search-trends` `network[]`(관련 검색어로 이어진 음식) | 홈 음식 연결 :236, 원재료 :620, Explore :818 | 음식 연결 가능(예: 두쫀쿠–버터떡 27건), 원재료 가능, Explore 연결은 없음(관련 검색어 미확보) | 선 굵기 = 게시물·제품 수. 함량이 아님 |
| **도넛** | `/instagram-insights` `media_types[].share`, `/public-supply` `market.food_types`·`industries`, `/search-trends` `share_pct` | 현재 화면은 막대(:600, :655) | 데이터 가능 | 합이 100%인 소수 항목일 때만(상위 N + 기타). 비교가 목적이면 막대가 낫습니다. 생산 상태(`market.production`)는 쓰지 마세요: 운영에서 모두 active이고(1,703 / 종료 0 / 미기재 0, 등록부 `PRODUCTION` 값이 모두 '아니오'), 판매 상태도 아니라서 조각 하나짜리 도넛이 없는 사실을 암시합니다 |
| 생애주기 | `/trend` `lifecycle`, `/trends/lists` `lifecycle_state`, `/search-trends` `long_term[].analysis.lifecycle` | :768 | 모두 `INSUFFICIENT_DATA` / 패널 없음 | 관측 상태이며 예측이 아님 |
| 막대(원재료, 유형, 지역, 관련 검색어) | `/public-supply` `top_ingredients`, `main_ingredients`, `/search-trends` `regions[]`·`related` | :600~631, :798, :850 | 원재료·유형·지역 가능, 관련 검색어 없음 | 두 원재료 지표는 질문이 다르니 섞지 마세요. `top_ingredients[].share`는 그 원재료(규칙 그룹)를 적은 core 제품의 비율(사용 비율)입니다. `market.main_ingredients[].share`는 첫 원재료(물·첨가물 제외)가 그것인 제품의 비율입니다. 예: 약과 밀가루 903 vs 344, 기준별 비교는 mz-16 인계서 §7.3. 둘 다 함량이 아닙니다 |

## 10. 지금 그릴 수 있는 것과 데이터가 더 필요한 것

| 구분 | 시각화 | 조건 |
| --- | --- | --- |
| 지금 가능 | KPI(수집 상태, 7일 값, 점수 구성값, 공급 수), 7×24 히트맵, 게시물 유형 비율, 함께 쓴 음식 태그, 음식 연결 네트워크, 제조사 트리맵·HHI, 식품유형·업종 비율, 원재료 빈도·첫 원재료·동시 기재 네트워크, 누적 제품화, 월별 신고, 관심×제품화 사분면, Explore 12개월 5개 음식 비교(선, 비중, 성장, 순위, 사분면), Explore 지역 막대, 점수 목록과 이동, NAVER 기간별 조회(누를 때) | – |
| 날짜가 지나면 가능 | 출처별 7일 변화율과 7일 순위 변화 | 12-15 KST부터(현재 12-08~12-14와 이전 12-01~12-07이 모두 관측되어야 함). RSS는 바로 비교됩니다. Instagram은 두 기간 모두 `COMPLETE`여야 해서, 쪽수 상한이 걸리는 4개 음식은 `COVERAGE_LIMITED`가 계속될 수 있습니다 |
| 날짜가 지나면 가능 | 30일 기간 값·순위 | RSS는 12-01부터 30일 연속 관측된 뒤(12-31 KST부터). Instagram 30일·90일 값은 캡션 30일 보존 때문에 대부분 계속 `INSUFFICIENT_COVERAGE`이므로, 7일 값과 추이를 쓰세요 |
| 날짜가 지나면 가능 | `trend_score`, 성장률, 가속도, 지속성, 생애주기 | 관측일이 쌓여야 합니다(mz-6b 판단: 12-15 KST 무렵부터) |
| 추가 데이터 필요 | Explore 한 음식 장기 패널(30일·90일 일별, 5년), 관련 검색어·급상승, Explore 네트워크, 장기 일별 추정, 신규 음식의 과거 관심 | 운영자의 추가 CSV 업로드, 또는 공식 API 승인 뒤 자동 수집(13장) |
| 추가 데이터 필요 | 생산 종료 추이 | 식품안전나라 `PRODUCTION`을 여러 번 갱신한 기록 |
| 추가 데이터 필요 | 자체 관측의 계절성·1년 추세 | 1년 이상 관측 |
| 제공 불가(정책) | NAVER 지수 저장·누적·요청 간 비교, YouTube 합산·순위·성장률, 30일 지난 게시물의 태그, 인물·계정 태그 이름, 판매량·매출 점유율, 출처 합산 점수의 앱 자체 계산 | 11장 |

## 11. 이용약관·정책 제한

| 출처 | 화면에서 지킬 것 |
| --- | --- |
| Google 트렌드(Explore, RSS) | 출처 문구 "Data source: Google Trends"(`/search-trends`의 `attribution`)를 표시합니다. 값은 0~100 상대값이며 검색량이 아닙니다. 다른 조회끼리 잇거나 비교하지 않습니다(추정치는 표시를 붙여 따로). RSS의 `provider_values`(예: `2,000+`)는 문구 그대로 보여 주고 숫자로 바꾸거나 합산하지 않습니다. 서버는 Google에 Explore 요청을 하지 않습니다(자동 수집 금지, 13장). 실제 Explore 값은 저장소에 커밋하지 않습니다 |
| Instagram | 캡션 근거는 30일만 보관합니다. 음식 태그만 이름을 보이고 인물·계정 태그는 개수만 셉니다. 게시물 원문, 링크, 이미지는 제공하지 않습니다. LIMITED는 하한값입니다 |
| YouTube | 영상별 값만 보여 줍니다(합산, 순위, 점수 금지: API 정책 III.E.2, III.E.4). YouTube가 출처임을 표시하고, `video_url`로 연결하고, `provider.terms_url`과 `privacy_url`을 함께 보여 줍니다. 29일 뒤 서버에서 삭제되므로 앱에도 오래 보관하지 마세요 |
| NAVER | 사용자가 누를 때만 조회합니다. 앱에도 저장하거나 캐시하지 않습니다(NAVER API HUB 약관 7.3③). 조건·기간이 다른 결과끼리 비교하지 않습니다. 하루 한도(`budget`)가 있습니다 |
| 식품안전나라 | 공공누리 출처 표시. 신고 건수는 판매량이 아니며, 수집 범위는 승인 음식 이름 검색입니다(`provider.notes`를 함께 표시) |
| 언론 RSS(점수 근거) | 매체명, 날짜, 링크만 제공합니다(제목 없음) |
| Mock | `[MOCK]` 표시와 `meta.notice`를 지우지 않습니다. Mock 화면을 실제 결과처럼 발표하지 않습니다 |
| 공통 | 관리 토큰을 앱에 넣지 않습니다. 운영 GET 응답을 저장소에 커밋하지 않습니다(Instagram·YouTube 보존 기한, Explore 원값) |

## 12. Mock 서버와 테스트 데이터

```powershell
py -3.12 -m food_trends.app_mock                         # http://127.0.0.1:8030, 가상 데이터, 외부 호출 없음
py -3.12 -m food_trends.app_mock --host 0.0.0.0          # 실기기·다른 PC에서 접속
py -3.12 frontend/serve.py --port 8098 --api-port 8030   # 기존 화면을 Mock API에 붙여 보기 (예: /#/menus/FOOD_MOCK_DUJJONKU)
py -3.12 -m food_trends.app_mock --write-examples docs/app-api/examples   # 예시 JSON 다시 만들기
```

- **시계**: 2026-11-03 12:00 KST로 고정되어 있습니다. `end_date`는 2026-11-03까지만 받으니, 생략하는 것이 안전합니다.
- **음식 ID**: `FOOD_MOCK_DUJJONKU`, `MALATANG`, `TANGHULU`, `YAKGWA`, `BUTTERTTEOK`, `PISTACHIO`, `HEUGIMJA`, `JJAPJJONKU`, `DUBAI_COOKIE`(병합 → `redirect`). 음식마다 보여 주는 상태(상승, 하락, 미관측, LIMITED, 파생, 병합)는 [README Mock 절](../../docs/app-api/README.md)의 표에 있습니다.
- **Mock이 주는 것**: 22개 경로 중 20개가 가상 데이터를 줍니다. `/search-trends`는 두쫀쿠에 90일·12개월 패널, 관련 검색어, 네트워크 2개, 지역, 3개 음식 비교가 있습니다(12-08 확인). `/search-interest`는 가상값이며 NAVER를 부르지 않습니다.
- **Mock이 주지 않는 것**: `/trend`, `/trends/lists`는 503 `not_available_in_mock`입니다. 이 두 경로의 화면은 운영 GET 응답을 개발 PC에 저장해 고정 데이터로 쓰세요(커밋 금지).
- **오류 화면**: 요청 헤더 `X-Mock-Error: 503` 또는 `500`.
- **계약 검사**: `tests/test_app_contract.py`가 예시 파일과 Mock 응답, OpenAPI가 서로 맞는지 검사합니다.
- **기존 화면 테스트**: 새 화면이 같은 도우미를 쓰면 회귀 확인에 쓸 수 있습니다.
  - `node --test frontend/tests/data-core.test.cjs`: 응답 해석 도우미 `supplyView`, `cumulativePermits`, `gtFirstTab`, 라벨 배치 등
  - `frontend/tests/live-dom.cjs`: jsdom
  - `browser-check.cjs`, `responsive-check.cjs`: Playwright, `mock` 또는 `real` 모드. `real`은 운영에 GET만 보내며, NAVER 조회 버튼은 누르지 않습니다

## 13. 미완료 사항 인계 (Google 트렌드)

| 항목 | 상태 |
| --- | --- |
| Google Trends 공식 API | **사용자 신청 완료, 승인 대기**(알파 테스터 신청, developers.google.com/search/apis/trends) |
| 공식 API 요청 어댑터 | **미구현**(`gt_adapters.ADAPTERS['official_api']['implemented'] = False`, 요청 규격은 승인 뒤 공개됨) |
| 과거 데이터 자동 확보(신규 음식 백필, 증분, 장기, 후보 확인) | **미활성**(운영 `GT_JOBS_ENABLED` 미설정, 정책 `trends_api_official = NOT_CONFIGURED`, 작업 0건, 외부 요청 0건) |
| 최종 통합 코드 Oracle 전체 회귀 | **프로젝트 최종 검증 때 수행**. 직전 전체 회귀는 `60a6d04`에서 975개, 실패 0, 건너뜀 21이었습니다. 그 뒤 코드 커밋(`555e0de`, `3b8f691`, `e0e3d7f`, `050b1d2`, `03f7452`, `feffbcc`, `0108221`)은 오프라인 회귀(최종 트리 808개 통과)와 모듈별 Oracle 테스트만 거쳤습니다 |

지금 Google 트렌드 자료를 얻는 길은 **관리자 화면의 수동 CSV 업로드뿐**입니다: 운영자가 브라우저의 Explore 화면에서 내려받아 `/admin/`에서 올리면 곧바로 `gt_*`에 적재됩니다. 비공식 경로(trendspyg, `/trends/api/*` 직접 호출, 브라우저 자동화)는 `BLOCKED_POLICY`이며, 환경변수로 켤 수 없습니다.

### 13.1 승인 뒤 재개 순서

1. 승인 메일과 문서로 요청 규격, 인증 방식, 할당량을 확인합니다. API 키는 운영 `app.env`에만 두고, Git과 보고서에는 넣지 않습니다.
2. **응답 파서**를 만듭니다. 공식 응답을 공통 배치로 바꾸는 함수를 `food_trends/gt_parsers.py`에 추가합니다.
   - 기존 `parse_multiline`, `parse_comparedgeo`, `parse_relatedsearches`와 같은 형태입니다.
   - 배치는 `gt_model.validate()`를 통과해야 하고, `acquisition_method = 'OFFICIAL_API'`여야 합니다.
3. **요청 어댑터**를 만듭니다.
   - `food_trends/gt_adapters.py`의 `ADAPTERS['official_api']`에 `implemented: True`를 넣고, 요청 함수 `fetch(job) -> (outcome, batch)`를 추가합니다.
   - 응답 분류는 `classify_response()`를 씁니다. 429, CAPTCHA, 403, 로그인 요구는 차단으로 보고 회로를 엽니다.
   - 공식 API는 `host: None`이라 robots 검사 대상이 아닙니다.
4. **실행 연결**을 합니다. `food_trends/gt_jobs.py`의 `explore_step()`이 지금은 `run_due(store, now, env)`를 fetcher 없이 부릅니다. 여기에 `fetchers={'official_api': fetch}`를 넘겨야 실제로 실행됩니다. trend 워커(`food_trends/trend_worker.py`, `deploy/app/trend_entry.py`)의 explore 단계가 이 함수를 부릅니다.
5. **정책**을 바꿉니다. `food_trends/source_policy.py`의 `trends_api_official`을 `ACTIVE`로 바꾸고 `operations`를 채웁니다. 이것은 검토를 거친 코드 변경으로만 합니다. 환경변수는 ACTIVE인 출처를 끌 수만 있고(`TREND_DISABLED_SOURCES`), 켤 수는 없습니다.
6. **테스트**를 추가합니다: `tests/test_gt_pipeline.py`, `tests/test_gt_oracle.py`.
   - 합성 응답으로 파서, 회로, 예산, 작업 상태를 검사합니다. 테스트는 실제 요청을 보내지 않습니다.
   - 오프라인 회귀와 MZ_TEST Oracle 회귀를 돌립니다.
7. **배포**는 mz-6b, mz-16과 합의한 순서를 지킵니다. `deploy/vm/update.sh`로 배포합니다. 일일 지표(14:55Z)와 식품안전나라 자동 실행 시간대(14:50~16:30 UTC)는 피하는 것을 권장합니다. 이것은 보수적인 선택일 뿐 필수는 아닙니다: 식품안전나라는 재시작하면 바로 한 번 실행되고, 중단된 회차도 복구됩니다(배포 전 `/api/execution/status`를 기록해 둡니다. 재시작하면 메모리 상태가 지워집니다).
8. **운영 스위치**를 켭니다(`app.env`):

   | 변수 | 값 | 기본값 |
   | --- | --- | --- |
   | `GT_JOBS_ENABLED` | `true` | 꺼짐 |
   | `GT_ADAPTER_OFFICIAL_API` | `true` | 꺼짐 |
   | `GT_DAILY_REQUESTS` | 문서화된 할당량 이하 | 0 = 요청 없음 |
   | `GT_MAX_CONCURRENT` | 필요할 때만 | 1 |
   | `GT_MAX_JOBS_PER_RUN` | 필요할 때만 | 10 |
   | `GT_TERM_JOBS_PER_DAY` | 필요할 때만 | 20 |
   | `GT_LONG_TERM_CHUNKS` | 필요할 때만 | 꺼짐 |

9. **관찰**합니다. 관리자 화면의 Google 트렌드 절에서 어댑터 상태(`connected`, `refusal`), 회로, 오늘 요청 수, 작업 상태(`WAITING_PROVIDER` → `QUEUED` → `SUCCEEDED`), `gt_events`를 확인합니다. 회로는 관리자가 확인한 뒤에만 닫습니다.

요청이 나가려면 다음 6개 관문을 모두 지나야 합니다(`gt_adapters.authorize`, 요청 직전 검사):

1. 정책 `ACTIVE`
2. `GT_ADAPTER_<NAME>=true`
3. 요청 구현 있음
4. 회로 CLOSED
5. 오늘 요청 수 < `GT_DAILY_REQUESTS`
6. robots 허용(호스트가 있는 어댑터만)

### 13.2 자료가 들어오면 바로 쓰는 곳 (추가 개발 없음)

| 사용처 | 경로 |
| --- | --- |
| 앱 화면 | `/api/v1/foods/{id}/search-trends`가 `gt_*`를 읽습니다. 한 음식 조회가 들어오면 `long_term`, `related`, `network`가 채워집니다. 같은 조회에 대해 `OFFICIAL_API`가 `MANUAL_CSV`보다 우선합니다(`gt_model.PRECEDENCE`) |
| 유행 점수(mz-6b) | `GtStore.scorer_batches('FOOD' 또는 'TERM', id)`. 일별 90일 배치가 성장률 계산에 쓰입니다. 정책이 ACTIVE가 되기 전에는 `OFFICIAL_API` 배치가 읽히지 않습니다(`active_methods`) |
| 후보 확인 | `trend_pipeline.explore_check`가 잠정 후보(TERM)마다 `TS_90D`와 `RELATED` 작업을 넣습니다(하루 20개 상한). 수동 CSV는 TERM에 연결되지 않으므로, TERM 자료는 자동 어댑터로만 들어옵니다 |
| 작업 계획 | `gt_jobs.plan`: 신규 음식 백필(30d, 90d, 12m, 5y, 관련, 지역), 주 1회 증분(90d), 월 1회 장기·비교·관련·지역 |

## 14. 역할 분리

| 담당 | 범위 | 이 세션이 하지 않는 것 |
| --- | --- | --- |
| 프론트엔드 담당자 | 화면 구조, UI/UX, 시각화 구현 | 이 세션은 `frontend/`를 더 고치지 않습니다 |
| mz-6b | 음식 발견, LLM 판정, 유행 점수, 자동 승인(`tr_*`, `/trends/lists`, `/trend`) | 중복 구현하지 않습니다 |
| mz-16 | 식품안전나라 수집·정제(`fs_*`, `/public-data/*`, `/public-supply`) | 중복 구현하지 않습니다 |
| mz-cf(이 세션) | Google 트렌드 Explore 파이프라인(`gt_*`, `/search-trends`, `/trends-explore`), 이 인계서 | 운영 수집기를 바꾸거나 새 수집원을 넣지 않습니다. 공식 API 권한을 얻기 전에는 인프라를 더 개발하지 않습니다 |

API에 필드가 더 필요하면 해당 담당 세션에 요청하세요. 앱 API는 1.x 안에서 필드를 추가만 합니다(README 버전 정책).

## 15. 이 문서의 검증

| 확인 | 방법 | 결과 |
| --- | --- | --- |
| 경로 22개와 파라미터 | `food_trends/app_api.py`의 `ROUTES` + `public_data_api.ROUTES`와 `openapi.json`의 경로·쿼리 파라미터·enum 대조 | 일치 |
| Mock 지원 범위 | 로컬 Mock 서버(포트 8037)에 22개 경로 GET | 20개 200, `/trend`·`/trends/lists` 503 `not_available_in_mock`, 없는 보고번호 404 |
| 운영 수치 | 운영 공개 API GET(12-08 04:55Z; `search-interest` 제외) | 5장의 값 |
| 공식 | `gt_api.py`(`analyze`, `_resurgences`, `comparison`, `regions`, `related`), `gt_model.py`(`analysis_value`, `LOW_VOLUME_*`), `analytics_service.instagram_insights`, DATA_DICTIONARY §5~§9 | 3장과 일치 |
| 갱신 주기 | `deploy/app/supervisor.py` `APPROVED_BUDGET`, `food_trends/config.py`, `trend_worker.py` | 6장과 일치 |
| 예시 파일 이름 | `docs/app-api/examples/` 목록 | 모두 존재 |
| 같은 출처 제한 | 운영에 Origin 헤더를 붙인 GET 1회 | 403 `Same-origin requests only` |
| 자동 수집 상태 | `gt_adapters.py`, `gt_jobs.py`, `source_policy.py`, [REPORT §3](../google-trends-automation/REPORT.md) | 13장과 일치 |

## 16. 2026-12-10 추가: 신규 음식 후보 목록과 후보 상세 (mz-6b)

최종 기능명세(F01~F07)에 맞춰 추가한 API입니다. 필드 정의의 기준은 [docs/app-api/README.md 3-1절](../../docs/app-api/README.md)이고, 수용 기록은 [reports/FINAL_SERVICE_ACCEPTANCE.md](../FINAL_SERVICE_ACCEPTANCE.md)에 있습니다. 운영 배포는 `67f02e0`(2026-12-10 13:18Z)입니다. 기존 경로와 필드는 바뀌지 않았고 추가만 했습니다.

### 16.1 바뀐 것

- `new_candidates`는 이제 `algorithm_version: semantic-rules-v2`입니다. 규칙으로 정제한 구체적인 새 음식 이름(일상어·흔한 재료·대형 브랜드·지명 제외)입니다. 홈의 "새로 발견된 음식명" 칸은 코드 수정 없이 이 목록을 보여 줍니다(운영 화면 확인 12-10 13:40Z).
- `candidate_rising`(언급이 늘고 있는 후보), `candidate_popular`(많이 언급되는 후보)가 공개 목록이 되었습니다. `candidate_tracked`는 최대 5개입니다.
- 후보 항목에 `candidate_id`와 `timeline`이 붙습니다. 승인 음식 항목은 둘 다 `null`입니다.
- 새 경로 23번 `GET /api/v1/trends/candidates/{candidate_id}`가 생겼습니다. 최근 30일 안에 후보 목록에 오른 이름만 조회되고, 그 밖은 `404 FOOD_NOT_FOUND`, 형식 오류는 `400 INVALID_PARAMETER`입니다.

> **2026-12-11 갱신(최종 기능명세 F04·F07 재검수).** 아래 16.2의 1~3은 이 저장소에서 직접 연동했습니다(프론트엔드 수정 허용, 다른 프론트엔드 세션 없음 확인).
> - 허용 경로 두 곳에 후보 상세를 넣었습니다.
> - 홈(`live-menus.js`) 구성: **지금 뜨는 음식**(증가가 확인된 승인 음식·후보만, 근거 수치와 "상승 확인 n일째"; 아래에 "초기 관심 신호"를 증가율 없이 따로), **새로 발견된 음식**, **인기 음식**(승인 음식의 Instagram 7일 관측 순위와 발견된 후보), 순위 변화, **직접 추적 중인 후보**. 숨겨 두던 홈 칸 5개(`#home-trend-slots`)는 없앴습니다.
> - 후보 행은 `#/menus/TERM_…`로 후보 상세를 엽니다(저장·제품 화면 없음, `#phone-detail.is-candidate`).
> - 목록 항목의 `rise`(README 3-1절)를 기준으로 상승·초기 신호를 나눕니다. 테스트는 `frontend/tests/live-dom.cjs`의 trend 모드에 있습니다.

### 16.2 프론트엔드에서 해야 하는 일

1. **허용 경로 추가(필수).** 운영 게이트웨이는 `frontend/serve.py`의 `API_PATH`를 그대로 씁니다. 그래서 23번 경로는 지금 공개 주소에서 `404 {"error": {"message": "Unsupported read endpoint"}}`입니다. 앱 API 자체는 200·404·400으로 정상 응답합니다(12-10 운영 확인). [TEAM_WORKFLOW.md](../../docs/handoff/TEAM_WORKFLOW.md) 1장에 따라 다음 두 곳에 `trends/candidates/[A-Za-z0-9_-]{1,128}`을 넣어 주세요.
   - `frontend/serve.py`: `API_PATH`의 `trends/(?:rankings|lists)` 옆
   - `frontend/public/data-core.js`: `validEndpoint`의 같은 자리
2. **화면 필드 대응.**

| 화면에 보일 것 | 목록 항목 | 후보 상세 |
| --- | --- | --- |
| 이름 | `name` | `name` |
| 현재 관심도 | `score`(목록마다 뜻이 다름: `basis`) | `interest.popularity`(수집 표본 안의 상대 수준, 0~100) |
| 최근 변화 | – | `interest.momentum`(50 = 변화 없음), `interest.by_source[].change_pct` |
| 발견 시점 | `timeline.first_observed_at`(관측 범위 안의 첫 언급), `timeline.discovered_at` | 같음 |
| 지속 기간 | `timeline.age_days` | 같음 |
| 상태 | `lifecycle_state`(README 3-1절의 화면 문구 예) | 같음 |
| 추이 그래프 | – | `series[]`(출처 묶음별 30일 일별 언급) |
| 추적 여부 | `active_tracking` | 같음 |
| 근거 | `links`, `basis` | `links`, `lists[]`, `active_tracking.found_path` |

3. **표시 규칙.**
   - 후보는 "승인 전 후보"로 승인 음식과 구분합니다. `food_id`가 없으니 `/foods/{id}` 화면으로 연결하지 않습니다.
   - `null`을 0으로 그리지 않습니다.
   - `series[].complete: false`인 출처는 빠진 날을 0으로 잇지 않습니다(미관측일 수 있음). 출처끼리 더하거나 한 축에 겹치지 않습니다.
   - `first_observed_at`을 "유행 시작일"로 쓰지 않습니다. 서비스 수집 시작(2026-11) 전 언급은 모릅니다.
   - 홈 칸 안내 문구 "기사·검색어에서 새로 찾은 이름이에요"는 이제 Instagram 공동 해시태그에서 찾은 이름도 포함합니다. 서버 `basis` 문구가 정확합니다.
4. **Mock.** Mock 서버는 이 경로도 503입니다. 운영 GET 응답을 개발 PC에 저장해 쓰고, 저장소에는 커밋하지 마세요(11장).
