# 프론트엔드 작업 목록

기준 2026-12-02 (FE-P1 전부 완료, `2acf8e9`). 근거와 재현 절차는 [FRONTEND_AUDIT.md](FRONTEND_AUDIT.md), 실행·검증 방법은 [FRONTEND_HANDOFF.md](FRONTEND_HANDOFF.md), 브랜치·PR 규칙은 [TEAM_WORKFLOW.md](TEAM_WORKFLOW.md).

- 작업 하나 = 브랜치 하나 = PR 하나(`frontend/<주제>`). PR 제목에 작업 ID.
- 난이도: S(반나절 이하), M(1~2일), L(3일 이상).
- 모든 작업의 공통 완료 조건: `node --test frontend/tests/data-core.test.cjs`, `test_server.py`, `product-dom.cjs`, `live-dom.cjs` 통과. 화면 변경이면 Mock에서 360·390·768px·데스크톱 캡처를 PR에 첨부.
- 모든 작업은 `frontend/` 안에서만. API에 없는 데이터가 필요하면 가짜 값을 만들지 말고 API 요청 이슈.

## P0 — 정상 동작에 필수

| ID | 상태 |
| --- | --- |
| FE-P0-01 Mock에서 상세 관측 기록 실패 (`end_date`가 기기 날짜) | **완료** (브랜치 `docs/frontend-handoff`, `MZDataCore.serverToday`) |
| FE-P0-02 실제 데이터 상세 → "관측 기록 보기"가 가상 예시 데이터를 엶 | **완료** (같은 브랜치, `#/observations?…&src=api`) |

남은 P0는 없습니다. 새로 발견하면 이 표에 추가하고 바로 백엔드 담당에게 알리세요.

## P1 — 발표·사용성 (권장 순서대로)

