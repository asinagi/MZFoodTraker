# 오픈소스 분석: trendspyg, google-trends-browser-fetch

작성 2026-12-07 · GT-PIPELINE-1 · 대상: 이 저장소의 운영자와 개발자

두 저장소를 내려받아 코드를 읽기만 했습니다. 실행하지 않았고 Google에 요청도 보내지 않았습니다. 오픈소스 라이선스는 코드를 쓸 권리일 뿐이며, Google 원천 데이터에 접근할 권한을 주지 않습니다. 그래서 접근 경로는 [COLLECTION_POLICY.md](COLLECTION_POLICY.md)에서 경로마다 따로 판단했습니다.

## 1. 기준 버전과 라이선스

| 저장소 | 기준 커밋 | 버전 | 라이선스 | 저작권 표시 |
|---|---|---|---|---|
| trendspyg (github.com/flack0x/trendspyg) | `9f07b2573e7287df85df9202da206569024723e9` | 1.9.0 | MIT | (c) 2025 AM |
| google-trends-browser-fetch (github.com/wan-huiyan/google-trends-browser-fetch) | `e9f4adbf96ceae1529da5fcce832b621df04b099` | 태그 없음 | MIT | (c) 2026 Huiyan Wan |

가져온 코드가 있는 두 파일에는 원문 MIT 고지 전문과 커밋을 넣었습니다(`food_trends/gt_parsers.py`, `food_trends/gt_stitch.py`, 각 파일의 `UPSTREAM` 상수).

## 2. 각 저장소가 하는 일

### trendspyg 1.9.0

| 영역 | 파일 | 내용 | 판단 |
|---|---|---|---|
| RSS 급상승 | `rss_downloader.py` | trends.google.com 공개 RSS | 이미 `google_trends_rss` 수집기가 있어 쓰지 않음 |
| Explore HTTP 엔진 | `explore/_http.py`, `_engine.py` | `/trends/api/explore`, `/trends/api/widgetdata/*`를 `requests`로 호출. 데스크톱 Chrome User-Agent(`Chrome/131`)를 붙이고 홈페이지 쿠키를 먼저 받음. 거절되면 300초 동안 브라우저 엔진으로 넘어감 | **가져오지 않음**: 식별 위장, 거절 뒤 다른 경로로 우회 |
| Explore 브라우저 엔진 | `downloader.py`, `explore/_cookies.py` | Selenium Chrome, `--disable-blink-features=AutomationControlled`, `enable-automation` 스위치 제거, `navigator.webdriver` 숨김 | **가져오지 않음**: 자동화 흔적 숨김, robots.txt가 막은 `/trends/explore?` 접근 |
| 위젯 파서 | `explore/_parsers.py` | `)]}',` 제거, multiline·comparedgeo·relatedsearches JSON을 표로 변환 | **순수 함수만 이식**(아래 3절에서 결함 수정) |
| 정규화·내보내기 | `normalize.py` 등 | 출력 형식 변환 | 우리 공통 모델이 대신함 |

### google-trends-browser-fetch

| 영역 | 파일 | 내용 | 판단 |
|---|---|---|---|
| 수집 | `cloud-run-google-trends-scraper/fetch_playwright.py`, `fetch_related_queries.py`, `create_storage_state.py` | Playwright로 Explore 화면을 열고 내보내기 버튼을 누름. 로그인한 `storage_state`를 재사용하고 `AutomationControlled`를 끔. 429를 만나면 최대 600초까지 지수 백오프로 다시 시도 | **가져오지 않음**: robots.txt 금지 경로, 로그인 세션 재사용, 차단 뒤 재시도 |
| 실행 환경 | `main.py`, `main_related.py`, `project.toml`, `bq_*.py` | Cloud Run 작업과 BigQuery 적재 | **가져오지 않음**: 신규 GCP 과금 서비스 금지. 기존 VM·Oracle에 맞춤 |
| 기간 분할 | `plan_chunks.py` | 긴 기간을 겹치는 일별 창으로 나눔 | **순수 함수 이식** (`gt_stitch.plan_chunks`) |
| 이어 붙이기 | `stitch_daily.py`, `references/stitching-math.md` | 겹침 구간의 비율 중앙값으로 창을 잇고, 주간 기준 조회로 척도를 맞춤 | **수식만 이식**하고 판정 기준은 새로 만듦(3절) |

## 3. 이식하면서 고친 결함

어느 저장소도 우리 데이터 규칙(빈 값과 0을 구분, 보정 실패 시 채우지 않음)을 지키지 않았습니다. 이식한 순수 함수에서 아래를 고쳤습니다.

| 출처 | 원래 동작 | 문제 | 우리 구현 |
|---|---|---|---|
| trendspyg `_parse_multiline` | `hasData=false`인 점을 0으로 씀 | 데이터 부족을 "관심 0"으로 바꿈 | `NO_DATA` 상태, 값 없음(`gt_parsers._cell`) |
| trendspyg `_parse_comparedgeo` | `hasData=false` 지역을 버림 | 어느 지역이 비었는지 사라짐 | 지역을 남기고 `NO_DATA` |
| trendspyg 파서 | `"<1"`을 0으로 읽음 | 0보다 큰 값을 0으로 만듦 | `BELOW_ONE` 상태로 원본 보관. 분석할 때만 0.5 |
| trendspyg | 관련 주제(topics) 파서 없음 | — | `parse_relatedsearches(..., topics=True)`, `topic_mid`·`topic_type` 보관 |
| trendspyg | `isPartial` 무시 | 진행 중인 마지막 구간이 하락처럼 보임 | `partial` 표시, 분석에서 제외 |
| gtbf `stitch_daily` | 주간 보정 때 ISO 주로 묶음 | Google 주간 값은 일요일 시작이라 6일 어긋남 | 기준 조회의 주 시작일 그대로 7일씩 묶음 |
| gtbf | 겹침이 없거나 0뿐이면 비율·배율 1.0으로 대신 이음 | 실패를 성공처럼 이어 붙임 | 실패 코드와 함께 저장, 점을 만들지 않음 |
| gtbf | 겹침 3일 미만일 때만 경고 | 사실상 검사 없음 | 겹침 15일 이상, 둘 다 0보다 큰 날 10일 이상 |
| gtbf | 이음새 비율들의 표준편차(`std_ratio`)로 품질 판단 | 서로 다른 이음새의 비율은 원래 달라 품질과 무관 | 한 이음새 안 일별 비율의 상대 중앙 절대편차(흔들림) ≤ 0.35 |
| gtbf `renormalize` | 값이 평평하면 50으로 채움 | 없는 값을 만듦 | 재정규화하지 않음. 주간 기준 척도 그대로 |
| gtbf | `"<1"`을 0.5로 계산에 사용 | 이음 비율이 0.5 근처에서 크게 흔들림 | 이음 비율은 둘 다 정수 값 > 0인 날만 사용 |

판정 기준값(창 90일, 겹침 30일 등)은 우리 데이터로 검증했습니다. 결과는 [TEST_RESULTS.md](TEST_RESULTS.md) 3절에 있습니다.

## 4. 가져오지 않은 것

- 요청을 보내는 코드: HTTP 세션, 쿠키, User-Agent, Selenium, Playwright, 로그인 상태 파일. 이 저장소에는 Google에 요청을 보내는 Explore 코드가 없습니다.
- selenium·playwright·requests 의존성. 서버 이미지에 추가하지 않았습니다.
- Cloud Run, BigQuery, Cloud Storage 코드.
- 재시도·백오프 루프. 우리 정책은 429·CAPTCHA·차단을 만나면 그 자리에서 멈추고 회로를 엽니다.
