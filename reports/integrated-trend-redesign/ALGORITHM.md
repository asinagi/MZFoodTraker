# 유행 판정 알고리즘 trend-v2.0 (2026-12-14)

코드: `food_trends/trend_v2.py` (정책 버전 `POLICY_VERSION = 'trend-v2.0'`), 설정: `food_trends/trend_settings.py`의 `v2`·`v2_lifecycle`·`v2_detection_weights`·`v2_tracking_weights`, 저장: `food_trends/trend_schema.py` (스키마 3), 실행: `food_trends/trend_worker.py`의 `v2` 단계(매시), 수집 주기 연결: `food_trends/oracle_execution.py`의 `_schedule_slot`/`_cadence`.

이전 점수(trend-score-v2, `trend_scoring.py`)와 후보 목록(semantic-rules-v2, probe-v1)은 지우지 않았다. 계산은 그대로 돌고 관리자 화면과 deprecated 경로(`/trends/lists`의 승인 음식 유형)에만 남는다. 공개 화면의 두 목록은 이 문서의 규칙만 쓴다.

## 1. 관측 계약 (F02)

| 원천 | v2에서의 역할 | 제한 |
|---|---|---|
| Instagram 음식별 직접 해시태그 검색 (`instagram.observed_posts`, 승인 음식의 자기 쿼리) | **유일한 판정 시계열** (P·G·A·S) | 자연 발견(공동 태그·캡션)과 후보 직접 검색은 넣지 않는다. 고유 게시물, 게시 시각 KST 일 단위 |
| 언론 RSS (승인 매체, 광고성 제외) | 확산 B, 최근성 R의 근거 | 기사 수를 언급량에 더하지 않는다 |
| Google 트렌드 RSS | 확산 B의 근거(등장 여부만) | `2,000+` 같은 문자열을 수치로 바꾸지 않는다 |
| NAVER DataLab | 쓰지 않음 | 응답·파생값 저장 금지(현행 정책) |
| Google 트렌드 Explore | 쓰지 않음 | 자동 수집 승인 전 우회 수집 금지, CSV는 상세 보조 화면만 |
| YouTube | 쓰지 않음 | 합산·순위·성장률 미제공 유지 |
| 식품안전나라 | 쓰지 않음 | 제품 신고는 판매량·현재 유행이 아님 |

### 1.1 하루의 관측 상태

- 한 검색 회차(`ingest_runs`, 음식의 쿼리 하나)는 검색 시각에서 24시간 전까지를 읽는다. 페이지 상한에 걸린 회차(`LIMITED`/`PARTIAL`)는 받은 가장 오래된 게시물 시각까지만 읽은 것으로 본다(`run_spans`). 실패한 회차(값 `NOT_OBSERVED`)는 아무것도 읽지 않은 것이다.
- KST 하루가 **COMPLETE**: 그날 쓰인 모든 쿼리의 읽은 구간이 그날 00:00~24:00을 빈틈없이 덮는다. **LIMITED**: 일부만 덮음(값은 하한 `lower_bound`로만 기록, 판정에 쓰지 않음). **NOT_OBSERVED**: 덮은 구간 없음(`null`, 0이 아님). 실제 0은 COMPLETE이면서 게시물 0건인 날이다.
- 게시물은 `food_mentions`(ACTIVE·EXPIRED: 캡션 보존 기간이 지나도 언급 기록은 남아 계속 센다)를 그 음식의 회차에 연결된 `run_items`로 묶어, 게시물 ID로 중복을 없애고 `source_items.published_at`의 KST 날짜로 센다.
- 수집 빈도와 무관하다: 매시 검색이든 6시간 검색이든 하루를 다 덮으면 같은 수를 센다(테스트 `test_collection_frequency_does_not_change_counts`). 검색을 자주 해서 늘어난 양은 성장으로 잡히지 않는다.
- 쿼리 집합이 바뀐 날(별칭 추가·삭제)이 비교 창 안에 있으면 G·A를 계산하지 않는다(`QUERY_SET_CHANGED`). 새 쿼리가 하루 중간에 시작하면 그날은 LIMITED다.
- 끝나지 않은 오늘은 평가하지 않는다. 하루가 끝난 뒤 `grace_hours`(6시간) 지나야 그날을 확정한다(늦게 잡히는 게시물 반영).

### 1.2 측정이 뜻하지 않는 것

값은 서비스가 그 음식 해시태그를 직접 검색해 읽은 게시물 수다. Instagram 전체 게시물 수, 검색량, 판매량이 아니다. 다른 원천의 값과 더하지 않는다.

