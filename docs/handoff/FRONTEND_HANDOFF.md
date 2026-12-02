# 프론트엔드 인계서

기준: 2026-12-01. 처음 작성 `d0c0356`, 앱 API의 YouTube 영상·NAVER 검색 관심도 추가(`3da8800`)와 Mock 서버의 가상 영상·NAVER 응답(`bb7a731`), FE-P1 전부 수정(`2acf8e9`, 2026-12-02)에 맞춰 갱신. **P1은 모두 끝났고 팀원의 시작 작업은 [FRONTEND_TASKS.md](FRONTEND_TASKS.md)의 P2입니다.** 대상: `frontend/`(모바일 웹)를 맡는 팀원.

이 문서만 보고 clone부터 화면 개발·검증까지 할 수 있게 쓰는 것이 목표입니다. 운영 DB 접속 정보나 외부 API 토큰은 **필요 없습니다**.

| 같이 볼 문서 | 내용 |
| --- | --- |
| [FRONTEND_AUDIT.md](FRONTEND_AUDIT.md) | 화면별 구현 현황, 실제 브라우저로 확인한 문제 |
| [FRONTEND_TASKS.md](FRONTEND_TASKS.md) | 할 일 목록 (P0/P1/P2) |
| [TEAM_WORKFLOW.md](TEAM_WORKFLOW.md) | 브랜치·PR 규칙, 작업 경계, API 변경 요청 방법 |
| [../app-api/README.md](../app-api/README.md) | 앱 API 전체 가이드 (규칙 1~6번은 꼭 읽기) |
| [../app-api/openapi.yaml](../app-api/openapi.yaml), [DATA_DICTIONARY.md](../app-api/DATA_DICTIONARY.md), [ERRORS.md](../app-api/ERRORS.md) | 계약의 기준 |
| [../../frontend/SERVICE_FLOW.md](../../frontend/SERVICE_FLOW.md) | 사용자 흐름, 제품 원재료 API 계약안 |

## 1. 저장소와 브랜치

- 저장소: https://github.com/asinagi/MZFoodTraker
- 기본 브랜치 `main`. 작업은 `main`에서 `frontend/<주제>` 브랜치를 만들어 PR로 제출합니다([TEAM_WORKFLOW.md](TEAM_WORKFLOW.md)).
- 원격의 `feat/mobile-frontend`, `feature/foodsafety` 등 다른 브랜치는 모두 `main`에 이미 들어 있습니다. 그 브랜치에서 시작하지 마세요.

## 2. 폴더 구조

```text
MZFoodTraker/
├── frontend/                ← 프론트엔드 담당 영역
│   ├── public/              브라우저에 그대로 나가는 파일 (빌드 단계 없음)
│   │   ├── index.html       모바일 앱 진입점. 모든 화면 마크업 + 인라인 CSS 3블록 + 아이콘 SVG
│   │   ├── app.js           화면 전환·검토 저장·로그인 시안 (원래 디자인 시안 코드, 전역 MZApp)
│   │   ├── data-core.js     순수 함수: null/0 판정, 응답 → 화면 문구, 허용 경로 검사 (Node 테스트 대상, 전역 MZDataCore)
│   │   ├── integration.js   "자료 보기" 패널: 음식 관측·제품 자료(JSON 파일)·저장한 데이터 근거 (전역 MZDataApp)
│   │   ├── live-menus.js    앱 API 연결: 홈 목록·지금 뜨는 음식·수집 상태·검색·상세 (전역 MZLive)
│   │   ├── mobile-app.js    해시 라우팅 (#/home, #/menus/{FOOD_ID} …), 뒤로 가기 (전역 MZRoute)
│   │   ├── *.css            styles → comparison → (index.html 인라인) → data-ui → mobile → editorial → brand → live 순서로 덮어씀
│   │   ├── assets/          글꼴(Pretendard), 아이콘, 시안 메뉴 사진 2장
│   │   ├── fixtures/        docs/app-api/examples 복사본 (자료 보기의 "계약 예시" 출처)
│   │   ├── developer.html   데스크톱 시안 페이지 (배포본에서 제외, 서비스 경로 아님)
│   │   └── mobile-check.html 320/390px iframe 비교용
│   ├── tests/               프론트엔드 테스트 (5절)
│   ├── serve.py             로컬 정적 서버 + 앱 API 읽기 전용 프록시 (Python 표준 라이브러리)
│   ├── build_static.py      dist/ 생성 (정적 배포용)
│   ├── README.md, SERVICE_FLOW.md, SOURCES.md
├── food_trends/             백엔드 (수정 금지) — app_mock.py가 Mock API
├── static/                  기존 관리자 화면 (수정 금지, 프론트엔드 범위 아님)
├── docs/app-api/            앱 API 계약 (변경은 백엔드 담당)
└── docs/handoff/            이 인계 문서들
```

