# GT-PIPELINE-1 최종 보고: Google Trends Explore 수집 파이프라인

작성 2026-12-07 · 대상: 프로젝트 소유자와 운영자

## 0. 상태 한눈에

| 구분 | 상태 |
|---|---|
| 구현 | **완료.** 파이프라인 `3b8f691`, 조회일 시간대 수정 `e0e3d7f`, 실데이터 화면 수정 `0108221`. 회귀: `3b8f691`에서 실제 Oracle 포함 1016개 통과, 최종 트리 `0108221`에서 기본 환경 808개 통과(둘 다 실패 0) |
| 운영 배포 | **완료.** `62be7c5` 16:33 UTC(파이프라인), `0108221` 16:56 UTC(화면 수정, mz-6b 배포 `8abb2f0` 뒤). 운영 gt_* 마이그레이션 16:35 UTC, 재실행으로 중복 없음 확인 |
| 실데이터 확보 | **수동 CSV로 일부 확보.** 관리자가 올린 파일 2개(음식 5개를 한 조회에 넣은 지난 12개월 주간 시계열 265점, 지역 80행)를 적재. 음식마다 단독 조회·관련 검색어·일별 자료는 아직 없음. **자동 확보 0건** |
| 자동 수집 활성화 | **비활성.** 허용된 자동 경로가 없음(공식 API 미승인, 나머지 3개 정책상 금지). 스위치 0개, 작업 0건, 외부 요청 0건 |

세부 문서: 오픈소스 분석 [UPSTREAM_ANALYSIS.md](UPSTREAM_ANALYSIS.md), 접근 정책 [COLLECTION_POLICY.md](COLLECTION_POLICY.md), 설계 [INTEGRATION.md](INTEGRATION.md), 시험 [TEST_RESULTS.md](TEST_RESULTS.md).

## 1. 오픈소스 활용 결과

두 저장소는 모두 `git clone`으로 받아 코드를 읽었습니다. **라이브러리로 설치하거나 import한 적은 없습니다.** 내려받은 코드는 실행하지 않았고, 그 코드로 Google에 요청을 보낸 적도 없습니다. 활용한 방법은 순수 함수 몇 개를 우리 저장소에 옮겨 적고(이식) 고친 것뿐입니다. 오픈소스 라이선스는 코드를 쓸 권리일 뿐, Google 데이터에 접근할 권한을 주지 않습니다.

### 1.1 trendspyg

| 항목 | 내용 |
|---|---|
| 저장소·버전·커밋 | github.com/flack0x/trendspyg, 1.9.0, `9f07b2573e7287df85df9202da206569024723e9` |
| 읽고 분석한 소스 | `trendspyg/explore/_parsers.py`(전부), `explore/_http.py`, `explore/_engine.py`, `explore/_cookies.py`, `downloader.py`, `rss_downloader.py`, `normalize.py`, `pyproject.toml`(의존성) |
| 직접 사용한 라이브러리·함수 | **없음.** `pip install`이나 `import trendspyg`를 하지 않았습니다. 서버 이미지의 의존성은 `oracledb`와 `kiwipiepy`뿐입니다(`requirements.txt`). |
| 이식한 코드 | `_parsers.py`의 `_strip_xssi`, `_parse_multiline`(+`_comparison`), `_parse_comparedgeo`(+`_comparison`), `_parse_relatedsearches` → `food_trends/gt_parsers.py`의 `strip_xssi`, `parse_multiline`, `parse_comparedgeo`, `parse_relatedsearches`. 위젯 JSON(시계열·지역·관련 검색어)을 표로 바꾸는 알고리즘입니다. |
| 이식하면서 고친 점 | `hasData=false`를 0이 아닌 `NO_DATA`로 저장, 데이터 없는 지역을 버리지 않음, `"<1"`을 `BELOW_ONE`으로 원문 보관, `isPartial` 보관, 잘못된 값은 조용히 건너뛰지 않고 배치 전체 거절 |
| 새로 만든 부분 | 관련 **주제** 파서(`topics=True`, `topic_mid`·`topic_type`), 공통 배치 모델로 변환, 출처 정보(`provenance.parser = UPSTREAM`) |
| 채택하지 않은 기능과 이유 | HTTP 엔진(`_http.py`, `_engine.py`): 데스크톱 Chrome User-Agent로 위장하고 거절되면 브라우저 엔진으로 넘어감 → 식별 위장·우회. 브라우저 엔진(`downloader.py`, `_cookies.py`): Selenium으로 `AutomationControlled`를 끄고 `navigator.webdriver`를 숨김, robots.txt가 막은 `/trends/explore?` 접근 → 금지. RSS(`rss_downloader.py`): 기존 `google_trends_rss` 수집기와 중복. 출력 형식 변환(`normalize.py`): 우리 공통 모델이 대신함. |
| 라이선스·의존성 | MIT, (c) 2025 AM. `gt_parsers.py` 머리말에 MIT 전문과 커밋, `UPSTREAM` 상수. upstream 의존성(`selenium`, `requests`)은 들이지 않음 |