## 2. 구성 점수 (모두 0~100, 계산 못 하면 `null`)

| 기호 | 이름 | 식 | 필요한 관측 |
|---|---|---|---|
| P | 인기도 | `100·ln(1+x7)/ln(1+x_ref)`, x7 = 최근 7일 게시물, `x_ref = 1000` (고정 척도: 7일 1,000건 = 100, 10배마다 약 33점). 상한 100 | 최근 7일 중 COMPLETE ≥ 5일(`p_min_days`). 5~6일이면 7일로 환산하고 `estimated` 표시 |
| G | 성장 | `50 + 50·tanh(ln((c+1)/(p+1)) / 0.7)`, c = 최근 3일, p = 그 앞 3일. 원시 변화율 `c/p − 1`은 p > 0일 때만 | 6일 모두 COMPLETE, 쿼리 집합 동일 |
| A | 가속 | 세 개의 3일 구간 a, b, c(오래된 순)에서 `50 + 50·tanh((ln((c+1)/(b+1)) − ln((b+1)/(a+1))) / 0.7)` | 9일 모두 COMPLETE, 쿼리 집합 동일 |
| B | 확산 | 최근 7일 근거가 있던 채널 수(Instagram 직접 검색 게시물 > 0, Google 트렌드 RSS 등장, 언론 기사) + 0.5·(언론 매체 수(최대 5) − 1), `100·(1 − exp(−e/2.5))` | 그 7일에 세 채널 중 하나라도 관측된 날이 있음(없으면 `null`) |
| R | 최근성 | `100·exp(−h/72)`, h = 평가일 끝에서 최근 30일 안의 마지막 실제 근거(게시물·기사)까지 시간. 30일 동안 검색했는데 근거가 없으면 0(실제 0) | 30일 안에 COMPLETE인 날이 없으면 `null` |
| S | 지속 | 최근 14일 중 COMPLETE인 날 가운데 게시물 ≥ 3건인 날의 비율 × 100 | COMPLETE ≥ 7일 |

음식별 과거 최대치를 100으로 만든 지수는 쓰지 않는다. P는 모든 음식에 같은 척도다.

## 3. 종합 점수

- 탐지 D = 0.10P + **0.40G + 0.20A** + 0.15B + 0.10R + 0.05S (성장·가속 60%)
- 추적 T = **0.40P** + 0.15G + 0.05A + 0.10B + 0.10R + **0.20S**
- 구성 점수가 하나라도 `null`이면 D·T도 `null`이다(채우거나 0으로 두지 않음). 관리자 화면에는 A·S 없이 계산한 `detection_short`(단기 D)를 따로 보여 주지만 공개 판정에는 쓰지 않는다.
- 가중치는 설정 `v2_detection_weights`·`v2_tracking_weights`(합 1.00 검사)이며 바뀌면 다음 평가부터 적용된다.

## 4. 공개 판정 (F03, F06)

공개 상태는 음식마다 하나(`RISING`, `SUSTAINED`, `NONE`, `UNKNOWN`)다. 두 목록은 같은 음식을 동시에 싣지 않는다(RISING 우선).

**지금 뜨는 음식 (RISING)**: 다음을 모두 만족하는 날.
1. 검증된(승인) 음식
2. D가 계산됨, D ≥ 75 (`rising_min_detection`)
3. 그 앞 3일 ≥ 3건 (`rising_min_previous`), 최근 3일 ≥ 10건 (`rising_min_recent`)
4. 증가율 ≥ 25% (`rising_min_increase`)
5. 최근 3일 중 2일 이상(`rising_min_days`)이 그 앞 3일의 하루 평균보다 많음 (하루 폭증은 상승이 아님)

**유행이 지속되는 음식 (SUSTAINED)**: 진입은 P ≥ 60이고 최근 7일 ≥ 20건인 날이 3일 연속, 유지는 P ≥ 40이고 7일 ≥ 10건. 유지 조건 아래로 내려가면 빠진다. 성장 둔화만으로는 빠지지 않는다.

**UNKNOWN**: 그날 P(또는 판정에 필요한 값)를 계산할 수 없음(결측·LIMITED·수집 장애). 모든 연속 카운트를 끊는다. 수집 장애로 퇴출되지 않는다.

