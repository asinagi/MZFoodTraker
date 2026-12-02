# 프론트엔드 감사 (화면별 구현 현황과 문제)

기준: 2026-12-01, `main` `a2c3eb8` + 브랜치 `docs/frontend-handoff`의 P0 수정 2건(`d0c0356`). **추가 확인(`3da8800`)**: 백엔드가 상세에 YouTube 영상·NAVER 검색 관심도 구역을 넣고 FE-P1-02를 고친 뒤 이 문서를 갱신했다. 아래 수치 중 브라우저 점검 53/44개는 `d0c0356` 기준이며, 새 구역은 [4절](#4-추가-확인-3da8800-youtube-영상naver-검색-관심도)에서 따로 확인했다. 대상 `frontend/public/` 모바일 웹. `static/`(관리자 화면)은 범위 밖입니다.

## 검증 방법

| 구분 | 방법 | 결과 |
| --- | --- | --- |
| 코드 감사 | `index.html`, `app.js`, `data-core.js`, `integration.js`, `live-menus.js`, `mobile-app.js`, CSS 10개 출처를 직접 읽음 | 아래 표 |
| 자동 테스트 | `data-core.test.cjs` 31, `test_server.py` 17, `product-dom.cjs` 12검사, `live-dom.cjs` 12검사, `product-flow.cjs`(Chrome) | 모두 통과 (수정 후) |
| 실제 브라우저 (Mock) | Chrome 158 + Playwright, `browser_check.cjs mock` — 360·375·390·430·768·1280px, 장애·느린 네트워크·빈 데이터·긴 이름·페이지네이션·뒤로 가기·저장 복원·키보드 | 53개 중 52 통과, 실패 1 = FE-P1-01 ([결과](../../reports/integration-audit-2026-12-01/browser/mock/result.json)) |
| 실제 브라우저 (실제 데이터, 읽기 전용) | 같은 스크립트 `real` — 운영 앱 API :8020에 GET만 | 44개 중 43 통과, 실패 1 = FE-P1-01 ([결과](../../reports/integration-audit-2026-12-01/browser/real/result.json)) |
| 페이지 오류·누락 리소스 | 위 두 실행 전체 | JavaScript 오류 0, 누락 리소스(이미지·글꼴·CSS) 0 |

캡처: [reports/integration-audit-2026-12-01/browser/](../../reports/integration-audit-2026-12-01/browser/) (`mock/`, `real/`, 상세 구역별 `sections/`, 수정 전 로그 `before-fix/`).

판정 기준: **완료** = API 연결·실제로 사용 가능, **부분** = 동작하지만 확인된 문제가 있음, **Mock/시안** = 가상 데이터나 디자인 시안, **미구현** = API나 화면이 없음.

## 1. 화면별 구현 현황

| 화면 | 판정 | 사용 데이터 | 확인 내용 |
| --- | --- | --- | --- |
| 시작 `#/welcome` | 완료 | — | 첫 방문 시 표시, "메뉴 탐색 시작하기"·"내 검토 이어보기" |
| 홈 · 지금 뜨는 음식 | 부분 | `trends/rankings` (Instagram 7일) → 비면 음식별 `timeline` 최근 관측일 | Mock: 7일 순위 3개. 실제: 7일 연속 관측이 없어 "음식별 최근 관측일 기준(7일 순위 아님)"으로 5개 표시. 쪽수 상한(LIMITED) 값과 전체 관측 값을 한 줄로 정렬함(FE-P1-10) |
| 홈 · 메뉴 목록 | 완료 | `foods?sort=-last_observed_at&limit=20` + 커서 | 페이지네이션 3→6→8 중복 없음, 빈 목록 문구, API 장애 시 오류+다시 불러오기(예시 메뉴 없음), 10초 무응답 → 오류 |
| 홈 · 출처별 수집 상태 | 완료 | `sources/status` | YouTube·NAVER 제외 사유 표시 |
| 검색 `#/search` | 부분 | `foods?q=&limit=50` | 일치·결과 없음·초기화·뒤로 가기 후 검색어 유지 정상. 100자 초과 시 `요청 파라미터를 확인하세요. [INVALID_PARAMETER]`(FE-P1-05). 50개 초과 결과는 더 보기 없음(FE-P2-06) |
| 상세 · 머리말/별칭 | 완료 | `foods/{id}` | 병합 ID → 대상 음식으로 이동, 없는 ID → "음식을 찾을 수 없어요" |
| 상세 · 출처별 관측 기록 | 부분 | `timeline`, `metrics` | **P0 수정됨**(FE-P0-01). null/0 구분, 미관측 `—`, 7/30/90일 전환, 빠른 음식 전환 시 이전 응답 무시 정상. 기간 합계가 항상 "관측 부족"(FE-P1-02), 내부 코드 노출(FE-P1-03), UTC 시각(FE-P1-04), 30일 그래프 가독성(FE-P1-08) |
| 상세 · 최근 YouTube 영상 | 완료 (`3da8800`) | `videos?limit=6` | 영상별 값 그대로, 출처·약관·개인정보 링크 표시, `NOT_COLLECTED`를 "0개 아님"으로 표시, `null` 조회수·좋아요는 "비공개". Mock 가상 영상(`bb7a731`) 확인. Mock이면 머리글에 "Mock · 가상 데이터" 배지(FE-P1-12, `ba566be`에서 해결) |
| 상세 · NAVER 검색 관심도 | 부분 (`3da8800`) | `search-interest` (버튼) | 화면을 열 때 호출하지 않고 버튼으로만 조회, 10초 버튼 잠금, "검색량 아님" 문구. 실패 사유별 문구(FE-P1-11, `e3b58c5`에서 해결). Mock은 가상 그래프(`bb7a731`), 머리글에 Mock 배지와 "가상 응답 · NAVER에 조회하지 않음"(FE-P1-12, `ba566be`에서 해결). 실제 응답은 "조회 시각 …". 30·90일은 30·90칸 가로 스크롤(FE-P1-08) |
| 상세 · 공공데이터 신고 제품 | 완료 | `public-supply` | `NOT_COLLECTED`를 0건과 구분, 신고 건수 ≠ 판매량 문구, 월별 그래프, 원재료 비율(함량 아님), 품목보고번호 ≠ food_id |
| 상세 · 제품별 원재료 비교 | 미구현 (API 없음) | — | "앱 API 미지원" 안내가 화면에 있음. 백엔드 API 필요 |
| 상세 · 도입 전 확인할 것 | 시안 | 고정 문구 | 체크 항목 3개는 고정 텍스트. 하단 문구가 "검색 관심은…"(FE-P1-06) |
| 상세 · 자료 출처 시트 | 완료 | 응답 meta | 관측·공공데이터 출처와 기간 표시 |
| 음식 관측 패널 `#/observations` | 완료 | `foods`, `timeline` 또는 저장소 예시 파일 | **P0 수정됨**(FE-P0-02): API 음식 상세에서 열면 이제 앱 API를 읽음. 상태표에 `COMPLETE` 등 코드 그대로(FE-P1-03) |
| 제품 자료 `#/product-evidence` | 완료 (파일 기반) | 사용자가 연 식품안전나라 JSON | 음식·재료 보고서, 원재료 원문 검색, 2개 비교, 연결 이유 필수, 잘못된 파일이면 이전 자료 유지 (product-dom/flow) |
| 내 검토 `#/reviews` | 부분 | localStorage | 저장→메모 수정→새로고침 복원, 로그아웃 후에도 기록 유지 정상. 미리보기 주소로 기록 덮어씀(FE-P1-01). "저장한 데이터 근거"와 별도 저장소(FE-P1-07) |
| 로그인·가입·재설정·탈퇴 | 시안 | 없음 | 모든 인증 화면에 "로그인 시안 · 실제 인증이 아닙니다" 표시. 어떤 이메일이든 `owner@example.com`으로 "로그인", 확인 코드 `123456` |
| 공통 UI | 완료 | — | 하단 탭 2개(메뉴 찾기·내 검토), 포커스 표시(2px), 360px 홈의 터치 대상 32px 미만 없음, 이미지 alt·버튼 이름·입력 라벨 누락 없음, `lang="ko"` |
| 반응형 | 부분 | — | 360·375·390·430px 가로 넘침 없음, 60자 음식 이름도 화면 안. 768·1280px은 폭 430px 휴대폰 열을 가운데 놓을 뿐 태블릿·데스크톱 배치 없음(FE-P2-01) |
| 시안 메뉴 버터떡·두바이 쫀득 쿠키 | 시안 | `app.js` 하드코딩 | 홈에서 빠짐. 예전 검토 기록을 열 때만 보이며 고정 제품 2개("제안서에 수록된 제품 기록 · 실시간 조회 아님" 표시) |

## 2. 발견한 문제

### P0 — 이번 브랜치에서 수정

| ID | 문제 | 재현 (수정 전) | 수정 |
| --- | --- | --- | --- |
| **FE-P0-01** | Mock 환경에서 상세 "출처별 관측 기록"이 항상 실패 | Mock(:8030)으로 실행 → 아무 음식 상세 → `요청 파라미터를 확인하세요 [INVALID_PARAMETER]`. 원인: `end_date`를 기기 날짜(2026-12-01)로 보내는데 Mock 시계는 2026-11-03 고정(`out_of_range`). 홈 "지금 뜨는 음식" 대체 경로도 같은 문제. 브라우저 점검 7개 폭 모두 실패([로그](../../reports/integration-audit-2026-12-01/browser/before-fix/browser-mock-before-fix.txt)) | `MZDataCore.serverToday(meta)` — 응답 `meta.generated_at`의 KST 날짜. 상세 timeline·metrics, 홈 대체 경로 3곳에 적용. 응답이 아직 없으면 `/health`로 서버 시각을 먼저 받음. 테스트: `data-core.test.cjs`, `live-dom.cjs`(end_date=2026-11-03 검사) |
| **FE-P0-02** | 실제 데이터 상세에서 "이 메뉴의 관측 기록 보기" → 가상 데이터 | 실제 데이터(:8020)로 "약과" 상세 → "이 메뉴의 관측 기록 보기" → `[MOCK] 약과`, `FOOD_MOCK_YAKGWA`, "Mock · 가상 관측 데이터". 원인: 관측 패널의 기본 출처가 저장소 예시 파일(`fixture`) | API 음식에서 열 때 `#/observations?q=…&src=api` → 출처 `local`(앱 API). 시안 메뉴·직접 주소는 기존대로 예시 파일. 테스트: `live-dom.cjs` |

### P1 — 발표·사용성 (2026-12-02 모두 해결, [6절](#6-fe-p1-수정-확인-2026-12-02))

| ID | 화면·파일 | 문제 | 재현 / 근거 |
| --- | --- | --- | --- |
| ~~FE-P1-01~~ **해결(`2acf8e9`)** | 내 검토 · `app.js` `seedMember`, `persistMobile` | **저장한 검토 기록 손실**: 디자인 미리보기용 주소 파라미터(`?session=member`, `?session=new`, `?state=resume`, `?state=empty`, `?error=edit` 등)를 열면 시안 기록(butter·cookie)이 실제 저장 기록을 덮어쓰고 localStorage에 저장됨 | 음식 하나를 검토에 담은 뒤 `http://127.0.0.1:8088/?session=member#/reviews` → 저장 기록이 `butter, cookie`로 바뀜 (Mock·실제 둘 다 재현) |
| ~~FE-P1-02~~ **해결(`3da8800`)** | 상세 · `live-menus.js` `loadObservations` | 기간 합계가 항상 "관측 부족", 이전 기간 대비가 항상 "비교 불가" — `/metrics`가 `end_date`를 보내지 않도록 수정됨 | `/metrics`에도 `end_date`=오늘을 보내 진행 중인 오늘이 기간에 들어감 → `INSUFFICIENT_COVERAGE`. 실제 데이터 "약과" 7일, Mock "두쫀쿠" 7일 모두 "관측 부족" ([캡처](../../reports/integration-audit-2026-12-01/browser/sections/real-390-detail-interest.png)) |
| ~~FE-P1-03~~ **해결(`2acf8e9`)** | 상세, 관측 패널 · `data-core.js` `metricView`, `integration.js` 상태표 | 내부 코드가 사용자에게 그대로 보임 | "비교 불가 · CURRENT_PERIOD_INSUFFICIENT", 관측 범위 열의 `COMPLETE`/`LIMITED`, `availability_reason`이 없을 때 `POLICY_BLOCKED` |
| ~~FE-P1-04~~ **해결(`2acf8e9`)** | 홈·상세·검색 · `live-menus.js` `when()` | 시각을 UTC로 표시 ("응답 2026-12-01 07:17 UTC", "마지막 관측 2026-11-03 00:00 UTC") | API 가이드는 기기 시간대 변환을 요구. 사용자는 KST로 읽음 |
| ~~FE-P1-05~~ **해결(`2acf8e9`)** | 검색 · `index.html` `#search-query`, `live-menus.js` `get()` | 개발자용·원문 오류 문구 | 120자 검색 → "요청 파라미터를 확인하세요. [INVALID_PARAMETER]". 연결 실패 → "frontend/serve.py를 --api-port 8020…으로 실행했는지 확인해 주세요" |
| ~~FE-P1-06~~ **해결(`2acf8e9`)** | 상세 탭·하단 · `index.html`, `live-menus.js` | 용어 불일치·내부 이름 노출 | 탭 "검색 관심"·하단 "검색 관심은 판매량이나…"(초기 NAVER 검색 관심 시안 용어, 실제 데이터는 SNS·트렌드 관측), "B8 음식", "B8 서버에 연결하지 못했습니다", "B8 응답 형식" |
| ~~FE-P1-07~~ **해결(`2acf8e9`)** | 내 검토 · `app.js` / `integration.js` | 검토 저장소가 둘(`mz-maker:mobile-demo:v1`, `mz-maker:data-reviews:v1`)이고 서로 연결되지 않음 | "내 검토"에 담은 메뉴와 "저장한 데이터 근거"의 제품 후보가 따로 보임 |
| ~~FE-P1-08~~ **해결(`2acf8e9`)** | 상세 그래프 · `live-menus.js` `sourceCard`, `data-ui.css` | 30일 그래프가 막대 30px × 30개로 가로 스크롤(1028px/350px). 첫 10일만 보이고 최근 날짜는 숨음, 스크롤 표시 없음 | 390px에서 30일 선택 ([캡처](../../reports/integration-audit-2026-12-01/browser/sections/mock-390-detail-30d.png)) |
| ~~FE-P1-09~~ **해결(`2acf8e9`)** | 상세 머리말 · `live-menus.js` `renderDetail` | 첫 화면에 데이터가 없음: 데이터 모드·응답 시각·Mock 안내 문장이 머리말·관측 블록·출처에서 반복되고 그래프는 스크롤 아래 | 390px 상세 첫 화면 ([캡처](../../reports/integration-audit-2026-12-01/browser/mock/390-2-detail.png)) |
| ~~FE-P1-12~~ **해결(`ba566be`)** | 상세 YouTube·NAVER · `live-menus.js` 영상·NAVER 구역 | `provider.origin`을 쓰지 않아 가상 데이터가 실제처럼 시작함 — 머리글 Mock 배지와 "조회 시각"으로 수정됨 | Mock(`bb7a731`) 두쫀쿠 → NAVER "조회하기" → 머리글 "2026-10-27 ~ 2026-11-02 · **실제 조회** 2026-11-03 03:00 UTC". 가상 안내는 맨 아래 주의사항에만 있음. 영상도 머리글은 "YouTube · 조회 …"이고 가상 표시는 맨 아래 출처 문구뿐 ([캡처](../../reports/integration-audit-2026-12-01/browser/sections/mock-390-detail-naver-7d.png)) |
| ~~FE-P1-11~~ **해결(`e3b58c5`)** | 상세 NAVER · `data-core.js` `apiError`, `live-menus.js` NAVER 구역 | NAVER 실패 사유를 구분하지 않음 — 사유별 문구로 수정됨 | Mock에서 "조회하기" → "데이터 저장소를 지금 읽을 수 없어요. [DATA_UNAVAILABLE]". 실제 사유는 `details[0].reason=not_available_in_mock`. 일일 한도·10초 재요청·키 미설정도 같은 문구가 됨 |
| ~~FE-P1-10~~ **해결(`2acf8e9`)** | 홈 지금 뜨는 음식 · `data-core.js` `latestObserved` | 대체 순위가 쪽수 상한(LIMITED, 하한값) 값과 전체 관측 값을 한 순위로 섞고, 진행 중인 오늘 값(`complete:false`)을 정렬에 씀 | 실제 데이터: 두쫀쿠 56(쪽수 상한) · 피자설기 36(전체 관측) — 줄마다 표시는 있으나 순서는 직접 비교 |

### P2 — 후속 고도화

| ID | 내용 |
| --- | --- |
| FE-P2-01 | 태블릿·데스크톱 배치 (현재 430px 열 가운데 배치) |
| FE-P2-02 | CSS 정리: `index.html` 인라인 3블록(약 600줄)과 외부 CSS 8개가 차례로 덮어씀 → 한 파일로 정리, 토큰 하나로 |
| FE-P2-03 | JS 공통화: `esc` 3중 정의(`app.js`·`integration.js`·`live-menus.js`), API 호출 래퍼 2개(`integration.js`의 `api()`는 `error.code`를 안 씀), 막대그래프 렌더러 2개 |
| FE-P2-04 | 시안 전용 코드 분리: 미리보기 시나리오(`scenario-picker`, `?screen=`, `?board`, `?error=`), `studio-header`, `developer.html`, `mobile-check.html` |
| FE-P2-05 | 요청 줄이기: 홈은 목록 → 순위를 순서대로 불러옴(느린 네트워크 3초/요청에서 목록+순위 6.2초), 대체 순위는 음식마다 timeline 요청(최대 20개) |
| ~~FE-P2-06~~ **해결(`3b4492f`)** | 검색 결과 50개 초과 시 "더 보기"(커서). 같은 감사에서 공공데이터 월별 신고 그래프(오래된 달부터 열려 최근 달이 숨음)와 신고 건수 `<strong>` 미닫힘도 고침(`80babc2`) — [최종 감사 FE-P2](../../reports/final-audit-2026-12-03/FE_P2_AUDIT.md) |
| FE-P2-07 | 음식 사진·설명 영역 (API에 없음 → 백엔드 결정 필요, 지금은 이름 첫 글자 카드) |
| FE-P2-08 | 애니메이션·전환 효과, 세부 디자인 |
| FE-P2-09 | 접근성 심화: 그래프의 표 형식 대체 텍스트, 스크린리더로 읽을 때 meta 문장 반복 줄이기 |
| FE-P2-10 | 이번 감사의 `browser_check.cjs`를 `frontend/tests/`로 옮겨 정식 회귀 테스트로 |

## 3. 코드 감사 결과 요약

| 항목 | 결과 |
| --- | --- |
| JavaScript 실행 오류 | 없음 (두 브라우저 실행 전체 `pageerror` 0) |
| 누락 이미지·리소스 | 없음 |
| 라우팅 | 해시 라우팅 정상: 새로고침 복원, 뒤로 가기(홈↔상세, 검색↔상세), 잘못된 ID → 찾을 수 없음 |
| API 응답 매핑 | 계약과 일치. 수정 전 문제는 `end_date`(FE-P0-01)뿐 |
| 하드코딩 음식 ID·가상 수치 | 운영 화면 코드에 `FOOD_…` 고정 없음. `integration.js`의 예시 파일 모드만 `FOOD_MOCK_…` 3개를 고정(Mock 전용, 표시됨). `app.js` 시안 메뉴·제품 2개는 하드코딩(시안 표시됨) |
| null/0, 미수집, 출처 합산, 신고 건수 표현 | 규칙 준수 (자동·브라우저 검사) |
| 긴 로딩·재요청 | 오류는 없음. 개선 여지 FE-P2-05 |
| 날짜·단위 | UTC 표시(FE-P1-04), 단위(게시물·트렌드 항목·건) 표시는 정상 |
| 용어·디자인 일관성 | FE-P1-06 |
| 터치 조작 | 390px 홈 32px 미만 대상 없음, `touch-action: manipulation` |
| 오류 후 복구 | 블록별 "다시 불러오기" 있음, 장애 해소 후 다시 불러오기로 복구 확인 |
| 저장 기록 손실 | FE-P1-01. 그 밖에는 알 수 없는 항목도 보존하고, 저장 실패 시 경고 |

## 4. 추가 확인 (`3da8800`): YouTube 영상·NAVER 검색 관심도

백엔드 담당 세션이 `d0c0356`을 병합한 뒤 상세 화면에 두 구역을 추가했다. 같은 커밋에서 확인한 내용이다.

| 항목 | 결과 |
| --- | --- |
| 프론트 테스트 | `data-core.test.cjs` 32/32, `test_server.py` 17/17, `live-dom.cjs`·`product-dom.cjs` 각 12검사 통과. `live-dom`에 영상·NAVER 검사 추가(버튼 전에는 NAVER를 호출하지 않음, 영상별 값과 약관 링크 표시) |
| Mock 서버 응답 | `/videos` → 200 `state=NOT_COLLECTED`(영상 0). `/search-interest` → 503 `not_available_in_mock`. `limit=0` → 400 |
| 실제 Chrome 390px (Mock) | 두 구역 모두 표시, 페이지 오류 0 ([캡처](../../reports/integration-audit-2026-12-01/browser/sections/mock-390-detail-videos-naver.png)). 영상: "아직 이 음식의 YouTube 검색 결과가 없어요. 0개라는 뜻이 아니에요." + YouTube 출처·약관 링크. NAVER: 조회하기 → "데이터 저장소를 지금 읽을 수 없어요. [DATA_UNAVAILABLE]"(FE-P1-11) |
| 개발 환경 문제 | Mock에 영상·NAVER 데이터가 없어 "데이터가 있는 상태"의 UI를 Mock으로 만들 수 없다. 예시 응답(`docs/app-api/examples`)도 없다 → 백엔드에 Mock 데이터·예시 추가 요청 |
| 실제 데이터 | 이번 갱신에서는 브라우저로 확인하지 않았다(NAVER 버튼은 외부 API를 호출하므로 소유자 승인 없이 누르지 않음) |

## 5. 추가 확인 (`bb7a731`): Mock 서버의 가상 YouTube 영상·NAVER 응답

| 항목 | 결과 |
| --- | --- |
| 프론트 테스트 | `data-core.test.cjs` 33/33, `test_server.py` 17/17, `live-dom.cjs`·`product-dom.cjs` 각 12검사 통과 |
| Mock `/videos` | 두쫀쿠·약과 200 `AVAILABLE` 5개(조회수 `null` 1·좋아요 `null` 1), 마라탕·탕후루 `NOT_COLLECTED`, 모두 `provider.origin=mock` |
| Mock `/search-interest` | 7d/30d/90d 모두 200, 점 7/30/90개, 마지막 2026-11-02 = 100, `provider {NAVER 데이터랩 (Mock), stored:false, origin:mock}`, 잘못된 기간 400 |
| 실제 Chrome 360·390px (Mock) | 영상 5개 표시, `null` → "비공개", 약관·개인정보 링크, 가로 넘침 없음, 페이지 오류 0. NAVER 7/30/90일 그래프 표시 ([영상](../../reports/integration-audit-2026-12-01/browser/sections/mock-390-detail-videos.png), [NAVER 7일](../../reports/integration-audit-2026-12-01/browser/sections/mock-390-detail-naver-7d.png), [90일](../../reports/integration-audit-2026-12-01/browser/sections/mock-390-detail-naver-90d.png)) |
| 새로 찾은 문제 | FE-P1-12: Mock 응답인데 NAVER 머리글이 "실제 조회", 영상·NAVER 머리글에 가상 표시 없음. NAVER 30·90일이 30·90칸 가로 스크롤(730px·2170px) → FE-P1-08에 포함 |

`ba566be`에서 FE-P1-12 해결을 다시 확인했다. 프론트 테스트는 33/17/12/12 통과했다. Chrome 390px Mock 두쫀쿠 화면에서는 `.live-mock-badge`가 2개 붙었고, NAVER 머리글은 "Mock · 가상 데이터 2026-10-04 ~ 2026-11-02 · 가상 응답 · NAVER에 조회하지 않음"이었다. 화면 어디에도 "실제 조회"가 없었고 페이지 오류는 0이었다([캡처](../../reports/integration-audit-2026-12-01/browser/sections/mock-390-detail-naver-mock-badge.png)).

## 6. FE-P1 수정 확인 (2026-12-02)

`2acf8e9`에서 FE-P1-01·03~10을 고쳤다. 수정 방법은 [FRONTEND_TASKS.md](FRONTEND_TASKS.md) 각 항목, 캡처와 결과 파일은 [reports/frontend-p1-2026-12-02](../../reports/frontend-p1-2026-12-02/).

| 검증 | 수정 전 (`4197535`) | 수정 후 |
| --- | --- | --- |
| 화면 폭별 실제 브라우저(Mock, 360~1280px) | `browser_check.cjs` 53개 중 52, 실패 1 = FE-P1-01 RISK CHECK | `frontend/tests/browser-check.cjs` **53/53** (RISK CHECK 통과) |
| 반응형·그래프(Mock, 320·360·390·430·1280px) | 30일 1028px/350px, NAVER 30일 730px·90일 2170px 가로 스크롤 | `frontend/tests/responsive-check.cjs` **41/41**: 가로 스크롤 0, 7/30/90일 관측·NAVER 그래프 모두 상자 안, 점 수 = API 점 수, 누른 막대 값 = API 응답 값, 콘솔 오류 0, 400 이상 응답 0 |
| `live-dom.cjs` | 12검사 | 12검사 + FE-P1 회귀(미리보기 6종 저장 유지, 근거 연결, 코드·UTC·B8 없음, 30일 30칸·라벨 밀도, 검색 120자 차단, 대체 목록 순위 번호 없음) |
| `data-core.test.cjs` | 33 | 37 (코드 표 전체·KST·검색 제한·라벨 밀도·대체 목록) |
| 실제 데이터(GCP 운영 화면, GET만) | 반응형 26개 중 0 (UTC, 요약 없음, 옛 그래프, 120자 검색 → 400) | `4e08c57` 배포 후 반응형 **26/26**, 폭별 점검 실제 모드 **44/44** |
| 첫 화면(390px) | 이름 아래 설명·모드·별칭 반복, 그래프는 아래 | 이름·Mock 배지 한 줄·출처별 최근 관측 요약이 첫 화면에 보임 ([320px](../../reports/frontend-p1-2026-12-02/after/320-detail-first.png), [390px](../../reports/frontend-p1-2026-12-02/after/390-detail-first.png)) |
