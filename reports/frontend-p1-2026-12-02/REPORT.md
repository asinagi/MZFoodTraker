# 잔여 프론트엔드 결함 해결 및 NAVER 신규 수집원 연동 (2026-12-02)

작업 브랜치 `feat/frontend-p1` (worktree `D:\mz-wt-disc`). 수정 커밋 `2acf8e9`(FE-P1 전체), `2990382`(FE-P1-07 출처 이름), `c447923`(NAVER 카페), `6d17ebf`(날짜 고정 테스트), 문서 `c6aae2a`. 중복 확인: 브랜치통합 세션·배포 세션(mz-68 → mz-e5) 모두 FE-P1·NAVER 신규 API를 진행하지 않음을 확인한 뒤 시작했다.

## 1. FE-P1 결함별 기존 문제와 수정

| ID | 기존 문제 (근본 원인) | 수정 |
| --- | --- | --- |
| FE-P1-01 | `?session=member` 등 미리보기 주소가 시안 기록(butter·cookie)을 만들고 `persistMobile`이 그대로 localStorage에 써서 실제 검토 기록을 덮어씀 | 미리보기 파라미터(`session`·`state`·`error`·`sheet`·`screen`·`board`)나 미리보기 버튼이면 `previewMode` → 저장 건너뜀, 화면 위 "저장되지 않음" 안내 |
| FE-P1-03 | `metricView`·관측 패널·상태표가 API enum(`CURRENT_PERIOD_INSUFFICIENT`, `COMPLETE`, `POLICY_BLOCKED` 등)을 그대로 출력 | `data-core.js` `CODE_LABELS`/`codeLabel()` 한 곳에서 한국어로(계약의 모든 값 테스트), 모르는 값은 "확인 필요"(원문은 `title`) |
| FE-P1-04 | `when()`이 ISO 문자열을 잘라 "… UTC"로 표시 | `formatKst()` → "12월 1일 16:17"(다른 해면 연도), 일자 필드는 그대로 |
| FE-P1-05 | 120자 검색이 API로 가서 "[INVALID_PARAMETER]", 연결 실패 문구에 `serve.py`·포트 | `maxlength="100"` + `searchQuery()`가 요청 전에 차단(붙여 넣은 링크 포함), 사용자 문장에서 코드·파일명·포트 제거(개발자 안내는 `console.warn`, 코드는 `error.code`·`title`) |
| FE-P1-06 | 탭 "검색 관심", 하단·시안·출처 시트의 "검색 관심", "B8 음식"·"B8 응답", API 문구 "B8 집계" | 탭 "관측 기록 / 신고 제품 / 확인할 것", "NAVER 검색어 트렌드", 사용자 문구의 B8 제거, API `availability_reason`도 "관측 기록 집계"로, README에 용어 표 |
| FE-P1-07 | "내 검토"(`mz-maker:mobile-demo:v1`)와 "저장한 데이터 근거"(`mz-maker:data-reviews:v1`)가 연결되지 않음 | 내 검토 상세에 같은 `food_id`(시안 메뉴는 `prototype:<key>`)의 관측 스냅숏·제품 후보를 **읽기 전용**으로 표시 + "근거 자세히 보기". 저장 형식 변경·이전·삭제 없음 |
| FE-P1-08 | 30px 막대를 flex로 나열 → 30일 1028px/350px, NAVER 30일 730px·90일 2170px 가로 스크롤, 최근 날짜가 화면 밖 | 공통 `chartHtml()`: 점마다 그리드 한 칸으로 상자 폭에 맞춤(점 제거·합치기 없음), 날짜 라벨 ≤7개(최근 날짜 항상), 값 라벨은 ≤7점이면 전부·그 외 최대·최근, 누르기·끌기·좌우 화살표로 그 날의 **API 값 그대로** 표시, "날짜별 값 전체 보기" 표, 진행 중인 날 빗금, Mock 배지 유지 |
| FE-P1-09 | 머리말에 데이터 모드·응답 시각·Mock 안내가 세 번 반복, 그래프는 첫 화면 아래 | 이름 + 모드 한 줄(Mock 배지) + 출처별 최근 관측 요약(합산 없음, 신고 제품 따로), 별칭 접기, 음식 ID·응답 시각·안내는 "자료 출처" 시트 |
| FE-P1-10 | 7일 순위가 없을 때 대체 목록이 쪽수 상한 값·전체 관측 값·진행 중인 오늘 값을 한 순위로 정렬 | 순위 번호 없음, 완결된 최근 관측일순(같으면 이름순), 상한 값은 "n건 이상", 오늘 값은 "오늘 수집 중"으로 따로 |

## 2. 수정 전후 증거