**목록**: 한 스냅숏(`tr_top_snapshots`, 하루 평가가 바뀔 때만 새로 씀)에서 rising은 D 내림차순(동점: P, food_id), sustained는 P 내림차순(동점: T, food_id). 목록마다 최대 10개, 채우지 않는다. `status`: `OK`, `EMPTY`(평가했지만 해당 없음), `INSUFFICIENT_DATA`(판정 가능한 음식 없음). 순위 이동은 이전 날짜의 마지막 스냅숏과 비교한다.

## 5. 수집 생애주기 (F04, F05)

세 축은 서로 독립이다.

| 축 | 값 | 저장 |
|---|---|---|
| 검증 | `CANDIDATE`(후보 직접 검색 중), `VERIFIED`(승인 음식), `REJECTED` | `tr_food_state.verification`, 후보는 `tr_terms`/`tr_probes` |
| 수집 생애주기 | `PROVISIONAL`(후보 임시 추적), `ACTIVE`, `COOLING`, `DORMANT` | `tr_food_state.lifecycle`, 에피소드 `tr_food_episodes` |
| 공개 상태 | `RISING`, `SUSTAINED`, `NONE`, `UNKNOWN` | `tr_food_state.public_status`, 날짜별 `tr_food_days` |

전이 (매일, 완료된 날 기준, `v2_lifecycle` 설정):

| 전이 | 조건 |
|---|---|
| ACTIVE → COOLING | P < 30이 3일 연속, 또는 P < 20이고 G < 40(확인된 하락) |
| COOLING → ACTIVE | P ≥ 30이 3일 연속 |
| ACTIVE/COOLING → DORMANT | P < 20이고 7일 게시물 < 10인 날이 14일 연속, 그 사이 상승 반전(G ≥ 60) 없음 |
| DORMANT → ACTIVE | 저빈도(주 1회) 검색 한 번에 24시간 게시물 ≥ 3 (`wake_posts_24h`, 사유 `WAKE_SEARCH_POSTS`) 또는 P ≥ 30 (`WAKE_P`): 같은 FOOD_ID로 새 에피소드(`episode_no + 1`). 정상 주기로 돌아가 표준 관측을 다시 쌓고, 공개 목록 자격은 그 관측으로 처음부터 다시 판정한다 |

- 결측·LIMITED 날(UNKNOWN)은 모든 연속 카운트를 0으로 되돌린다. 13일 저인기 + 결측 1일 + 저인기는 휴면이 아니다.
- 휴면은 승인 취소나 삭제가 아니다. 공개 목록에서 빠지고 검색 간격이 늘어날 뿐이며 이력은 남는다.
- 수동 변경: 관리자 `v2_lifecycle` 작업(처리자·사유 필수, 이벤트 `V2_LIFECYCLE_MANUAL`, 낙관적 잠금 `expected_revision`). 다음 평가는 그 상태에서 이어진다. 수동 DORMANT는 자동 휴면과 같이 에피소드를 닫고 지속 진입 연속일을 0으로 돌린다. 그래서 다음 날 재진입 조건(P ≥ 30 또는 24시간 3건)을 만족해 깨어나도 새 에피소드로 시작하며, "꾸준히 인기"에는 3일을 다시 채워야 오른다. 휴면을 영구 제외로 쓰지 않는다. 공개에서 영구히 빼려면 음식 승인 취소(revoke)를 쓴다.

**수집 주기** (`v2_lifecycle.mode = ON`일 때): ACTIVE는 원래 간격(Instagram 1시간), COOLING 6시간(`cooling_hours`), DORMANT 168시간(`dormant_hours`, 주 1회 재점검). 스케줄러는 더 긴 쪽만 따르고(짧게 만들지 않음), 슬롯은 epoch 기준 고정 배수라 재시작해도 같은 시각에 돈다. 상태를 읽지 못하면 원래 간격으로 돌아간다(fail safe). COOLING 음식은 게시물이 적어 6시간 검색도 하루를 다 덮으므로(상한에 안 걸림) 비교 기준이 유지되고, 덮지 못하면 그날은 UNKNOWN이 되어 저빈도 전환이 퇴출을 만들지 않는다. 후보 임시 추적(PROVISIONAL)은 기존 probe 설정(최대 5개, 3시간 검색, 최대 14일)을 그대로 쓴다.

**자동 편입(후보 → 승인 음식)**: 기존 자동 승인 파이프라인(`auto_approval`)이 그대로 판정하며 운영 모드는 **SHADOW**다(코드 가드: `AUTO_APPROVAL_ENABLED`가 꺼져 있고 NVIDIA NIM은 평가 전용). 조건 충족은 기록만 하고 실제 승인은 관리자가 한다. 승인된 음식은 다음 평가부터 같은 FOOD_ID로 v2 평가에 들어간다.