### 1.2 google-trends-browser-fetch

| 항목 | 내용 |
|---|---|
| 저장소·버전·커밋 | github.com/wan-huiyan/google-trends-browser-fetch, 태그 없음, `e9f4adbf96ceae1529da5fcce832b621df04b099` |
| 읽고 분석한 소스 | `cloud-run-google-trends-scraper/plan_chunks.py`, `stitch_daily.py`(전부), `fetch_playwright.py`, `fetch_related_queries.py`, `create_storage_state.py`, `main.py`, `main_related.py`, `bq_*.py`, `requirements.txt`, `plugins/google-trends-browser-fetch/references/stitching-math.md` |
| 직접 사용한 라이브러리·함수 | **없음.** 이 저장소는 패키지가 아니며 실행하지 않았습니다. upstream이 쓰는 pandas·numpy도 쓰지 않습니다. |
| 이식한 코드 | `plan_chunks.plan_chunks` → `gt_stitch.plan_chunks`(긴 기간을 겹치는 창으로 나눔). `stitch_daily.stitch`의 겹침 구간 비율 중앙값으로 창을 잇는 수식과 `calibrate_to_weekly`의 주간 기준 보정 수식 → `gt_stitch.stitch`. pandas 없이 표준 라이브러리로 다시 썼습니다. |
| 이식하면서 고친 점 | 주간 보정을 ISO 주가 아니라 Google 주 시작일(한국은 일요일) 기준 7일로 맞춤(upstream은 6일 어긋남), 겹침이 없거나 0뿐일 때 비율 1.0으로 이어 붙이던 동작을 실패로 바꿈, `"<1"`을 비율 계산에서 뺌, 평평한 시계열을 50으로 채우던 `renormalize_to_0_100`은 옮기지 않음 |
| 새로 만든 부분 | 판정 기준 5개(겹침 15일·신호 10일·이음새 흔들림 0.35·보정 4주·기준 상관 0.3)와 실패 코드 9개, 실패 시 점을 하나도 만들지 않는 규칙, 같은 입력 재시도 방지(`input_hash`), 결과를 원본과 분리 저장(`gt_stitch_runs`, `gt_stitched_points`). 기준값은 운영 CSV 모양으로 검증(TEST_RESULTS.md 3절) |
| 채택하지 않은 기능과 이유 | Playwright 수집(`fetch_playwright.py`, `fetch_related_queries.py`): robots.txt 금지 경로, 자동화 표식 숨김. 로그인 상태 재사용(`create_storage_state.py`): 인증 우회. 429 뒤 최대 600초 지수 백오프 재시도: 차단 뒤 재시도 금지(우리는 그 자리에서 멈춤). Cloud Run·BigQuery·Cloud Storage(`main*.py`, `bq_*.py`, `project.toml`): 신규 과금 서비스 금지 |
| 라이선스·의존성 | MIT, (c) 2026 Huiyan Wan. `gt_stitch.py` 머리말에 MIT 전문과 커밋, `UPSTREAM` 상수. upstream 의존성(pandas, numpy, playwright, google-cloud-*)은 들이지 않음 |