| 검증 | 수정 전 | 수정 후 |
| --- | --- | --- |
| 실제 Chrome 폭별 점검(Mock, 360·375·390·430·768·1280px) | 53 중 52 (실패: FE-P1-01 RISK CHECK) [`before/browser-check-result.json`](before/browser-check-result.json) | 53/53 [`after/browser-check-result.json`](after/browser-check-result.json) |
| 반응형·그래프(Mock, 320·360·390·430·1280px) | — (감사: 30일 1028px, NAVER 90일 2170px) | 41/41, 가로 스크롤 0, 누른 막대 = API 값, 페이지 오류 0, 400 이상 응답 0 [`after/responsive-result.json`](after/responsive-result.json) |
| 실제 데이터(GCP 운영 화면, 읽기 전용, NAVER 버튼 안 누름) | 26 중 0: UTC 표시, 요약 없음, 옛 그래프, 120자 검색 → API 400 | **26/26** (가로 스크롤 0, 콘솔·페이지 오류 0, 400 이상 0) [`real-after/responsive-result.json`](real-after/responsive-result.json) · 폭별 화면 점검 실제 모드 **44/44** [`real-after/browser-check-result.json`](real-after/browser-check-result.json) |

캡처: 상세 첫 화면 [수정 전 390px](before/390-2-detail.png) → [320px](after/320-detail-first.png)·[390px](after/390-detail-first.png)·[1280px](after/1280-detail-first.png), 30일 [전](before/390-detail-30d.png) → [후](after/390-observations-30d.png), NAVER 90일 [전](../integration-audit-2026-12-01/browser/sections/mock-390-detail-naver-90d.png) → [후 360px](after/360-naver-90d.png), 검색 120자 [전](before/390-search-too-long.png) → [후](after/390-search-too-long.png), [내 검토 근거 연결](after/390-review-linked-evidence.png), [미리보기 안내](after/390-preview-notice.png).

브라우저 점검의 콘솔 오류 12건은 모두 일부러 만든 상황(없는 음식 404, 장애 503, 서버 중지 502)이며, 수정 전에만 있던 400(120자 검색)은 사라졌다.

## 3. 전체 테스트 결과

| 테스트 | 결과 |
| --- | --- |
| `data-core.test.cjs` | 37/37 (33 → 37: 코드 표·KST·검색 제한·라벨 밀도·대체 목록) |
| `test_server.py` (프록시) | 17/17 |
| `live-dom.cjs` | 12검사 + FE-P1 회귀(미리보기 6종 저장 유지, 근거 연결, 코드·UTC·B8 없음, 30일 30칸·라벨, 검색 차단, NAVER 값 표시) 통과 |
| `product-dom.cjs` | 12검사 통과 |
| `product-flow.cjs` (실제 Chrome 320·390px) | 통과 |
| `check_b8.py` (Mock B8) | 통과 |
| API 계약 (`app_contract --check`) | 최신 (예시·OpenAPI 재생성: `availability_reason` 문구만 변경) |
| 관리자 화면 브라우저 검사 (`admin_discovery_browser_check.py`) | 8/8 (NAVER 3회 요청: 뉴스·블로그·카페, 저장 없음) |
| 전체 오프라인 회귀 (`4e08c57`) | **636개 / 실패 0 / 오류 0**, 건너뜀 199(Oracle 전용) ([요약](regression/offline-test-summary.json)) |
| 전체 Oracle 회귀 (MZ_TEST, 잠금, `4e08c57`) | **834개 / 실패 0 / 오류 0**, 건너뜀 1(배포 테스트의 POSIX 심볼릭 링크 — Windows에서 불가) ([요약](regression/oracle-test-summary.json)) |

첫 전체 Oracle 실행은 829개 중 실패 1이었다: `test_public_supply`의 일일 갱신 테스트가 `now`를 2026-12-01로 고정했는데 `fetched_at`은 실제 시계로 찍혀 2026-12-02부터 실패(운영 코드는 둘 다 실제 시계라 정상). 테스트를 실제 날짜 기준으로 고치고(`6d17ebf`) origin/main(`726dd9b`)을 병합한 뒤 처음부터 다시 돌렸다. 두 번째 실행은 808개 중 오류 172개로 끝났는데, 전부 `TransientError: connection_or_timeout`이었다(배포 세션의 복원 훈련이 같은 시간에 두 번째 Oracle 컨테이너를 띄워 WSL 메모리가 부족했고, 그 뒤 Windows 재부팅으로 컨테이너가 멈춤; [요약](regression/oracle-interrupted-summary.json)). 컨테이너를 다시 켜고 세 번째로 처음부터 돌린 결과가 위 표다. 부분 재실행을 전체 통과로 치지 않았다.

## 4. NAVER 신규 API 연동 상태 (2026-12-02 실제 호출, 기존 앱·`.env` 키)

