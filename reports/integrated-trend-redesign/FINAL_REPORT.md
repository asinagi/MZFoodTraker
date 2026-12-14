# 최종 완료 보고 — 유행 판정 trend-v2.0 · 공개 목록 · 프론트엔드 연동 (2026-12-14/15)

- **운영 실행 코드**: `160e385`(원격 `main`과 같음).
- **운영 주소**: https://34-64-236-178.sslip.io (GCP VM `mzfoodtraker`).
- **작업 전 기준**: `e81a212`(코드는 `f603f82`).
- **상세 근거 문서**(같은 폴더):
  - BASELINE.md: 작업 전 감사
  - ALGORITHM.md: 산식과 설정
  - API_CONTRACT.md: API 명세
  - EVALUATION.md: 실데이터 비교
  - TEST_REPORT.md: 테스트
  - DEPLOYMENT.md: 배포
- **화면 설계·감사**: `reports/frontend-redesign/`

**종합 판정: PARTIAL**

| 완료 | 미완 |
|---|---|
| 코드 구현 | 실데이터 탐지 성능: 관측 13일, 라벨 없음, 급상승 사례 0건 |
| 테스트 | 자동 정식 편입 활성화: SHADOW 유지 |
| 운영 배포와 실행 확인 | 휴면·재편입의 운영 실관측 |

미완 세 가지는 시간 경과나 외부 결정이 필요한 항목이다. 기능별 판정은 부록 A에 있다.

---

## 1. 백엔드 변경사항 및 구현 기능

| 기능 | 내용 | 위치 |
|---|---|---|
| 일별 관측 계약 | 승인 음식마다 자기 검색(Instagram 해시태그)이 읽은 게시물을 게시 시각(KST 하루)으로 한 번씩만 센다. 하루를 다 읽은 날만 COMPLETE, 일부만 읽은 날은 LIMITED(하한값), 못 읽은 날은 NOT_OBSERVED(null, 0과 다름). 끝나지 않은 오늘과 끝난 뒤 6시간이 안 된 날은 평가하지 않는다 | `food_trends/trend_v2.py` `protocol_days`, `load_observations` |
| 점수 6개와 종합 2개 | P 인기도(고정 척도, 7일 1,000건 = 100), G 성장(최근 3일 대 그 앞 3일), A 가속, B 확산(채널·매체 수), R 최신성, S 지속. 탐지 D = .10P+.40G+.20A+.15B+.10R+.05S(성장·가속 60%), 추적 T = .40P+.15G+.05A+.10B+.10R+.20S. 구성요소가 하나라도 없으면 D·T는 null | `trend_v2.py` `popularity`~`combine`, `evaluate_day` |
| 공개 판정 | 지금 뜨는 음식(RISING): 그 앞 3일 3건↑, 최근 3일 10건↑, +25%↑, 3일 중 2일↑, D ≥ 75, 승인 음식. 유행이 지속되는 음식(SUSTAINED): P ≥ 60·7일 20건↑이 3일 연속이면 진입, P ≥ 40·7일 10건↑이면 유지 | `trend_v2.py` `rising_gate`, `advance` |
| 생애주기 | ACTIVE / COOLING / DORMANT. 이력 현상: P<30 3일 → COOLING, P≥30 3일 → ACTIVE, P<20·7일 10건 미만 14일 → DORMANT, 다시 늘면 같은 FOOD_ID로 새 에피소드. 관측 없는 날은 연속일을 끊는다(수집 장애로 퇴출되지 않음) | `trend_v2.py` `advance` |
| 검색 주기 연동 | COOLING 6시간, DORMANT 168시간마다 검색한다(고정 슬롯). 늘리기만 하고, 읽기 실패나 v2 미적용이면 원래 주기를 쓴다 | `food_trends/oracle_execution.py` `_cadence`, `trend_v2.food_cadence` |
| 워커 단계 | trend 워커에 `v2` 단계를 추가했다(매시). 승인 음식의 확정된 날을 한 번씩만 평가하고 하루씩 한 트랜잭션으로 저장한다. 재시작하면 이어서 하고, 이미 평가한 날은 건너뛴다. 처음에는 45일을 소급한다. 관측 읽기 오류는 단계 실패로 기록하고 아무것도 쓰지 않는다 | `food_trends/trend_worker.py` `step_v2`, `trend_v2.TrendV2.run` |
| 공개 목록 스냅숏 | 두 목록(서로 겹치지 않음, 최대 10, 채우지 않음)을 한 스냅숏으로 저장한다. 내용이 같으면 새로 쓰지 않는다. 이전 스냅숏 대비 순위 변화를 기록한다 | `trend_v2.TrendV2.snapshot`, `build_lists` |
| 설정 | `v2`, `v2_lifecycle`, `v2_detection_weights`, `v2_tracking_weights` 4종. 서버 검증(가중치 합 1, 범위, 이력 현상 순서)을 통과해야 저장된다. 바뀔 때마다 revision과 이벤트(전·후 값)를 남기고 되돌릴 수 있다. 평가한 날마다 그때 쓴 설정 revision·hash를 기록한다 | `food_trends/trend_settings.py`, `trend_admin.rollback_setting`, `trend_v2.settings_trace` |
| 공개 API | `GET /api/v1/trends/top` 신설, `/foods/{id}/trend`에 `v2` 블록(최근 90일) 추가. 후보 상세 경로 삭제, 후보 목록 유형 거부 | `food_trends/app_api.py`, `food_trends/trend_public.py` |
| 관리자 API·화면 | v2 요약, 음식별 평가 이력, 후보 목록·상세(공개 API에서 옮김), 설정 저장·되돌리기, 수동 생애주기 변경(revision 충돌 409) | `food_trends/trend_admin.py`, `trend_http.py`, `static/trend_v2_admin.js`, `static/index.html` |