### 1.3 조사만 한 것과 실제로 활용한 것

| 구분 | trendspyg | google-trends-browser-fetch |
|---|---|---|
| 조사만 함(코드 미사용) | 요청 엔진 전부, RSS, 정규화·내보내기, CLI·MCP 서버 | 수집기 전부(Playwright), 로그인 상태, Cloud Run·BigQuery 적재, 재정규화 |
| 실제 코드 활용(이식) | 위젯 JSON 파서 4개 → `gt_parsers.py` (165줄) | 창 계획 + 비율 중앙값 이음 + 주간 보정 → `gt_stitch.py` (215줄) |
| 라이브러리로 사용 | 없음 | 없음 |

나머지 파이프라인(공통 모델, Oracle 스키마·적재, 중복 제거, 작업 스케줄러, 접근 관문, 분석 API, 관리·사용자 화면)은 모두 새로 만들었습니다.

## 2. 구현된 파이프라인 상세

"시험"의 단위 시험은 `tests/test_gt_pipeline.py`(SQLite, 40개), Oracle 시험은 `tests/test_gt_oracle.py`(MZ_TEST, 잠금 사용)입니다. 전체 회귀는 커밋 `3b8f691`에서 실제 Oracle 포함 1016개 통과, 실패 0입니다.

| 기능 | 구현 | 파일 | 실행 방식 | 시험 |
|---|---|---|---|---|
| Explore 수집 어댑터 | **관문과 수동 CSV만.** 어댑터 5개 등록, 요청 직전 6단계 관문, 차단 응답 분류, 위젯 JSON 파서. 자동 어댑터 4개의 요청 코드는 만들지 않음(3절) | `food_trends/gt_adapters.py`, `gt_parsers.py`, `trends_explore_http.py`(CSV 업로드 → 즉시 적재) | 관리자가 Explore 화면에서 받은 CSV를 관리 화면에 올림. 자동 어댑터는 관문이 거절 | AdapterTest 4(robots.txt 판정, 차단 분류, 스위치를 다 켜도 정책에서 거절, 관문 순서), ParserTest 4 |
| 신규 음식 과거 데이터 조회 작업 | 구현 | `gt_jobs.plan` (`NEW_FOOD_BACKFILL`: 30일·90일·12개월·5년, 관련 검색어·주제, 지역) | 승인 음식마다 한 번 계획 → 제공처가 없으면 `WAITING_PROVIDER` → 같은 조회의 CSV가 오면 `fulfil`이 완료 처리 | JobsTest `test_plan_waits_for_a_provider_and_csv_fulfils`, Oracle 시험 |
| 증분 갱신 | 구현 | `gt_jobs.plan` (`INCREMENTAL`: 90일, ISO 주마다 새 `job_key`) | 위와 같음 | JobsTest |
| 조회 작업 스케줄러 | 구현, **기본 꺼짐** | `gt_jobs.plan/enqueue/run_due/fulfil/stitch_due/suggest_due`, `trend_worker.py`의 `explore` 단계 | trend worker가 `GT_JOBS_MINUTES`(60분)마다 호출. `GT_JOBS_ENABLED`가 없으면 DB를 읽지도 쓰지도 않고 끝남. 임대 10분, 동시 1, 재시도 30분×2^n, 429·CAPTCHA·403·로그인 → 회로 열고 정지 | JobsTest 7(꺼짐이면 무접근, 계획 중복 없음, 429에서 1건 뒤 정지, 재시도, 후보 검색어 enqueue) |
| 장기 시계열 보정 및 통합 | 구현 | `gt_stitch.plan_chunks/stitch`, `gt_jobs.stitch_due`, `gt_stitch_runs`, `gt_stitched_points` | 같은 검색어의 90일 일별 창들 + 주간 기준 조회가 모이면 이음. 실패하면 사유만 저장. 지금은 일별 창을 받을 허가된 경로가 없어 운영에서 추정치가 생기지 않음 | StitchTest 5(참값 대비 WAPE < 0.05, 실패 코드 9개, 앞쪽 0 창), 실험 A·B·C |
| 데이터 정규화 | 구현 | `gt_model.py` (값 상태 4종, 정규화 기준 4종, `normalization_group`) | 적재 때 배치마다 기록. 비교는 한 조회 안에서만 | ModelTest 5 |
| Oracle 적재 | 구현 | `gt_schema.py`(테이블 12개 + `gt_schema_migrations`), `gt_store.migrate/load/sync_csv` | 추가 전용 마이그레이션, 원본(`gt_points` 등)과 추정(`gt_stitched_*`) 분리 | StoreTest 5, Oracle 시험(DDL 두 번, SQLite와 같은 분석 결과), 운영 4절 |
| 중복 방지 | 구현 | 고유 키: `gt_batches.payload_hash`(내용), `gt_loads(acquisition_method, origin_ref)`(출처), `gt_jobs.job_key`, `gt_stitch_runs.input_hash` | 같은 파일 재업로드 = DUPLICATE 기록만, 같은 출처 재적재 = ALREADY_LOADED | StoreTest `test_load_dedups_by_origin_and_by_content`, `test_sync_csv_twice_and_withdraw`, 운영 재실행(4절) |
| 데이터 품질 검증 | 구현 | `gt_model.validate/term_quality` | 거절(`BatchRejected`: 기간·해상도·간격·값 범위), 품질 `OK`·`LOW_VOLUME`·`EMPTY`, 진행 중 구간 분석 제외 | ModelTest, StoreTest |
| 분석 API | 구현 | `gt_api.py`, `app_api.py`·`app_contract.py` (`GET /api/v1/foods/{food_id}/search-trends`, 경로 22개) | 기간별 장기 추세·이동평균·정점·생애주기·재유행, 관련 검색어 변화, 같은 조회 안 비교, 지역 | ApiTest 4, AppRouteTest 2, 계약 시험 |
| 관리자 화면 | 구현 | `static/gt_admin.js`, `gt_admin_http.py` (`/api/gt/*`) | 어댑터·권한, 음식별 수집 범위, 작업, 오류·차단, 적재·중복, 배치 원본 값, 관련 검색어 제안 → 후보 검토 대기열 | AdminRoutesTest 4, jsdom 점검("연결됨" 0개) |
| 사용자 시각화 화면 | 구현 | `frontend/public/live-menus.js`, `live-insights.js`, `insights.css` | 상세 화면 "Google 트렌드 분석" 탭 4개(장기 추세·연관 검색어·비교·지역), 추정치 빗금·점선, 출처 표시 | `data-core.test.cjs` 42, `live-dom.cjs`, 390·1280px 화면 확인, 운영 데이터 점검(5절) |

