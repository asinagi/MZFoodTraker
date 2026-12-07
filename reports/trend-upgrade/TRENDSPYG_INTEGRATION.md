# trendspyg 통합 검토 — 결론: 운영 활성화 보류

작성 2026-12-07 · 대상: MZFoodTraker 소유자·개발자 · 검토 대상: trendspyg 1.9.0(MIT, PyPI 휠을 내려받아 코드를 직접 읽음, 실행하지 않음)

## 1. 결론
trendspyg는 **서버에 설치하지 않았고 호출하지도 않습니다.** 과거 검색 추세 작업은 대기열에 `WAITING_PROVIDER` 상태로 쌓이며, 그동안은 관리자가 올린 Google Trends 수동 CSV를 씁니다(BACKFILL_REPORT.md).

이유는 요청서의 금지 사항에 해당하기 때문입니다. 요청서는 "브라우저 식별 위장"을 금지하는데, trendspyg의 두 엔진이 모두 신원을 숨깁니다.

| 엔진 | 확인한 코드 | 판단 |
|---|---|---|
| HTTP 엔진(`explore/_http.py`) | `requests` 세션에 `User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) ... Chrome/131.0.0.0 Safari/537.36`을 붙여 Python 요청을 데스크톱 Chrome처럼 보이게 함. 홈 페이지에서 쿠키를 받아 같은 세션으로 재사용 | 브라우저 식별 위장 → 금지 |
| 브라우저 엔진(`explore/_engine.py`) | `--disable-blink-features=AutomationControlled`, `excludeSwitches: enable-automation`(주석: "webdriver 흔적을 줄여 새 IP에서 도움이 됨"). `_cookies.py`는 이전 세션의 Google 쿠키를 저장해 다음 세션에 주입("새 방문자가 아니라 단골처럼 보이게") | 탐지 회피 → 금지. 또한 robots.txt가 금지한 `/trends/explore?`를 엶 |
| 의존성 | `selenium>=4.15.0`이 필수 의존성 | HTTP 엔진만 써도 selenium이 서버 이미지에 들어감 |

## 2. 검토한 대안
| 대안 | 상태 | 이유 |
|---|---|---|
| 같은 내부 엔드포인트(`/trends/api/explore`, `/trends/api/widgetdata/*`)를 정직한 User-Agent로 부르는 자체 클라이언트 | 만들지 않음, 호출하지 않음 | trends.google.com/robots.txt는 `/explore?`와 `/trends/explore?`만 금지하므로 `/trends/api/`는 robots.txt상 금지는 아닙니다. 그러나 공개 문서가 없는 내부 API라 비공식 출처이고, 비공식 출처는 소유자 승인 전에는 쓰지 않는다는 기존 운영 규칙이 있습니다. trendspyg 문서도 "IP가 바빠지면 Google이 새 방문자를 첫 요청부터 429로 거절"한다고 적고 있어, 위장 없이 GCP 고정 IP에서 안정적으로 동작한다는 보장도 없습니다 |
| Google Trends API(공식, 알파) | 소유자 신청 필요 | developers.google.com/search/apis/trends: 알파 테스터 신청서로만 접근 |
| Google Trends 수동 CSV 내보내기 | 운영 중 | 관리자가 공식 화면에서 내려받아 올림. 점수 엔진이 배치 단위로 읽음(배치끼리 이어 붙이지 않음) |
| GDELT DOC 2.0 | 사용 안 함 | 한국어 키워드 빈 응답, 429 다수(SOURCE_AUDIT.md) |

## 3. 준비된 것(제공자가 승인되면 바로 쓰는 부분)
- **작업 대기열 `tr_jobs`:** 음식 승인(자동·수동)이나 임시 추적 시작 때 `TS_90D`·`TS_12M`·`TS_5Y`·`RELATED`·`REGION` 작업을 만듭니다. 임시 추적은 `TS_90D`·`RELATED`만 만듭니다. `job_key`로 멱등하게 만들고, 임대(lease)와 재시도 칸이 있습니다.
- **시계열 저장 `tr_series_points`:** 배치 단위로 저장합니다. 한 배치의 0–100 지수는 그 배치 안에서만 비교하고, 서로 다른 요청의 지수를 이어 붙이거나 음식끼리 비교하지 않습니다.
- **설정 `backfill`:** 종류별 갱신 주기는 90일 매일, 12개월 7일, 5년 30일, 관련어·지역 7일입니다. 동시 실행은 1이고, 차단되면 24시간 멈춥니다.
- **제공자 판정:** 제공자가 `ACTIVE`일 때만 작업이 `QUEUED`가 됩니다. 지금은 활성화할 수 있는 제공자가 없어, 스위치 하나로 실행기 없는 작업이 `QUEUED`에 쌓이는 일도 없도록 스위치를 없앴습니다.

## 4. 소유자 결정 사항
1. Google Trends API 알파 신청 여부. 승인되면 그 API용 실행기를 붙입니다(공식 문서의 형식 확인 후).
2. 비공식 내부 엔드포인트를 위장 없이 소량(하루 12회 이하, 요청 간 2분 이상) 쓰는 자체 클라이언트를 허용할지 여부. 허용하면 GCP 서버에서 먼저 소량 검증을 하고, 429나 CAPTCHA가 나오면 그 자리에서 중단하고 결과를 보고합니다.