바꾸지 않은 것:

- 후보 발견·의미 정제·LLM 판정·임시 추적 파이프라인.
- 자동 승인 SHADOW 가드.
- 수집 예산, 식품안전나라 수집.
- 인증, 게이트웨이 구조, 배포 스크립트.

## 2. 프론트엔드 변경사항 및 구현 기능

| 화면 | 내용 | 위치 |
|---|---|---|
| 홈 "유행 음식" 탭 | `/trends/top`의 두 목록만 보여 준다. 기본 5행, "더 보기"로 10행. 행 내용: 순위, 이름, 순위 변화, 7일 게시물, 3일 증감, 7일 스파크라인(결측은 끊김). 빈 목록·판정 불가·오류 상태를 구분하고, 기준일과 갱신 시각을 표시한다. "데이터 안내"는 홈 위 `<dialog>`로 열린다 | `frontend/public/live-menus.js` `loadTop`, `renderTopList`, `topRow`, `openTopInfo` |
| 후보 공개 제거 | "신규·추적 후보" 탭, 후보 상세, 후보 차트를 지웠다. 옛 주소 `#/menus/TERM_…`는 요청 없이 홈으로 보내고 안내 문구를 띄운다 | `live-menus.js` `CANDIDATE_ID`, `leaveCandidate` |
| 상세 대표 영역 | v2 판정 배지, 7일 게시물 수, 3일 증감. 차트는 게시물 수·인기도·상승 점수 중 하나를 7/30/90일로 고르고, 결측일은 끊긴 선으로 그린다. 키보드 화살표로 날짜를 읽고 날짜별 값 표를 둔다. 아래에 v2 생애주기("관심이 이어지는 중" 등)와 언론 링크가 있다. 옛 점수 타일과 옛 생애주기는 공개 화면에서 뺐다 | `live-menus.js` `loadTrend`, `renderHero`, `heroChart` |
| 상세 상단 | "최근 업데이트 <이 음식의 마지막 관측 시각>". 시각이 없으면 표시하지 않는다 | `live-menus.js` 상세 로드(`160e385`) |
| 디자인 토큰·스타일 | 밝은 라임 글자(대비 2.2:1)를 진한 녹색 #3D5635로 바꿨다. v2 구성요소 스타일과 감사 수정(차트 라벨 12px, 44px 터치 영역, 긴 이름 줄바꿈, 점선 중앙값)을 넣었다 | `frontend/public/trend-v2.css`(신규), `index.html` 토큰 |
| 문구 | FE v2 카피 사전: "월별 등록 건수", "서비스에 등록", "제품 자료로 비교하기", "상승 점수", "언론 관심" 등. 5xx 오류는 "서버에 연결하지 못했어요…"로 표시한다 | `live-menus.js`, `app.js`, `mobile-app.js`, `integration.js`, `data-core.js` |
| 프록시 허용 목록 | `trends/top`을 허용하고 후보 경로는 거부한다(브라우저·서버 양쪽) | `frontend/serve.py` `API_PATH`, `data-core.js` `validEndpoint` |

## 3. 백엔드 API 명세 및 응답 예시

전체 명세는 API_CONTRACT.md에 있고, OpenAPI 문서는 `docs/app-api/openapi.yaml`·`openapi.json`(코드에서 생성)이다.

### 공개 API (인증 없음)

