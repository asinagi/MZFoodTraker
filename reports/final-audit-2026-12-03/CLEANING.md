# 데이터 정제·정규화 감사와 신규 음식 발견 검증 (2026-12-03)

수치는 모두 운영 Oracle `MZ_APP` 읽기 전용 감사(**2026-12-02T16:32:42Z**, [data_audit.json](gcp/server-audit-20261202T163233Z/data_audit.json))와 서버 상태([status-20261202T172913Z.json](gcp/status-20261202T172913Z.json)), 식품안전나라 실측(다른 세션 mz-1d, 2026-12-01)에서 왔다. 과거 정제 전후 수치 중 기록이 남아 있지 않은 것은 **"기록 없음"**으로 적었고, 다시 만들어 내지 않았다. 원본 예시는 제3자가 쓴 글(캡션·영상 제목·뉴스 요약)을 옮기지 않고 필드 이름·형태와 공개 검색어·음식명만 쓴다.

## 1. 한눈에 보는 정제 전후 (Oracle 운영 이후 `live_api`, 2026-11-07 ~ 12-02)

| 단계 | Google 트렌드 RSS | Instagram | YouTube | 근거 테이블 |
| --- | ---: | ---: | ---: | --- |
| ① 제공자 요청 [원천] | 66회 성공 | HTTP 200 795회 (+상태 미기록 2) | HTTP 200 76회 | `rss_runs`, `execution_calls` |
| ② 제공자 응답 레코드 [원천] | 660 | 6,029 | 3,522 | 같음 |
| ③ 적재 단계로 넘어온 레코드 [DB] | 660 | 5,051 | 1,761 | `ingest_runs.returned_count` |
| ④ 검증 탈락 [DB] | **0** | **0** | **0** | `ingest_runs.rejected_items`, `quality_results` FAIL 0 |
| ⑤ 고유 항목(중복 제거 후) [DB] | 232 | 394 | 705 | `source_items` (`UNIQUE(source_code, external_key)`) |
| ⑥ 중복으로 합쳐진 등장 [계산 ③−⑤] | 428 (64.8%) | 4,657 (92.2%) | 1,056 (60.0%) | `run_items` |
| ⑦ 음식 연결 확정 [DB] | 0 (FOOD 분류 0) | 게시물 284(활성) + 115(만료) | 지표로 쓰지 않음(정책) | `food_mentions` |
| ⑧ 음식별 관측 행 [DB] | 항목 지표 1,560 | 음식 지표 166행(완전 33·상한 133) | 0 | `metric_observations` |

- ②와 ③의 차이: ②는 HTTP 응답 한 장에 담긴 레코드 수(해시태그 조회 응답과 여러 쪽 포함)를 호출 기록에 남긴 값이고, ③은 실행이 끝난 뒤 적재 단계에 넘어온 게시물·영상 수다. 둘은 정의가 다른 실측값이며 차이의 원인을 레코드 단위로 나눈 기록은 **없다**.
- 반복 수집 때문에 같은 게시물이 계속 다시 돌아오므로 중복 비율이 높다(Instagram은 같은 해시태그를 1시간마다 다시 조회).
- 이전(SQLite) 수집분(`legacy_unknown`)은 2026-11-07 이전 때 그대로 옮겼다: `source_items` 555, `source_contents` 986, `item_snapshots` 840, `run_items` 1,085, `quality_results` 10,402, `rss_classifications` 370 — 거부 0(`migration_batches`).

## 2. 수집원별 원본 → 정규화 필드 매핑

원본은 공통 봉투(`food_trends/contracts.py`, `source-envelope-v1`)에 출처·어댑터 버전·정책·요청 맥락과 함께 싸이고, 인증정보처럼 생긴 키(`apikey`, `token`, `client_secret` 등 30여 개)나 인증정보가 든 URL이 들어오면 저장 전에 거부한다.