## 3. 자동 수집 상태

**지금 접근이 허용된 자동 수집 경로는 없습니다.** 허용된 경로는 관리자가 브라우저로 Explore 화면에서 파일을 내려받아 올리는 수동 CSV뿐입니다. 권한이 확보되기 전까지 아래 금지 경로는 켜지 않습니다.

### 3.1 경로별 상태와 이유

| 경로 | 정책 상태(`source_policy`) | 요청 코드 | 이유 |
|---|---|---|---|
| 관리자 수동 CSV (`trends_explore_manual`) | ACTIVE | 해당 없음(사람이 내려받음) | Google Trends 공식 화면의 내보내기 파일. 자동 접근이 아님 |
| 공식 Trends API 알파 (`trends_api_official`) | NOT_CONFIGURED | 없음 | 알파 테스터 승인, API 키, 공개된 요청 규격이 없음. 소유자 신청 필요 |
| trendspyg HTTP 엔진 (`trends_explore_trendspyg`) | BLOCKED_POLICY | 없음 | 데스크톱 Chrome User-Agent로 식별을 위장하고, 거절되면 브라우저 엔진으로 넘어감 |
| `/trends/api/*` 직접 호출 (`trends_explore_direct_http`) | BLOCKED_POLICY | 없음 | robots.txt에는 적혀 있지 않지만 공개 문서가 없는 화면용 내부 엔드포인트이고, 같은 데이터의 공식 API가 따로 있음. 허용 여부가 불명확하므로 요청하지 않음 |
| Explore 화면 브라우저 자동화 (`trends_explore_browser`) | BLOCKED_POLICY | 없음 | robots.txt `Disallow: /explore?`, `/trends/explore?`. Google 약관이 robots.txt를 어기는 자동 접근을 금지 |
| (참고) 기존 급상승 RSS (`google_trends_rss`) | ACTIVE | 기존 수집기 | Explore와 별개인 공개 RSS. 이번 작업에서 바꾸지 않음 |