스크립트 로드 순서는 `index.html` 끝: `app.js → data-core.js → integration.js → live-menus.js → mobile-app.js`. 뒤 파일이 앞 파일의 전역 객체를 씁니다.

## 3. 기술 스택

| 항목 | 내용 |
| --- | --- |
| 화면 | 빌드 없는 HTML + CSS + 바닐라 JavaScript (프레임워크·번들러·npm 런타임 의존성 없음) |
| 로컬 서버 | Python 3.12 표준 라이브러리 `frontend/serve.py` (정적 파일 + `/api/v1/*` GET 프록시) |
| 데이터 | 앱 API v1 (읽기 전용 JSON). 개발은 Mock 서버 `python -m food_trends.app_mock` |
| 저장 | 브라우저 `localStorage`만 (서버 저장·계정 없음) |
| 테스트 | Node 내장 `node --test`, Python `unittest`, jsdom(DOM), Playwright + Chrome(브라우저) |

새 프레임워크로 바꾸지 마세요. 필요하면 이슈로 먼저 합의합니다.

## 4. 실행

### 필요한 것

- Git, **Python 3.12** (Windows: python.org 설치 프로그램 → `py -3.12`, macOS: `brew install python@3.12` → `python3.12`)
- Node.js 18 이상 (테스트용. 화면 실행에는 필요 없음)
- Chrome (브라우저 확인)
- 추가 Python 패키지 **없음** (Mock API와 프론트엔드 서버는 표준 라이브러리만 사용. `requirements.txt`의 `oracledb`는 백엔드용)

### 처음 받기

```bash
git clone https://github.com/asinagi/MZFoodTraker.git
cd MZFoodTraker
```

### Mock 데이터로 실행 (기본 개발 환경)

터미널 두 개를 열고 저장소 루트에서 실행합니다.

| | Windows (PowerShell) | macOS (터미널) |
| --- | --- | --- |
| ① Mock API (:8030) | `py -3.12 -m food_trends.app_mock` | `python3.12 -m food_trends.app_mock` |
| ② 프론트엔드 (:8088) | `py -3.12 frontend\serve.py --api-port 8030` | `python3.12 frontend/serve.py --api-port 8030` |

