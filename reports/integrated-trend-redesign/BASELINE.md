# 기준선 감사 (F01) — 2026-12-14

이번 작업 전의 실제 코드·설정·운영 데이터·정책 상태다. 숫자는 2026-12-14 운영 DB(GCP, Oracle `MZ_APP`)를 읽기 전용으로 조회하거나 공개 API로 확인한 값이다. 후보 이름(승인 전)은 적지 않고 개수만 적는다.

## 1. 버전

| 항목 | 값 |
|---|---|
| 원격 `origin/main` / 로컬 `main` | `e81a212` (프론트엔드 개편 통합 기록) |
| 운영 서버 checkout | `e81a212` |
| 운영 실행 코드 | `f603f82` 이미지(프론트엔드 개편 `05429a2`+`5ce299b`+`f603f82`), 롤백 대상 `b89cf40` |
| 작업 브랜치 | `integrate/trend-v2` (`e81a212`에서 분기, 별도 worktree) |
| 기준선 테스트 | 오프라인 961개(건너뜀 231, kiwipiepy 필요), Oracle 회귀 241개 OK (2026-12-14 같은 날 기록, `FINAL_SERVICE_ACCEPTANCE.md`) |

## 2. 기존 점수·판정 (코드 위치와 실제 동작)

| 기능 | 위치 | 식·임계값 | 운영 활성 |
|---|---|---|---|
| 종합 유행 점수 trend-score-v2 | `food_trends/trend_scoring.py` `FoodScorer`, 설정 `trend_weights` | 0.20P + 0.25G + 0.15A + 0.15 확산 + 0.15R + 0.10 지속, 여섯 항목이 모두 있어야 계산. **P = 100·ln(1+x)/ln(1+모집단 최대)** — 그날 가장 많은 음식이 100이 되는 상대 척도. G는 최근 7일 대 그 앞 23일 | 계산 ON(6시간). 12-07~12-14 승인 음식 5개 모두 `trend_score = null`, 생애주기 `INSUFFICIENT_DATA`(23일 기준선이 없음) |
| 생애주기(점수 기반) | `trend_scoring.py` | NEW/EMERGING/RISING/HOT/SUSTAINED/PEAKING/COOLING/DECLINING/DORMANT/RESURGENT/INSUFFICIENT_DATA | 계산 ON, 수집 주기와 연결 없음 |
| 공개 목록 | `trend_public.py` `lists()`, `trend_ranking.py` | popular·rising·trend·sustained·resurgent·market + 후보 5종(new_candidates, early_candidates, candidate_rising, candidate_popular, candidate_tracked) | **후보 목록과 후보 상세(`/trends/candidates/{id}`)가 공개 API로 나감**. 12-14 13:31Z 목록: popular 5(상대 척도 두쫀쿠 100, 피자설기 80.4, 버터떡 64.7, 탕후루 64.1, 약과 60.0), market 5, rising·sustained·trend 0 |
| 후보 발견 | `discovery_engine.py`, `semantic_refine.py` (semantic-rules-v2), `simple_trend.py`, `early_v2`, `simple-v1` | 규칙 의미 정제, 자기 언급 인기도·모멘텀, rise 판정(RISING/EARLY_SIGNAL) | ON. 용어 상태: NLP_FILTERED 25,802 · REJECTED 3,918 · PROVISIONAL_TRACKING 157 · DORMANT 152 · WATCHLIST 122 · DISCOVERED 30 · REACTIVATED 20 · MERGED 4 (14:26Z) |
| 후보 임시 추적 probe-v1 | `candidate_probe.py`, 설정 `candidate_probe` | 최대 5개, 3시간 검색, 최소 72시간·최대 14일, 교대 | ON |
| 자동 승인 | `trend_pipeline.py`/`trend_admin.py`, 설정 `auto_approval` | 게이트 + LLM 판정 | **SHADOW**, `AUTO_APPROVAL_ENABLED=false`(코드 가드). NVIDIA NIM은 평가 전용 |
| 수집 계획 | `query_planner.py`, `oracle_execution.py` | 승인 음식 Instagram 1시간 간격 | 생애주기와 무관하게 고정 |
| 설정 | `trend_settings.py` `TrendSettings` | `tr_settings` revision + `SETTING_CHANGED` 이벤트(이전·이후) | 이력은 있으나 **되돌리기 기능 없음** |
| 관리자 | `trend_http.py` `/api/trend-admin/*`, `static/trend_admin.js` | GET 열람, POST는 관리 토큰 | 운영은 게이트웨이 `/admin/` Basic 인증 뒤 |