| 출처 | 원본 필드 | 정규화 필드 (`source_contents.content_json`) | 자료형 변환 |
| --- | --- | --- | --- |
| RSS | `title` | `keyword` | 문자열, NFC·공백 정리 |
| | `ht:approx_traffic` ("2000+") | `traffic` | 문자열 그대로(수치로 바꾸지 않음, 단위 `approximate_search_traffic_text`) |
| | `pubDate` (RFC 822) | `published_at`(ISO 8601 UTC) + `published_raw`(원문) | 시각 파싱, 원문 보존 |
| | `ht:news_item` | `news[]{title, snippet, url, source}` | 목록 |
| Instagram | `id` | `id`(외부 키, 형식 검사) | 문자열 |
| | `caption` | `caption` + `caption_tags[]` | 캡션에서 해시태그 추출(NFC·공백 정리 후 casefold, 게시물당 한 번) |
| | `timestamp` | `published_at` | ISO 8601 |
| | `media_type`, `permalink` | 같은 이름 | 문자열 |
| YouTube | `id.videoId` / `id` | `video_id`, `video_url` | 문자열 |
| | `snippet.*` | `title`, `description`, `channel_id`, `channel_title`, `published_at`, `thumbnail_url` | ISO 8601, 빈 문자열 유지 |
| | `statistics.*Count` | `view_count`, `like_count`, `comment_count` | 제공자가 준 문자열 그대로 보관, 화면에서만 숫자 표시. 없으면 `null`(0으로 바꾸지 않음) |
| | `contentDetails.duration` | `duration` | ISO 8601 기간 문자열 |
| 식품안전나라 | `PRDLST_REPORT_NO`, `PRDLST_NM`, `BSSH_NM`, `PRDLST_DCNM`, `PRMS_DT`, C002 `RAWMTRL_NM` | `report_no`, `name`, `maker`, `food_type`, `permitted_on`, `raw_materials` | 보고번호는 **문자열**(앞자리 0 보존, 숫자형 거부), 허가일 YYYYMMDD → YYYY-MM-DD |

## 3. 결측값 처리 (필드 상태, `item_snapshots.field_states_json`)

각 레코드의 필드마다 `provided`/`not_provided`/`null`/`empty` 상태를 남기고, 값이 없으면 빈 값이나 0으로 채우지 않는다. 운영 DB의 최신 스냅숏 기준 [DB]:

| 출처 | 필드 | 제공 | 없음 |
| --- | --- | ---: | --- |
| RSS (232) | `news` | 224 | not_provided 8 |
| | `related_queries` | 0 | not_provided 232 (피드가 주지 않음) |
| Instagram (579) | `caption` | 576 | null 3 |
| YouTube (705) | `description` | 489 | empty 216 |
| | `comment_count` | 670 | null 35 (댓글 비공개) |
| | `like_count` | 689 | null 16 (좋아요 비공개 → 화면 "비공개") |
| | `duration` | 704 | null 1 |

화면 규칙도 같다: 관측하지 않은 날은 `—`(미관측), 관측했는데 0건이면 `0`. 같은 값으로 취급하지 않는다.

## 4. 검증 규칙(16종)과 결과 [DB, `quality_results`]

| 규칙 | 검사 | PASS | WARN | FAIL |
| --- | --- | ---: | ---: | ---: |
| `required.external_key`, `format.external_key` | 외부 키가 있고 출처별 형식에 맞음 | 8,557 / 8,557 | 0 | 0 |
| `payload.json`, `encoding.text` | 본문이 올바른 JSON, 제어문자 등 깨진 글자 없음 | 8,557 / 8,557 | 0 | 0 |
| `time.published_at` | 게시 시각 파싱 가능 | 8,557 | 0 | 0 |
| `fields.states` | 기대 필드의 존재 | 7,264 | 1,293 (선택 필드 없음: 위 3절) | 0 |
| `type.counts` | 조회수 등 숫자 필드 형식 | 1,761 | 0 | 0 |
| `coverage.scope` | 실행이 끝까지 받았는지 | 204 | 165 (쪽수·예산 상한 LIMITED) | 0 |
| `request.metadata`, `version.source_schema`, `version.api` | 요청 맥락에 인증정보 없음, 스키마·API 버전 | 369 / 369 / 166 | 0 | 0 |
| `unit.defined`, `type.metric_value`, `policy.metric_storage` | 지표 단위·값·저장 허용 | 1,560 각 | 0 | 0 |
| `policy.naver_values` | NAVER 지수는 저장하지 않음 | 2 | 0 | 0 |

출처별 합계: RSS PASS 13,858·WARN 665, Instagram PASS 31,882·WARN 201, YouTube PASS 11,852·WARN 592, NAVER PASS 8. **FAIL 0건**이라 탈락(④)도 0이다. WARN은 버리지 않고 표시(상한 → 화면 "n건 이상", 필드 없음 → "비공개"/"미기재").

## 5. 중복 식별·제거

