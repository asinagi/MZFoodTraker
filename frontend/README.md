# MZ제조기 모바일 프론트엔드

소규모 카페·디저트 매장 운영자가 유행 음식을 찾고(홈·검색), 출처별 관측 기록과 식품안전나라 신고 제품을 확인하고(상세), 검토를 이어가는(내 검토) 모바일 웹입니다. 빌드 없는 HTML·CSS·JavaScript이며 앱 데이터 API(`/api/v1`, 읽기 전용)를 씁니다.

팀원 인계 문서: [docs/handoff/FRONTEND_HANDOFF.md](../docs/handoff/FRONTEND_HANDOFF.md) (구조·API·규칙·문제 해결), [FRONTEND_TASKS.md](../docs/handoff/FRONTEND_TASKS.md) (할 일), [TEAM_WORKFLOW.md](../docs/handoff/TEAM_WORKFLOW.md) (브랜치·PR).

`frontend/` 밖(`food_trends/` 백엔드, `static/` 관리 화면, `docs/app-api/` 계약)은 이 영역에서 수정하지 않습니다.

## 실행 — Mock 데이터 (기본, 인증정보 불필요)

Python 3.12만 있으면 됩니다(추가 패키지 없음). 저장소 루트에서 터미널 두 개:

| | Windows (PowerShell) | macOS |
| --- | --- | --- |
| ① Mock API :8030 | `py -3.12 -m food_trends.app_mock` | `python3.12 -m food_trends.app_mock` |
| ② 프론트엔드 :8088 | `py -3.12 frontend\serve.py --api-port 8030` | `python3.12 frontend/serve.py --api-port 8030` |

http://127.0.0.1:8088 을 엽니다. ①은 처음 15~30초 걸립니다. 화면 상단·상세에 “Mock · 가상 관측 데이터”, 음식 이름에 `[MOCK]`이 보이면 Mock 연결입니다. Mock의 시계는 **2026-11-03 고정**이라 기간 날짜가 오늘과 다릅니다(정상).

Windows 한 번에 켜기(`.venv` 필요): `powershell -ExecutionPolicy Bypass -File scripts\ops\start-frontend.ps1 -Mock`, 끄기 `scripts\ops\stop-frontend.ps1`.

## 실행 — 실제 데이터 (백엔드 PC에서만)

운영 앱 API(:8020)는 백엔드 담당 PC의 루프백에서만 열립니다. 그 PC에서 백엔드가 켜져 있을 때 `py -3.12 frontend\serve.py --api-port 8020`(또는 `start-frontend.ps1`). 표시가 “DB 관측 기록 · 실시간 조회 아님”이 됩니다. 실행 전체 순서는 [RUN_GUIDE.md](../RUN_GUIDE.md).

`serve.py`는 `127.0.0.1`에만 바인딩하고, `--api-port`는 8020·8030만 받으며, 앱 API의 GET 경로만 프록시합니다(쓰기·관리 API·외부 주소 없음).

## 화면별 데이터