| API | 인증·실제 응답 | 한도 | 약관상 허용 범위 | 연동 |
| --- | --- | --- | --- | --- |
| 뉴스 검색 | HTTP 200 (12-01 확인, 총 21,976건) | 검색 API 하루 25,000회 | 결과를 그대로 보여 주는 것은 허용, 저장(캐시 포함)·가공·재배포 금지(API HUB 약관 7.3③) | 관리자 후보 검토의 "NAVER 뉴스·블로그·카페 확인" (누를 때만, 저장 없음) |
| 블로그 검색 | HTTP 200 (총 899,683건) | 같음 | 같음 | 같음 |
| 카페 검색 | **HTTP 200 (총 116,761건, 필드 title·link·description·cafename·cafeurl, 날짜 없음)** | 같음 | 같음 | **이번에 추가** (`c447923`) |
| 쇼핑인사이트 | **HTTP 401 "요청한 API는 이 Application에서 활성화되어 있지 않습니다"** | 월 50,000회(데이터랩과 별도) | 요청마다 기간 최댓값=100으로 다시 매기는 상대값, 저장 금지 조항 동일 | **미연동** (인증 불가, 검증 못 한 기능은 만들지 않음) |

발견 파이프라인 연결: 뉴스·블로그·카페 본문에서 음식명을 뽑아 저장하는 것은 7.3③의 "저장·가공"에 해당하므로 하지 않았다. 대안은 (1) Instagram 공동 해시태그·식품안전나라 신규 신고로 후보를 만들고 (2) 관리자가 후보를 검토할 때 NAVER 세 검색을 독립 근거로 그 자리에서 확인하는 것(저장은 날짜·호출 수뿐). 쇼핑인사이트도 같은 조항 때문에 "추적(저장된 시계열)"은 불가하며, 활성화 후 가능한 것은 상세 화면의 NAVER 검색어 트렌드 버튼처럼 누를 때 조회·표시뿐이다. 추가 과금 없음(모두 무료 한도 안).

## 5. 사용자 설정·인증정보

1. 쇼핑인사이트를 쓰려면 NAVER API HUB 콘솔에서 기존 FoodTrendTracker Application에 "쇼핑인사이트"를 추가(키는 그대로). 추가해도 저장 추적이 아니라 누를 때 조회만 가능하다는 점을 확인한 뒤 요청해 주면 구현·검증한다.
2. 카페 검색은 이미 동작(추가 설정 없음). 관리자 확인 1회 = NAVER 3회, 하루 100회 기록 한도(`NAVER_SEARCH_DAILY_LIMIT`)는 약 33번 확인.

## 6. GCP 배포 반영

- 배포 세션(mz-e5)이 `deploy/vm/update.sh`로 `4e08c57`을 배포(상태 정상, 되돌림 대상 `726dd9b`). 수집은 계속 live-automatic.
- 확인: 운영 화면의 `live-menus.js`에 `formatKst`, `data-core.js`에 `chartHtml`이 있음(새 코드). 실제 데이터 반응형 점검 26/26, 폭별 화면 점검 44/44.
- 실제 데이터 캡처(390px): [첫 화면](real-after/390-detail-first.png) — 약과, "DB 관측 기록" 한 줄, 출처별 요약(Instagram "게시물 7건 이상 · 진행 중", 신고 제품 "1000건 이상"), [30일 그래프](real-after/390-observations-30d.png), [홈 대체 목록](real-after/390-home.png) — 순위 번호 없이 최근 관측일순, "99건 이상", "오늘 수집 중 (지금까지 42건 이상)". 수정 전 홈: [real-before/390-home.png](real-before/390-home.png).
- 관리자 화면(카페 검색 포함)은 서버 내부 주소라 공개 점검 대상이 아니며, 대역 검사(8/8)로만 확인했다.

## 7. 운영 DB와 자동 수집

- 이 PC: 자동 수집 꺼짐(2026-12-01 18:23 UTC 중지, `collection-moved-to-cloud` 표시 파일로 `-Collect` 거부). 이번 작업에서 로컬 운영 DB 쓰기·외부 수집 없음.
- 운영(GCP): 배포 세션이 운영하는 수집기만 동작(live-automatic). 이번 작업은 운영 DB에 쓰지 않았고, GCP 확인은 공개 화면 GET만 했다(NAVER 버튼 안 누름).
- NAVER 확인 호출: 카페 1·쇼핑인사이트 2(401)회. 운영 DB·원장에 기록하지 않음.

## 8. SHA

- 코드 반영·배포: `main` = `origin/main` = **`4e08c57`** (GCP 서버 동일).
- 이 보고서 커밋은 그 위의 문서 전용 커밋이며, 최종 SHA는 전달 메시지에 적는다.

## 9. 남은 결함·미구현

- 쇼핑인사이트: Application 미활성(401) — 사용자 조치 필요, 그 뒤에도 저장 추적은 약관상 불가.
- FE-P2(태블릿 2열, CSS 정리, 공통 모듈화, 시안 코드 분리, 더 보기, 사진 등)는 그대로 남음. FE-P2-10은 일부(브라우저 점검을 `frontend/tests/`로 이관).
- 두 검토 저장소는 합치지 않았다(읽기 전용 연결). 서버 저장·기기 간 동기화는 백엔드 API가 먼저 필요.
- 실제 데이터에서 NAVER 그래프는 버튼을 눌러야 해서(유료 전환·한도 보호) 자동 점검에서는 Mock으로만 확인했다.