- ①은 처음 한 번 가상 데이터셋을 만드느라 15~30초 걸립니다. `Mock app API (synthetic data): http://127.0.0.1:8030/api/v1/health`가 보이면 준비 완료.
- 브라우저에서 http://127.0.0.1:8088 → "메뉴 탐색 시작하기". 목록 위에 **"Mock · 가상 관측 데이터"**, 음식 이름에 `[MOCK]`이 보이면 정상입니다.
- 휴대폰 크기 확인: Chrome 개발자 도구(F12) → 기기 툴바(Ctrl+Shift+M) → 360/390px.
- 끄기: 각 터미널에서 `Ctrl+C`.
- Windows에서 한 번에: `.venv`를 만든 뒤(`py -3.12 -m venv .venv`) `powershell -ExecutionPolicy Bypass -File scripts\ops\start-frontend.ps1 -Mock`, 끄기는 `scripts\ops\stop-frontend.ps1`. 로그는 `data\ops-prod\logs\`.

**Mock 서버의 시계는 2026-11-03 12:00 KST로 고정**입니다. 화면의 날짜·기간(예: 7일 순위 10-27 ~ 11-02)이 오늘과 다른 것이 정상입니다. `end_date`는 기기 날짜로 만들지 말고 `MZDataCore.serverToday(meta)`(응답 `meta.generated_at` 기준)를 쓰세요. 기기 날짜를 보내면 Mock이 `400 out_of_range`를 돌려줍니다(2026-12-01 수정된 P0, [FRONTEND_AUDIT.md](FRONTEND_AUDIT.md)).

Mock 음식별 시나리오(미관측, 관측 0, 병합 ID, 하락, 신규 등록 등)는 [app-api README의 Mock food_id 표](../app-api/README.md#mock-서버-가상-데이터--백엔드-없이-화면-개발)에 있습니다. 오류 화면은 요청 헤더 `X-Mock-Error: 503`/`500`으로 재현할 수 있지만, 프론트 서버 프록시는 이 헤더를 전달하지 않으므로 브라우저에서는 개발자 도구의 요청 차단(Network request blocking)이나 Playwright `page.route`로 시험합니다.

### 실제 데이터와 연결 (읽기 전용)

실제 운영 앱 API(:8020)는 **백엔드 담당 PC의 루프백에서만** 열립니다. 다른 PC에서는 연결할 수 없습니다.

- 백엔드 담당 PC에서: 백엔드가 켜져 있으면 `py -3.12 frontend\serve.py --api-port 8020` 또는 `scripts\ops\start-frontend.ps1`(기본이 8020). 화면 표시가 "DB 관측 기록 · 실시간 조회 아님"으로 바뀝니다.
- 팀원 PC에서 실제 데이터 화면을 확인해야 하면 백엔드 담당에게 캡처나 화면 공유를 요청하세요. 운영 DB 접속 정보는 공유하지 않습니다.
- 실제 데이터는 음식 5개(2026-12-01), 관측이 적어 `NOT_OBSERVED`(미관측)와 빈 상태가 **기본 상태**입니다. 7일 Instagram 순위는 7일 연속 관측이 쌓이기 전까지 비어 있고, 홈은 "음식별 최근 관측일 기준"으로 대체 표시합니다.

`serve.py`의 `--api-port`는 8020과 8030만 받습니다(다른 서버로 프록시하지 않기 위한 제한).

## 5. 검증 명령

저장소 루트에서:

```powershell
node --test frontend/tests/data-core.test.cjs        # 순수 함수 37개
py -3.12 -B frontend/tests/test_server.py            # 프록시 서버 17개
```

DOM 테스트(jsdom)와 브라우저 테스트(Playwright)는 도구를 **저장소 밖**에 설치해 씁니다(저장소에 `package.json`·`node_modules`를 추가하지 않음).

```powershell
mkdir $HOME\mz-test-tools; cd $HOME\mz-test-tools; npm init -y; npm install jsdom playwright
cd <저장소 루트>
$env:NODE_PATH = "$HOME\mz-test-tools\node_modules"
node frontend/tests/product-dom.cjs                  # 제품 자료·검토 근거 12개 검사
node frontend/tests/live-dom.cjs                     # 앱 API 연결 화면 12개 검사 + FE-P1 회귀 (null/0, 미수집, API 장애, 미리보기 저장 유지, 그래프)
$env:PYTHON = "py"; $env:CHROMIUM_PATH = "C:\Program Files\Google\Chrome\Application\chrome.exe"
node frontend/tests/product-flow.cjs                 # 실제 Chrome, 320·390px
```

macOS는 `export NODE_PATH=~/mz-test-tools/node_modules`, `PYTHON=python3.12`, `CHROMIUM_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"`.