| 화면 | 데이터 |
| --- | --- |
| 홈 “지금 뜨는 음식” | `GET /api/v1/trends/rankings?source=instagram_graph&period=7d`. 순위가 비면(7일 연속 관측 없음) 음식별 `/timeline`의 최근 관측일 값으로 대체하고 그렇게 표시 |
| 홈 메뉴 목록 | `GET /api/v1/foods?sort=-last_observed_at&limit=20` + 커서 “음식 더 보기” (사진 대신 이름 카드) |
| 홈 출처별 수집 상태 | `GET /api/v1/sources/status` |
| 홈 요약 카드 | `/sources/status`의 출처별 마지막 성공(서버 `generated_at` 기준 "N분 전")과 승인 음식 수. 값이 없으면 —, 꾸며낸 값 없음 |
| 홈 순위 변화 | `/trends/rankings?source=instagram_graph&period=7d`를 지금과 `basis.previous_period.end_date`로 두 번 조회한 기울기 차트. 두 순위 모두에 있는 음식만 선으로 잇고, 이전 순위가 없으면 그리지 않음 |
| 홈 관심과 제품화 (화면에 들어올 때 불러옴) | 7일 순위 음식별 `/public-supply` → 가로 7일 게시물·세로 신고 제품 사분면(중앙값 기준선). 공공데이터 조회 전 음식은 빼고 이름을 적음. 동시에 최대 4건만 요청 |
| 홈 함께 확인되는 음식 (화면에 들어올 때 불러옴) | 음식별 `/instagram-insights`의 `co_foods`(30일 확인 게시물을 함께 쓴 승인 음식 쌍) → 네트워크 그래프. 동시에 최대 4건만 요청 |
| 검색 | `GET /api/v1/foods?q=` (대표명·승인 별칭) |
| 상세 `#/menus/{FOOD_ID}` | 탭 **최근 동향 · 장기 추세 · 시장 제품화 · 연관 관계 · 확인할 것**. `/foods/{id}`(병합 ID는 대상으로 이동), `/timeline`(`end_date`=API 시계의 오늘), `/metrics`(`end_date` 생략 = 어제까지), `/public-supply` |
| 상세 · 최근 동향 | 요약 카드(7일 게시물·변화, 마지막 관측, 신고 제품 수)와 출처별 관측 기록, `/foods/{id}/instagram-insights`(30일 확인 게시물의 게시물 유형 막대, 요일×시간 히트맵(KST), 최근 YouTube 영상) |
| 상세 · 장기 추세 | NAVER 검색 관심도(아래), `/foods/{id}/search-trends`("Google 트렌드 분석": 장기 추세·연관 검색어·비교·지역 탭, 조회 한 건씩 분석, 추정치는 따로 표시), `/foods/{id}/trends-explore`(운영자가 가져온 Google 트렌드 Explore CSV, 가져오기마다 따로 그림) |
| 상세 · 시장 제품화 | `/public-supply`의 `market`: 누적 신고 제품(월별, 48개월이 넘으면 연말 누계), 제조사 트리맵(상위 3곳 점유·HHI), 식품 유형 막대, 생산 여부 막대. 판매량·생산량이 아님 |
| 상세 · 연관 관계 | `instagram-insights`의 함께 쓴 음식 해시태그(승인·알려진 음식만, 그 밖은 개수만), `/public-supply`의 원재료 쌍 네트워크·빈도·첫 원재료(함량 아님) |
| 상세 · 최근 YouTube 영상 | `/foods/{id}/videos?limit=6` — 영상별 값 그대로(합산·순위 없음), YouTube 출처·약관·개인정보 링크. Mock은 두쫀쿠·약과만 가상 영상 5개(그 밖은 `NOT_COLLECTED`) |
| 상세 · NAVER 검색 관심도 | `/foods/{id}/search-interest?period=7d\|30d\|90d\|180d\|365d[&device=pc\|mo][&gender=f\|m][&age=10s\|20s\|30s\|40s\|50s\|60s]` — **버튼을 눌렀을 때만** 외부 조회, 상대값(그 요청의 최댓값 100, 검색량 아님), 저장 안 함. 180일·1년은 월요일 시작 주 단위(마지막 주는 진행 중 표시). 기기·성별·연령은 요청마다 따로 100으로 맞춰지므로 서로 비교하지 않음. Mock은 모든 음식에 가상 그래프(외부 호출 없음, `provider.origin: "mock"`) |
| 제품 자료 `#/product-evidence` | 식품안전나라 JSON 파일 가져오기(제품별 원재료 비교). 파일은 서버로 보내지 않음 |
| 내 검토 | 브라우저 localStorage `mz-maker:mobile-demo:v1`, 저장한 데이터 근거 `mz-maker:data-reviews:v1` |
| 로그인·가입·메일 | **시안** — 실제 인증 아님(계정 생성·비밀번호 저장·전송 없음) |

- 조회가 실패하면 오류와 “다시 불러오기”만 보여주고 예시 수치로 바꾸지 않습니다.
- `null`(미관측)은 —, 관측 결과 0은 0. 공공데이터 `NOT_COLLECTED`는 0건과 다르게 표시합니다.
- SNS 관측 기록과 식품안전나라 신고 건수는 서로 다른 섹션이며 합산하지 않습니다. 신고 건수는 판매량·생산량이 아닙니다.
- `end_date`는 기기 날짜가 아니라 `MZDataCore.serverToday(meta)`(응답 `meta.generated_at`의 KST 날짜)로 만듭니다.
- 버터떡·두바이 쫀득 쿠키(`butter`, `cookie`)는 화면 시안 메뉴입니다. 홈에서는 빠졌고, 이전에 저장한 검토 기록을 열 때만 시안 화면으로 보입니다.