| 메서드·경로 | 상태 | 응답 요지 |
|---|---|---|
| `GET /api/v1/trends/top?limit=1..10` | **신규** | 스냅숏 하나에서 나온 `rising`, `sustained`. 각 목록은 `status`(OK·EMPTY·INSUFFICIENT_DATA), `ranked_by`, `basis`, `items[]`를 갖는다. 항목: `rank`, `previous_rank`, `rank_change`, `movement`(NEW·UP·DOWN·SAME), `food_id`, `name`, `public_status`, `lifecycle`, `components`{P,G,A,B,R,S,D,T}, `posts_7d`, `posts_7d_estimated`, `recent_72h`, `previous_72h`, `growth_rate`, `sparkline[7]`{date,value,state}. 공통: `policy_version`, `snapshot_id`, `calculated_at`, `as_of_date`, `previous_as_of_date`, `foods_evaluated`, `notes[]` |
| `GET /api/v1/foods/{food_id}/trend` | 필드 추가 | 기존 응답 + `v2`: `policy_version`, `state`(EVALUATED·NOT_EVALUATED), `as_of_date`, `components`, `missing`, `public_status`, `lifecycle`, `lifecycle_since`, `sustained`, `episode_no`, `posts_7d`, `recent_72h`, `previous_72h`, `growth_rate`, `days[]`(최근 90일: `date`, `state`, `posts`, `popularity`, `detection`, `tracking`, `public_status`) |
| `GET /api/v1/trends/lists?type=` | deprecated | 승인 음식 유형 6종만(`popular`, `rising`, `trend`, `sustained`, `resurgent`, `market`). 후보 유형은 400 |
| `GET /api/v1/trends/candidates/{id}` | **삭제** | 404 `ROUTE_NOT_FOUND` |

운영 응답 예시(`/trends/top`, 2026-12-14 18:17Z, 첫 항목만):

```json
{"meta": {"api_version": "1.0.0", "data_mode": "database", "observation_origin": "live_api", "generated_at": "2026-12-14T18:17:50Z", "timezone": "Asia/Seoul"},
 "data": {"policy_version": "trend-v2.0", "snapshot_id": "TRTOP_3f65c5980ad947bcacf56bfc5f707e31", "calculated_at": "2026-12-14T17:42:37Z",
  "as_of_date": "2026-12-13", "previous_as_of_date": null, "foods_evaluated": 5,
  "rising": {"status": "EMPTY", "ranked_by": "detection", "items": []},
  "sustained": {"status": "OK", "ranked_by": "popularity", "items": [
   {"rank": 1, "previous_rank": null, "rank_change": null, "movement": "NEW", "food_id": "FOOD_3007c29a43654e0fb9571c2a2c8c1c86", "name": "두쫀쿠",
    "public_status": "SUSTAINED", "lifecycle": "ACTIVE",
    "components": {"popularity": 86.4, "growth": 49.2, "acceleration": 42.7, "diffusion": 33.0, "recency": 98.6, "sustain": 100.0, "detection": 56.7, "tracking": 77.2},
    "posts_7d": 390.0, "posts_7d_estimated": false, "recent_72h": 170, "previous_72h": 172, "growth_rate": -0.0,
    "sparkline": [{"date": "2026-12-07", "value": 48, "state": "COMPLETE"}, "… 52, 58, 62, 61, 54 …", {"date": "2026-12-13", "value": 55, "state": "COMPLETE"}]}]}}}
```

7일 합은 48+52+58+62+61+54+55 = 390이다. 이 값을 DB 원천(`COUNT(DISTINCT)`)과 대조한 결과는 §5-3에 있다.

### 관리자 API (게이트웨이 `/admin/` Basic 인증 뒤, POST는 관리 화면 토큰과 같은 출처 필요)

| 메서드·경로 | 내용 |
|---|---|
| `GET /api/trend-admin/v2` | 정책 버전, v2 설정 4종과 이력, 음식별 상태·점수·관문·결측, 최신 스냅숏, 최근 전이 100건, 활성 후보 임시 추적 |
| `GET /api/trend-admin/v2/foods/{food_id}` | 날짜별 평가 전체, 에피소드, 이벤트 |
| `GET /api/trend-admin/candidate-lists?type=&limit=` | 후보 목록 5종(공개 API에서 옮김). limit가 숫자가 아니면 400 |
| `GET /api/trend-admin/candidate/{term_id}` | 후보 상세 |
| `POST /api/trend-admin/setting` · `setting_rollback` | 설정 저장(검증 실패 시 400, 저장 안 함) · 이력에서 되돌리기 |
| `POST /api/trend-admin/v2_lifecycle` | 수동 ACTIVE·COOLING·DORMANT(`expected_revision` 불일치 409) |

운영에서 확인한 응답 코드(2026-12-14 18:10Z):