| 방법 | 결과 [DB] |
| --- | --- |
| 출처+외부 키 유일(`source_items`), 회차마다 등장은 `run_items`로 기록 | RSS 660 등장 → 232 항목, Instagram 5,051 → 394, YouTube 1,761 → 705 (1절 ⑥) |
| 본문 해시(`payload_hash`)가 바뀔 때만 새 스냅숏 | 스냅숏 RSS 1,148, Instagram 602, YouTube 1,393 |
| 같은 배치 안 중복 → `duplicate.batch` 경고 | 운영 기간 0건 |
| 한 게시물 안에서 같은 해시태그 여러 번 → 한 번만 | 해시태그 추출 단계(`instagram_analysis.extract_hashtags`) |
| 식품안전나라: 대표명·별칭 검색 결과를 품목보고번호로 합침 | 두쫀쿠(12-01 실측): I1250 42행 + C002 42행 → 제품 42, 중복 0, 보고번호 연결 100% |

## 6. 비음식 데이터 제거

### 6.1 Google 트렌드 RSS 분류 (`rss_classifications`, 분류기 `target-context-rules-v2`)

검색어 자체가 음식이라는 직접 근거가 있을 때만 FOOD/REVIEW로 두고, 뉴스 기사에 음식 단어가 나와도 검색어의 음식성으로 옮기지 않는다.

| 분류 | 개체 유형 | 항목 [DB] |
| --- | --- | ---: |
| NON_FOOD | UNKNOWN(직접 근거 없음) | 452 |
| | EVENT(행사·경기) | 49 |
| | ORGANIZATION | 41 |
| | NON_FOOD_PRODUCT | 23 |
| | LOCATION | 20 |
| | PERSON | 15 |
| REVIEW | UNKNOWN | 2 (`호박`, `헬로 키티 리 유저 블컵`) |
| FOOD | — | 0 |
| **합계** | | 602 → 음식 후보로 넘어간 것 1(REVIEW 1건이 후보) |

주요 제외 사유(개수): "검색어 자체가 음식임을 뒷받침하는 직접 근거 없음" 452, "행사/경기/활동" 49, "기관/조직 형태" 22, "음식/출시 표현이 있는 배경 뉴스는 직접 근거에서 제외" 21, "장소/시설" 20, "금융/기업 활동 문맥만" 19, "인물 역할" 14, "비식품 상품 범주" 14. NON_FOOD 예시(공개 검색어, 인물 제외): `선박`, `서울지하철`, `삼성디스플레이`, `spotify wrapped`, `acl two`.

### 6.2 Instagram: 검색으로 찾은 게시물 vs 음식 연결 확정

해시태그 검색으로 돌아온 게시물은 "그 해시태그로 검색해 찾았다"는 사실만 `item_query_matches`(SEARCH_ONLY)에 남긴다. 음식에 연결(`food_mentions`)하는 것은 **캡션 해시태그가 승인된 별칭과 정확히 같을 때**만이다(`resolution_version approved-exact-alias-v1`).

| 단계 [DB] | 값 |
| --- | ---: |
| 검색 일치 기록(live) | 6,812행, 항목 1,099 (Instagram·YouTube 포함) |
| 정확 별칭 연결(활성) | 295행, 게시물 284 |
| 정확 별칭 연결(만료: 캡션 30일 경과) | 115 |
| 음식별 활성 연결 | 두쫀쿠 159, 피자설기 74, 버터떡 32, 탕후루 17, 약과 13 |

## 7. 음식명 추출·대표명·별칭·FOOD_ID

| 처리 | 실제 동작 | 결과 [DB] |
| --- | --- | --- |
| 이름 정규화 | `food-nfc-space-v1`: 유니코드 NFC, 연속 공백 1칸, 앞뒤 공백 제거, 제어문자 거부, 1~200자 | 별칭 5개 모두 정규화 전후 같음(바뀐 것 0) |
| 해시태그 비교 | 정규화 후 casefold | — |
| 대표명·별칭 | 음식마다 대표명 1개, 승인된 별칭(범위 `food:ko`). 같은 이름이 다른 음식에 붙지 않게 검사 | 음식 5개(두쫀쿠·피자설기·버터떡·약과·탕후루, 모두 PRODUCT), 별칭 5개 |
| FOOD_ID | 승인 시 `FOOD_` + UUID4(32자리 16진수) 발급, 병합되면 `merged_into`로 새 ID를 가리킴 | 5개, 병합 0 |
| 별칭 승인 후 재연결 | 새 별칭이 승인되면 남아 있는 근거로 과거 항목을 다시 연결(`entity_change_effects`) | 별칭 승인 5회: 새 연결 116, 근거가 없어 재처리 불가 745 (만료 캡션·지표 비대상 항목) |
| 관계 | 변형·관련 음식(`food_relations`) | 0 |

