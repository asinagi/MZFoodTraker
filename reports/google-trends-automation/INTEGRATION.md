# 통합 설계: Explore 수집 파이프라인 (GT-PIPELINE-1)

작성 2026-12-07 · 대상: 이 저장소의 개발자와 운영자

기존 GCP VM(Docker: app, trend, oracle, caddy), Oracle `MZ_APP`, 기존 trend worker 위에 얹었습니다. 새 서비스, Cloud Run, BigQuery, 유료 API는 쓰지 않습니다.

## 1. 흐름

```
승인된 음식(foods, ACTIVE + 승인 별칭)
  └─ gt_jobs.plan ─────────────── 작업(gt_jobs, job_key로 한 번만)
                                    ├─ 허가된 자동 어댑터 있음 → gt_jobs.run_due → 어댑터 → gt_parsers(위젯 JSON)
                                    └─ 없음(지금)             → WAITING_PROVIDER
관리자 수동 CSV (기존 가져오기: /api/trends-explore/import → GTX_*.json)
  └─ gt_model.from_csv_record ─┐
어댑터 응답 ─ gt_parsers ───────┴─ 공통 배치 모델(gt_model) → validate(품질) → finish(해시·정규화 그룹)
                                      └─ gt_store.load (내용 해시·출처로 중복 제거) → Oracle gt_*
                                           ├─ gt_jobs.fulfil: 같은 조회의 대기 작업을 그 배치로 완료
                                           ├─ gt_jobs.stitch_due: 일별 창 → 추정 시계열(원본과 분리 저장)
                                           └─ gt_jobs.suggest_due: 등록되지 않은 관련 검색어 → 관리자 제안
Oracle gt_* → gt_api(조회 한 건 안에서만 분석) → GET /api/v1/foods/{id}/search-trends → 앱 상세 "Google 트렌드 분석"
             → /api/gt/* → 관리 화면 "Google 트렌드 수집 파이프라인"
```

## 2. 모듈

| 파일 | 역할 |
|---|---|
| `food_trends/gt_model.py` | 공통 배치 모델. 값 상태(OBSERVED·ZERO·BELOW_ONE·NO_DATA), 기간·해상도·진행 중 구간, 정규화 기준, 내용 해시, 품질 판정, CSV 기록 변환 |
| `food_trends/gt_parsers.py` | trendspyg 파서 이식(MIT): multiline·comparedgeo·relatedsearches(검색어·주제) 위젯 JSON → 배치 |
| `food_trends/gt_stitch.py` | gtbf 이음 수식 이식(MIT) + 엄격한 판정: 실패하면 코드만 남기고 점을 만들지 않음 |
| `food_trends/gt_schema.py` | gt_* 테이블 12개와 마이그레이션 기록(추가 전용, 체크섬) |
| `food_trends/gt_store.py` | 적재·중복 제거·철회·읽기, 이음 결과, 어댑터 상태(회로·하루 요청 수), 제안. CLI `--migrate`, `--sync-csv`, `--status` |
| `food_trends/gt_adapters.py` | 어댑터 목록과 요청 직전 관문(정책·스위치·구현·회로·한도·robots.txt), 응답 차단 분류 |
| `food_trends/gt_jobs.py` | 작업 계획·실행·CSV 충족·이음·제안·수집 범위, trend worker의 `explore` 단계 |
| `food_trends/gt_api.py` | 앱 응답: 기간별 장기 추세, 추정치, 관련 검색어·주제와 변화, 연관 음식, 지역, 같은 조회 안 비교 |
| `food_trends/gt_admin_http.py` | 관리 API `/api/gt/*` |
| `static/gt_admin.js` | 관리 화면 패널 |
| `frontend/public/live-menus.js`, `live-insights.js`, `insights.css` | 앱 상세 "Google 트렌드 분석" 탭 4개 |

기존 파일 변경: `api.py`(관리 라우트), `app_api.py`·`app_contract.py`(앱 라우트·계약), `trends_explore_http.py`(가져오기·삭제 때 gt 적재·철회, 실패해도 가져오기는 성공), `trend_worker.py`(`explore` 단계), `source_policy.py`(직접 HTTP·브라우저 경로 BLOCKED_POLICY 항목).