| 요청 | 결과 |
|---|---|
| 비로그인 `/admin/` | 401 |
| 공개 쪽 `/api/trend-admin/*` | 404 |
| 인증 POST, Origin 없음 | 403 |
| 인증 POST, 토큰 없음 | 401 |
| 잘못된 가중치(합 0.9) | 400 "가중치 합은 1이어야 합니다". 이력 0건, 저장값 그대로 |

## 4. 프론트엔드와 백엔드 간 연동 사항

| 화면 동작 | 호출 | 쓰는 필드 | 실패·빈 상태 |
|---|---|---|---|
| 홈 두 목록 | `GET /api/v1/trends/top` (`loadTop`) | `rising`·`sustained`의 `status`·`items[]`(`rank`, `movement`, `rank_change`, `name`, `food_id`, `posts_7d`, `posts_7d_estimated`, `growth_rate`, `sparkline`), `as_of_date`, `calculated_at` | EMPTY → "지금은 기준을 넘게 늘어난 음식이 없어요."(지속 목록은 "지속 조건을 채운 음식이 없어요."). INSUFFICIENT_DATA → "…판단할 관측이 아직 부족해요.". 503 → "이 데이터 모드에서는 유행 목록을 제공하지 않아요". 그 밖의 오류 → 재시도 버튼 |
| 목록 행 클릭 | 해시 `#/menus/{food_id}` → 상세 | `food_id` | |
| 상세 대표 영역 | `GET /api/v1/foods/{id}/trend` (`loadTrend`) | `v2.public_status`, `posts_7d`, `growth_rate`, `as_of_date`, `days[]`(`date`, `state`, `posts`, `popularity`, `detection`), `lifecycle`, `lifecycle_since`, `episode_no`, `press_links` | `v2.state`가 EVALUATED가 아니거나 `days`가 없으면 "유행 추이는 하루 전체 관측이 쌓이면 보여드려요.". 오류는 대표 영역에 한 번만 표시 |
| 상세 상단 갱신 시각 | `GET /api/v1/foods/{id}` | `freshness.last_observed_at`, `meta.data_mode`·`observation_origin` | 시각 없으면 숨김 |
| 후보 주소 | 호출 없음 | | 홈으로 이동 + 안내 |
| 프록시 | 브라우저 `data-core.js validEndpoint`와 서버 `frontend/serve.py API_PATH`(운영 게이트웨이 `deploy/app/gateway.py`가 이 파일을 그대로 씀)가 같은 허용 목록을 쓴다 | | 목록 밖 경로는 요청 전에 거부 |

목록과 상세는 같은 `tr_food_days` 평가를 읽는다. 그래서 목록의 숫자와 상세의 숫자가 같다.

## 5. DB 스키마 및 데이터 처리 변경사항

### 5-1. 스키마 (trend 스키마 v2 → v3, 추가만 함)

| 테이블 | 키 | 주요 열 | 용도 |
|---|---|---|---|
| `tr_food_days` | (`food_id`, `day_key`, `policy_version`) | `day_state`(COMPLETE·LIMITED·NOT_OBSERVED), `posts`, `posts_7d`, `popularity`~`sustain`, `detection`, `tracking`, `rising`(0/1), `lifecycle`, `public_status`, `episode_no`, `components_json`(구성요소 근거·관문·결측·설정 revision/hash), `evaluated_at` | 음식 × 확정일 평가 한 줄. CHECK 제약으로 상태값과 `posts ≥ 0`을 보장 |
| `tr_food_state` | `food_id` | `food_name`, `verification`, `lifecycle`, `lifecycle_since`, `public_status`, `sustained`, `episode_no`, `last_day_key`, `cadence_seconds`, `state_json`(연속일), `revision` | 음식별 현재 상태와 검색 주기 |
| `tr_food_episodes` | `episode_id`, UNIQUE(`food_id`, `episode_no`) | `started_day`, `ended_day`, `start_reason`(FIRST_EVALUATION·REENTRY), `end_reason` | 유행 에피소드(휴면 후 재편입은 새 번호) |
| `tr_top_snapshots` | `snapshot_id` | `snapshot_key`(내용 hash), `as_of_day`, `calculated_at`, `policy_version`, `payload_json` | 공개 두 목록 |

- 날짜 키는 KST 날짜 문자열 `YYYY-MM-DD`다. Oracle은 시간대 있는 타임스탬프를 키로 쓸 수 없다(ORA-02329).
- 기존 테이블의 구조와 데이터는 바꾸지 않았다.
- 마이그레이션은 trend 워커 시작 때 자동으로 적용된다. 운영 적용은 2026-12-14 17:33Z.

### 5-2. 데이터 처리