정책 상태는 코드(검토된 변경)로만 바뀝니다. 환경 변수로 BLOCKED_POLICY나 NOT_CONFIGURED 경로를 켤 수 없습니다.

### 3.2 운영 검증 (2026-12-07 16:33~16:40 UTC, 배포 `62be7c5`)

| 항목 | 기본값 | 운영에서 확인한 값 |
|---|---|---|
| `GT_JOBS_ENABLED` | 꺼짐 | app·trend 컨테이너 환경에 `GT_JOBS_ENABLED`, `GT_ADAPTER_*`, `GT_DAILY_REQUESTS` 0개(배포 전후 모두). 일회용 컨테이너의 `GT_` 변수 이름 목록도 비어 있음 |
| `GT_DAILY_REQUESTS` | 0 (요청 없음) | 설정 없음 → 0 |
| `GT_ADAPTER_<이름>` | 꺼짐 | 자동 어댑터 4개 모두 `switch_on: false` |
| 스케줄러 등록 | trend worker `explore` 단계, 60분마다 | **등록됨.** 새 worker(16:33:01 시작)의 단계 목록에 `explore`가 있고, 16:35:22에 실행돼 결과 `{"enabled": false}`, 오류 0. 꺼져 있으면 DB를 읽지도 쓰지도 않음 |
| 작업 대기열 | — | `gt_jobs` 0행 |
| 관문 | — | 자동 어댑터 중 통과 0개(`usable_automated: []`). 거절 사유: 공식 API `POLICY_NOT_CONFIGURED`, 나머지 3개 `POLICY_BLOCKED_POLICY`. 관리 API `/api/gt/status`에서도 "연결됨" 0개 |
| 실제 외부 호출 | — | **없음.** `gt_adapter_state` 0행(요청이 한 번도 기록되지 않음), `gt_events`는 CSV 적재 2건뿐(어댑터·회로 기록 0), trend 로그 2시간 동안 Explore 요청 언급 0줄. `food_trends/gt_*.py`가 import하는 모듈은 표준 라이브러리뿐이고 네트워크 모듈이 없음(코드를 파싱해 확인, `urllib.parse`는 주소 조립용). worker의 `explore` 단계는 요청 함수 없이 실행기를 부름 |

### 3.3 자동 수집 기능 구현과 실제 자동 확보의 구분

| 구분 | 상태 |
|---|---|
| 자동 수집 **기능**(작업 계획·대기열, 요청 직전 관문, 실행 루프, 429·CAPTCHA·403·로그인 시 정지와 회로, 재시도, CSV로 작업 충족) | 구현, 시험 통과(가짜 요청 함수로 시험) |
| Google에 요청을 보내는 **어댑터 코드** | 4개 모두 만들지 않음(정책상 금지 3개, 미승인 1개) |
| **실제 자동 확보** | 0건. 운영 gt_* 데이터는 전부 관리자 수동 CSV 2개에서 왔음 |