2026-12-02 기준 **남은 P1은 없습니다.** 팀원이 새로 시작할 작업은 아래 P2입니다. 확인 방법은 [FRONTEND_AUDIT.md 6절](FRONTEND_AUDIT.md#6-fe-p1-수정-확인-2026-12-02).

### FE-P1-01 미리보기 주소가 저장한 검토 기록을 덮어씀 — **완료** (`2acf8e9`)
- 수정: 미리보기 파라미터(`session`·`state`·`error`·`sheet`·`screen`·`board`)가 있으면 `previewMode`로 시안 기록을 메모리에만 만들고 `persistMobile`이 저장하지 않음. 화면 위에 "저장되지 않음" 안내. RISK CHECK 52/53 → 53/53

아래는 기록용.

- 대상: `frontend/public/app.js` (`seedMember`, `persistMobile`, 파일 끝의 `params` 처리)
- 현재 문제: `?session=member`·`?session=new`·`?state=resume|empty|paused`·`?error=…`·`?sheet=save`를 열면 시안 기록(butter·cookie)이 실제 저장 기록을 대체하고 localStorage에 저장된다.
- 개선 목표: 어떤 주소로 열어도 사용자가 저장한 기록이 사라지지 않는다.
- 변경 요구사항: 미리보기 파라미터로 만든 상태는 localStorage에 쓰지 않는다(예: 미리보기 모드 플래그일 때 `persistMobile` 건너뛰기). 또는 모바일 앱(`body.mobile-app`)에서는 미리보기 파라미터를 무시한다. 기존 기록 읽기·보존 로직(`restoreMobile`, `preservedRaw`)은 유지.
- API 의존성: 없음 · 난이도 S · 우선순위 1
- 검증: 기록 1개 저장 → `/?session=member#/reviews` → 새 창에서 `#/reviews`를 열어 원래 기록 확인. `browser_check.cjs`의 "RISK CHECK" 통과. `live-dom.cjs`에 같은 검사 추가.
- 완료 조건: 위 시나리오에서 저장 기록 유지, 기존 테스트 통과.

### FE-P1-02 기간 합계가 항상 "관측 부족" — **완료** (`3da8800`, 백엔드 담당이 `/metrics`의 `end_date` 제거)
아래는 기록용. 남은 부분: 그래프의 오늘(`complete:false`) 칸을 "진행 중"으로 구분하는 표시는 FE-P1-08과 함께 진행.

- 대상: `live-menus.js` `loadObservations`, `sourceCard`
- 현재 문제: `/metrics`에 `end_date`=오늘을 보내 진행 중인 오늘이 기간에 포함 → 기간 값이 늘 `INSUFFICIENT_COVERAGE`, 이전 기간 대비가 늘 "비교 불가".
- 개선 목표: 완결된 기간의 합계·증감이 숫자로 보이고, 오늘 수집분은 그래프에서 "진행 중"으로 구분된다.
- 변경 요구사항: `/metrics`는 `end_date`를 생략(서버 기본 = 어제까지)하고 화면에 그 기간(`data.period`)을 적는다. 그래프(`/timeline`)는 오늘 포함을 유지하되 `complete:false` 칸을 다른 색·"진행 중" 라벨로 표시. 합계 옆에 "어제까지 7일" 같은 기준 문구.
- API 의존성: 기존 `/metrics`, `/timeline` (변경 없음) · 난이도 S~M · 우선순위 2
- 검증: Mock `[MOCK] 두쫀쿠` 7일 → Instagram 기간 값이 숫자이거나, 실제 미관측이 있으면 "7일 중 n일 관측". `live-dom.cjs`에 metrics 호출에 `end_date`가 없는지 검사 추가.
- 완료 조건: Mock 두쫀쿠·마라탕에서 기간 합계와 증감(COMPARABLE)이 보임, null/0 규칙 유지.

### FE-P1-03 내부 코드가 화면에 그대로 보임 — **완료** (`2acf8e9`)
- 수정: `data-core.js` `CODE_LABELS`·`codeLabel()` 한 곳에서 coverage·change state/reason·availability·value state·kind를 한국어로. 모르는 값은 "확인 필요"(원문은 `title`). API의 `availability_reason` 문구의 "B8 집계"도 "관측 기록 집계"로

아래는 기록용.

- 대상: `data-core.js` `metricView`(change.reason), `integration.js` 상태표(coverage), `live-menus.js` `availability_reason` 대체값
- 현재 문제: "비교 불가 · CURRENT_PERIOD_INSUFFICIENT", 관측 범위 열 `COMPLETE`/`LIMITED`.
- 개선 목표: 모든 enum을 한국어 문장으로.
- 변경 요구사항: `change.state`/`change.reason`, `coverage`, `availability` 한국어 매핑 표를 `data-core.js` 한곳에 두고 두 화면이 같이 쓴다. 모르는 값은 "확인 필요"(원문은 `title` 속성). 값 목록은 [DATA_DICTIONARY.md](../app-api/DATA_DICTIONARY.md).
- API 의존성: 없음 · 난이도 S · 우선순위 3
- 검증: `data-core.test.cjs`에 매핑 테스트(알려진 값 전부 + 모르는 값). 화면에서 대문자 영어 코드가 안 보이는지 확인.
- 완료 조건: 상세·관측 패널에 `[A-Z_]{6,}` 형태 텍스트 없음.

### FE-P1-04 시각을 KST(기기 시간대)로 — **완료** (`2acf8e9`)
- 수정: `formatKst()` → "12월 1일 16:17"(올해가 아니면 연도). 일자 필드는 변환하지 않음

아래는 기록용.

- 대상: `live-menus.js` `when()`, `integration.js`(응답 시각·저장 근거 시각)
- 현재 문제: "응답 2026-12-01 07:17 UTC".
- 변경 요구사항: `Intl.DateTimeFormat('ko-KR', {timeZone: 'Asia/Seoul', …})`로 "12월 1일 16:17" 형식. 일자 필드(`start_date` 등, 이미 KST)는 변환하지 않는다.
- API 의존성: 없음 · 난이도 S · 우선순위 4
- 검증: `data-core.test.cjs`에 `2026-12-01T15:30:00Z` → 12월 2일 00:30 테스트.
- 완료 조건: 화면에 "UTC" 문자열 없음.

### FE-P1-05 검색 입력 검증과 사용자용 오류 문구 — **완료** (`2acf8e9`)
- 수정: `maxlength="100"` + `searchQuery()`가 100자 초과를 요청 전에 막음(붙여 넣은 링크 포함). 연결 실패·비 JSON·INVALID_PARAMETER 문구에서 파일명·포트·코드 제거, 개발자 안내는 `console.warn`, 코드는 `error.code`·`title`로만

아래는 기록용.

- 대상: `index.html` `#search-query`, `live-menus.js` `get()`·`search()`, `data-core.js` `apiError`
- 현재 문제: 100자 초과 → "[INVALID_PARAMETER]", 연결 실패 → "frontend/serve.py를 --api-port…".
- 변경 요구사항: 입력 `maxlength="100"`과 공백만 입력 처리. 사용자 문구는 "검색어는 100자까지 입력할 수 있어요", "서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요". 개발자용 안내는 `console.warn`이나 접힌 상세로.
- API 의존성: 없음 · 난이도 S · 우선순위 5
- 검증: Mock에서 120자 입력, 서버 중지 상태에서 검색.
- 완료 조건: 사용자 화면에 파일명·포트·영문 오류 코드 없음(코드는 괄호 안 작은 글씨 정도는 허용).

### FE-P1-06 용어 정리 ("검색 관심", "B8") — **완료** (`2acf8e9`)
- 수정: 탭 "관측 기록 / 신고 제품 / 확인할 것", 시안 구역·하단 문구·출처 시트의 "검색 관심"·"B8" 제거, NAVER 구역 이름은 "NAVER 검색어 트렌드". 용어 표는 `frontend/README.md`

아래는 기록용.

- 대상: `index.html`(상세 탭 `.section-tabs`, `.disclaimer`), `live-menus.js`·`integration.js` 문구
- 현재 문제: 실제 데이터는 SNS·트렌드 **관측 기록**인데 탭은 "검색 관심", 하단은 "검색 관심은 판매량이나…". 내부 프로젝트 이름 "B8"이 사용자 문구에 노출.
- 변경 요구사항: 탭을 "관측 기록 / 신고 제품 / 확인할 것"처럼 섹션 제목과 맞춘다. "B8" → "서버"/"데이터". 용어 표(관측 기록, 확인된 게시물, 트렌드 항목, 신고 제품, 미관측, 관측 0건)를 README에 추가.
- API 의존성: 없음 · 난이도 S · 우선순위 6
- 완료 조건: `grep -n "B8\|검색 관심" frontend/public/*.js frontend/public/index.html`의 사용자 문구 결과 0 (주석·전역 이름 제외).

### FE-P1-07 두 검토 저장소 연결 — **완료** (`2acf8e9`)
- 수정: 내 검토의 메뉴 상세에 같은 `food_id`(시안 메뉴는 `prototype:<key>`)로 저장한 관측 스냅숏·제품 후보를 **읽기 전용**으로 표시하고 "근거 자세히 보기" 링크. 두 저장소의 형식은 그대로라 옮기기·삭제 없음(합치기는 하지 않음)

아래는 기록용.

- 대상: `app.js`(`mz-maker:mobile-demo:v1`), `integration.js`(`mz-maker:data-reviews:v1`)
- 현재 문제: "내 검토"의 메뉴와 "저장한 데이터 근거"의 제품 후보·스냅숏이 따로 보인다.
- 변경 요구사항: 내 검토의 메뉴 카드에서 같은 `food_id`로 저장된 근거(제품 후보·관측 스냅숏)를 보여 주고 이동 링크 제공. **저장 형식을 바꾸면 기존 기록을 읽어 옮기는 코드 필수**(삭제 금지). 한 저장소로 합칠지는 PR 전에 백엔드 담당과 합의.
- API 의존성: 없음(브라우저 저장만) · 난이도 M · 우선순위 7
- 검증: 기존 두 키에 기록이 있는 상태에서 새 코드로 열어 손실 없음 확인(`live-dom.cjs`의 legacyStorage 방식).
- 완료 조건: 메뉴 하나에 대해 검토 상태·메모·제품 후보·근거를 한 화면에서 확인.

### FE-P1-08 30일 그래프 가독성 (관측 기록 + NAVER) — **완료** (`2acf8e9`)
- 수정: `chartHtml()` 공통 그래프: 점마다 그리드 한 칸(점 제거·합치기 없음)으로 화면 폭에 맞춤, 날짜 라벨 최대 7개(최근 날짜는 항상), 값 라벨은 7개 이하일 때 전부·그 외 최대값과 최근값, 누르기·끌기·좌우 화살표로 그 날 API 값 그대로 표시, "날짜별 값 전체 보기" 표, 진행 중인 날은 빗금. NAVER 7/30/90일과 관측 패널도 같은 그래프

아래는 기록용.

- 대상: `live-menus.js` `sourceCard`, NAVER 구역 그래프, `data-ui.css` `.live-chart`
- 현재 문제: 30일이 30px 막대 30개로 가로 스크롤, 최근 날짜가 화면 밖, 스크롤 표시 없음. NAVER 검색 관심도도 같은 렌더러를 써서 30일 730px, 90일 2170px(일 단위 90칸)이 된다.
- 변경 요구사항: 30일은 한 화면에 들어가는 좁은 막대(값 라벨은 최대·최근만) 또는 최근 날짜가 보이도록 오른쪽 끝 정렬 + 스크롤 표시. 미관측(—)·0·진행 중 구분 유지. 90일 주 단위도 같은 기준.
- API 의존성: 없음 · 난이도 M · 우선순위 8
- 검증: 360·390px Mock 두쫀쿠 7/30/90일 캡처, 실제 데이터처럼 대부분 미관측인 경우(Mock 흑임자 라떼 Instagram).
- 완료 조건: 360px에서 30일 전체가 보이거나 최근 날짜가 처음부터 보임.

### FE-P1-09 상세 첫 화면 정리 — **완료** (`2acf8e9`)
- 수정: 머리말 = 음식 이름 + 데이터 모드 한 줄(Mock 배지 유지) + 출처별 최근 관측 요약(합산 없음, 공공데이터 신고 건수 따로). 별칭은 접기, 음식 ID·응답 시각·안내문은 "자료 출처" 시트로

아래는 기록용.

- 대상: `live-menus.js` `renderDetail`, `index.html` 상세 머리말
- 현재 문제: 데이터 모드·응답 시각·Mock 안내가 3번 반복되고 그래프가 첫 화면 아래.
- 변경 요구사항: 데이터 모드 표시는 상단 한 줄(Mock이면 눈에 띄는 배지 — **지우지 말 것**), 상세 출처는 "자료 출처" 시트로. 첫 화면에 출처별 최근 값 요약(예: Instagram 최근 관측일 값, 공공데이터 신고 건수)을 둔다.
- API 의존성: 없음 · 난이도 M · 우선순위 9
- 완료 조건: 390px 첫 화면에 음식 이름과 관측 요약이 보임, Mock 표시는 유지.

### FE-P1-11 NAVER 조회 실패 사유별 문구 — **완료** (`e3b58c5`, 백엔드 담당이 `apiError`에 사유별 문구와 `error.reason` 추가)
아래는 기록용.

- 대상: `data-core.js` `apiError`, `live-menus.js` NAVER 구역(`loadNaver`)
- 현재 문제: `503 DATA_UNAVAILABLE`이면 사유와 관계없이 "데이터 저장소를 지금 읽을 수 없어요"로 표시된다. NAVER 실패는 저장소 문제가 아니다.
- 개선 목표: 사용자가 다시 누를지, 기다릴지, 안 되는 환경인지 알 수 있다.
- 변경 요구사항: `apiError`가 `details[0].reason`을 보존(예: `error.reason`)하고, NAVER 구역에서 사유별 문구를 쓴다. 예: `naver_debounced` → "10초 뒤에 다시 조회할 수 있어요", `naver_daily_budget` → "오늘 조회 한도를 다 썼어요(내일 다시)", `not_available_in_mock` → "Mock 서버에서는 NAVER 조회를 지원하지 않아요", `naver_not_configured`·`naver_authentication` → "지금은 NAVER 조회를 쓸 수 없어요(관리자 확인 필요)", `naver_rate_limited`·`naver_upstream` → "NAVER 응답이 없어요. 잠시 후 다시 시도해 주세요". 다른 화면의 `DATA_UNAVAILABLE` 문구는 그대로.
- API 의존성: 기존 `/search-interest` · 난이도 S · 우선순위 2
- 검증: `data-core.test.cjs`에 사유별 매핑 테스트. Mock에서 조회하기 → Mock 미지원 문구. `live-dom.cjs`의 `fakeApi`에 503 사유 응답 추가.
- 완료 조건: 7개 사유가 각각 다른 안내로 보이고 버튼 잠금(10초)은 유지.

### FE-P1-12 YouTube·NAVER 구역의 Mock 표시 — **완료** (`ba566be`, 백엔드 담당이 머리글 Mock 배지와 "조회 시각" 문구 적용)
아래는 기록용.

- 대상: `live-menus.js` 영상 구역·NAVER 구역(`loadNaver`)
- 현재 문제: 응답의 `provider.origin`(`mock`/`live_api`)을 쓰지 않는다. Mock NAVER 결과 머리글이 "실제 조회 2026-11-03…"이고, 영상·NAVER 모두 가상 안내가 맨 아래(출처 문구·주의사항)에만 있다.
- 개선 목표: 다른 화면처럼 Mock 데이터가 첫눈에 가상으로 보인다.
- 변경 요구사항: `provider.origin === "mock"`이면 구역 머리글에 "Mock · 가상 데이터" 배지(관측 기록의 `modeLabel`과 같은 표현). NAVER 머리글의 "실제 조회"는 "조회 시각"으로 바꾸고 Mock이면 "가상 응답 · NAVER에 조회하지 않음". `origin`이 없는 옛 응답은 `meta.data_mode`로 판단.
- API 의존성: 기존 `/videos`, `/search-interest`의 `provider.origin` · 난이도 S · 우선순위 3
- 검증: Mock 두쫀쿠에서 두 구역 머리글에 Mock 배지. `live-dom.cjs` 합성 응답에 `origin: "mock"` 추가 후 배지 검사.
- 완료 조건: Mock 화면에 "실제 조회" 문구 없음, 실제 서버 응답에서는 배지 없음.

### FE-P1-10 "지금 뜨는 음식" 대체 순위 표시 — **완료** (`2acf8e9`)
- 수정: 대체 목록에 순위 번호 없음, 완결된 최근 관측일순(같은 날이면 이름순)으로만 정렬, 쪽수 상한 값은 "n건 이상", 진행 중인 오늘은 "오늘 수집 중 (지금까지 n건)"으로 따로

아래는 기록용.

- 대상: `data-core.js` `latestObserved`, `live-menus.js` `loadTrending`
- 현재 문제: 7일 순위가 없을 때 쪽수 상한(하한값) 값과 전체 관측 값, 진행 중인 오늘 값을 한 순위로 정렬.
- 변경 요구사항: 순위 번호 대신 "최근 관측" 목록으로 표현하거나, 하한값에 "이상" 표기(예: "56건 이상"), 진행 중인 날은 "오늘 수집 중". 순위 번호를 쓸 경우 완결된 날 기준으로 정렬.
- API 의존성: 없음 · 난이도 S · 우선순위 10
- 완료 조건: 실제 데이터 홈에서 서로 비교할 수 없는 값이 순위처럼 보이지 않음.

## P2 — 후속 고도화

FE-P2-10은 일부 진행: 감사용 `browser_check.cjs`를 `frontend/tests/browser-check.cjs`로 옮기고 FE-P1 기준으로 고쳤으며, 화면 폭별 검사 `frontend/tests/responsive-check.cjs`를 추가했습니다(둘 다 Playwright, 저장소 밖 설치).

| ID | 대상 | 내용 | 난이도 | API |
| --- | --- | --- | --- | --- |
| FE-P2-01 | CSS, `index.html` | 태블릿(768px)·데스크톱 배치: 2열(목록+상세) 등 | L | 없음 |
| FE-P2-02 | `index.html` 인라인 CSS, `*.css` | 덮어쓰기 체인 정리, 인라인 3블록을 파일로, 토큰 일원화 (기능 변경과 분리된 PR) | L | 없음 |
| FE-P2-03 | `app.js`, `integration.js`, `live-menus.js` | `esc`·API 호출·막대그래프 공통 모듈화 | M | 없음 |
| FE-P2-04 | `app.js`, `index.html`, `developer.html` | 디자인 미리보기 코드·시안 페이지 분리 또는 제거 | M | 없음 |
| FE-P2-05 | `live-menus.js` | 목록·순위 병렬 요청, 대체 순위의 timeline 요청 수 제한, 짧은 캐시 | S | 없음 |
| ~~FE-P2-06~~ **완료**(`3b4492f`) | `live-menus.js` 검색 | 50개 초과 시 "N개 중 M개 표시"와 커서 "검색 결과 더 보기" | S | 기존 `foods` |
| FE-P2-07 | 홈·상세 카드 | 음식 사진·설명 영역 | M | **백엔드 결정 필요** |
| FE-P2-08 | 전체 | 전환 애니메이션·세부 디자인 | M | 없음 |
| FE-P2-09 | 그래프 | 스크린리더용 표 대체, 반복 문장 축소 | S | 없음 |
| FE-P2-10 | `frontend/tests/` | **일부 완료**: `browser-check.cjs`·`responsive-check.cjs`로 이관됨(위 문단). 남은 일: 모든 프론트 테스트를 한 명령으로 돌리는 실행 스크립트, PR마다 자동 실행 검토 | S | 없음 |

## 백엔드 개발이 먼저 필요한 기능 (팀원 단독 작업 아님)

| 기능 | 필요한 것 | 그때까지 화면 |
| --- | --- | --- |
| 상세 안 제품별 원재료 비교 | `GET /api/v1/foods/{food_id}/public-supply/products` ([계약안](../../frontend/SERVICE_FLOW.md)) | "앱 API 미지원" 안내 유지, 제품 자료(JSON 파일) 화면 사용 |
| 실제 로그인·회원가입 | 인증 서버·계정 저장·메일 | "시안" 표시 유지 |
| 검토 기록 서버 저장·기기 간 동기화 | 사용자·검토 쓰기 API | 브라우저 저장 유지 |
| YouTube 음식별 집계(영상 수 합계·순위), NAVER 지수 저장·추이 | 소유자의 정책 결정 | 영상 목록(영상별 값)·NAVER 버튼 조회만 |
| 신규 음식 발견 후보를 사용자 화면에 노출 | 앱 API (현재 관리자 화면 전용) | 노출하지 않음 |
| 인터넷 공개 주소 | 공개 읽기 API·HTTPS | 로컬 실행 |
