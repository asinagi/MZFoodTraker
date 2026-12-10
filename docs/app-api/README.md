# MZFoodTraker 앱 데이터 API 연동 가이드 (v1)

모바일·웹 앱 개발자를 위한 읽기 전용 HTTP/JSON API입니다. Flutter·Kotlin·Swift·React Native·웹 어디서나 같은 계약을 씁니다. 백엔드 Python 코드를 읽지 않고 이 문서와 [openapi.yaml](openapi.yaml)만으로 화면을 구현할 수 있도록 작성했습니다.

## 문서 구성

| 문서 | 내용 |
| --- | --- |
| [openapi.yaml](openapi.yaml) / [openapi.json](openapi.json) | OpenAPI 3.0.3 계약 (스키마·파라미터·예시). 코드 생성기(openapi-generator 등)에 그대로 사용 |
| [DATA_DICTIONARY.md](DATA_DICTIONARY.md) | 필드 의미, 계산 규칙, `null`과 0, coverage, 기간·순위 규칙 |
| [ERRORS.md](ERRORS.md) | 오류 코드와 처리 방법 |
| [ACCESS.md](ACCESS.md) | 인증·접근 범위, 관리 API와의 분리, 외부 공개 전 과제 |
| [examples/](examples/) | 요청·응답 예시 JSON (`request`, `status`, `response`) |

## 빠른 시작

