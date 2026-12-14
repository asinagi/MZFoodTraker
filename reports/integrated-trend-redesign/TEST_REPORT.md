# 테스트 보고 (F01–F10 검증 근거)

환경: Windows 11, Python 3.12 (`.venv`), kiwipiepy 경로 추가, Node 22. Oracle은 로컬 테스트 스키마 MZ_TEST(Oracle 26ai Free, 컨테이너)에서 돌렸다. 운영 DB에는 테스트 데이터를 넣지 않았다.

## 1. 실행 결과

| 묶음 | 명령 | 결과 |
|---|---|---|
| 기본 오프라인 전체 | `python -B tests/run_offline.py --output …` | **993 / 0 실패 / 0 오류 / 232 건너뜀** (`59e37ab`, §1-1) |
| Oracle 회귀 | `KEEP_AWAKE_ENV_FILE=…oracle-test.env python -B tests/run_offline.py --pattern "test_*oracle*.py"` | **242 / 0 실패 / 0 오류 / 0 건너뜀** (1,062 s; 기준선 241 + `TrendV2OnOracle` 1) |
| trend-v2 단위 | `python -B -m unittest tests.test_trend_v2 tests.test_trend_worker tests.test_app_contract` | 59 OK (test_trend_v2 32개) |
| trend-v2 Oracle(최종 코드) | `python -m unittest test_trend_oracle.TrendV2OnOracle test_oracle_backend` | 15 OK (76 s). 관측 읽기 실패 처리와 설정 추적을 넣은 뒤 다시 돌림 |
| 계약·백엔드 | `tests.test_app_contract`, `tests.test_oracle_backend`, `tests.test_trend_worker`, `tests.test_trend_v2` | 60 OK, 7 skip(Oracle 미설정 시) |
| 프론트 서버 | `python -m unittest tests.test_server` (frontend) | 19 OK |
| 프론트 데이터 규칙 | `node tests/data-core.test.cjs` | 47/47 (감사 수정 뒤) |
| 프론트 DOM(jsdom) | `node tests/live-dom.cjs` | PASS, pageErrors 0 (감사 수정 뒤: 데이터 안내 dialog, 공개 상세 판정 하나) |
| 브라우저(Playwright, mock) | `node tests/browser-check.cjs mock http://127.0.0.1:8098 …` | 60/60, page errors 0 (감사 수정 뒤, dialog와 상세 제목 넘침 단계 추가) |
| 반응형(Playwright, mock) | `node tests/responsive-check.cjs http://127.0.0.1:8098 …` | 41/41, page errors 0 (감사 수정 뒤. 첫 재실행에서 320px 90일 NAVER 차트가 2px 넘쳐 촘촘한 차트 라벨을 11px로 조정) |

browser-check와 responsive-check의 4xx/5xx는 모두 Mock 모드의 `/api/v1/trends/top`과 `/foods/{id}/trend` 503이다. 둘 다 Mock 서버가 유행 데이터를 만들지 않아 생기는 의도된 응답이다. 화면은 "이 데이터 모드에서는 유행 목록을 제공하지 않아요"를 보여 준다.

### 1-1. 통합 SHA 최종 실행

통합 SHA `59e37ab`(원격 main으로 push한 커밋)에서 기본 오프라인 전체를 다시 돌렸다(2026-12-14 15:54~16:06Z).

| 묶음 | 결과 |
|---|---|
| 기본 오프라인 전체 `python -B tests/run_offline.py` | **993 / 실패 0 / 오류 0 / 건너뜀 232**, 745 s, `successful: true`, 외부 호출 시도 0, 운영 DB 차단 |

추가한 테스트는 33개다: test_trend_v2 32개와 Oracle 테스트 `TrendV2OnOracle` 1개(Oracle 미설정 실행에서는 건너뜀). 테스트 탐색 수로 보면 `e81a212` 1,192개 → `59e37ab` 1,225개(+33)이고 삭제한 테스트는 없다. BASELINE.md의 961(건너뜀 231)은 그 전 실행 기록이라 이번 993과 정확히 33이 차이 나지 않는다(1개 차이, 원인은 확인하지 않음). 로그의 `ERROR:root:Collection failed` 줄은 수집 실패를 일부러 만드는 테스트의 로그 출력이며 실패가 아니다.

### 1-2. 배포 뒤 수정 `160e385`

1차 배포 화면에서 상세 상단 "최근 업데이트"에 시각이 빠진 것을 발견해 고쳤다. 다시 돌린 테스트는 아래 둘이다(바뀐 파일은 `live-menus.js` 하나).