## 3. 저장 구조 (Oracle, 운영 `MZ_APP`과 시험 `MZ_TEST` 분리)

| 테이블 | 키 | 내용 |
|---|---|---|
| `gt_batches` | `batch_id`, 고유 `payload_hash` | 조회 1건: 종류, 검색어, 지역, 카테고리, 검색 유형, 기간(코드·라벨·시작·끝·근거), 해상도, 수집일·시각, 수집 방식·어댑터 버전·스키마 버전, 정규화 기준·그룹, 품질, 출처 정보 |
| `gt_points` | (배치, 검색어 번호, 날짜) | **원본** 상대값, 표시 문자열, 상태, 진행 중 여부 |
| `gt_regions` | (배치, 검색어 번호, 지역 키) | 원본 지역 값 |
| `gt_related` | (배치, 검색어 번호, 구분, 순위) | 원본 관련 검색어·주제, 급등 여부 |
| `gt_batch_subjects` | (배치, 종류, ID, 검색어 번호) | 배치 ↔ 음식(FOOD)·후보 검색어(TERM) |
| `gt_loads` | 고유 (방식, 출처) | 적재 기록: NEW·DUPLICATE, ACTIVE·WITHDRAWN |
| `gt_stitch_runs`, `gt_stitched_points` | 고유 `input_hash` | **보정(추정)** 결과와 실패 사유. 원본 테이블과 분리 |
| `gt_jobs` | 고유 `job_key` | 작업 상태, 제공처, 우선순위, 시도·최대 시도, 다음 시도, 마지막 오류·성공, 임대(lease), 결과 배치 |
| `gt_events` | — | 적재·거절·차단·회로·이음·제안 기록 |
| `gt_adapter_state` | 어댑터 | 회로, 하루 요청 수 |
| `gt_suggestions` | 제안 키 | 관련 검색어 후보 제안과 처리 상태 |

## 4. 중복 제거와 CSV·어댑터 겹침 규칙

- **내용이 같으면 한 배치**: `payload_hash`는 조회 조건(검색어·지역·카테고리·검색 유형·기간·해상도)과 값으로 만듭니다. 수집 방식, 파일 이름, 수집일은 넣지 않습니다. 같은 파일을 다시 올리든 어댑터가 같은 값을 받든 배치는 하나이고, 적재 기록만 DUPLICATE로 늘어납니다.
- **같은 출처를 두 번 적재해도 변화 없음**: (방식, 출처 ID: CSV는 `GTX_…`, 어댑터는 응답 ID)이 이미 있으면 ALREADY_LOADED.
- **철회**: CSV 가져오기를 지우면 그 적재가 WITHDRAWN이 되고, 남은 적재가 없는 배치는 읽지 않습니다. 가져오기 폴더가 통째로 비어 있으면(마운트 누락 등) 아무것도 철회하지 않습니다.
- **값이 다른 겹침**: 같은 조회 조건이라도 수집 시점이 다르면 Google이 다시 표본을 뽑아 값이 조금 다릅니다. 둘 다 별도 배치로 보관하고 서로 섞거나 평균 내지 않습니다. 화면은 기간마다 **가장 최근 수집일** 배치 하나를 쓰고, 수집일이 같으면 방식 우선순위(공식 API 3 > 수동 CSV 2 > 직접 HTTP·trendspyg 1 > 브라우저 0)로 고릅니다.
- **정책이 꺼진 방식은 읽지 않음**: 읽기 함수는 source_policy가 ACTIVE인 방식의 배치만 돌려줍니다(지금은 MANUAL_CSV만).

## 5. 정규화와 비교 규칙