## 8. 품목보고번호 기반 공공데이터 연결 (식품안전나라)

1. 승인 음식의 대표명·별칭으로 I1250(제품)과 C002(원재료)를 각각 조회한다.
2. 두 결과를 **품목보고번호**(`PRDLST_REPORT_NO`, 문자열)로 합친다. 별칭 두 개로 같은 제품이 나와도 한 번만 센다.
3. 제품명 규칙으로 "음식 자체·변형"(core)과 "파생 제품"(derived)을 나눈다. 원재료는 표기 정리 후 빈도를 세고, 식품유형으로 추정한 재료는 "추정"으로 표시한다.
4. 음식 ID별 JSON 파일에 요약만 둔다.

| 음식 | 신고 제품 [파일] | core / derived | 원재료 기재 |
| --- | ---: | --- | ---: |
| 약과 | 1,000 (조회 상한 → 화면 "1000건 이상") | 840 / 148 | 1,000 |
| 버터떡 | 168 | 158 / 10 | 168 |
| 탕후루 | 141 | 131 / 10 | 141 |
| 피자설기 | 76 | 76 / 0 | 76 |
| 두쫀쿠 | 42 | 29 / 13 | 42 |

두쫀쿠 실측(12-01): 원재료 토큰 366개 → 정규화 후 269개, 제조사 28곳, 신고 월 8개. 다른 음식의 원재료 토큰 전후 수는 파일에 요약만 있어 **기록 없음**.

## 9. 시계열 집계

| 지표 | 정의 | 행 [DB] |
| --- | --- | ---: |
| `instagram.observed_posts` (음식) | 실행 한 번에 확인한 그 음식의 고유 게시물 수. 쪽수 상한에 닿으면 coverage LIMITED(하한값) | 166 (COMPLETE 33, LIMITED 133). 음식별 행·합: 두쫀쿠 34·2,495, 피자설기 33·1,239, 버터떡 33·807, 약과 33·302, 탕후루 33·208 |
| `rss.approx_traffic` (항목) | RSS 항목의 대략 검색량 문자열 | 1,560 |

- 화면의 일별 값(`/timeline`)은 그 날 관측된 **고유 게시물**을 다시 세어 만든다(같은 게시물이 여러 실행에 나와도 하루에 한 번). 위 "합"은 실행별 값을 더한 것이라 고유 게시물 수가 아니다.
- 기간 값(`/metrics`)은 모든 날이 관측·완결일 때만 숫자, 증감은 두 기간 모두 완전 관측일 때만 계산하고 그 외에는 "관측 부족"·"비교 불가"로 표시한다. 관측하지 않은 기간은 0으로 보지 않는다.
- NAVER 지수와 YouTube 통계는 스키마 제약으로 이 테이블에 들어갈 수 없다.

## 10. 보존 기간 만료 데이터 삭제

| 대상 | 기한 | 실제 [DB/로그] |
| --- | --- | --- |
| Instagram 캡션 | 30일 후 비움(`field_purged_at`) | 이전 수집분 185 중 184 비움(10-26 수집분), 연결 115 EXPIRED |
| YouTube 영상 정보 | 29일 | 운영 기간 만료 0 (가장 오래된 영상 11-07 수집 → 12-06 이후 만료 예정) |
| 예약 명령(`planner_commands`) | 1시간 | 운영 이전 후 30회 정리에서 1,292건 삭제(`retention.jsonl`, 12-01 18:43Z ~ 12-02 16:31Z) |
| 그 밖의 만료(`expired_items`·`purged_snapshots` 등) | — | 같은 30회 모두 0 |

## 11. 신규 음식 발견 알고리즘 검증 (§6)

### 11.1 구조

발견 v2(`food_trends/discovery.py`): 승인 음식 게시물의 캡션에서 같이 쓰인 해시태그를 7일 창으로 모은 뒤, 지명·지명 접두·일반어·잡음 문자열/접미·기호·숫자·길이·음식어 없음·기존 음식·이미 후보를 거르고, **식별 점수**(음식명일 가능성)와 **유행 판단**(직전 7일을 관측했을 때만 RISING/NOT_RISING, 아니면 INSUFFICIENT_DATA)을 따로 붙여 후보로 제출한다. 자동 승인은 없다.

### 11.2 실제 운영 수치