화면 폭별 실제 브라우저 점검(Mock 서버와 `serve.py --port 8098 --api-port 8030`을 띄운 뒤, `NODE_PATH`·`CHROMIUM_PATH` 지정):
`node frontend/tests/browser-check.cjs mock http://127.0.0.1:8098 <출력 폴더>` (53개: 폭별 화면, 장애, 느린 네트워크, 저장 복원, 미리보기 저장 유지)
`node frontend/tests/responsive-check.cjs http://127.0.0.1:8098 <출력 폴더> mock` (41개: 320·360·390·430·1280px 가로 스크롤, 첫 화면, 7/30/90일 관측·NAVER 그래프 폭과 값). 실제 서버 주소에 `real`로 돌리면 NAVER 버튼은 누르지 않습니다.

## 6. 화면에서 쓰는 API

모두 `GET`, 프론트 서버의 같은 출처(`/api/v1/...`)로 호출합니다. 성공 `{data, meta[, page]}`, 오류 `{error:{code,message,details}, meta}`. 필드 정의는 [openapi.yaml](../app-api/openapi.yaml), 응답 예시는 [examples/](../app-api/examples/).

| API | 쓰는 화면 (코드) | 주요 파라미터 | 꼭 지킬 것 |
| --- | --- | --- | --- |
| `/api/v1/health` | 연결 확인, 서버 날짜 확인 (`live-menus.js` 상세) | 없음 | `meta.data_mode`가 `mock`이면 Mock 표시 유지 |
| `/api/v1/foods` | 홈 목록(`sort=-last_observed_at&limit=20`+`cursor`), 검색(`q`, `limit=50`) | `q` 1~100자, `sort`, `limit` 1~100, `cursor` | 빈 목록은 오류가 아님. `cursor`는 `page.next_cursor` 그대로, 다른 파라미터는 첫 요청과 같게 |
| `/api/v1/trends/rankings` | 홈 "지금 뜨는 음식" | `source=instagram_graph`(필수), `period=7d`, `limit` | 출처별 순위만. 출처를 합친 종합 점수 금지. `youtube`·`naver_datalab`은 422 |
| `/api/v1/foods/{food_id}` | 상세 머리말, 별칭 | — | 응답 `food_id`가 요청과 다르면 병합된 ID → 응답 ID로 이동(구현됨) |
| `/api/v1/foods/{food_id}/timeline` | 상세 "출처별 관측 기록" 막대그래프 | `period` 7d/30d/90d, `granularity=week`(90d), `end_date`=`serverToday(meta)` | `value:null` = 미관측(—), `0` = 관측 0건. 선·막대를 0으로 이어 그리지 않기 |
| `/api/v1/foods/{food_id}/metrics` | 상세 기간 합계·이전 기간 대비 | `period` (`end_date` 생략 = 어제까지 완결된 기간) | `change.state == "COMPARABLE"`일 때만 증감 표시 |
| `/api/v1/foods/{food_id}/public-supply` | 상세 "공공데이터 신고 제품" | — | `NOT_COLLECTED`(조회 전)는 0건과 다름. 신고 건수는 판매량·생산량이 아님. `report_no`(품목보고번호)는 `food_id`가 아님 |
| `/api/v1/sources/status` | 홈 "출처별 수집 상태" | `period` | YouTube `POLICY_BLOCKED`, NAVER `NOT_STORED` 사유를 그대로 표시 (관측 집계에서 빠진다는 뜻. 아래 두 API와 별개) |
| `/api/v1/foods/{food_id}/videos` | 상세 "최근 YouTube 영상" (`#live-videos`) | `limit` 1~100 (기본 10, 화면은 6) | 영상마다 API가 준 값(`view_count`·`like_count`, 비공개면 `null`) 그대로. **영상끼리 합산·순위·점수 금지**. `provider.attribution`과 `terms_url`·`privacy_url` 링크를 반드시 표시, 영상은 `video_url`(YouTube)로 연결. `state=NOT_COLLECTED`는 "0개"가 아니라 "아직 검색 결과 없음". 29일 지나면 목록에서 빠짐 |
| `/api/v1/foods/{food_id}/search-interest` | 상세 "NAVER 검색 관심도" (`#live-naver`, 버튼 `#live-naver-go`) | `period` 7d/30d/90d (기본 30d) | **외부 API를 부르는 유일한 경로**: 화면을 열 때가 아니라 사용자가 버튼을 눌렀을 때만 호출. 같은 음식 10초 내 재요청은 서버가 거절. `ratio`는 요청 안에서의 상대값(최댓값 100, `scale: RELATIVE_0_100_WITHIN_REQUEST`)이며 **검색량이 아님**. 결과를 저장·캐시하지 않음(`provider.stored: false`, localStorage 포함). 실패는 `503 DATA_UNAVAILABLE` + `details[0].reason` |