| 정규화 기준 | 뜻 |
|---|---|
| `MAX_POINT_IN_REQUEST_100` | 시계열: 그 조회의 가장 높은 점 = 100 |
| `TOP_REGION_100` | 검색어 1개 지역: 가장 높은 지역 = 100 |
| `SHARE_ACROSS_TERMS_PER_REGION` | 검색어 여러 개 지역: 지역마다 검색어끼리 나눈 비중(합 100) |
| `TOP_RELATIVE_100_RISING_GROWTH_TEXT` | 관련 항목: 인기 = 1위 대비, 급상승 = 증가율 문구 |

`normalization_group = 'GTN_' + payload_hash[:32]`: 한 조회 = 한 척도입니다. 비교(트리맵, 관심도×성장 사분면, 순위 변화)는 한 조회에 함께 넣은 음식끼리만 합니다. 서로 다른 조회의 원본 값은 잇거나 비교하지 않습니다. 여러 조회를 잇는 것은 `gt_stitch`뿐이고, 결과는 "추정치"로 따로 저장해 따로 보여 줍니다.

## 6. 이어 붙이기(장기 일별 추정)

- 창 90일, 겹침 30일(`plan_chunks`), 주간 기준 조회 1건으로 척도를 맞춥니다.
- 판정 기준: 겹침 15일 이상, 둘 다 정수 값 > 0인 날 10일 이상, 이음새 흔들림 ≤ 0.35, 보정에 쓸 온전한 주 4주 이상, 주간 기준과 상관 ≥ 0.3.
- 실패 코드: NO_CHUNKS, CHUNK_GAP, OVERLAP_TOO_SHORT, LOW_OVERLAP_SIGNAL, RATIO_UNSTABLE, NO_REFERENCE, REFERENCE_SHORT, NO_CALIBRATION_WINDOW, REFERENCE_MISMATCH. 실패하면 점을 하나도 만들지 않습니다.
- 처음이나 끝의 창이 전부 0이면(아직 없던 음식) 0으로 두고, 신호가 있는 첫 창부터 잇습니다.
- 입력이 같으면 한 번만 시도합니다(`input_hash`).

## 7. 작업 스케줄러 (`gt_jobs`, trend worker의 `explore` 단계, 기본 꺼짐)

| 작업 | 대상 | 주기(job_key의 갱신 단위) | 우선순위 |
|---|---|---|---|
| NEW_FOOD_BACKFILL | 단독 시계열이 없는 음식: 30일·90일·12개월·5년, 관련 검색어·주제, 지역 | 한 번 | 2 |
| INCREMENTAL | 90일 시계열 | ISO 주마다 | 4 |
| LONG_TERM | 12개월·5년 시계열(+ `GT_LONG_TERM_CHUNKS=true`이면 이음용 90일 창) | 월마다 | 5·6 |
| COMPARISON | 승인 음식을 이름순으로 5개 이하씩 고르게 나눈 그룹을 한 조회로(12개월·5년) | 월마다 | 5 |
| RELATED | 관련 검색어·주제(90일) | 월마다 | 6 |
| REGION | 지역(12개월) | 월마다 | 7 |
| CANDIDATE_CHECK | mz-6b 후보 검색어(TERM), `enqueue()`로만, 하루 `GT_TERM_JOBS_PER_DAY`(20)건 | 한 번 | ≥ 8 |

- 중복 방지: `job_key`(종류·대상·검색어·지역·기간·창·갱신 단위) 고유.
- 동시 실행: `GT_MAX_CONCURRENT`(1), 한 번에 `GT_MAX_JOBS_PER_RUN`(10)건, 임대 10분. 만료된 임대는 다시 대기열로 돌립니다.
- 재시도: 일반 오류는 30분 × 2^시도 뒤 다시 시도하고, `max_attempts`에 닿으면 FAILED.
- **429·CAPTCHA·403·로그인 요구**: 회로를 열고 그 실행을 즉시 멈춥니다. 작업은 대기열로 돌아가지만 관리자가 회로를 닫기 전에는 실행되지 않습니다.
- 마지막 성공: `last_success_at`, `result_batch_id`.
- 실행자는 하나: 음식 단위 Explore 작업은 `gt_jobs`만 만들고 실행합니다. mz-6b의 `tr_jobs`(search_backfill)는 이전 기록으로 남고, 앞으로의 요청은 `gt_jobs.enqueue()`로 넘깁니다.