## 4. 운영 마이그레이션 결과

`gt_report.py`(일회용 앱 컨테이너, 운영 승인 파일)로 2026-12-07 16:35:23 UTC에 1회 실행하고, 16:35:51 UTC에 새 프로세스로 다시 실행했습니다. 각 실행은 마이그레이션 전후 스냅숏(모든 테이블의 행 수와 열·인덱스·제약 요약), CSV 폴더 상태, 적재 결과, 음식별 범위, 관문 상태를 기록합니다. 결과 파일은 운영 서버 `/srv/mzfoodtraker/audit/gt-migrate-20261207T163523Z/`와 `…T163551Z/`에 있습니다. 같은 스크립트를 먼저 MZ_TEST에서 세 번 돌려 확인했습니다.

### 4.1 생성된 테이블과 열 (스키마 v1, 객체 24개: 테이블 13 + 인덱스)

| 테이블 | 열 |
|---|---|
| `gt_batches` (33) | batch_id, payload_hash, kind, provider, acquisition_method, adapter_version, source_schema_version, keywords_json, keyword_group, term_foods_json, food_ids_json, geo, category, search_property, period_code, period_label, period_start, period_end, period_basis, resolution, collected_on, collected_at, normalization, normalization_group, quality_state, quality_json, is_empty, row_count, provenance_json, origin_ref, status, loaded_at, updated_at |
| `gt_points` (8) | batch_id, term_no, obs_date, obs_end, relative_value, value_text, value_state, is_partial |
| `gt_regions` (7) | batch_id, term_no, region_key, region_name, relative_value, value_text, value_state |
| `gt_related` (11) | batch_id, term_no, section, rank_no, label, label_key, topic_mid, topic_type, relative_value, value_text, breakout |
| `gt_batch_subjects` (4) | batch_id, subject_kind, subject_id, term_no |
| `gt_loads` (10) | load_id, batch_id, payload_hash, acquisition_method, origin_ref, outcome, status, loaded_at, withdrawn_at, details_json |
| `gt_stitch_runs` (14) | stitch_id, input_hash, food_id, keyword, geo, period_start, period_end, method, status, failure_reason, chunk_batch_ids_json, reference_batch_id, metrics_json, created_at |
| `gt_stitched_points` (5) | stitch_id, obs_date, estimated_value, value_state, windows |
| `gt_jobs` (27) | job_id, job_key, job_type, kind, subject_kind, subject_id, food_ids_json, keywords_json, geo, period_code, window_start, window_end, params_json, status, provider, priority, attempts, max_attempts, next_attempt_at, last_error, lease_owner, lease_until, last_success_at, result_batch_id, created_at, updated_at, finished_at |
| `gt_events` (7) | event_id, occurred_at, scope, subject, action, adapter, detail_json |
| `gt_adapter_state` (9) | adapter, circuit, opened_at, reason, last_request_at, request_day, requests_today, updated_at, updated_by |
| `gt_suggestions` (14) | suggestion_key, label, source_keyword, source_food_id, section, first_batch_id, last_batch_id, times_seen, first_seen_on, last_seen_on, status, candidate_ref, updated_at, updated_by |
| `gt_schema_migrations` (3) | version, checksum, applied_at |

### 4.2 적재 결과