| 묶음 | 결과 |
|---|---|
| 프론트 DOM(jsdom) `node tests/live-dom.cjs` | PASS, pageErrors 0. 새 검사: database 모드 상세가 "최근 업데이트 11월 3일 11:01"을 보이고, 관측 시각이 없으면 비운다 |
| 브라우저(Playwright, mock) `node tests/browser-check.cjs mock …` | 60/60, page errors 0 |

제출 일정 때문에 이 수정 뒤 오프라인 전체와 Oracle 회귀는 다시 돌리지 않았다. 바뀐 파일은 백엔드가 아니며, 두 묶음은 백엔드 코드를 읽지 않는다.

## 2. 요구사항별 테스트

| AC | 시나리오 | 테스트 |
|---|---|---|
| F02 | 중복 게시물(같은 날 여러 검색), 관측 안 됨 ≠ 0, 진짜 0 | `ProtocolTest.test_duplicates_count_once_and_zero_is_not_null`, `LoadObservationsTest.test_reads_unique_posts_and_keeps_expired_mentions` |
| F02 | 쪽수 상한(LIMITED, 하한값) | `ProtocolTest.test_page_capped_runs_read_only_back_to_their_oldest_post` |
| F02 | 수집 실패 회차, 수집 빈도 변화 | `ProtocolTest.test_failed_run_breaks_the_day`, `test_collection_frequency_does_not_change_counts` |
| F02 | 정책 만료(EXPIRED 언급 유지, INVALIDATED 제외) | `LoadObservationsTest.test_reads_unique_posts_and_keeps_expired_mentions` |
| F02 | 관측 읽기 실패는 "관측 없음"이 아니라 단계 실패 | `LoadObservationsTest.test_missing_core_reads_nothing_and_a_broken_read_raises` |
| F02 | 오늘(미완결) 평가 안 함 | `WorkerTest.test_today_is_never_evaluated` |
| F02 | 별칭 변경, 자연→직접 검색 전환(질의 집합 변경) | `ProtocolTest.test_query_set_change_blocks_growth` (질의 집합이 다른 구간끼리는 성장을 비교하지 않음) |
| F03 | 고정 척도, 1→5 저기저, 이전 0, 모든 관문 | `ScoreTest.test_popularity_is_a_fixed_scale`, `test_growth_from_low_and_zero_bases`, `test_rising_needs_every_gate` |
| F03 | 꾸준히 높음 vs 새 급등, 급등 후 하락 | `ScoreTest.test_growth_carries_detection_and_level_carries_tracking`, `LifecycleTest.test_fast_cooling_on_confirmed_decline` |
| F03 | 성장·가속이 D의 60%, D는 성장에 단조 증가 | `ScoreTest.test_growth_carries_detection_and_level_carries_tracking` |
| F03 | 미검증(비식품·별칭 미확정)은 급상승 불가, 결측 구성요소 → D·T null | `ScoreTest.test_unverified_never_rises`, `test_a_missing_component_nulls_d_and_t` |
| F04 | 같은 ID 재사용, 수동 관리, 검증과 공개 상태 분리 | `WorkerTest.test_manual_dormant_food_reenters_as_a_new_episode_without_its_old_streak`, `TrendV2OnOracle` |
| F04 | 실제 워커·Oracle 저장 | `TrendV2OnOracle.test_daily_step_persists_once_and_reads_back` (중간 충돌 → 재시작, 재실행 무변화, READ ONLY 공개 읽기) |
| F05 | 13일 vs 14일, 중간 결측, API 실패, 상한, 인기 중 성장 둔화, 하락 후 상승, 재유행, 중복 실행, 재시작, 주기 변경 | `LifecycleTest`(`test_dormant_needs_14_low_days_not_13`, `test_reentry_is_a_new_episode_of_the_same_food`, `test_unknown_day_breaks_streaks`, `test_cooling_after_three_low_days_and_back_after_three_high`, `test_restart_replays_to_the_same_state`), `WorkerTest.test_restart_after_partial_run_continues`, `CadenceTest.test_cadence_only_lengthens_and_fails_safe` |
| F05 | 휴면 음식이 목록에서 빠지고 검색 주기가 느려짐, 데이터 보존 | `test_dormant_food_leaves_the_lists_and_slows_its_search`, `TrendV2OnOracle`(13일 기록 유지) |
| F06 | 두 목록만, 정렬·동점, 서로 겹치지 않음, 최대 10, 순위 변화 | `ListTest.test_at_most_ten_never_padded_and_disjoint`, `test_ties_and_statuses`, `test_rank_change_against_the_previous_snapshot` |
| F06 | 빈 목록 / 10개 미만 / 판정 불가 | `ListTest`, live-dom "Mock 상태", browser-check |
| F06 | 목록과 상세가 같은 스냅숏 | `WorkerTest.test_idempotent_snapshot_and_public_read`, live-dom(상세 v2 블록) |
| F06 | 후보 누출 없음(API·검색·URL·그래프·시장 차트) | `test_app_contract`(공개 경로 23개, 후보 경로 없음), `test_server`(프록시 거부), data-core `validEndpoint`, live-dom(`#/menus/TERM_…` → 홈, 후보 호출 0) |
| F07 | 360/390/430/768/1280, 5행 → 10행, 44px, 차트 180–240, 선택 탭 색 | browser-check v2 단계, responsive-check |
| F07 | 로딩·오류·결측·빈 상태 | browser-check(api-down, recovered, slow-loading, 503, not-found, search-empty) |
| F08 | 관리자 경로(Basic 인증 뒤), 설정 변경·잘못된 가중치 거부·이력·되돌리기, 수동 생애주기 | `SettingsTest.test_defaults_are_valid_and_hysteresis_is_enforced`, `test_rollback_restores_the_previous_value`, `test_trend_worker.AdminRoutes`, `TrendV2OnOracle`(409 낡은 revision) |
| F08 | 내 검토·로그인 회귀 | browser-check(4-reviews, 5-login, review-restored) |