- **읽기**: 핵심 관측 원장(`ingest_runs`, `run_items`, `source_items`, `food_mentions`, `metric_observations`). 읽기만 한다.
- **쓰기**:
  - trend 스키마의 위 4개 테이블.
  - `tr_settings`: 설정 revision.
  - `tr_events`: `V2_LIFECYCLE`, `V2_PUBLIC`, `V2_SUSTAINED`, `V2_EPISODE`, `V2_LIFECYCLE_MANUAL`, `SETTING_CHANGED`. 처리자, 사유, 전·후 상태, 날짜, 정책 버전을 함께 남긴다.
- **멱등성**: 한 날의 평가와 상태 갱신이 한 트랜잭션이다. 이미 평가한 날은 건너뛰고, 같은 내용의 스냅숏은 다시 쓰지 않는다.
- **데이터 보존**: 휴면은 승인 취소나 삭제가 아니다. 과거 평가 행은 지우지 않는다.
- **정책 유지**:
  - NAVER DataLab 값은 저장하지 않는다.
  - Google 트렌드 Explore는 자동 수집하지 않는다.
  - YouTube는 합산·순위에 쓰지 않는다.
  - 운영 DB에 합성·테스트 데이터를 넣지 않았다.

### 5-3. 원천 대조(운영, 읽기 전용)

5개 음식 × 12-11~12-13, 15개 음식-일에서 저장값 `tr_food_days.posts`와 같은 검색의 원천 SQL `COUNT(DISTINCT)`가 모두 같았다. 다른 음식의 검색에서만 잡힌 게시물(두쫀쿠 12-12·12-13 각 1건)은 계약대로 빠졌다. 증거: 서버 `audit/v2-crosscheck-20261214T181033Z`.

## 6. 변경 파일 목록 (`e81a212` → `160e385`, 34개)

### 백엔드 (17)

| 파일 | 변경 |
|---|---|
| `food_trends/trend_v2.py` | 신규. 관측 계약, 점수, 판정, 생애주기, 워커 단계, 스냅숏, 읽기 함수 |
| `food_trends/trend_schema.py` | v3 테이블 4개 |
| `food_trends/trend_settings.py` | v2 설정 4종과 검증 |
| `food_trends/trend_worker.py` | `v2` 단계(매시) |
| `food_trends/trend_public.py` | `top()`, 상세 `v2` 블록(90일), 공개 목록 유형 제한, 후보 공개 제거 |
| `food_trends/app_api.py`, `food_trends/api.py` | `/trends/top` 경로, 후보 경로 삭제 |
| `food_trends/oracle_execution.py` | 생애주기별 검색 주기 |
| `food_trends/trend_admin.py`, `food_trends/trend_http.py` | 관리자 v2 API, 후보 목록·상세 이전, 설정 되돌리기, 수동 생애주기 |
| `static/trend_v2_admin.js`(신규), `static/index.html`, `static/style.css` | 관리자 화면 "유행 판정 v2" 패널 |
| `docs/app-api/openapi.yaml`, `openapi.json`, `README.md` | 생성된 API 문서 |

백엔드 테스트(5): `tests/test_trend_v2.py`(신규 32), `tests/test_trend_oracle.py`(+1), `tests/test_trend_worker.py`, `tests/test_app_contract.py`, `tests/test_oracle_backend.py`.

### 프론트엔드 (12)

| 파일 | 변경 |
|---|---|
| `frontend/public/live-menus.js` | 홈 두 목록, 데이터 안내 dialog, 상세 대표 영역·차트, v2 생애주기, 후보 화면 삭제와 주소 처리, 오류 처리, 갱신 시각 |
| `frontend/public/trend-v2.css` | 신규. v2 구성요소와 감사 수정 스타일 |
| `frontend/public/index.html` | 색 토큰, `trend-v2.css` 연결 |
| `frontend/public/data-core.js` | 허용 목록, 모드 문구, 5xx 문구 |
| `frontend/public/app.js`, `mobile-app.js`, `integration.js` | 문구 |
| `frontend/serve.py` | 프록시 허용 목록(운영 게이트웨이도 이 파일을 씀) |

프론트엔드 테스트(5): `frontend/tests/live-dom.cjs`, `browser-check.cjs`, `responsive-check.cjs`, `data-core.test.cjs`, `test_server.py`.

## 7. Git 커밋 및 운영 서버 배포 현황