| 항목 | 값 | 기준 |
| --- | --- | --- |
| 분석 게시물 | 256 | 12-02 17:01:00Z 자동 실행 [서버] |
| 추출 해시태그(고유) | 856 | 같음 |
| 필터 탈락 | 게시물 수 부족 526, 잡음 문자열 89, 지명 접두 59, 일반어 40, 잡음 접미 36, 기호·숫자 34, 이미 후보 29, 지명 23, 길이 8, 음식어 없음 7, 기존 음식 5 | 같음 |
| 이번 실행 새 후보 | 0 (한도 초과 0) | 같음 |
| 같은 시점 재분석 | 게시물 284, 고유 태그 897, 태그 출현 1,618, 제안 0 | 12-02 16:32Z 분석만 [DB] |
| 실행별 이력 | **기록 없음**(실행 결과는 메모리에 최근 1회만, DB에 저장하지 않음) | — |
| 누적 후보 [DB] | Instagram 공동 해시태그 33(모두 NEEDS_REVIEW), RSS 1(NEEDS_REVIEW), 직접 입력 6(승인 5·거절 1) | `food_candidates` |
| 별칭 후보 | 별칭으로 분류된 자동 후보 0. 단, `두바이쫀득쿠키`(두쫀쿠의 다른 이름)가 신규 후보로 올라옴 | 후보 목록 |
| 운영 DB 관리자 승인·거절 | 자동 발견 후보에 대해서는 **0건**(모두 검토 대기). 승인 5건은 직접 입력 음식 | `food_events` |
| 승인 후 추적 | 승인 음식 5개 모두 Instagram 추적 ACTIVE, YouTube ACTIVE, NAVER DataLab은 두쫀쿠만 등록 후 PAUSED | `tracking_targets` |
| 실제 수집 | 5개 음식 모두 Instagram 관측 33~34행, 마지막 성공 16:01Z(피자설기), 다른 음식은 LIMITED로 수집 중 | `metric_observations`, `tracking_targets` |
| 승인 흐름 시연 | 최신 백업 복구본에서: `머랭롤` 신규 승인 → 공개 API 목록에 즉시 노출, `두바이쫀득쿠키` → `두쫀쿠` 별칭 연결 → 검색이 두쫀쿠로 해석, `인스타툰` 거절 | [gcp/captures/approval-restored-copy](gcp/captures/approval-restored-copy/) |
| 식품안전나라 신규 신고 발견 | 12-02 16:31:45Z: 최근 7일 변경 2,733행 → 신규 신고 992건, 제조사 3곳 이상 음식명 목록(후보는 관리자가 등록할 때만) | [서버] |

### 11.3 음식 식별 정확도와 유행 여부 — 구분해서

- **정확도·재현율은 산출하지 않는다.** 정답 데이터(사람이 판정한 음식/비음식 표본)가 없고, 운영 DB에서 자동 후보에 대한 관리자 판정도 아직 0건이다.
- 참고로 이 보고서 작성자가 대기 후보 33개 이름을 읽어 본 결과(공식 판정 아님): 음식명으로 보이는 것 19(`베이글`, `초코바람떡`, `과일찹쌀떡`, `생딸기파블로바`, `쫀득쿠키`, `수제쿠키`, `티라미수`, `조개마카롱`, `마카롱`, `초코설기`, `요거트찹쌀떡`, `콘치즈설기`, `소금빵`, `찹쌀떡`, `요거트모찌`, `파블로바`, `모찌`, `머랭케이크`, `머랭롤`), 기존 음식의 다른 이름 1(`두바이쫀득쿠키`), 재료 2(`카다이프`, `피스타치오`), 음식명이 아닌 것 11(`두바이`, `상해`, `상해여행`, `이디야커피`, `디저트트렌드`, `제품제공`, `한정선`, `shorts`, `편의점신상`, `편의점디저트`, `인스타툰`). 이 중 `shorts`·`인스타툰`·`편의점신상`·`편의점디저트`는 12-01 필터 보강(`a8ace9f`) 이전에 들어온 후보이며, 지금 필터는 이런 태그를 거른다.
- **유행 판단**: 발견 v2는 직전 7일을 관측한 경우에만 RISING/NOT_RISING을 매기고 아니면 INSUFFICIENT_DATA로 둔다. 자동 수집이 12-01에 시작되어 직전 7일 관측이 쌓이는 12-08 이전에는 대부분 INSUFFICIENT_DATA가 정상이며, "실제로 유행했는가"를 검증할 외부 정답은 없다.
