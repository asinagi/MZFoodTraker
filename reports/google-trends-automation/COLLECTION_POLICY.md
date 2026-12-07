# 수집 정책: Google Trends Explore 접근 경로별 판단

작성 2026-12-07 · GT-PIPELINE-1 · 대상: 이 저장소의 운영자와 소유자

## 1. 확인한 근거

- `https://trends.google.com/robots.txt` (2026-12-07에 읽음, 사본: `tests/fixtures/google_trends_robots.txt`):

  ```
  User-agent: *
  Disallow: /explore?
  Disallow: /trends/explore?
  ```

  조회 조건이 붙은 Explore 화면만 막혀 있습니다. `/trends/api/*`는 적혀 있지 않습니다. 적혀 있지 않다고 해서 허용 문서가 있는 것은 아니므로 **불명확**으로 분류합니다(금지로 보지도 않음).
- Google 서비스 약관: robots.txt 등 기계 판독 지침을 어기는 자동화된 방식으로 콘텐츠에 접근하는 것을 금지합니다.
- Google Trends 도움말: 데이터를 쓸 때 출처 "Data source: Google Trends"를 표시합니다. 앱 화면과 API 응답(`attribution`)에 넣었습니다.
- Google Trends API(공식, 알파): `developers.google.com/search/apis/trends`. 알파 테스터 신청서를 내야만 접근할 수 있습니다.

## 2. 경로별 판단

| 경로 | 방식 | robots.txt | 판단(source_policy) | 이 저장소의 상태 |
|---|---|---|---|---|
| 관리자 수동 CSV | 운영자가 브라우저로 Explore를 열고 내보내기 버튼으로 받은 파일을 관리 화면에 올림 | 사람의 일반 사용 | `trends_explore_manual` **ACTIVE** | 사용 중. 유일한 실제 입력 |
| Explore 화면 자동화 (`/trends/explore?…`, Playwright·Selenium·확장 프로그램) | 브라우저 자동 조작 | **금지** | `trends_explore_browser` **BLOCKED_POLICY** | 코드 없음 |
| trendspyg HTTP·브라우저 엔진 | Chrome User-Agent 위장, 자동화 흔적 숨김, 거절 시 브라우저로 우회 | HTTP 경로는 적혀 있지 않음, 브라우저 경로는 금지 | `trends_explore_trendspyg` **BLOCKED_POLICY** | 코드 없음, 파서만 이식 |
| 자체 HTTP 클라이언트 (`/trends/api/explore`, `/trends/api/widgetdata/*`) | 정직한 User-Agent로 내부 위젯 API 호출 | 적혀 있지 않음 | `trends_explore_direct_http` **BLOCKED_POLICY**(허용 여부 불명확 → 요청하지 않음) | 코드 없음 |
| 자동완성 (`/trends/api/autocomplete`) | 내부 API | 적혀 있지 않음 | 위와 같은 이유로 불명확 | 쓰지 않음 |
| Google Trends API (공식, 알파) | 공개 API | 해당 없음 | `trends_api_official` **NOT_CONFIGURED** | 어댑터 자리만 있음(구현 없음) |
| 급상승 RSS | 공개 RSS | 허용 | `google_trends_rss` ACTIVE | 기존 수집기(이번 작업과 별개) |

## 3. 자동 어댑터가 요청하려면 통과해야 하는 관문

`food_trends/gt_adapters.authorize()`가 요청 직전에 아래를 모두 확인합니다. 하나라도 걸리면 요청하지 않고 사유를 남깁니다(`gt_events`, 관리 화면).

1. 정책: source_policy 항목이 ACTIVE일 것. 코드 변경과 검토로만 바뀌고, 환경 변수로는 켤 수 없습니다.
2. 운영 스위치: `GT_ADAPTER_<이름>=true`.
3. 구현: 요청 코드가 있을 것. 지금은 모든 자동 어댑터에 구현이 없습니다.
4. 회로: 닫혀 있을 것. 429, CAPTCHA·"unusual traffic" 화면, 403, 로그인 요구를 만나면 회로가 열리고 그 실행이 멈춥니다. 다시 닫는 것은 관리자가 확인 내용(사유)을 적을 때뿐이며, 자동 재시도는 없습니다.
5. 하루 한도: `GT_DAILY_REQUESTS`(기본 0, 곧 요청 0건). 제공처가 문서로 정한 한도를 보고 정합니다.
6. robots.txt: 그 실행에서 받은 robots.txt가 해당 경로를 허용할 것. 받지 못했으면 허용하지 않은 것으로 봅니다.

관리 화면은 이 관문을 통과할 때만 "연결됨"으로 표시합니다. 지금 자동 어댑터 4개(공식 API, trendspyg, 직접 HTTP, 브라우저)는 모두 1번에서 거절됩니다(정책 BLOCKED_POLICY 또는 NOT_CONFIGURED).

작업 스케줄러(`GT_JOBS_ENABLED`)도 기본값은 꺼짐입니다. 켜더라도 허가된 제공처가 없으면 작업은 "제공처 대기"로 남고, 같은 조회의 CSV가 들어오면 그 배치로 완료됩니다.

## 4. 지키는 제한

- CAPTCHA, 차단, 요청 제한, 인증 요구를 우회하지 않습니다. 다른 경로로 넘어가거나 백오프 후 재시도하지 않습니다.
- 브라우저 식별을 위장하지 않고, 로그인 세션을 재사용하지 않습니다.
- 로컬 PC에서 자동 수집기를 실행하지 않습니다. 운영 수집은 GCP VM에서만 합니다. PC 보조 도구(`deploy/vm/trends_explore_guide.py`)는 운영자가 직접 링크를 열고 받은 파일을 올리는 일만 돕습니다.
- 검색어라는 이유만으로 음식으로 승인하지 않습니다. 관련 검색어는 관리 화면의 "제안"으로만 나오고, 운영자가 "후보로 올리기"를 눌러도 기존 후보 검토 대기열에 들어갈 뿐입니다.
- NAVER 저장·가공 제한은 바꾸지 않았습니다. NAVER 값은 이 파이프라인에 들어오지 않습니다.

## 5. 소유자가 할 일 (권한 신청만)

1. **Google Trends API 알파 테스터 신청**: `https://developers.google.com/search/apis/trends`의 신청서를 소유자 Google 계정으로 제출합니다. 용도는 "음식 유행 추적 서비스의 검색 관심도 장기·지역·관련 검색어 수집(하루 수백 건 이하)"입니다.
   - 승인되면 API 키(또는 승인 계정 정보)를 서버 `app.env`에만 넣습니다. Git과 보고서에는 넣지 않습니다.
   - 승인 메일의 이용 조건과 요청 한도를 이 저장소 담당자에게 알려 주세요. 그 뒤 `official_api` 어댑터의 요청 코드 구현, 정책 ACTIVE 전환, `GT_DAILY_REQUESTS` 설정을 별도 변경으로 검토합니다.

그 밖의 경로(직접 HTTP, trendspyg, 브라우저 자동화)는 Google의 명시적 허가가 없는 한 신청할 곳이 없어 열지 않습니다.