## 검증

```powershell
node --test frontend/tests/data-core.test.cjs     # 40개
py -3.12 -B frontend/tests/test_server.py         # 18개
```

DOM·브라우저 검증은 jsdom·Playwright를 **저장소 밖**에 설치하고 `NODE_PATH`로 가리킵니다:

```powershell
# 한 번: mkdir $HOME\mz-test-tools; cd $HOME\mz-test-tools; npm init -y; npm install jsdom playwright
$env:NODE_PATH = "$HOME\mz-test-tools\node_modules"
node frontend/tests/product-dom.cjs               # 12개 검사
node frontend/tests/live-dom.cjs                  # 12개 검사 + FE-P1 회귀
$env:PYTHON = "py"; $env:CHROMIUM_PATH = "C:\Program Files\Google\Chrome\Application\chrome.exe"
node frontend/tests/product-flow.cjs              # 실제 Chrome 320·390px
```

macOS: `export NODE_PATH=~/mz-test-tools/node_modules PYTHON=python3.12 CHROMIUM_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"`. Windows의 `python3`는 Store 안내 프로그램일 수 있으니 `PYTHON`을 꼭 지정하세요.

화면 폭별(360~1280px)·장애·느린 네트워크 점검: Mock API와 `serve.py --port 8098 --api-port 8030`을 띄운 뒤 `node frontend/tests/browser-check.cjs mock http://127.0.0.1:8098 <출력 폴더>`(53개).
반응형·그래프 점검(320·360·390·430·1280px): `node frontend/tests/responsive-check.cjs http://127.0.0.1:8098 <출력 폴더> mock`(41개).

## 화면 용어

| 용어 | 뜻 |
| --- | --- |
| 관측 기록 | 출처(Instagram·Google 트렌드 RSS)에서 확인한 고유 콘텐츠 수. 관심의 단서이며 판매량이 아님 |
| 확인된 게시물 / 트렌드 항목 | 관측 기록의 단위. 출처마다 다르며 서로 합산하지 않음 |
| 신고 제품 | 식품안전나라 품목제조보고에 신고된 제품 수. 판매량·생산량이 아니며 관측 기록과 합산하지 않음 |
| 미관측 (—) | 그 날·기간을 관측하지 않음. 0건과 다름 |
| 관측 0건 (0) | 관측했고 결과가 0건 |
| n건 이상 | 수집 쪽수 상한에 걸려 실제보다 작을 수 있는 값 |
| 진행 중 | 아직 끝나지 않은 오늘(또는 이번 주) 값 |
| NAVER 검색어 트렌드 | 누를 때만 조회하는 상대값(기간 최댓값=100), 저장하지 않음. 검색량이 아님 |
| Google 트렌드 Explore | 운영자가 Google 트렌드 화면에서 내려받아 가져온 CSV. 파일마다 따로 0~100으로 맞춰진 상대값이라 서로 잇거나 비교하지 않음. `<1`은 0이 아님 |
| HHI | 제조사 집중도(점유율 제곱합, 0~1). 신고 제품 수 기준이며 매출 점유율이 아님 |

## 배포와 한계

`python frontend/build_static.py`는 frontend/dist/를 생성합니다(`developer.html`, `mobile-check.html` 제외). 정적 배포본에는 API 프록시가 없어 목록·상세가 오류 상태로 보입니다(가상 수치로 대체하지 않음). 공개 API·HTTPS는 백엔드 과제입니다. 기존 개인 Sites ID, 배포 자격정보, Git 이력은 이관하지 않습니다. 현재 계정은 시안, 검토 저장은 브라우저 로컬이며 앱 API는 읽기 전용입니다.
서비스 화면과 API의 연결 범위는 [SERVICE_FLOW.md](SERVICE_FLOW.md)를 참고하세요.