## 3. 운영 데이터 커버리지 (2026-12-14)

- 승인 음식 5개: 두쫀쿠, 버터떡, 약과, 탕후루, 피자설기.
- Instagram 음식별 검색: 12-01부터 매시(두쫀쿠는 11-08에 한 번, 11-30부터 재개, 쿼리 2개). 회차 319~321개. 회차 기록은 대부분 `LIMITED`(페이지 상한), 피자설기만 `COMPLETE`.
- 상한 회차도 매시 돌며 받은 게시물이 앞 회차와 겹쳐 하루 전체를 이어 덮는다. 게시 시각 기준으로 12-01~12-13 13일이 5개 음식 모두 완결일이다.
- 고유 게시물(게시 시각 기준, 12-14까지): 두쫀쿠 829, 피자설기 362, 버터떡 163, 탕후루 130, 약과 97.
- 관측 기간이 13일이라 14일 조건(휴면)은 실제 데이터로 확인할 수 없다.

## 4. 감사에서 찾은 결함

1. **음식 간 인기도가 상대 척도**: 기존 P는 그날 모집단 최대가 100이라 같은 값이 다른 날·다른 모집단과 비교되지 않는다(요청서 §2.1 위반).
2. **일별 값이 수집일 기준**: 기존 `/foods/{id}/timeline` 일별 값은 그날 수집한 고유 게시물이다. 매시 검색이 24시간 전까지 읽어 한 게시물이 게시일과 다음 날 모두에 잡힌다. 두쫀쿠 12-07~12-13 일별 합 760(95~122/일) 대 게시 시각 기준 고유 390(48~62/일), 7일 고유 순위값 442(창 시작 전날 게시물 포함) 대 390.
3. **승인 전 후보가 공개됨**: 후보 목록·후보 상세가 공개 API와 공개 홈 탭(`신규·추적 후보`)에 나왔다. 운영 화면 캡처에 후보 이름이 보인다(캡처는 git 제외 `data/captures/integrated-trend-redesign/before/`).
4. **판정이 기준선 부족으로 멈춤**: 기존 G가 23일 기준선을 요구해 12-14까지 모든 승인 음식의 종합 점수가 `null`이다.
5. **생애주기와 수집이 분리됨**: 관심이 식은 음식도 매시 검색한다. 휴면·재편입 에피소드 기록이 없다.
6. **평가 이력의 재시작 안전성 부족**: 6시간 점수 스냅숏만 있어 날짜별 판정 이력·멱등 재개 기준이 없다.
7. **화면 대비**: 개편 화면의 활성 탭·아이콘·라벨 등 26곳이 밝은 라임 글자 `#8FB31D`를 아이보리 배경에 썼다(대비 약 2.2:1, WCAG AA 미달).
8. **문구**: "DB 관측 기록 · 실시간 조회 아님", "수집 쪽수 상한", "식약처 신고 제품", "함께 쓰인 해시태그", "처음 관측" 등 FE v2 카피 사전 대상 표현.

## 5. 이미 있어 재사용한 것

- 관측 원장(`ingest_runs`, `run_items`, `source_items`, `food_mentions`, `metric_observations`)과 회차별 상한 기록.
- 트렌드 저장소(`TrendStore`, 추가형 마이그레이션, `tr_events` 감사 기록, `tr_settings` revision).
- 자동 승인 파이프라인과 SHADOW 가드, 후보 임시 추적(probe-v1, 예산·교대·TTL).
- 관리자 서버 인증(게이트웨이 Basic + 프로세스별 관리 토큰), 프론트엔드 개편 화면(탭, 상세 탭 패널, 차트 컴포넌트 `viz`).

## 6. 정책(유지)

- NAVER DataLab 응답·파생값 저장 금지, Google 트렌드 Explore 자동 수집 금지(수동 CSV만), YouTube 합산·순위·성장률 미제공.
- NVIDIA NIM 운영 사용 제한(평가 전용), 공개 자동 승인 보류.
- 운영 DB에 합성 데이터 삽입 금지, 백업 cron 18:30Z, 배포 회피 시간 14:50~16:30Z.