앱 API는 저장소의 기본 브랜치 `main`에 있습니다. Python 3.12만 있으면 되고 추가 패키지는 설치하지 않습니다. 설치 방법과 버전별 검증 상태는 [Python 버전](#python-버전)에 있습니다.

Windows (PowerShell)

```powershell
git clone https://github.com/asinagi/MZFoodTraker.git
cd MZFoodTraker
py -3.12 -m food_trends.app_mock
```

macOS (터미널)

```bash
git clone https://github.com/asinagi/MZFoodTraker.git
cd MZFoodTraker
python3.12 -m food_trends.app_mock
```

1. 처음 한 번은 가상 데이터셋을 만드느라 15~30초 걸립니다. `Mock app API (synthetic data): http://127.0.0.1:8030/api/v1/health`가 출력되면 준비된 것이고, 다음 실행부터는 1초 안에 시작합니다.
2. 같은 PC의 브라우저로 `http://127.0.0.1:8030/api/v1/health`를 열어 `data_mode`가 `mock`인지 확인합니다.
3. 앱의 Base URL을 앱이 실행되는 환경에 맞게 설정합니다. Android 에뮬레이터, iOS 시뮬레이터, 실기기마다 주소가 다릅니다([Base URL 설정](#base-url-설정)).
4. 서버는 `Ctrl+C`로 종료합니다.

이미 `feat/b8-app-api` 브랜치로 받았다면 `git switch main` 후 `git pull`로 바꾸세요. 계약(경로·필드·예시)은 같습니다. git이 없으면 GitHub 저장소 화면(`main`)의 **Code → Download ZIP**으로 받아, 압축을 푼 폴더(저장소 루트)에서 마지막 줄 명령만 실행합니다.

## 응답 형식 기본

- Base URL 뒤에 `/api/v1/...` 경로를 붙입니다. 예: `http://127.0.0.1:8030/api/v1/health`
- GET만 사용합니다(HEAD·OPTIONS도 응답). 인증 헤더가 필요 없고, 관리 토큰(`X-MZ-Admin-Token`)을 보내면 거부됩니다([ACCESS.md](ACCESS.md)).
- 성공은 `{"data": ..., "meta": ...}`(목록은 `page` 추가), 오류는 `{"error": ..., "meta": ...}`입니다.
- 시각은 UTC 초 단위(`2026-11-02T03:00:00Z`), 일자는 KST(`Asia/Seoul`) 기준 `YYYY-MM-DD`입니다. 시각을 화면에 보여 줄 때는 기기 시간대로 바꾸세요.
- 스키마의 필드는 항상 존재합니다(값이 없으면 `null`). 1.x에서 필드·enum 값이 추가될 수 있으니 모르는 필드·enum 값은 무시하세요.
- 목록의 다음 페이지는 `page.has_more`가 `true`일 때 `page.next_cursor`를 `cursor`로 그대로 보냅니다. `limit` 말고 다른 파라미터는 첫 요청과 같아야 합니다(다르면 `400 INVALID_CURSOR`).

## 꼭 지켜야 할 규칙

### 1. `null`과 `0`은 다릅니다

| 응답 | 의미 | 화면 |
| --- | --- | --- |
| `value: 0`, `value_state: "OBSERVED"` | 정상적으로 수집했고 확인된 콘텐츠가 0건 | `0`으로 표시 |
| `value: null` | 수집하지 못했거나 계산할 수 없음. 이유는 `value_state`에 있음 | 0으로 표시하지 않음(아래 2번) |

- 그래프에서 `null`을 0으로 이어 그리면 "수집 실패"가 "인기 없음"으로 보입니다. 선을 끊거나 회색 구간으로 그리세요.
- 앱에서 합계·평균을 낼 때도 `null`을 0으로 바꾸지 마세요. 기간 값은 서버가 고유 콘텐츠 기준으로 따로 계산해 줍니다(일별 값을 더하면 같은 콘텐츠가 중복으로 셉니다).
- 변화율 `change.ratio`가 `null`이면 비교할 수 없다는 뜻입니다(이유는 `change.state`, `change.reason`). 0%로 표시하지 마세요.

### 2. `value_state`별 표시

| `value_state` | 나오는 곳 | 의미 | 권장 표시 |
| --- | --- | --- | --- |
| `OBSERVED` | 일·주 점, 기간 값 | 관측 완료. `value`는 숫자(0 포함) | 값 그대로 |
| `NOT_OBSERVED` | 일·주 점, 기간 값 | 성공한 수집이 없음 | 선 끊기·회색, "수집되지 않음" |
| `EVIDENCE_EXPIRED` | 일 점 | 근거 보존 기간(예: Instagram 캡션 30일)이 지나 값을 다시 만들 수 없음 | "보존 기간 경과" |
| `INSUFFICIENT_COVERAGE` | 주 점, 기간 값 | 일부 날짜만 관측됨(미관측·근거 만료·진행 중인 오늘 포함) | 숫자 대신 "7일 중 6일 관측" (기간 값은 `day_counts.observed`/`period.days`, 주 점은 `observed_days`/`days`) |

`OBSERVED`여도 `coverage`가 `LIMITED`·`PARTIAL`이면 하한값입니다(점선·표식 권장). 그래프의 나머지 규칙은 [화면 구현 시 주의](#화면-구현-시-주의)에 있습니다.

### 3. 순위는 출처별로만 제공합니다

- `GET /api/v1/trends/rankings`는 `source`가 필수이며 `google_trends_rss`·`instagram_graph`만 순위를 만들 수 있습니다. `youtube`(정책상 비활성)·`naver_datalab`(저장하지 않는 지수)은 `422 SOURCE_NOT_RANKABLE`입니다.
- 출처 탭(Google 트렌드 / Instagram)으로 나눠 보여 주세요. 두 출처의 값이나 순위를 더하거나 평균 내서 종합 순위·유행 점수를 만들지 마세요. 단위가 다르고(트렌드 항목 수와 게시물 수) 확정된 종합 공식이 없습니다.
- 순위 기준(출처·지표·기간)은 `data.basis`에 있고, `basis.scope`는 항상 `SINGLE_SOURCE`입니다.
- 동점은 같은 순위이고 다음 순위는 건너뜁니다(예: 1, 2, 2, 4).

### 3-1. 서버가 계산한 유행 점수는 별도 경로입니다 (TREND-UPGRADE)

- `GET /api/v1/trends/lists?type=popular|rising|trend|sustained|resurgent|market|new_candidates|early_candidates|candidate_rising|candidate_popular|candidate_tracked&limit=1~30`(기본 10), `GET /api/v1/foods/{food_id}/trend`, `GET /api/v1/trends/candidates/{candidate_id}`는 trend 워커가 저장한 점수와 근거를 읽기만 합니다. `/trends/rankings`(출처별 순위)는 그대로입니다.
- 원시 수치를 출처끼리 더하지 않습니다. 각 항목(인기도·성장률·가속도·확산도·최근성·지속성)을 규칙대로 0~100으로 만든 뒤, 유행 점수는 여섯 항목이 모두 있을 때만 가중합으로 계산합니다(`null`은 관측 부족으로 계산하지 않은 값이며 0이 아님). 식과 가중치는 `algorithm_version`으로 구분하며 `reports/trend-upgrade/SCORING_ALGORITHM.md`에 있습니다.
- 앱에서 출처별 순위를 직접 합쳐 점수를 만들지 말고, 이 경로의 값과 `components`·`basis`를 그대로 보여 주세요.
- `new_candidates`는 아직 승인되지 않은 이름 후보입니다(`subject: CANDIDATE`, `food_id: null`). 확정된 음식으로 표시하지 마세요. 언론 근거는 매체명·날짜·링크만 있습니다(제목 없음).
  - `algorithm_version`이 `semantic-rules-v2`(2026-12-10부터 기본)이면 규칙 기반 의미 정제로 고른 구체적인 새 음식 이름입니다(일상 음식명·흔한 재료·대형 브랜드·지명·국가명 제외, 같은 음식의 다른 표기와 국내 지역명만 앞에 붙인 같은 음식 이름은 하나로 묶음). 정렬은 그 이름 자체의 언급 점수(인기도 0.5 + 모멘텀 0.5)이고, 막 나타나 모멘텀이 아직 없는 이름은 자기 언급 인기도로 정렬합니다. 항목의 `canonical_name`·`entity_type`·`aliases`가 채워집니다.
  - `algorithm_version`이 `simple-v1`(2026-12-08~12-10)이면 이 목록은 언급이 늘고 있는 음식 관련 이름을 `candidate_score` 순으로 정렬한 것입니다. 유행 판정이 아닙니다.
  - 항목의 `candidate_type`은 이름의 종류입니다(규칙 판정, 일상 음식명·재료·식품 브랜드 포함; 음식점·카페는 기본으로 목록에서 빠짐). 정의는 `reports/trend-upgrade/SIMPLE_ALGORITHM.md`에 있습니다.
- `candidate_tracked`(2026-12-09부터, `algorithm_version: probe-v1`)는 서비스가 지금 Instagram 해시태그로 직접 검색하며 관측 중인 승인 전 후보입니다.
  - 규칙으로 자동 선정하며 한 번에 최대 5개입니다(2026-12-10 전에는 3개). 관리자 승인 없이 검색만 시작한 이름이므로 확정 유행이나 승인 음식으로 표시하지 마세요.
  - 슬롯이 모두 차 있고 기다리는 후보가 있으면, 연속 완전 관측일이 6일 이상(`sufficiency: SUFFICIENT`, 2026-12-11부터; 그 전에는 완전 관측일 3일)인 가장 오래된 추적이 끝나고(`release_reason: ROTATED`) 기다리던 후보가 그 자리를 받습니다(주기당 1개). `rise.status`가 `RISING`인 후보의 추적은 끝내지 않습니다(최대 추적 기간까지).
  - `score`는 최근 24시간 게시물 수의 로그 척도입니다(하루 1,000개 = 100). 이 후보의 해시태그 게시물만 센 값입니다. 언론 언급 수나 승인 음식의 Instagram 수치와 수집 범위가 달라 서로 비교하거나 더하지 마세요.
- 모든 후보 목록(`new_candidates`, `candidate_tracked` 등)의 항목에 `active_tracking`이 붙습니다. 능동 추적 중(또는 최근 7일 안에 끝난) 후보면 객체이고, 아니면 `null`입니다. 승인 음식 항목은 항상 `null`입니다.
  - `status`: `ACTIVE`(검색 중) 또는 `RELEASED`(종료). `started_at`은 추적 시작 시각, `released_at`·`release_reason`은 종료 시각과 사유입니다. 사유는 `ROTATED`(교대), `LOW_ACTIVITY`, `HASHTAG_NOT_FOUND`, `MAX_DURATION`, `NOT_FOOD`, `TERM_RESOLVED`, `DISABLED` 등입니다.
  - `found_path`: 처음 발견된 경로입니다. `INDEPENDENT`(언론·Google 트렌드 RSS·식품안전나라 등 독립 출처), `APPROVED_FOOD_INSTAGRAM`(승인 음식 검색 게시물의 공동 태그), `PROBE_COTAG`(다른 후보 검색 게시물의 공동 태그), `OTHER` 중 하나입니다.
  - `source`는 `instagram_hashtag_recent_media`로 고정입니다. `observation`은 이 후보 해시태그의 관측값입니다.
    - `posts_24h`, `posts_72h`, `posts_7d`: 게시 시각 기준 게시물 수입니다.
    - `daily`: 최근 8일의 KST 일별 수입니다(`complete: true`는 그날을 빠짐없이 관측한 날). 페이지 한도에 걸린 검색은 받은 가장 오래된 게시물까지만 읽은 것으로 보므로, 추적을 시작한 첫날은 보통 `complete: false`입니다.
    - `complete_days`, `observed_hours`, `searches`, `failed_searches`, `last_observed_at`, `hashtag_found`도 들어 있습니다.
    - `growth`는 완전 관측일이 2일 이상일 때만 계산한 일간 성장(0~100, 50 = 변화 없음)이고, 아니면 `null`입니다.
    - `lower_bound: true`면 검색 페이지 한도에 걸려 실제보다 적게 센 하한값입니다.
    - `sufficiency`는 `INSUFFICIENT`(24시간 미만), `PARTIAL`(24시간 이상), `SUFFICIENT`(연속 완전 관측일 6일 이상: 최근 3일과 그 앞 3일을 같은 검색으로 비교할 수 있음)입니다. `INSUFFICIENT`일 때는 수치를 "관측 시작"으로만 보여 주세요.
  - 목록과 `active_tracking`은 trend 워커가 약 6시간마다 저장한 스냅숏입니다. 후보 검색은 3시간마다 하지만, 응답의 관측값은 `calculated_at` 시점 값입니다. 새로 선정된 후보는 첫 스냅숏에서 관측값이 비어 있고 `INSUFFICIENT`입니다. 화면에 `calculated_at`을 함께 보여 주세요.
- `candidate_rising`·`candidate_popular`(2026-12-10부터 공개, `semantic-rules-v2`)는 승인 전 이름 가운데 "지금 언급이 늘고 있는 이름"과 "지금 많이 언급되는 이름"(자기 언급 인기도 순)입니다. 2026-12-11부터(최종 기능명세 F04 재검수) `candidate_rising`은 `rise.status`가 `RISING`인 이름만 싣습니다. 언급 몇 건에서 나온 높은 모멘텀은 상승이 아닙니다.
  - `rise`(2026-12-11부터 계산된 스냅숏, 그 전·음식 항목은 `null`): 같은 수집 범위의 두 창(서비스가 그 후보를 직접 검색해 찾은 게시물 제외: 검색을 시작하면 보이는 양만 늘기 때문)으로 본 증감입니다. `status`는 `RISING`(두 창 모두 언급이 충분하고 늘었음), `EARLY_SIGNAL`(늘어난 듯하지만 근거 부족: `reason` `NO_BASELINE` 이전 기록 없음, `FEW_MENTIONS` 언급 적음, `ONE_DAY` 하루에 몰림), `STEADY`, `FALLING`, `UNKNOWN`입니다. `recent`·`previous`는 `window`(24h·72h·7d) 두 창의 언급 수, `active_days`는 최근 창에서 언급이 있던 날 수, `change_pct`는 직전 창이 3건 이상일 때만 값이 있습니다. `since`는 지금 상태가 시작된 시각(상태가 이어지는 동안 유지)으로, `RISING`이면 "상승 확인 n일째"를 셀 수 있습니다. `scope`(2026-12-11 추가)는 `OWN_MENTIONS`(위의 자기 언급) 또는 `TRACKING`입니다: 직접 추적 중인 후보는 그 검색이 하루 전체를 읽은 날이 연속 6일 쌓이면, 최근 3일과 그 앞 3일의 검색 게시물 수를 같은 기준으로 비교합니다(검색 첫날은 부분 관측이라 비교에 넣지 않음). 이때 `window`는 `72h`, `recent`·`previous`는 두 기간의 게시물 수, `periods`는 두 기간의 KST 날짜(`OWN_MENTIONS`면 `null`)입니다. 화면에는 어느 범위의 비교인지 함께 보여 주세요. `EARLY_SIGNAL`에는 증가율을 붙이지 말고 "초기 관심 신호"로 따로 보여 주세요.
  - `candidate_popular`의 값(인기도)과 `rise.mentions_7d`도 2026-12-11부터 같은 수집 범위 기준입니다. 구체적인 새 음식 이름 외에 자기 관심이 늘어난 일상 음식명·재료·식품 브랜드도 들어갈 수 있습니다(`entity_type`으로 구분). `early_candidates`는 최근 처음 나타난 이름의 조기 발견 점수 목록입니다.
- 후보 항목의 `candidate_id`(2026-12-10부터)로 `GET /api/v1/trends/candidates/{candidate_id}` 상세를 조회합니다. 승인 음식 항목은 `candidate_id: null`이고 `food_id`로 `/foods/{food_id}/trend`를 씁니다.
- 후보 항목의 `timeline`(2026-12-10부터 계산된 스냅숏, 그 전 스냅숏이면 `null`)은 시간 정보입니다. 기록되지 않은 시각은 `null`이며 추정하지 않습니다.
  - `first_observed_at`: 서비스가 모은 출처(기사 게시·게시물 작성 시각)에서 처음 언급된 시각. 수집 시작(2026-11) 전 언급은 알 수 없으므로 "관측 범위 안의 첫 언급"으로 표시하세요(유행 시작일로 단정하지 마세요).
  - `discovered_at`: 서비스가 이 이름을 처음 추출한 시각. `first_rising_at`: 증가가 처음 확인되어(`rise.status` `RISING`) 급상승 후보 목록에 오른 시각(이 기준의 기록은 2026-12-11부터; 그 전 기준의 진입은 세지 않음). `tracking_started_at`: 능동 추적(Instagram 검색) 시작. `last_observed_at`: 마지막 언급. `age_days`: 첫 언급부터 지난 일수(관측 범위 안의 지속 기간).
- 후보의 `lifecycle_state`(2026-12-10부터)는 그 이름 자체 언급의 인기도·모멘텀에 승인 음식과 같은 규칙을 적용한 상태입니다. 모멘텀이 아직 없으면 첫 언급 14일 안은 `NEW`(초기 관심), 그 뒤는 `INSUFFICIENT_DATA`(데이터 부족)입니다. 화면 문구 예: `NEW`·`EMERGING` 초기 관심, `RISING`·`HOT` 상승 중, `SUSTAINED`·`PEAKING` 높은 관심 유지, `COOLING`·`DECLINING`·`DORMANT` 관심 감소, `RESURGENT` 재유행, `INSUFFICIENT_DATA` 데이터 부족.
- 후보 상세(`GET /api/v1/trends/candidates/{candidate_id}`)는 최근 30일 안에 후보 목록에 오른 이름만 조회됩니다(그 밖은 `404 FOOD_NOT_FOUND`, `details[0].parameter: candidate_id`).
  - `timeline`(위와 같음), `lifecycle_state`, `interest`(`popularity` 자기 언급 인기도 = 수집 표본 안의 상대 수준, `momentum` 50 = 변화 없음(`rise`가 `RISING`·`STEADY`·`FALLING`일 때만 값), `mentions_7d`, `by_source[]` 출처별 최근 7일·직전 7일·변화율, `last_observed_at`, `sufficiency`, `rise`), `series[]`(출처 묶음별 최근 30일 일별 언급 수), `active_tracking`, `lists[]`(지금 실린 후보 목록과 순위), `links`(언론 근거).
  - `series[].source` `instagram_probe`(2026-12-11부터)는 서비스가 그 후보 해시태그를 직접 검색해서만 찾은 게시물입니다. 검색 시작·종료에 따라 양이 바뀌므로 시간 비교에 쓰지 마세요(`instagram_cotag`는 승인 음식 검색에서 함께 쓰인 해시태그로, 2026-12-01부터 같은 범위).
  - `series[].complete: true`(언론)는 나열된 날이 모두 수집된 날이라 0이 실제 0입니다. `false`는 언급이 있던 날만 나열하므로 빠진 날을 0으로 그리지 마세요(미관측일 수 있음). 출처끼리 더하거나 같은 축에서 비교하지 마세요.
  - 변화율(`change_pct`)은 두 주가 모두 수집된 출처에서만 값이 있고, 아니면 `null`입니다.
- 트렌드 스키마가 아직 없거나 DB를 읽을 수 없으면 `503`입니다. Mock 서버(`app_mock`)는 이 경로에 예시 데이터를 만들지 않습니다.
- 기간 값이 `OBSERVED`가 아닌 음식은 순위에서 빠지고 `data.excluded`에 사유별 수(`insufficient_coverage`, `not_observed`, `zero_value`)로 나옵니다. 값이 0인 음식은 기본으로 빠지며 `include_zero=true`로 포함할 수 있습니다.

### 4. Mock 데이터 표시

Mock 서버의 데이터는 모두 가상이며 실제 유행 분석 결과가 아닙니다. 다음 값으로 구분합니다.

| 구분 | Mock 서버 | 실제 데이터 서버 |
| --- | --- | --- |
| `meta.data_mode` | `mock` | `database` |
| `meta.notice` | `가상 데이터입니다. 실제 유행 분석 결과가 아닙니다.` | `null` (Mock 수집으로 만든 테스트 DB면 안내문) |
| 음식 이름 | `[MOCK] `으로 시작 (예: `[MOCK] 두쫀쿠`) | 실제 이름 |
| `food_id` | `FOOD_MOCK_`으로 시작 | `FOOD_<영숫자>` |

- `meta.notice`가 `null`이 아니면 배너 등으로 화면에 항상 보여 주세요. 앱 시작 시 `/api/v1/health`의 `data_mode`로 Mock 연결 여부를 확인해 개발 빌드 표시에 쓰는 것을 권장합니다.
- 음식 이름의 `[MOCK]`을 지우거나 가리지 말고, Mock 화면 캡처를 실제 유행 결과처럼 발표·배포하지 마세요.
- `food_id`는 코드에 고정하지 말고 목록·검색 응답에서 받아 쓰세요. 실제 서버의 ID는 다릅니다.

### 5. 명세에 없는 파라미터와 값은 거부합니다

오타를 일찍 발견하도록 서버는 모르는 입력을 무시하지 않고 `400 INVALID_PARAMETER`로 돌려줍니다. 원인은 `error.details[]`의 `parameter`, `reason`, `allowed`(허용 값 목록)에 있습니다.

| 보낸 요청 | `details[].reason` | 고치는 방법 |
| --- | --- | --- |
| 명세에 없는 파라미터 (캐시 방지용 `_t=123`, 오타 `perod=7d`) | `unknown_parameter` | 명세에 있는 파라미터만 보내기 |
| 같은 파라미터 반복 (`q=a&q=b`) | `repeated_parameter` | 한 번만 보내기 |
| 빈 값 (`q=`, `kind=`, `limit=`) | `out_of_range`, `unsupported_value`, `invalid_format` | 값이 없으면 파라미터를 아예 빼기 |
| 대소문자가 다른 값 (`period=7D`, `kind=dish`, `include_zero=True`) | `unsupported_value` | 값은 대소문자를 구분. 불리언은 `true`·`false` 소문자만 |
| 형식이 다른 날짜·숫자 (`end_date=2026-1-3`, `limit=abc`) | `invalid_format` | 날짜는 `YYYY-MM-DD`, 숫자는 정수 |
| 범위 밖 (`limit=0`, 오늘 이후 `end_date`) | `out_of_range` | `limit`은 1~100, `end_date`는 오늘(KST)까지 |
| `sort=relevance`인데 `q` 없음 | `requires_parameter` | `q`와 함께 보내기 |
| 순위 요청에 `source` 없음 | `required` | `source` 지정 |

- HTTP 클라이언트가 캐시 방지 파라미터를 자동으로 붙이거나 `null` 값을 빈 문자열(`q=`)로 보내지 않도록 설정하세요.
- 경로도 정확해야 합니다. 끝에 `/`를 붙이면(`/api/v1/foods/`) `404 ROUTE_NOT_FOUND`이고, `food_id`도 대소문자를 구분합니다.

### 6. 날짜와 `end_date`

- Mock 서버의 시계는 **2026-11-03 12:00 KST로 고정**되어 있습니다. 실제 날짜와 상관없이 기본 기간은 2026-11-02(어제)까지이고, `end_date`는 2026-11-03까지만 받습니다.
- **`end_date`는 생략하는 것이 안전합니다.** 생략하면 서버가 기준일(KST 어제)을 정하므로 Mock과 실제 서버에서 똑같이 동작합니다. 기기 날짜로 계산한 `end_date`(예: 2026-11-04 이후)를 Mock에 보내면 `400 INVALID_PARAMETER`(`end_date`, `out_of_range`)입니다.
- 화면에 기준 기간을 표시할 때는 기기 날짜가 아니라 응답의 기간을 쓰세요. 추이·통계는 `data.period`(통계는 `data.previous_period`도), 순위는 `data.basis.period`입니다.
- 이전 기간으로 넘기는 화면처럼 `end_date`가 꼭 필요하면 기기 날짜가 아니라 응답 날짜(예: `period.start_date`의 하루 전)를 기준으로 계산하세요.

## 오류 처리

HTTP 상태 코드로 **큰 분류**(요청 문제인지 서버 문제인지, 재시도할지)를 정하고, `error.code`로 **세부 처리**를 정하세요. 같은 400에도 여러 `code`가 있고 1.x에서 `code`가 추가될 수 있으므로, 앱이 모르는 `code`는 상태 코드 분류에 따라 처리합니다.

| HTTP 상태 | 분류와 기본 처리 (모르는 `code` 포함) | `error.code`별 세부 처리 |
| --- | --- | --- |
| 응답 없음 | 타임아웃·연결 실패. 연결 오류 화면과 재시도 버튼, Base URL과 서버 실행 여부 확인 | - |
| 200 | 정상. 빈 목록·`null` 값도 오류가 아님 | - |
| 400 | 요청 문제. 자동 재시도하지 않고 `details`를 로그로 남김 | `INVALID_CURSOR`: 커서를 버리고 첫 페이지부터 다시 요청 · `INVALID_PARAMETER`: 앱 버그로 수정, 사용자 입력이면 입력 안내(검색어 1~100자) · `ADMIN_TOKEN_NOT_ACCEPTED`: 요청에서 관리 토큰 헤더 제거 |
| 403 | 접근 설정 문제 | `FORBIDDEN_HOST`: Base URL을 IP 주소나 `localhost`로 변경 |
| 404 | 대상 없음 | `FOOD_NOT_FOUND`: "음식을 찾을 수 없음" 화면, 저장해 둔 ID면 목록을 새로 받기 · `ROUTE_NOT_FOUND`: Base URL·경로 확인(앱 버그) |
| 405 | 앱 버그 | `METHOD_NOT_ALLOWED`: GET으로 요청 |
| 422 | 앱 버그 | `SOURCE_NOT_RANKABLE`: 순위 `source`는 `google_trends_rss`·`instagram_graph`만 |
| 500 | 서버 오류. "잠시 후 다시 시도", 자동 재시도는 1~2회까지 | `INTERNAL_ERROR` |
| 503 | 일시적 사용 불가. 점검 안내 후 지수 백오프로 재시도 | `DATA_UNAVAILABLE` |
| 그 밖의 상태, JSON이 아닌 본문 | 4xx는 요청 문제, 5xx는 서버 문제로 처리 | 앱 API가 아닌 곳(프록시, 잘못된 Base URL)에서 온 응답일 수 있음 |

처리 순서 (프레임워크와 무관한 의사 코드)

```text
응답 = GET(baseUrl + 경로)
응답이 없으면                  → 연결 오류 화면 (재시도 버튼)
상태가 200이면                 → data 표시 (빈 목록·null은 정상 상태로 표시)
그 밖이면:
    code = 본문이 JSON이고 error가 있으면 error.code, 아니면 없음
    code에 정해 둔 처리가 있으면 → 그 처리 (예: INVALID_CURSOR → 첫 페이지부터 다시)
    상태가 4xx이면             → 요청 오류 화면, details 로그, 자동 재시도 안 함
    상태가 5xx이면             → 서버 오류 화면, 재시도 (503은 지수 백오프)
```

- `error.message`는 사용자에게 그대로 보여 줘도 되는 한국어 문장이지만 분기 조건으로는 쓰지 마세요. 분기는 `error.code`로 합니다.
- Mock 서버에서는 요청 헤더 `X-Mock-Error: 503` 또는 `X-Mock-Error: 500`으로 오류 화면을 재현할 수 있습니다(실제 서버는 이 헤더를 무시).
- 전체 코드와 `details[].reason` 목록은 [ERRORS.md](ERRORS.md)에 있습니다.

## 엔드포인트와 화면

| 화면 | 요청 | 주요 필드 |
| --- | --- | --- |
| 앱 시작·연결 확인 | `GET /api/v1/health` | `data.status`, `data.data_mode` |
| 유행 음식 목록 (출처별 탭) | `GET /api/v1/trends/rankings?source=instagram_graph&period=7d` | `items[].rank`, `food`, `current.value`, `change` |
| 음식 검색 | `GET /api/v1/foods?q=두쫀쿠` | `items[].canonical_name`, `match`, `aliases` |
| 음식 목록 (가나다·최근 관측순) | `GET /api/v1/foods?sort=-last_observed_at` | `items[].last_observed_at` |
| 음식 상세 | `GET /api/v1/foods/{food_id}` | `aliases`, `relations`, `sources[].availability`, `redirect`, `freshness` |
| 일별 추이 그래프 | `GET /api/v1/foods/{food_id}/timeline?period=30d` | `series[].points[]` (`value`, `value_state`, `coverage`) |
| 주별 추이 그래프 | `GET /api/v1/foods/{food_id}/timeline?period=90d&granularity=week` | 주 단위 점 (`complete`) |
| 플랫폼별 지표 | `GET /api/v1/foods/{food_id}/metrics?period=7d` | `sources[].metrics[].current/previous/change`, `provider_values` |
| 데이터 갱신 상태 | `GET /api/v1/sources/status` | `data_through`, `sources[].last_successful_run_at`, `window_stats` |
| 공공데이터 공급·원재료 (음식 상세 하위) | `GET /api/v1/foods/{food_id}/public-supply` | `state`, `counts`, `monthly_permits[]`, `top_ingredients[]`, `recent_products[]`, `market`(업소 집중도·식품유형·업종·생산종료·원재료 동시 기재·주원료, 갱신 전 기록은 null) |
| NAVER 검색 관심도 (음식 상세, 사용자 요청 시) | `GET /api/v1/foods/{food_id}/search-interest?period=30d` | `points[]`(상대값 0~100), `queried_at`, `keywords`, `budget`, `time_unit`(180d·365d는 월요일 시작 주별), `filters`(`device`=pc·mo, `gender`=f·m, `age`=10s~60s; 조건마다 별도 기준이라 서로 비교 금지), `partial_last_point` |
| Instagram 게시물 특성 (음식 상세 하위) | `GET /api/v1/foods/{food_id}/instagram-insights` | 최근 30일 근거 창의 확인 게시물: `media_types[]`, `posting_time`(요일×시간 KST), `co_tags`(음식 해시태그만), `co_foods[]`, `sampling`(LIMITED면 표본 비율) |
| Google 트렌드 Explore 가져오기 (음식 상세 하위) | `GET /api/v1/foods/{food_id}/trends-explore` | 운영자가 직접 내려받아 가져온 CSV: `items[]`(`kind`, `query`(조회일·지역·기간·검색 유형), `normalization`, `time_series`·`geo`·`related`). 가져오기끼리 잇거나 비교하지 않음 |
| Google 트렌드 분석 (음식 상세 하위) | `GET /api/v1/foods/{food_id}/search-trends` | Explore 조회 한 건씩 분석: `long_term[]`(기간별 패널: `points`, `analysis`(이동평균·정점·최근 변화·재유행·`lifecycle`)), `estimate`(이어 붙인 추정치, 원본과 별도·없으면 null), `related`(`queries`·`topics`: 인기·급상승·지난 조회 대비 `changes`), `network`(관련 검색어가 이름인 등록 음식), `regions[]`, `comparisons[]`(한 조회에 함께 넣은 음식끼리만: 비중·성장·순위 변화), `attribution`. 자료가 없으면 `state: NOT_COLLECTED` |
| 유행 점수 목록 (인기·급상승·지속·재유행·시장·새 후보) | `GET /api/v1/trends/lists?type=rising&limit=10` | `items[].rank`, `previous_rank`, `movement`, `subject`, `food_id`, `name`, `score`, `components`, `evidence_confidence`, `lifecycle_state`, `links`; `basis`, `calculated_at`, `algorithm_version` |
| 새 음식명 후보 상세 (2026-12-10) | `GET /api/v1/trends/candidates/{candidate_id}` | `name`, `canonical_name`, `lifecycle_state`, `timeline`(첫 언급·발견·급상승 진입·추적 시작·마지막 언급·경과 일수), `interest`(인기도·모멘텀·출처별 7일 대 7일·충분성), `series[]`(출처별 30일 일별 언급), `active_tracking`, `lists[]`, `links[]` |
| 유행 점수 상세 (음식 상세 하위) | `GET /api/v1/foods/{food_id}/trend` | `state`(SCORED·NOT_SCORED), `components`, `evidence_confidence`, `lifecycle`(state·since·previous_state), `basis`(성장 기준·확산 출처·누락 항목), `history[]`, `search_backfill[]`, `press_links[]` |
| 식품안전나라 제품 목록·검색 | `GET /api/v1/public-data/products?food_id=...&match=core` | `items[]`(`report_no`, `name`, `maker`, `food_type`, `reported_on`, `production`, `datasets`), `query`, `provider`, `page` |
| 식품안전나라 제품 상세 (제품별 원재료) | `GET /api/v1/public-data/products/{report_no}` | `ingredients[]`(표시 순서·괄호 보존), `foods[]`(연결 음식·`match`), `provenance[]`, `raw_materials_text` |
| 원재료 표기·제조사·식품유형 집계 | `GET /api/v1/public-data/ingredients`, `GET /api/v1/public-data/makers`, `GET /api/v1/public-data/food-types` | 표기·제조사·유형별 제품 수 (`food_id`로 음식 범위 지정) |
| 식품안전나라 저장 현황 | `GET /api/v1/public-data/status` | `counts`, `foods[]`(연결 제품 수·제공처 총건수·마지막 성공), `runs[]`(최근 수집 회차) |
| 음식별 제품화 분석 | `GET /api/v1/public-data/foods/{food_id}/analysis?match=core` | `state`, `monthly[]`(보고 제품·제조사·신규 제조사), `food_types_by_year[]`, `ingredients_by_year[]` |
| 최근 YouTube 영상 (음식 상세 하위) | `GET /api/v1/foods/{food_id}/videos?limit=10` | `state`, `items[]`(제목·채널·게시일·썸네일·영상별 조회수·좋아요·링크), `provider`(출처·약관 링크), `notes` |

### NAVER 검색 관심도 (사용자 요청 시 조회)

- 이 경로만 외부 API를 부릅니다. 화면을 열 때 자동으로 부르지 말고 사용자가 '조회'를 누를 때만 요청하세요.
- 결과는 서버가 저장·캐시하지 않습니다(NAVER API HUB 약관 7.3③). 앱도 저장하지 마세요.
- `ratio`는 이 조회 기간의 최댓값을 100으로 둔 상대값입니다. 검색량으로 표시하지 말고, 따로 조회한 음식끼리 비교하지 마세요.
- 하루 한도(`budget`)와 같은 요청 연속 차단이 있습니다. 실패 사유는 503 `details[0].reason`(`naver_*`)으로 옵니다.

### 최근 YouTube 영상

- 이 음식의 YouTube 추적 검색(대표명·승인 별칭)이 반환한 공개 영상입니다. 조회 후 29일이 지나면 삭제되어 목록에서 빠집니다.
- 조회수·좋아요는 영상마다 API가 준 값 그대로입니다. 영상끼리 합산하거나 순위·점수로 쓰지 마세요(YouTube API 정책 III.E.2·III.E.4).
- 화면에 YouTube가 출처임을 표시하고, 영상은 `video_url`(YouTube)로 연결하며, `provider.terms_url`·`privacy_url` 링크를 함께 보여주세요.
- 검색 결과라 음식과 관계없는 영상이 섞일 수 있습니다. `NOT_COLLECTED`는 아직 검색 결과가 없다는 뜻입니다(0건과 다름).

### 공공데이터 공급·원재료 (식품안전나라)

- 식약처 식품안전나라 품목제조보고(I1250)·원재료(C002)로 본 **공급** 정보입니다. 관심도(관측) 수치와 다른 종류라 합산하지 마세요.
- `state=NOT_COLLECTED`는 아직 조회하지 않은 음식입니다(0건과 다름). `AVAILABLE`이면서 `counts.products=0`이 정상 0건입니다.
- `monthly_permits`는 신고가 있는 달만 들어 있습니다. 그래프에서 빠진 달은 0으로 그리세요.
- `top_ingredients[].share`는 그 재료를 쓴 제품 비율(0~1)이며 함량이 아닙니다. `estimated=true`(예: 마시멜로·카다이프 추정)는 화면에 '추정'으로 표시하세요.
- `notes`는 해석 주의사항입니다. 상세 화면 하단에 함께 보여주세요.
- `recent_products[].report_no`는 식품안전나라 품목보고번호(제품 식별자)입니다. `food_id`와 다른 값이니 섞어 저장하지 마세요. 이 필드 이전에 만든 기록은 `null`입니다.
- 기록 파일이 깨졌거나 다른 버전·다른 음식의 기록이면 `NOT_COLLECTED`가 아니라 **503 `DATA_UNAVAILABLE`**(`details[0].reason`: `public_supply_record_unreadable`·`public_supply_record_version`·`public_supply_record_food_mismatch`)입니다. 다시 sync하면 복구됩니다.
- 신고 건수는 판매량·생산량이 아닙니다. 제품별 원재료는 `GET /api/v1/public-data/products/{report_no}`(아래)로 받으세요.
- 실제 서버는 외부 호출을 하지 않습니다. DB 저장소(Oracle)로 실행하면 서버 DB의 `fs_food_sync` 기록을, 식품안전나라 테이블이 만들어지기 전이면 미리 조회해 둔 파일(`python -m food_trends.public_supply`)을 읽습니다. Mock 서버는 `FOOD_MOCK_DUJJONKU`·`FOOD_MOCK_YAKGWA`에 가상 값을 줍니다.

### 식품안전나라 제품·원재료 (`/api/v1/public-data/*`, 서버 DB)

- 서버 DB(운영은 Oracle)에 저장한 식품안전나라 I1250(품목제조보고)·C002(원재료) 행을 읽습니다. 요청마다 외부 호출을 하지 않습니다(수집은 서버의 자동 수집과 운영자 명령만).
- **범위**: 승인 음식의 대표명·별칭으로 제품명을 검색한 결과만 저장합니다(`provider.scope=APPROVED_FOOD_NAMES`). 식품안전나라 전체 제품 수나 시장 전체로 표시하지 마세요. `provider.notes`를 화면에 함께 보여 주세요.
- **연결 분류** `match`: `core`(그 음식 자체·변형), `derived`(그 맛·스타일의 다른 제품, 예: 약과쿠키), `other`(제품명에 음식명이 없음). 제품명 규칙으로 추정한 값입니다. 음식별 개수는 `core`를 기본으로 쓰세요.
- **보고일** `reported_on`은 품목제조 보고일입니다. 실제 출시일로 표시하지 마세요. 보고 건수는 판매량·소비량이 아닙니다.
- **원재료** `ingredients[]`는 C002 원재료명 원문을 표시 순서대로 나눈 것입니다. 괄호 안 쉼표(하위 원재료)는 나누지 않으며, 서로 다른 표기(예: `버터`와 `가공버터`)를 합치지 않습니다. `rule_group`은 분석용 규칙 그룹(없으면 `null`)입니다. C002 행이 없는 제품은 빈 목록입니다(원재료 없음이 아니라 미제공).
- `analysis`의 `state=NOT_COLLECTED`는 아직 수집 성공이 없는 음식입니다(빈 시계열, 0건과 다름). `monthly[]`는 보고가 있는 달만 들어 있습니다.
- 서버에 식품안전나라 테이블이 없거나 DB 저장소가 아니면 503 `DATA_UNAVAILABLE`(`public_data_not_ready`·`public_data_not_configured`)입니다. Mock 서버는 `[MOCK]` 가상 제품 8건(보고번호 `9999…`, `origin=mock`)을 줍니다.

### 파라미터

| 파라미터 | 사용처 | 값 |
| --- | --- | --- |
| `q` | 음식 목록 | 1~100자, 대표명·승인 별칭 부분 일치(공백·대소문자 무시) |
| `kind` | 음식 목록, 순위 | `DISH`, `PRODUCT`, `INGREDIENT`, `FOOD_CONCEPT` |
| `sort` | 음식 목록 | `relevance`(q 필요, q가 있으면 기본), `name`(기본), `-last_observed_at` |
| `period` | 추이(기본 `30d`), 통계·순위·상태(기본 `7d`) | `7d`, `30d`, `90d` |
| `end_date` | 추이·통계·순위 | `YYYY-MM-DD`(KST), 기본 어제, 최대 오늘. 생략 권장(규칙 6번) |
| `granularity` | 추이 | `day`(기본), `week`(월요일 시작) |
| `source` | 추이·통계(선택), 순위(필수) | `google_trends_rss`, `instagram_graph` (순위에 `youtube`·`naver_datalab`은 422) |
| `metric` | 순위 | `confirmed_items`(기본, 유일) |
| `include_zero` | 순위 | `false`(기본) / `true` |
| `limit`, `cursor` | 음식 목록, 순위, `/public-data` 목록 | `limit` 1~100(기본 20), `cursor`는 `page.next_cursor` 그대로 |
| `q` | `/public-data/products`·`ingredients`·`makers` | 1~100자, 제품명·원재료 표기·제조사명 부분 일치(대소문자 무시) |
| `food_id` | `/public-data/*` 목록·유형 | 이 음식과 활성 연결된 제품만 (없는 음식은 404) |
| `match` | `/public-data/products`(`food_id` 필요), `analysis` | 목록: `core`·`derived`·`other` / 분석: `core`(기본)·`core_and_derived` |
| `food_type_id`, `maker_id`, `ingredient_id` | `/public-data/products` | 목록 응답의 ID (`FT_…`, `LCNS_…`, `ING_…`) |
| `reported_from`, `reported_to` | `/public-data/products` | `YYYY-MM-DD`, 보고일 범위(포함) |
| `production` | `/public-data/products` | `active`(생산 중) / `ended`(생산 종료) |
| `sort` | `/public-data/products` | `recent`(기본, 보고일 최신순, 보고일 없는 제품은 끝) / `name` |
| `kind` | `/public-data/ingredients` | `INGREDIENT`, `ADDITIVE`, `WATER`, `COMPOSITE_LABEL` |

## 화면 구현 시 주의

### 그래프

- `value_state`별 표시는 위 [꼭 지켜야 할 규칙](#꼭-지켜야-할-규칙)의 1·2번을 따르세요.
- `coverage`가 `LIMITED`·`PARTIAL`인 점은 하한값입니다(점선·표식 권장).
- `complete: false`인 점(오늘, 기간 경계로 잘린 주)은 다른 점과 높이를 직접 비교하지 마세요.
- `legacy_unknown_value`는 별도 표식으로만 보여 주고 본 값에 더하지 마세요.

### 통계·순위

- 기간 값은 기간의 모든 날이 관측되었을 때만 숫자입니다. `INSUFFICIENT_COVERAGE`이면 `day_counts.observed`/`period.days`로 "7일 중 6일 관측" 같은 안내를 보여 주세요.
- 증가율은 `change.state == "COMPARABLE"`이고 `ratio`가 숫자일 때만 표시하세요. `PREVIOUS_ZERO`는 "신규 관측"처럼 표현할 수 있습니다.
- 순위 화면은 규칙 3번(출처별로만, 종합 점수 없음)을 따르세요.

### 음식 ID

- `GET /api/v1/foods/{food_id}` 응답의 `redirect`가 있으면 병합된 이전 ID입니다. 북마크 등에 저장한 ID를 `data.food_id`로 바꾸세요.

## 예시

[examples/](examples/)의 각 파일은 `{"summary", "request": {"method", "path", "query", "headers"}, "status", "in_spec", "response"}` 형식이며 **Mock 서버가 실제로 돌려준 응답**입니다(`python -m food_trends.app_mock --write-examples docs/app-api/examples`로 다시 만들 수 있고, 테스트가 Mock 서버 출력과 같은지 검사합니다). `in_spec: true`인 예시는 [openapi.yaml](openapi.yaml)의 응답 `examples`에도 들어 있어 Swagger UI·Redoc 같은 도구에서 바로 볼 수 있습니다.

| 화면 | 예시 파일 |
| --- | --- |
| 유행 음식 목록 | `rankings-instagram-7d`, `rankings-rss-7d`, `rankings-rss-30d-zero` |
| 음식 검색·목록 | `foods-search`, `foods-search-empty`, `foods-list`, `foods-recent-page-1`, `foods-recent-page-2` |
| 음식 상세 | `food-detail`, `food-detail-merged-redirect` |
| 일별·주별 추이 그래프 | `food-timeline-7d`, `food-timeline-30d`, `food-timeline-90d-week`, `food-timeline-today` |
| 플랫폼별 지표 | `food-metrics-7d`, `food-metrics-insufficient`, `food-metrics-legacy` |
| 미관측·부분 관측 | `food-timeline-not-observed`, `food-timeline-partial` |
| 데이터 갱신 상태 | `sources-status`, `health` |
| 식품안전나라 제품·원재료 | `public-data-products`, `public-data-products-search`, `public-data-product`, `public-data-product-without-c002`, `public-data-ingredients`, `public-data-makers`, `public-data-food-types`, `public-data-status`, `public-data-analysis`, `public-data-analysis-not-collected` |
| 오류 | `error-*` (400·403·404·405·422·500·503) |

## 버전 정책

- 경로의 `v1`은 주 버전입니다. 1.x에서는 필드·enum 값 추가만 하며 기존 의미를 바꾸지 않습니다. `meta.api_version`으로 세부 버전을 확인할 수 있습니다.
- 파괴적 변경은 `/api/v2`로 별도 제공합니다.

## 실행 환경

저장소 루트에서 실행합니다. 표준 라이브러리만 쓰므로 추가 패키지는 필요 없고, 두 서버 모두 외부 API를 호출하지 않습니다.

### Python 버전

| 버전 | 검증 상태 |
| --- | --- |
| **3.12 (권장)** | 실행 검증 완료. Windows 11 + Python 3.12에서 Push된 커밋을 새로 받아 추가 패키지 없이 Mock 서버를 실행했고, 계약 테스트가 통과했습니다 |
| 3.11 | 프로젝트의 최소 요구 버전입니다. Mock 서버가 불러오는 모듈 전체를 코드 검사해 3.12 전용 문법·표준 라이브러리 기능이 없음을 확인했지만, **3.11로 실제 실행 검증은 하지 않았습니다** |
| 3.13 이상 | 검증하지 않았습니다 |
| 3.10 이하 | 지원하지 않습니다 |

- Windows: [python.org](https://www.python.org/downloads/) 설치 프로그램으로 3.12를 설치하면 `py -3.12`를 쓸 수 있습니다(`py -0`으로 설치된 버전 확인). `py`가 없으면 3.12의 `python`으로 `python -m food_trends.app_mock`을 실행합니다.
- macOS: `brew install python@3.12` 또는 python.org 설치 프로그램으로 설치한 뒤 `python3.12`를 씁니다. `python3 --version`이 3.12이면 `python3`도 됩니다.
- macOS·Linux 실행은 아직 직접 검증하지 않았습니다(Windows와 같은 표준 라이브러리 코드). 문제가 생기면 터미널 출력 전체를 백엔드 담당자에게 보내 주세요.

### Mock 서버 (가상 데이터) — 백엔드 없이 화면 개발

| 목적 | Windows (PowerShell) | macOS (터미널) |
| --- | --- | --- |
| 기본 실행 (`http://127.0.0.1:8030`) | `py -3.12 -m food_trends.app_mock` | `python3.12 -m food_trends.app_mock` |
| 실기기·다른 PC에서 접속 허용 | `py -3.12 -m food_trends.app_mock --host 0.0.0.0` | `python3.12 -m food_trends.app_mock --host 0.0.0.0` |
| 포트 변경 | `py -3.12 -m food_trends.app_mock --port 8031` | `python3.12 -m food_trends.app_mock --port 8031` |

Linux는 macOS와 같은 명령입니다.

- 실제 백엔드 코드(같은 계산 규칙)를 가상 데이터셋에 실행하므로 검색·필터·정렬·페이지·오류가 실제 서버와 같은 계약으로 동작합니다.
- 첫 실행은 가상 데이터셋을 만드느라 15~30초(PC 성능에 따라 다름) 걸리고, 이후에는 1초 안에 시작합니다. 백엔드 코드가 바뀌면(최신 `main`을 받으면) 다시 만듭니다. 데이터는 OS 임시 폴더에만 있습니다.
- 시계가 **2026-11-03 12:00 KST로 고정**되어 있어 응답이 항상 같습니다. 기본 기간은 2026-11-02까지이고 `end_date`는 2026-11-03까지만 받습니다(규칙 6번).
- 가상 데이터 표시(`[MOCK]`, `meta.data_mode`, `meta.notice`)는 규칙 4번을 따르세요.
- 브라우저 웹앱을 위해 모든 Origin에 CORS를 허용합니다.
- 오류 화면 개발: 요청 헤더 `X-Mock-Error: 503`(저장소 사용 불가) 또는 `X-Mock-Error: 500`(내부 오류)을 보내면 해당 오류를 돌려줍니다(Mock 서버 전용).
- 서버 없이 정적 응답이 필요하면 [examples/](examples/)의 JSON을 쓰거나, 예시가 들어 있는 [openapi.yaml](openapi.yaml)을 Prism 같은 OpenAPI Mock 도구에 넣을 수 있습니다(선택 사항, 이 저장소의 의존성이 아님).

| Mock `food_id` | 이름 | 보여 주는 상태 |
| --- | --- | --- |
| `FOOD_MOCK_DUJJONKU` | [MOCK] 두쫀쿠 | 대표 사례. 별칭 여러 개, Instagram 상승(7일 +27%), 두 해시태그 질의에 함께 잡힌 게시물 중복 제거, 병합된 이전 ID, 파생 음식, 10-15 한 질의 실패(`PARTIAL`), RSS 제공자 표시값 |
| `FOOD_MOCK_MALATANG` | [MOCK] 마라탕 | 꾸준한 관측, 출처 불명 과거 데이터(`legacy_unknown`) |
| `FOOD_MOCK_TANGHULU` | [MOCK] 탕후루 | 하락(7일 −20%) |
| `FOOD_MOCK_YAKGWA` | [MOCK] 약과 | 10-30 수집 실패(`NOT_OBSERVED`), 11-01 페이지 상한(`LIMITED`) → 7일 순위 제외 |
| `FOOD_MOCK_BUTTERTTEOK` | [MOCK] 버터떡 | 10-31 신규 등록: Instagram 7일 `INSUFFICIENT_COVERAGE`, RSS 급상승, 오늘 포함 점 |
| `FOOD_MOCK_PISTACHIO` | [MOCK] 피스타치오 크림 | RSS만 관측 (Instagram 미추적 → `NOT_OBSERVED`) |
| `FOOD_MOCK_HEUGIMJA` | [MOCK] 흑임자 라떼 | 정상 관측 0(RSS)과 미관측(Instagram)의 차이 |
| `FOOD_MOCK_JJAPJJONKU` | [MOCK] 짭쫀쿠 | 두쫀쿠의 파생 음식(`VARIANT_OF`), 수치는 따로 셈 |
| `FOOD_MOCK_DUBAI_COOKIE` | [MOCK] 두바이 쿠키 | 두쫀쿠로 병합된 이전 ID → 상세에서 `redirect` |

데이터셋 특성: Google 트렌드 RSS는 180일(07-20 수집 장애 → 90일 변화 `NOT_COMPARABLE`), Instagram은 40일 추적입니다. Instagram 캡션 근거는 30일 보존이라 **30일·90일 Instagram 기간 값은 가장 오래된 날의 근거 만료로 대부분 `INSUFFICIENT_COVERAGE`**입니다. 실제 운영에서도 같은 제약이므로 화면이 이 상태를 처리해야 합니다.

### Base URL 설정

`127.0.0.1`(`localhost`)은 **요청을 보내는 기기 자기 자신**을 뜻합니다. 그래서 같은 서버라도 앱이 어디서 실행되는지에 따라 Base URL이 달라집니다.

**Mock 서버와 앱(에뮬레이터·시뮬레이터)이 같은 PC에 있을 때**

| 앱 실행 위치 | Base URL | 이유 |
| --- | --- | --- |
| iOS 시뮬레이터 (Mac) | `http://127.0.0.1:8030` | 시뮬레이터는 Mac의 네트워크를 그대로 쓰므로 `127.0.0.1`이 Mac 자신입니다 |
| Android 에뮬레이터 | `http://10.0.2.2:8030` | 에뮬레이터 안의 `127.0.0.1`은 에뮬레이터 자신입니다. `10.0.2.2`가 에뮬레이터를 실행한 PC를 가리킵니다 |
| 데스크톱 앱, 같은 PC의 브라우저 웹앱 | `http://127.0.0.1:8030` | |
| Android 실기기 (USB 연결) | `http://127.0.0.1:8030` | PC에서 `adb reverse tcp:8030 tcp:8030`을 먼저 실행합니다(휴대폰의 8030 포트를 PC로 연결) |
| iOS·Android 실기기 (Wi-Fi) | `http://<서버 PC의 IP>:8030` | 실기기의 `127.0.0.1`은 휴대폰 자신입니다. 아래 방법을 따르세요 |

**Mock 서버가 다른 PC에 있거나 실기기에서 Wi-Fi로 접속할 때** (예: 백엔드 담당자 PC의 Mock 서버를 함께 쓰는 경우)

- 에뮬레이터·시뮬레이터·실기기 모두 `127.0.0.1`이나 `10.0.2.2`가 아니라 **서버 PC에 접근할 수 있는 IP 주소**를 씁니다. 예: `http://192.168.0.23:8030`
- 서버 PC에서 Mock 서버를 `--host 0.0.0.0`으로 실행해야 합니다. 기본값(`127.0.0.1`)으로 실행하면 같은 PC에서만 접속할 수 있습니다.
- 서버 PC 방화벽에서 TCP 8030 수신을 허용합니다(Windows는 첫 실행 때 뜨는 방화벽 창에서 허용).
- 두 기기가 같은 네트워크에 있어야 합니다. 학교·회사 Wi-Fi는 기기끼리의 통신을 막는 경우가 많으니, 연결되지 않으면 휴대폰 핫스팟 같은 개인 네트워크를 쓰세요.
- 서버 PC의 IP 확인: Windows는 `ipconfig`의 "IPv4 주소", macOS는 `ipconfig getifaddr en0`.
- 연결 확인: 앱을 실행할 기기의 브라우저에서 `http://<서버 PC의 IP>:8030/api/v1/health`가 열리는지 먼저 봅니다.
- iOS 14 이상 실기기는 LAN 주소에 처음 접속할 때 "로컬 네트워크" 접근 허용을 묻습니다. 허용해야 하며, Info.plist에 `NSLocalNetworkUsageDescription`을 넣어 두세요.

**공통**

- 도메인 이름(예: `my-pc.local`, `backend-pc`)으로 접속하면 `403 FORBIDDEN_HOST`입니다. 항상 IP 주소나 `localhost`를 쓰세요(웹 페이지의 DNS 재바인딩 공격 방어).
- 평문 HTTP입니다. Android는 개발 빌드에만 cleartext 허용, iOS는 개발 빌드에만 ATS 예외(`NSAllowsLocalNetworking` 등)를 두고 배포 빌드에는 넣지 마세요([ACCESS.md](ACCESS.md) §4).
- 실제 데이터 서버는 현재 루프백 전용이라 다른 PC나 Wi-Fi 기기에서 접속할 수 없습니다. 위의 다른 PC 접속 방식은 Mock 서버에만 해당합니다.
- Base URL은 빌드 설정(환경별 설정 파일·빌드 플래그)으로 주입하고 코드에 하드코딩하지 마세요. 앱 시작 시 `/api/v1/health`로 연결과 `data_mode`를 확인하는 것을 권장합니다.

### 실제 데이터 서버 (읽기 전용, 로컬)

Windows (PowerShell)

```powershell
py -3.12 -m food_trends.app_api --database <최신 스키마의 SQLite DB 경로>                 # http://127.0.0.1:8020
py -3.12 -m food_trends.app_api --database <경로> --cors-origin http://localhost:3000  # 브라우저 웹앱 개발 시
py -3.12 -m food_trends.app_api --database <경로> --observation-origin mock            # B3 Mock 수집으로 만든 테스트 DB
```

macOS (터미널)

```bash
python3.12 -m food_trends.app_api --database <최신 스키마의 SQLite DB 경로>                 # http://127.0.0.1:8020
python3.12 -m food_trends.app_api --database <경로> --cors-origin http://localhost:3000  # 브라우저 웹앱 개발 시
python3.12 -m food_trends.app_api --database <경로> --observation-origin mock            # B3 Mock 수집으로 만든 테스트 DB
```

- DB를 읽기 전용으로 열고 쓰기·마이그레이션·외부 호출을 하지 않습니다. 스키마가 최신(v11)이 아니면 시작하지 않습니다. 운영 SQLite 원본(v0)은 보관용이라 이 서버로 열 수 없습니다. **운영 데이터는 아래 Oracle 운영 서버(`--store oracle-production`)가 제공합니다.**
- 루프백(`127.0.0.1`)에만 바인딩합니다. 실기기는 `adb reverse tcp:8020 tcp:8020`으로만 접속할 수 있고, 다른 기기 공개는 [ACCESS.md](ACCESS.md) §6의 별도 과제입니다.
- 기본으로 `live_api` 회차만 집계합니다. Mock 수집 회차가 섞인 DB에서도 Mock 행은 값에 들어가지 않습니다.
- 읽을 저장소는 `--store`로 명시합니다(기본 `sqlite`). 어느 저장소든 응답 계약은 같으므로 앱 코드는 바꿀 필요가 없습니다.

| `--store` | 읽는 곳 | 용도 |
| --- | --- | --- |
| `sqlite` (기본) | `--database`로 지정한 최신 스키마(v11) SQLite DB | 개발·검증 |
| `oracle-test` | 백엔드 개발 PC의 `ORACLE_TEST_*` 환경변수가 가리키는 개발용 Oracle 테스트 스키마. 요청마다 읽기 전용 트랜잭션 (`python-oracledb` 필요) | 백엔드의 Oracle 동등성 확인 |
| `oracle-production` | 운영 Oracle 스키마 `MZ_APP`(백엔드 운영 PC의 `data\oracle-prod\oracle-prod.env`: 선언된 운영 스키마와 승인 기록이 있어야 열림). 요청마다 읽기 전용 트랜잭션 | **실제 운영 데이터** (아래 절) |

Oracle 테스트 스키마의 접속 정보는 앱 개발자에게 제공하지 않습니다. 화면 개발은 Mock 서버 또는 SQLite 서버로 충분합니다.

### 실제 운영 서버 (Oracle 운영 스키마, 읽기 전용)

ORACLE-PRODUCTION-CUTOVER-1부터 운영 데이터의 주 저장소는 Oracle 운영 스키마 `MZ_APP`입니다(기존 SQLite 데이터 이관 + 실제 수집 데이터). 관리 서버와 앱 API가 **같은 스키마**를 읽고, 앱 API는 읽기 전용 트랜잭션만 씁니다(DML·DDL 없음).

백엔드 운영 PC(Windows, Oracle은 WSL2·Podman 컨테이너)에서:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\ops\start-oracle.ps1    # Oracle 시작·운영 스키마 응답 확인
powershell -ExecutionPolicy Bypass -File scripts\ops\start-backend.ps1   # 관리 서버 :8000 + 앱 API :8020 (중복 실행 거부)
powershell -ExecutionPolicy Bypass -File scripts\ops\status.ps1          # 상태 확인
powershell -ExecutionPolicy Bypass -File scripts\ops\verify.ps1          # 비파괴 점검(앱 API 응답을 OpenAPI로 검증)
powershell -ExecutionPolicy Bypass -File scripts\ops\stop-backend.ps1    # 정지 → 재기동은 start-backend.ps1
```

앱 API만 직접 띄울 때(운영 환경변수를 불러온 셸에서): `py -3.12 -m food_trends.app_api --store oracle-production --port 8020`.

| 항목 | Mock 서버 | 실제 운영 서버 |
| --- | --- | --- |
| Base URL (백엔드 PC 자신) | `http://127.0.0.1:8030/api/v1` | `http://127.0.0.1:8020/api/v1` |
| Android 에뮬레이터(같은 PC) | `http://10.0.2.2:8030/api/v1` | `http://10.0.2.2:8020/api/v1` |
| Android 실기기(USB) | `adb reverse tcp:8030 tcp:8030` 후 `127.0.0.1:8030` | `adb reverse tcp:8020 tcp:8020` 후 `http://127.0.0.1:8020/api/v1` |
| 다른 PC·Mac·Wi-Fi 실기기 | `--host 0.0.0.0`으로 접속 가능 | **접속 불가**(루프백 전용). Mac·iOS 개발은 Mock 서버를 쓰고, 실데이터 확인은 백엔드 PC의 에뮬레이터·USB 실기기로 합니다 |
| `meta.data_mode` | `mock` | `database`(`observation_origin: live_api`) |

실데이터 확인:

1. `GET /api/v1/health` → 200, `data_mode`가 `database`.
2. `GET /api/v1/foods` → 승인된 음식 목록(현재 `두쫀쿠` 1개). `food_id`는 목록 응답에서 받으세요.
3. `GET /api/v1/foods/{food_id}/timeline?period=7d&source=instagram_graph` → 기본 기간은 어제(KST)까지입니다. 오늘 수집분은 `end_date`에 오늘(KST)을 주면 보입니다.
4. `GET /api/v1/sources/status` → 출처별 마지막 성공 수집 시각.

연결 오류 대응: `503 STORAGE_UNAVAILABLE`이면 Oracle이 내려간 상태입니다(백엔드 담당자가 `start-oracle.ps1`; 앱 API는 재시작 없이 다시 연결됩니다). 연결 거부면 앱 API 프로세스가 없는 상태입니다(`start-backend.ps1`). `403 FORBIDDEN_HOST`면 도메인 이름 대신 IP·`localhost`를 쓰세요. 관리 서버(:8000)의 관리 토큰은 앱에 넣지 않습니다([ACCESS.md](ACCESS.md) §2).

### Mock에서 실제 서버로 바꿀 때

| 항목 | Mock | 실제 서버 |
| --- | --- | --- |
| Base URL 포트 | 8030 | 8020 |
| `meta.data_mode` / `meta.notice` | `mock` / 안내문 | `database` / `null` (테스트 DB면 `observation_origin: mock`과 안내문) |
| 날짜 | 2026-11-03 고정 (`end_date` 최대 2026-11-03) | 현재 날짜 (기본 기간은 어제까지) |
| `food_id` | `FOOD_MOCK_...` | `FOOD_<영숫자>` — 어떤 ID도 코드에 고정하지 말고 목록·검색 응답에서 받으세요 |
| 데이터 양 | 시나리오별로 고르게 채움 | MVP 단계라 음식·관측이 적고 `NOT_OBSERVED`가 많을 수 있음. 빈 상태·미관측 화면이 기본 상태일 수 있습니다 |
| 오류 시뮬레이션 | `X-Mock-Error` 헤더 | 없음 (헤더는 무시) |

계약(경로·필드·enum·오류 형식)은 같으므로 앱 코드는 Base URL만 바꾸면 됩니다.

## 아직 제공하지 않는 기능

| 기능 | 상태 |
| --- | --- |
| 인터넷 공개 배포, TLS, API 키·속도 제한 | 별도 과제 ([ACCESS.md](ACCESS.md) §6) |
| 사용자 계정·로그인·즐겨찾기 동기화·푸시 알림 | 범위 밖. 앱 로컬 저장으로 구현하세요 |
| 출처를 합친 종합 유행 점수 | 제공하지 않음. 공식이 확정되기 전에는 활성화하지 않습니다 |
| YouTube 음식 언급·집계 지표 | 정책상 비활성 (`POLICY_BLOCKED`). 영상 목록은 `/foods/{food_id}/videos`로 영상별 값만 제공(합산·순위 없음) |
| NAVER 검색 지수 저장·집계 | 저장·집계하지 않음 (`NOT_STORED`). 사용자 요청 시 실시간 조회만 `/foods/{food_id}/search-interest`(저장 안 함) |
| 개별 콘텐츠(게시물·기사) 원문·링크·이미지 | 제공하지 않음 (출처 정책·재배포 권한 미확인) |
| 음식 대표 이미지·설명문 | 없음. 앱에서 기본 이미지·아이콘을 쓰세요 |
| 사용자 지정 기간(start_date~end_date), 시간 단위 추이 | v1은 7·30·90일, 일·주 단위만 |
| 저장 집계(빠른 대용량 조회) | 읽기 시 계산. 설계만 있음 |
| 운영 Oracle 저장소로 서비스 | 미승인 (`--store oracle-production`은 시작 거부). 개발용 Oracle 테스트 스키마(`--store oracle-test`)만 지원 |