### Mock과 실제 응답의 차이

| 항목 | Mock (:8030) | 실제 (:8020) |
| --- | --- | --- |
| `meta.data_mode` / `meta.notice` | `mock` / "가상 데이터입니다…" (화면에 항상 표시) | `database` / `null` |
| 음식 | `[MOCK] 두쫀쿠` 등 9개(목록 8개 + 병합 ID 1개), `FOOD_MOCK_…` | 승인 음식 5개(약과·탕후루·두쫀쿠·버터떡·피자설기), `FOOD_<32자리 hex>` |
| 날짜 | 2026-11-03 고정 | 현재. 기본 기간은 어제까지, 오늘 수집분은 `end_date`=오늘 |
| 관측 | 시나리오별로 고르게 채움, 7일 순위 있음 | 대부분 `NOT_OBSERVED`, 7일 순위 비어 있음 |
| 공공데이터 | `FOOD_MOCK_DUJJONKU`·`FOOD_MOCK_YAKGWA`만 `AVAILABLE`(가상) | 두쫀쿠만 `AVAILABLE`(42건, 2026-12-01 조회), 나머지 `NOT_COLLECTED` |
| 오류 재현 | `X-Mock-Error` 헤더 | 없음 |
| YouTube 영상 `/videos` | `FOOD_MOCK_DUJJONKU`·`FOOD_MOCK_YAKGWA`만 `AVAILABLE`: 가상 영상 5개("[MOCK] … 영상 N", "[MOCK] 가상 채널 N", 썸네일 없음, 영상 2는 `view_count:null`, 영상 4는 `like_count:null`). 나머지 음식은 `NOT_COLLECTED`. `provider.origin: "mock"`, 출처 문구 "[MOCK] 가상 영상입니다…" | 수집한 영상(29일 보관). `provider.origin: "live_api"` |
| NAVER `/search-interest` | 모든 음식 200 가상 응답: 2026-11-02까지 오르는 상대값, `provider {name: "NAVER 데이터랩 (Mock)", stored: false, origin: "mock"}`, `budget.used_today: 0`, `notes[0]` "가상 데이터입니다. NAVER에 조회하지 않았습니다." **외부 호출 없음** | NAVER 데이터랩 실시간 조회(일일 한도), `provider.origin: "live_api"` |

### 오류 처리