| 커밋 | 구분 | 내용 |
|---|---|---|
| `429d3d6` | 백엔드(+관리자 화면) | trend-v2.0 일별 평가, 생애주기, 공개 TOP, 설정, 관리자 API·화면, 후보 공개 제거, API 문서 |
| `1ed607f` | 백엔드 | 관측 읽기 실패 시 단계 중단("관측 없음"으로 기록하지 않음) |
| `14ec756` | 백엔드 | 평가일마다 설정 revision·hash 기록 |
| `0909dc7` | 프론트엔드 | 두 목록, 상세 대표 영역·차트, FE v2 토큰·문구, 허용 목록 |
| `59e37ab` | **혼합** | 프론트 감사 수정(데이터 안내 dialog, 공개 판정 하나, 오류, 접근성) + 백엔드 `trend_public.py` 상세 90일과 API 문서 |
| `160e385` | 프론트엔드 | 상세 "최근 업데이트" 시각 |
| (이 보고서 커밋) | 문서 | `reports/integrated-trend-redesign/`, `reports/frontend-redesign/` |

| 배포 | 시각(UTC) | 결과 | 되돌리기 |
|---|---|---|---|
| 1차 `59e37ab` | 2026-12-14 17:27~17:43 | 백업 → `update.sh` healthy. trend 스키마 v3, 첫 v2 단계 17:42Z(음식 5, 88일). 정적 파일 4개 해시 = 저장소. 재시작 0. 증거 `audit/v2-deploy-20261214T172752Z` | `e81a212` |
| 2차 `160e385` | 2026-12-14 18:17:35 시작, 백업 18:18:17, app 18:21:25·trend 18:21:27 시작 | `update: healthy at 160e385`, checkout 변경 파일 0, 재시작 0. 공개 API·삭제 경로 응답은 1차와 같음. 배포 `live-menus.js` 해시 = 저장소. 운영 상세에 "최근 업데이트 12월 15일 03:01" 확인. 재시작 뒤 첫 v2 단계(18:30Z)는 음식 5개 up_to_date·스냅숏 unchanged(멱등). 증거 `audit/v2-deploy-20261214T181735Z` | `59e37ab` |

- 원격 `main` = 로컬 `main` = 운영 checkout = `160e385`. 이 보고서 커밋은 문서만 바꾸므로 서버 checkout만 앞당긴다(재시작 없음).
- 배포는 금지 시간(14:50~16:30Z) 밖에서 했다. 배포 전마다 운영 백업(Data Pump 덤프 + 같은 SCN 무결성 스냅숏)을 떴다.
- 운영 검증 결과:
  - 공개 API, 삭제한 후보 경로, 관리자 인증 3역할(§3), 원천 대조(§5-3)를 확인했다.
  - 운영 화면 390/1280 캡처: `reports/frontend-redesign/screens/after/`.
  - 캡처의 API 요청에는 4xx·5xx가 없었고, 화면에는 승인 음식 이름만 있었다.

## 8. 미완료 기능 및 알려진 제약사항

**미완료**

1. **자동 정식 편입(후보 → 승인)은 SHADOW다.** 코드와 경로는 있으나 실제 승인은 하지 않는다. NVIDIA NIM 평가 전용 조건과 공개 자동 승인 보류 결정 때문이다. 새 음식은 관리자 승인으로만 들어간다.
2. **휴면·재편입은 운영에서 아직 일어나지 않았다.** 관측이 13~14일이고 5개 음식 모두 ACTIVE다. 14일 조건은 시각을 제어한 테스트로만 검증했다.
3. **탐지 성능은 입증하지 못했다.** 정답 라벨이 없고 급상승 사례가 0건이다(최대 D 73.7). 12-15·12-22 이후 재측정한다(EVALUATION.md).

**알려진 제약·결함**

4. **첫 스냅숏의 "새로 진입"**: 비교할 이전 스냅숏이 없어 지속 목록 3개가 모두 "새로 진입"으로 나온다. 12-14가 확정되는 21:00Z(KST 12-15 06:00) 뒤 다음 스냅숏부터 정상 비교한다. 이 한 번만 생긴다.
5. **기준일은 하루 늦다**: 날이 끝나고 6시간 뒤에 확정하므로 목록 기준일이 "어제"보다 하루 더 늦을 수 있다. 예: KST 12-15 06:00 전에는 12-13 기준이다.
6. **`/trends/lists`(deprecated)가 남아 있다**: 승인 음식 6종을 옛 점수로 계속 응답한다. 공개 화면은 쓰지 않는다. 앱 개발용 호환 때문에 남겼다.
7. **디자인 감사 P2·P3 일부를 남겼다**: 시장 차트 축, 상세 아래쪽 옛 원천별 차트, 약관 링크 간격, MutationObserver, 옛 토큰 통합, 로딩 문장, px 글자. 목록은 `reports/frontend-redesign/DESIGN.md` §7에 있다.
8. **일반회원 로그인이 프로토타입이다**: 서버는 회원을 비로그인과 같게 처리한다. 둘 다 내부 정보는 보지 못한다.
9. **외부 정책 제약**: NAVER DataLab 저장 금지, Google 트렌드 Explore 자동 수집 금지(공식 API 승인 대기), YouTube 합산 미사용. 그래서 점수는 Instagram 자기 검색과 RSS·언론 언급 채널 수만 쓴다.
10. **기존 한계**: 게이트웨이 단일 프로세스의 동시 무거운 요청 502(개편 전과 같음).