## 3. 실패와 해결 기록

| 증상 | 원인 | 해결 |
|---|---|---|
| `test_oracle_backend` import 오류 | `oracle_support`가 tests 폴더에 있음 | 실행 시 tests를 PYTHONPATH에 추가 |
| 계약 검증 실패(NOT_EVALUATED v2 키 누락), OpenAPI 불일치 | 평가 전 음식의 v2 블록에 키 일부가 없음 | 모든 키를 null로 채우고 `episode_no` nullable, 문서 재생성 |
| 문구 일괄 치환이 일부만 적용 | 파일에 원문과 `\uXXXX` 표기가 섞임 | 모든 표기 변형을 순회해 치환(17곳) |
| 죽은 코드 삭제 뒤 상세 화면 오류 | `kstDays`·`dayText`·`CANDIDATE_ID`가 상세에서 계속 쓰임 | 세 함수 복원 |
| 대표 숫자가 회색 | `.menu-heading p` 선택자 우선순위가 더 높음 | 대표 영역 규칙을 `.v2-hero` 아래로 한정 |
| 스파크라인이 평평, 축 눈금 52/104/208 | 0 기준 축, 임의 간격 | 최솟값–최댓값 축(최소 폭 25%), 1·2·5×10^k 간격 |
| 관리자 표의 D·T 빈칸 | D·T는 `components` 아래에 있음 | 읽는 경로 수정 |
| `cp949` 출력 오류 | Windows 콘솔 인코딩 | `PYTHONIOENCODING=utf-8` |
| **관측 읽기 실패가 "관측 없음"으로 기록될 위험** (코드 검토) | `load_observations`가 모든 예외에서 `{}` 반환 → 일시적 DB 오류 하루가 모든 음식을 NOT_OBSERVED로 만들어 목록을 비울 수 있음 | 핵심 테이블이 없을 때만 `{}`, 그 밖에는 예외 → 단계 실패로 기록, 쓰기 없음, 다음 시간 재시도. 테스트 2개 (`1ed607f`) |
| **독립 디자인 감사 9/20, P0 1건** (데이터 안내가 홈에서 열리지 않고 주소를 바꿈) 외 P1 3건 | 상세 화면 시트를 홈에서 호출, 옛 점수 타일 잔존, 오류 제목, 옛 차트 대비 | 홈 `<dialog>`, 공개 상세 판정 v2 하나, 오류 제목·중복 제거, 대비·크기, 90일, 접근성(`59e37ab`). 상세는 `reports/frontend-redesign/DESIGN.md` §7 |
| **수동 휴면 후 다음 날 바로 "꾸준히 인기" 재진입** (Oracle 테스트가 발견) | 수동 DORMANT가 지속 진입 연속일을 지우지 않음(자동 휴면은 지움) | 수동 DORMANT도 연속일 0. SQLite·Oracle 테스트 추가, 수정 전 코드에서 실패 확인 |

## 4. 테스트로 대신하지 않은 것

- 14일 휴면, 재편입, 실제 급상승은 운영 데이터에서 아직 일어나지 않았다. 테스트는 시각과 관측을 주입해 규칙만 검증한다. 운영 관측 결과는 EVALUATION.md와 FINAL_REPORT.md에 따로 적었다.
- 운영 배포 뒤 확인은 DEPLOYMENT.md에 있다.