| 상황 | 화면이 받는 것 | 현재 처리 |
| --- | --- | --- |
| API 서버 꺼짐 | 프록시 `502` `{error:{message}}` (code 없음) | "서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요." + "다시 불러오기". 개발자 안내(serve.py·포트)는 `console.warn`. 예시 수치로 대체하지 않음 |
| 응답 10초 초과 | `AbortSignal.timeout(10000)` | 연결 실패 문구 + 다시 불러오기 |
| 저장소 사용 불가 | `503 DATA_UNAVAILABLE` | "데이터 저장소를 지금 읽을 수 없어요." |
| 없는 음식 | `404 FOOD_NOT_FOUND` | "음식을 찾을 수 없어요" |
| 잘못된 입력 | `400 INVALID_PARAMETER` (`details[].reason`) | 검색어 100자 초과는 화면에서 먼저 막음(`maxlength`, `searchQuery`). 그 밖은 "요청 조건을 확인해 주세요". 코드는 문장에 넣지 않고 `error.code`·`title`로만 |
| NAVER 조회 실패 (실제 서버) | `503 DATA_UNAVAILABLE`, `details[0].reason`: `naver_not_configured`, `naver_daily_budget`, `naver_debounced`(10초), `naver_authentication`, `naver_rate_limited`, `naver_upstream` (`not_available_in_mock`은 호환용으로 남아 있지만 `bb7a731`부터 Mock은 가상 응답을 줌) | 사유별 문구로 표시 (`apiError`가 `error.reason`으로 사유를 넘김, `e3b58c5`). 저장소 장애(`storage_unavailable`)만 "데이터 저장소…" |

분기는 `error.code`로(필요하면 `details[0].reason`까지), 문구는 `error.message`로 합니다(`data-core.js` `apiError`). 전체 코드는 [ERRORS.md](../app-api/ERRORS.md).

**Mock에서 YouTube·NAVER 화면 만들기**: Mock 서버만으로 됩니다(`bb7a731`부터). 영상이 있는 상태는 `[MOCK] 두쫀쿠`·`[MOCK] 약과`, "아직 검색 결과 없음" 상태는 그 밖의 음식(예: `[MOCK] 마라탕`)으로 봅니다. `null` 조회수·좋아요 표시는 두쫀쿠의 영상 2·4로 확인합니다. NAVER는 아무 음식에서나 "조회하기"를 누르면 가상 그래프가 나옵니다(외부 호출 없음). 실패 문구(일일 한도·10초 제한 등)는 Mock으로 재현되지 않으니 Chrome 개발자 도구 Network 탭의 **Override content**나 Playwright `page.route`로 503 응답을 돌려주세요(`frontend/tests/live-dom.cjs`의 `fakeApi` 참고). 응답 예시: [food-videos.json](../app-api/examples/food-videos.json), [food-videos-not-collected.json](../app-api/examples/food-videos-not-collected.json), [food-search-interest.json](../app-api/examples/food-search-interest.json). 응답 구조의 기준은 [openapi.yaml](../app-api/openapi.yaml)의 `FoodVideosResponse`·`SearchInterestResponse`입니다. `provider.origin`이 `mock`이면 두 구역 머리글에 "Mock · 가상 데이터" 배지(`.live-mock-badge`)가 붙고, NAVER 머리글은 "가상 응답 · NAVER에 조회하지 않음"으로 표시됩니다(`origin`이 없으면 `meta.data_mode`로 판단, FE-P1-12 `ba566be`). 이 표시는 지우지 마세요.

## 7. 현재 API로 할 수 없는 것 (백엔드 추가 개발 필요)

아래는 **앱 API에 없습니다**. 화면에서 실제 동작처럼 보이게 만들지 말고 "미지원/시안"으로 표시하세요. 필요하면 [TEAM_WORKFLOW.md](TEAM_WORKFLOW.md) 5절 양식으로 요청합니다.