| 항목 | 값 |
|---|---|
| 기존 CSV 가져오기 파일 (`/data/google_trends/explore/GTX_*.json`) | **2개** (33,301바이트, 깨진 파일 0). 둘 다 12-07에 관리자가 올린 같은 조회(음식 5개를 한 조회에 넣은 지난 12개월)의 시계열·지역 파일 |
| 적재 성공 파일 | **2개** (NEW 2, DUPLICATE 0, 거절 0) |
| 적재 레코드 | `gt_batches` 2, `gt_points` 265 (53주 × 검색어 5), `gt_regions` 80 (16개 지역 × 5), `gt_batch_subjects` 10, `gt_loads` 2, `gt_events` 2. `gt_related`·`gt_stitch_*`·`gt_jobs`·`gt_adapter_state`·`gt_suggestions` 0 |
| 중복·오류 | 중복 0, 거절 0, 깨진 파일 0 |
| 품질 | 시계열 배치 `LOW_VOLUME`: 약과·탕후루·피자설기는 그 조회에서 최고값이 6·4·5라 바닥 근처에 그려짐. 두쫀쿠(100)·버터떡(30)은 OK. 지역 배치 OK |

### 4.3 음식별 확보 범위 (ACTIVE 음식 5개)

| 음식 | 시계열 | 지역 | 이 음식만 넣은 조회·관련 검색어·일별·5년 |
|---|---|---|---|
| 두쫀쿠 (검색어 "두쫀쿠 + 두바이쫀득쿠키") | 주간 53점, 2025-12-07 ~ 2026-12-13(마지막 주는 진행 중이라 분석 제외), 5개 음식 한 조회 | 16개 지역, 2025-12-07 ~ 2026-12-07, 같은 조회 | 없음 |
| 버터떡 | 같음 | 같음 | 없음 |
| 약과 | 같음(저검색량) | 같음 | 없음 |
| 탕후루 | 같음(저검색량) | 같음 | 없음 |
| 피자설기 | 같음(저검색량) | 같음 | 없음 |

- 데이터가 전혀 없는 음식: 0개. 다만 5개 모두 **이 음식만 넣은 조회가 없어** 장기 추세 탭이 비어 있고, 관련 검색어 조회도 없습니다. 지금 볼 수 있는 것은 같은 조회 안 비교와 지역입니다.
- 서로 다른 조회를 잇거나 비교하지 않으므로, 이 데이터로 음식 간 비교는 이 한 조회 안에서만 합니다.

### 4.4 기존 데이터 보존과 재실행

| 확인 | 1회차 (16:35:23) | 2회차 재실행 (16:35:51) |
|---|---|---|
| 마이그레이션 | 객체 24개 생성, v1 적용 | 생성 0, 적용 없음 |
| CSV 적재 | NEW 2 | NEW 0, ALREADY_LOADED 2 |
| 같은 실행 안 즉시 재적재 | ALREADY_LOADED 2, gt 행 수 변화 0 | 같음 |
| gt 행 수 | 위 4.2 | 1회차 뒤와 같음(`gt_events`도 늘지 않음) |
| gt 이외 테이블 | 81개 → 81개, 삭제·추가 0, 열·인덱스·제약 변경 0 | 같음 |
| gt 이외 행 수 | 558,306 → 558,306 | 558,306 → 558,306 (16:35:25 ~ 16:35:54 사이 변화 없음) |

재실행해도 중복 적재가 생기지 않습니다. 같은 파일은 출처 키(`gt_loads`의 방식·GTX ID)로, 내용이 같은 다른 파일은 내용 해시(`gt_batches.payload_hash`)로 막힙니다.

## 5. 최종 배포와 인계

### 5.1 배포 순서 (다른 세션과 합의한 순서 그대로)