## 6. 실행 (워커)

- `trend_worker`의 `v2` 단계가 매시 돈다. 마지막으로 확정한 날 다음 날부터 확정 가능한 마지막 날까지(처음에는 `backfill_days` 45일 범위의 첫 검색일부터) 하루씩 평가한다.
- 하루 평가 = `tr_food_days` 행(기본키 food_id·day_key·policy_version, `insert_ignore`) + `tr_food_state` 갱신 + 에피소드 + `tr_events`(`V2_*`)를 한 트랜잭션으로 쓴다. 중간에 멈추면 다음 실행이 마지막으로 쓴 날 다음부터 이어 간다. 같은 날을 두 번 쓰지 않는다.
- 스냅숏은 모든 음식의 평가가 끝난 뒤 내용 키(`snapshot_key`)가 바뀔 때만 새로 쓴다.
- 운영 DB에는 실제 관측만 들어간다. 테스트와 재생은 격리된 SQLite나 읽기 전용 조회로 한다.

## 7. 설정 (단일 진실 공급원, 버전 관리)

| 키 | 기본값 |
|---|---|
| `v2_detection_weights` | popularity 0.10, growth 0.40, acceleration 0.20, diffusion 0.15, recency 0.10, sustain 0.05 |
| `v2_tracking_weights` | popularity 0.40, growth 0.15, acceleration 0.05, diffusion 0.10, recency 0.10, sustain 0.20 |
| `v2` | x_ref_posts_7d 1000, p_min_days 5, growth_scale 0.7, acceleration_scale 0.7, recency_half_hours 72, diffusion_scale 2.5, sustain_days 14, sustain_min_days 7, sustain_min_posts 3, rising_min_previous 3, rising_min_recent 10, rising_min_increase 0.25, rising_min_days 2, rising_min_detection 75, grace_hours 6, backfill_days 45 |
| `v2_lifecycle` | mode ON, cooling_p 30, cooling_days 3, cooling_fast_p 20, decline_max_growth 40, reactivate_p 30, reactivate_days 3, dormant_p 20, dormant_days 14, dormant_max_posts_7d 10, reversal_growth 60, wake_posts_24h 3, sustained_enter_p 60, sustained_enter_posts_7d 20, sustained_enter_days 3, sustained_keep_p 40, sustained_keep_posts_7d 10, cooling_hours 6, dormant_hours 168 |

- 서버 검사(`_check_v2`): 가중치 합 1.00·음수 금지, 점수 임계값 0~100, 일수는 1 이상 정수, 척도 > 0, p_min_days ≤ 7, rising_min_days ≤ 3, sustain_min_days ≤ sustain_days ≤ 30, rising_min_recent ≥ rising_min_previous, grace_hours ≤ 48, backfill_days ≤ 90, 히스테리시스(dormant_p ≤ cooling_p, cooling_fast_p ≤ cooling_p, reactivate_p ≥ cooling_p, 유지 기준 ≤ 진입 기준, dormant_days ≥ cooling_days, 1 ≤ cooling_hours ≤ dormant_hours ≤ 672), mode ∈ OFF/SHADOW/ON. 어기면 400이고 저장되지 않는다.
- 변경은 `tr_settings`의 새 revision과 `SETTING_CHANGED` 이벤트(이전·이후 값, 처리자, 사유)로 남는다. 관리자 화면에서 이력의 변경 하나를 골라 그 이전 값으로 되돌릴 수 있다(`SETTING_ROLLED_BACK`, 되돌린 값도 같은 검사를 거침).
- 평가된 하루마다 `tr_food_days.components_json.settings`에 그날 계산에 쓴 설정이 남는다: 네 설정 키(`v2`, `v2_lifecycle`, `v2_detection_weights`, `v2_tracking_weights`)의 revision(0 = 코드 기본값)과 실제 값의 해시(16자). 정책 버전은 `policy_version` 열(`trend-v2.0`)에 있다. 설정을 바꾸면 그 뒤에 평가하는 날부터 새 값이 쓰이고, 이미 평가한 날은 다시 계산하지 않는다.
- 위 임계값은 요청서의 초기 정책값이다. 운영 데이터로 검증된 값이 아니다(EVALUATION.md 참고).

## 8. 예산

v2는 외부 API를 부르지 않는다. 이미 수집한 관측을 다시 계산할 뿐이다. 수집 호출 수는 생애주기 주기 연결로 줄어들 수만 있다(COOLING·DORMANT). LLM 호출은 없다.