## 8. mz-6b(유행 판별)와의 인터페이스

| 함수 | 용도 |
|---|---|
| `gt_jobs.enqueue(store, subject_kind, subject_id, names, kinds, priority, reason, now, environ)` | 후보 검색어·신규 음식의 조회 요청. 꺼져 있거나 스키마가 없으면 아무것도 하지 않음 |
| `GtStore.related(since, sections, kinds, methods)` | 관련 검색어·주제 행(급상승 문구 포함). 발견 엔진의 입력 |
| `GtStore.scorer_batches(subject_kind, subject_id, methods)` | 점수 계산용 배치(단독 여부, 검색어별 품질 포함) |

## 9. 화면과 API

- 앱: `GET /api/v1/foods/{food_id}/search-trends` (OpenAPI `getFoodSearchTrends`). 상세 화면 "장기 추세" 안 "Google 트렌드 분석" 탭:
  - 장기 추세: 기간 선택, 영역 차트(이동평균 점선, 정점 표시), 단계, 정점, 최근 변화, 재유행.
  - 연관 검색어: 인기·급상승, 지난 조회 대비 변화, 연관 음식 네트워크.
  - 비교: 같은 조회 안의 최근 관심도 비중(트리맵), 관심도×성장 사분면, 순위 변화.
  - 지역: 지역별 막대.
  - 추정치는 빗금 배경과 점선으로 따로 그립니다. 출처 표시 "Data source: Google Trends"를 붙입니다. 기존 "Google 트렌드 Explore"(파일별 보기)는 그대로 둡니다.
- 관리: `GET /api/gt/status|coverage|jobs|events|suggestions|batches/<id>`, `POST /api/gt/sync|circuit|suggestions/submit|suggestions/dismiss`(관리 토큰). 어댑터·권한 상태, 음식별 수집 범위, 작업 상태, 오류·차단, 적재·중복, 배치 원본 값과 그 배치를 쓴 추정, 관련 검색어 제안.

## 10. 환경 변수

| 변수 | 기본 | 뜻 |
|---|---|---|
| `GT_JOBS_ENABLED` | 꺼짐 | trend worker `explore` 단계. 꺼져 있으면 DB를 읽지도 쓰지도 않음 |
| `GT_JOBS_MINUTES` | 60 | `explore` 단계 간격 |
| `GT_ADAPTER_<이름>` | 꺼짐 | 어댑터별 운영 스위치. 정책이 ACTIVE가 아니면 무시됨 |
| `GT_DAILY_REQUESTS` | 0 | 어댑터별 하루 요청 한도 |
| `GT_MAX_CONCURRENT`, `GT_MAX_JOBS_PER_RUN` | 1, 10 | 동시 실행, 한 번 실행 건수 |
| `GT_PLAN_MAX_NEW`, `GT_TERM_JOBS_PER_DAY`, `GT_LONG_TERM_CHUNKS` | 2000, 20, 꺼짐 | 계획 상한, 후보 검색어 하루 상한, 이음용 창 계획 |

## 11. 배포와 마이그레이션

1. 배포만으로는 아무 일도 일어나지 않습니다. 스키마가 없으면 앱 라우트는 NOT_COLLECTED를 돌려주고, 관리 API는 503(스키마 없음)을 돌려주며, worker 단계는 꺼져 있습니다.
2. 운영 스키마 생성(관리자, 협의 후): `python -m food_trends.gt_store --store oracle-production --migrate` (추가만, 두 번 실행해도 같음).
3. 기존 CSV 적재: `python -m food_trends.gt_store --store oracle-production --sync-csv` 또는 관리 화면 "가져온 CSV 지금 반영". 이후 새 가져오기는 바로 적재됩니다.
4. `GT_JOBS_ENABLED`는 허가된 제공처가 생기기 전에는 켤 이유가 없습니다. 켜더라도 작업은 "제공처 대기"로만 쌓입니다.