| 시각 (UTC, 12-07) | 내용 |
|---|---|
| 15:36 | mz-16의 식품안전나라 자동 실행(두쫀쿠 첫 두 이름 동기화). 14:50~16:30에는 앱을 재시작하지 않기로 합의 |
| 15:40 | 두쫀쿠 두 이름 중복 확인(읽기 전용): 연결 108 = 서로 다른 품목보고번호 108, 중복 0([../data-expansion-2026-12-07/FOLLOWUP.md](../data-expansion-2026-12-07/FOLLOWUP.md) 4장) |
| 16:33 | 이 작업 배포 `62be7c5`(= `e0e3d7f` + mz-16 문서 커밋). `update.sh` healthy, 되돌리기 대상 `a5bc4ea` |
| 16:35 | 운영 gt_* 마이그레이션과 CSV 적재, 재실행(4절) |
| 16:42 | mz-6b 배포 `8abb2f0`(유행 판별: gt 시계열 읽기 어댑터 포함, gt_* 쓰기 없음) |
| 16:56 | 화면 수정 배포 `0108221`(= `8abb2f0` + 화면 수정, mz-6b의 어휘 적재가 끝난 뒤). `update.sh` healthy, 되돌리기 대상 `8abb2f0`. 배포 뒤 `browser-check real` 44/44, `responsive-check real` 26/26, 새 화면 음식 5개 모두 "비교" 탭으로 열림·오류 0 |

main은 매번 빨리 감기만 썼고, 다른 세션이 배포한 SHA 위에 다시 얹어 배포했습니다.

### 5.2 운영 검증 요약

| 검사 | 결과 |
|---|---|
| 앱 경로 `GET /api/v1/foods/{id}/search-trends` | 마이그레이션 전 200 `NOT_COLLECTED`, 뒤 음식 5개 모두 200 `AVAILABLE`(비교 1, 지역 1) |
| 관리 API `/api/gt/status` | 마이그레이션 전 스키마 없음 표시, 어댑터 5개 중 연결됨 0 |
| 수집 루프 | 재시작 뒤 running, 출처 차단 0 |
| 화면 | `browser-check real` 44/44, `responsive-check real` 26/26, 새 화면 음식 5개 × 2폭 오류 0 |
| 두쫀쿠 두 이름 중복 | 중복 0(위 5.1) |

### 5.3 인계와 남은 일

- mz-6b(유행 판별): `GtStore.scorer_batches`로 gt 시계열을 읽는 어댑터를 `trend_scoring`에 넣어 배포했습니다. 규칙은 한 배치 안에서만 성장 계산, 최신 배치 하나, 진행 중 구간 제외, `"<1"`=0.5, 추정치 미사용, gt가 준비되면 CSV 폴더 대신 gt 하나만 읽기입니다. 후보 검색어 조회 요청은 `gt_jobs.enqueue()`로 넘기며, 지금은 꺼져 있어 아무 일도 하지 않습니다.
- 운영자: 음식마다 "이 음식만" 조회(지난 90일·12개월)와 관련 검색어 파일을 Explore 화면에서 내려받아 관리 화면에 올리면 장기 추세·연관 검색어 탭이 채워집니다. 조회 계획과 내려받기 도우미(`deploy/vm/trends_explore_guide.py`)가 이미 있습니다.
- 자동 수집을 켜려면 먼저 아래 소유자 신청이 승인되어야 하고, 그 뒤 요청 구현과 정책 변경을 별도 검토로 진행합니다.
- 2026-12-08 최종 인계: 화면(UI/UX·시각화)은 별도 담당자가 맡습니다. 분석 API·데이터 인계서와 미완료 사항의 재개 절차(파일, 함수, 활성 조건, 환경변수)는 [HANDOVER_FRONTEND.md](../data-expansion-2026-12-07/HANDOVER_FRONTEND.md) 13장에 있습니다. 공식 API 승인 전에는 인프라를 더 개발하지 않습니다.

## 소유자가 할 일

1. Google Trends API 알파 테스터 신청: `https://developers.google.com/search/apis/trends`. **2026-12-08 기준 신청 완료, 승인 대기.** 승인되면 키를 서버 `app.env`에만 넣고, 이용 조건과 한도를 알려 주세요. 그 뒤 요청 구현과 정책 변경을 별도로 검토합니다. 자세한 내용은 [COLLECTION_POLICY.md](COLLECTION_POLICY.md) 5절에 있습니다.