---

## 9. 프론트엔드 통합 가이드 (교체·선택 반영용)

별도 프론트엔드 담당자의 작업과 합칠 때, 무엇이 백엔드 계약에 묶여 있고 무엇이 독립인지 정리했다.

### 9-1. 어떤 프론트엔드든 지켜야 할 것 (백엔드 계약)

| 조건 | 이유 | 어기면 |
|---|---|---|
| 후보 경로(`/trends/candidates/{id}`, `lists?type=new_candidates·early_candidates·candidate_*`)를 부르지 않는다 | 백엔드에서 삭제·거부했다(404/400) | 후보 탭·상세가 오류로 보인다 |
| `frontend/serve.py`의 `API_PATH`에 `trends/top`이 있어야 한다 | 운영 게이트웨이가 이 파일의 허용 목록을 그대로 쓴다 | 프론트를 옛 `serve.py`로 바꾸면 운영에서 `/trends/top`이 막힌다 |
| 공개 유행 목록은 `/trends/top`을, 상세 판정은 `/foods/{id}/trend`의 `v2`를 쓴다 | 공개 판정의 기준은 trend-v2.0이다 | 옛 `lists`·옛 `components`를 쓰면 공개 판정이 옛 로직이 된다(요청서 F07 불충족) |
| `posts`가 null인 날(NOT_OBSERVED·LIMITED)을 0으로 그리지 않는다 | 관측 계약 | 결측이 "0건"으로 잘못 보인다 |

### 9-2. 파일별 의존 관계

| 파일 | 백엔드 의존 | 다른 프론트 파일 의존 | 단독 교체 |
|---|---|---|---|
| `frontend/serve.py` | `API_PATH` = 공개 API 경로 목록 | 없음 | 교체하되 `trends/top` 포함·후보 제외 유지 |
| `data-core.js` | `validEndpoint`(같은 목록), `modeLabel`(`meta.data_mode`) | `live-menus.js`가 `core.*`를 씀 | 허용 목록 정규식을 그대로 옮기면 가능 |
| `live-menus.js` | `/trends/top`, `/foods/{id}/trend`(`v2`), `/foods/{id}`(`freshness`) | `data-core.js`(`get`, `formatKst`), `trend-v2.css` 클래스, `index.html`의 `#phone-home`·`#phone-detail` 골격 | 아래 9-3처럼 부분 반영 가능 |
| `trend-v2.css` | 없음 | `live-menus.js`가 만드는 클래스(`.top-*`, `.v2-*`, `.hero-*`, `.v2-dialog`)에만 적용. 끝부분 감사 수정은 기존 선택자(`.live-column`, `#detail-menu-name` 등)에도 적용 | 독립. 빼면 v2 구성요소가 스타일 없이 보인다 |
| `index.html` | 없음 | 색 토큰(`--mz-lime-text: #3D5635`, `--mz-lime: #C5E74B`), `trend-v2.css` 링크 | 독립(디자인만) |
| `app.js`, `mobile-app.js`, `integration.js` | 없음 | 없음 | 독립(문구만) |

### 9-3. 선택 반영 방법

- **프론트 전체를 다른 구현으로 교체**: 9-1 네 조건만 지키면 백엔드는 그대로 동작한다. 공개 목록 데이터는 `/trends/top` 응답을 그대로 그리면 된다. 순위·필터·채우기를 프론트에서 하지 않는다.
- **디자인만 반영**: `index.html` 토큰과 `trend-v2.css`. 백엔드와 무관하다.
- **데이터 연동만 반영**(다른 디자인에 붙이기): `live-menus.js`의 아래 함수만 가져간다. 공용 도우미 `get`, `esc`, `when`, `shortDate`, `pctText`가 필요하다. 화면 골격은 `topSection(id, …)`이 만드는 `#top-rising-body`·`#top-sustained-body` 컨테이너와 상세의 `#v2-hero`다.

| 영역 | 함수 |
|---|---|
| 목록 | `loadTop`, `renderTopList`, `topRow`, `movementHtml` |
| 데이터 안내 | `openTopInfo` |
| 상세 | `loadTrend`, `renderHero`, `heroChart`, `V2_LIFE_TEXT` |
| 후보 주소 | `CANDIDATE_ID`, `leaveCandidate` |