| 기능 | 현재 상태 | 필요한 백엔드 작업 |
| --- | --- | --- |
| 제품별 원재료 비교 (상세 안에서 두 제품 원재료 원문 비교) | 상세에 "앱 API 미지원" 안내. "제품 자료" 화면에서 식품안전나라 JSON 파일을 직접 열 때만 비교 가능 | `GET /api/v1/foods/{food_id}/public-supply/products` (계약안: [SERVICE_FLOW.md](../../frontend/SERVICE_FLOW.md)), sync 기록 `record_version` 2 |
| 로그인·회원가입·비밀번호 재설정·탈퇴 | **시안**. 아무 이메일로 "로그인"되며 계정 생성·비밀번호 저장·전송 없음. 확인 코드 `123456` 고정 | 인증 서버, 계정 저장소, 메일 발송 (현재 범위 밖) |
| 검토 기록 서버 저장·기기 간 동기화 | 브라우저 `localStorage`만 | 사용자·검토 쓰기 API (앱 API는 읽기 전용) |
| 음식 사진·설명문 | 없음. 이름 첫 글자 카드로 표시 | 편집 데이터 또는 이미지 저장소 |
| YouTube 음식별 **집계 지표**(영상 수 합계·순위) / NAVER 지수 **저장·추이 집계** | 미제공 (관측 집계에서 `POLICY_BLOCKED` / `NOT_STORED`). 대신 영상 목록(`/videos`, 영상별 값)과 NAVER 실시간 조회(`/search-interest`, 버튼)는 제공 | 정책 변경은 소유자 결정 |
| 신규 음식 발견 후보 | 관리자 화면 전용(출처 "Instagram 공동 해시태그 발견"). 앱 API 없음 | 사용자 화면에 노출하려면 API 요청 |
| 출처 합산 종합 유행 점수 | 제공하지 않음 | 공식 확정 전 활성화하지 않음 |
| 인터넷 공개 주소 | 없음 (루프백 전용). `dist/` 정적 배포본은 API가 없어 오류 상태로 보임 | 공개 읽기 API·HTTPS ([ACCESS.md](../app-api/ACCESS.md) §6) |

## 8. 반드시 지킬 데이터 표시 규칙

1. `null`(미관측·계산 불가)은 `—`·"미관측", `0`은 관측 결과 0건. 절대 섞지 않습니다(`MZDataCore.pointValue`, `metricView`).
2. 실패한 조회는 오류와 "다시 불러오기"만. 가짜·예시 수치로 바꾸지 않습니다.
3. Mock 데이터 표시(`[MOCK]`, "Mock · 가상 관측 데이터", `meta.notice`)를 지우지 않습니다.
4. 출처(Instagram, Google 트렌드 RSS)별로 따로 보여 주고 합산·평균하지 않습니다.
5. 관측 수치는 "확인된 게시물·트렌드 항목 수"이며 판매량이 아닙니다. 식품안전나라 신고 건수도 판매량·생산량이 아닙니다.
6. `food_id`(음식)와 `report_no`(식품안전나라 품목보고번호)는 다른 식별자입니다. 어떤 `food_id`도 코드에 고정하지 않습니다(목록·검색 응답에서 받기).
7. YouTube 영상의 조회수·좋아요는 영상별 값 그대로만 보여 주고 합산·순위·점수를 만들지 않습니다. YouTube 출처 문구와 이용약관·개인정보처리방침 링크를 지우지 않습니다. NAVER 값은 "상대값(최댓값 100)"이며 검색량이 아니고, 버튼을 눌렀을 때만 조회하며 저장하지 않습니다.
8. 공공데이터 신고 건수가 1,000건(요청 상한)에 닿으면 "1,000건 이상"으로 표시합니다(`supplyView().capped`).
9. `coverage`가 `LIMITED`·`PARTIAL`이면 하한값입니다. `complete:false`(오늘·진행 중)는 다른 날과 높이를 직접 비교하지 않게 표시합니다.
10. 버터떡·두바이 쫀득 쿠키(`butter`, `cookie`)는 **디자인 시안 메뉴**입니다(하드코딩된 사진·제품 2개). 홈에서는 빠졌고, 예전에 저장한 검토 기록을 열 때만 보입니다. 새 기능의 데이터로 쓰지 마세요.

## 9. 브라우저 저장소

| 키 | 쓰는 곳 | 내용 |
| --- | --- | --- |
| `mz-maker:mobile-demo:v1` | `app.js` (내 검토 탭) | `{signedIn, records:{<FOOD_ID 또는 butter/cookie>: {status, next, memo, product, productInfo, name, food_id}}}`. 알 수 없는 항목도 지우지 않고 보존 |
| `mz-maker:data-reviews:v1` | `integration.js` (저장한 데이터 근거) | 제품 자료·관측 스냅숏 근거와 메모 |