- **커밋 단위로 고르기**: `0909dc7`, `160e385`는 프론트엔드만 바꾼다. `59e37ab`는 섞여 있다.

```
git checkout 59e37ab -- frontend/                                       # 59e37ab의 프론트 부분만
git checkout 59e37ab -- food_trends/trend_public.py docs/app-api/       # 59e37ab의 백엔드 부분만(상세 90일)
```

  백엔드 커밋(`429d3d6`, `1ed607f`, `14ec756`)은 이미 운영에 들어갔다. 프론트를 되돌려도 백엔드를 되돌릴 필요는 없다. 다만 `e81a212` 시점의 프론트는 삭제된 후보 경로를 부르므로, 그대로 되돌리면 9-1 첫 조건을 어긴다.
- **테스트**: `frontend/tests/live-dom.cjs`의 trend 모드 응답(`TOP`, `V2_FOOD`)이 두 API의 예시 계약이다. 다른 구현도 이 응답 모양으로 시험할 수 있다.

---

## 부록 A. 기능별 판정 (추가 요청서 F01~F10)

| ID | 기능 | 판정 | 근거 | 운영 반영·제약 |
|---|---|---|---|---|
| F01 | 기준선 감사 | PASS | BASELINE.md | 읽기 전용 조회 |
| F02 | 관측 계약 | PASS | `ProtocolTest` 5, `LoadObservationsTest` 2. 운영 원천 대조 15/15 일치(§5-3) | NAVER·Explore·YouTube 정책 유지 |
| F03 | 성장 중심 판정 | PASS | `ScoreTest` 6. D의 성장+가속 60%. 평가일별 설정 revision 기록 | 실데이터 급상승 0건 |
| F04 | 검증·동적 편입 | PARTIAL | 세 상태 축 분리, 같은 FOOD_ID, 수동 생애주기, Oracle 워커 테스트 | 자동 정식 편입 SHADOW |
| F05 | 유지·퇴출·재편입 | PASS (운영 실측 없음) | `LifecycleTest` 9, `CadenceTest`, `WorkerTest`, Oracle 재시작 | `v2_lifecycle.mode = ON` 운영 적용. 휴면·재편입 실관측 0 |
| F06 | 두 순위·API | PASS | `ListTest` 3, 계약 테스트. 운영 `/trends/top` 확인, 후보 경로 404/400 | 급상승은 빈 목록(관문 미충족) |
| F07 | 사용자 UI·FE v2 | PARTIAL | 브라우저 60/60, 반응형 5폭 41/41, jsdom, 독립 감사(P0·P1 수정), 전후 화면 | 감사 P2·P3 일부 남김 |
| F08 | 관리자·접근제어 | PASS | `SettingsTest`, `AdminRoutes`, Oracle 409. 운영 3역할 확인(§3) | 회원 = 비로그인 처리 |
| F09 | 실증·회귀 | PARTIAL | 오프라인 993/0F/0E, Oracle 242/242, EVALUATION.md | 구현 PASS, 탐지 성능 PARTIAL |
| F10 | 통합·배포 | PASS | 원격 main = 운영 checkout, update.sh healthy, 정적 파일 해시 일치, 운영 API·DB 확인 | 자동 편입: 구현 O / 활성화 X / 실측 X · 자동 퇴출: 구현 O / 활성화 O / 실측 X · 자동 재편입: 구현 O / 활성화 O / 실측 X |

| 축 | 판정 |
|---|---|
| (1) 코드 구현 | PASS |
| (2) 테스트·통합 | PASS |
| (3) 실데이터 성능 | PARTIAL |
| (4) 운영 활성화 | PARTIAL: v2 판정·공개 목록·생애주기 주기 ON, 자동 승인 SHADOW |
| (5) 운영 실관측 | PARTIAL: 첫 평가·목록·원천 대조는 확인. 급상승·휴면·재편입 사례 없음 |

**기존 대비**(같은 운영 표본: 승인 음식 5개, 12-01~12-13):

| 항목 | 기존 | v2 |
|---|---|---|
| 종합 점수 | 5개 모두 null(23일 기준선 부족) | 12-09부터 5개 모두 D·T 계산 |
| 인기도 척도 | 그날 최대 = 100(상대) | 7일 1,000건 = 100(고정) |
| 두쫀쿠 일별 게시물 | 95~122(수집일 기준, 중복 포함) | 48~62(게시일 기준 고유) |
| 공개 지속 목록 | 0(popular 5는 상대 순위) | 3(두쫀쿠·피자설기·버터떡) |
| 공개 급상승 목록 | 0 | 0(최대 D 73.7) |
| 후보 공개 | 홈과 API에 후보 이름 노출 | 공개 경로 없음(관리자만) |