두 저장소는 형식을 그대로 둔 채, "내 검토"의 메뉴 상세가 같은 `food_id`(시안 메뉴는 `prototype:<key>`)로 저장된 근거를 읽기 전용으로 보여 줍니다(FE-P1-07, `2acf8e9`). 디자인 미리보기 주소(`?session=` 등)는 저장소에 쓰지 않습니다(FE-P1-01). 키 이름이나 구조를 바꿀 때는 기존 기록을 읽어 옮기는 코드를 함께 넣어야 합니다(사용자 기록 손실 방지).

## 10. 알려진 실행 오류와 해결

| 증상 | 원인 / 해결 |
| --- | --- |
| 화면에 "서버에 연결하지 못했어요" | Mock API(①)가 안 떠 있거나 아직 데이터셋을 만드는 중. ① 터미널의 준비 문구 확인 후 "다시 불러오기" |
| "B8 연결이 설정되지 않았습니다" | `serve.py`를 `--api-port` 없이 실행함. `--api-port 8030` 추가 |
| `index.html`을 파일로 직접 열었더니 데이터가 안 나옴 | `file://`에서는 `/api` 프록시가 없음. 반드시 `serve.py`로 열기 |
| 상세 "관측 기록"이 `요청 파라미터를 확인하세요 [INVALID_PARAMETER]` | `end_date`를 기기 날짜로 보낸 코드(2026-12-01 이전 버전). 최신 `main`을 받거나 `serverToday(meta)` 사용 |
| `OSError: [WinError 10048]` / `port 8088 is in use` | 같은 포트에 이미 서버가 있음. 기존 창을 끄거나 `--port 8089`(프론트) |
| `localhost:8088`으로 열면 403 | Host 검사 때문. `127.0.0.1:8088` 또는 `localhost:8088` 외 이름(PC 이름, IP)은 거부됨 — 정상 |
| Windows에서 `python3`가 Microsoft Store를 염 | `py -3.12` 사용. 테스트는 `$env:PYTHON="py"` |
| `Cannot find module 'jsdom'` / `'playwright'` | 5절처럼 저장소 밖에 설치하고 `NODE_PATH` 지정 |
| Playwright가 브라우저를 못 찾음 | `CHROMIUM_PATH`에 설치된 Chrome 경로 지정(브라우저 별도 다운로드 불필요) |
| 상세 "NAVER 검색어 트렌드"에서 조회하기를 누르면 오류 | Mock에서 "Mock 서버에서는 NAVER 실시간 조회를 하지 않아요"가 나오면 `bb7a731` 이전 코드 → 최신 `main`을 받고 Mock 서버를 다시 시작. 실제 서버에서는 일일 한도·10초 재요청 제한·키 미설정일 수 있음(`details[0].reason`) |
| 상세 "최근 YouTube 영상"이 비어 있음 | Mock은 두쫀쿠·약과만 영상이 있음 — 다른 음식은 정상. 실제 서버도 영상이 수집되지 않은 음식은 `NOT_COLLECTED` |
| 저장한 검토가 사라짐 | 시크릿 창·다른 브라우저·다른 포트(출처가 다르면 저장소가 다름)인지 확인. `?session=member` 같은 미리보기 주소는 `2acf8e9`부터 저장 기록을 바꾸지 않고 노란 "저장되지 않음" 안내를 띄움(그 이전 코드는 덮어썼음) |

## 11. 문의할 곳

- API 응답·계약·데이터 의미, 실제 데이터 확인, 새 API 필요: 백엔드 담당(프로젝트 소유자) — GitHub 이슈 `[API 요청]` 또는 `[질문]`
- 디자인 기준 자료: [frontend/SOURCES.md](../../frontend/SOURCES.md)의 디자인 가이드(mz-design-standard v2.1)
