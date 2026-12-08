# 운영 최종 검증 — 2026-12-08

작성 2026-12-08 · 대상: MZFoodTraker 운영자, 함께 일하는 세션, 발표 자료 작성자
운영: GCP VM `mzfoodtraker`(asia-northeast3-a), `https://34-64-236-178.sslip.io`

**점검 방법.** 모든 점검은 읽기 전용입니다.
- 서버 명령은 `gjgjs` 계정의 `sg docker`로 실행했습니다(sudo 아님).
- DB 점검은 일회용 앱 컨테이너에서 했습니다. 승인 파일을 쓰고 `SET TRANSACTION READ ONLY` 트랜잭션 한 번만 열었습니다.
- 원본 결과는 서버에 있습니다:
  - `/srv/mzfoodtraker/audit/final-validation-20261208T082820Z/`
  - `/srv/mzfoodtraker/audit/empirical-*/`

## 0. 결론

| 항목 | 판정 | 근거 |
|---|---|---|
| 최신 백엔드 운영 반영 | **PASS** | §1. 실행 중인 두 컨테이너의 코드가 최신 코드 커밋 `99cfa1d`의 트리와 파일 단위로 같음(214/214) |
| 기존 수집 기능 | **PASS** | §3. Instagram, YouTube, 급상승 RSS, 전문지 6곳, 식품안전나라 모두 정상. NAVER DataLab은 의도적으로 멈춤 |
| Oracle 무결성 | **PASS** | §7. 스키마 체크섬이 코드와 같음, 객체 전부 VALID, 제약 전부 ENABLED·VALIDATED, 백업 대비 줄어든 표 0 |
| 서버 안정성 | **PASS** | §5. 재시작 0회, 24시간 오류 0, 메모리 여유 4.2 GB, 디스크 25% |
| Shadow Mode | **PASS** | §6. 모드 SHADOW, `AUTO_APPROVAL_ENABLED=false`, 공개 LLM 사용 false, 실제 승인 0 |
| 공개 자동 승인 | **BLOCKED(의도)** | 코드 가드와 이용약관 범위 때문에 공개 자동 승인과 LLM 판정 공개는 막혀 있음. 켜지 않음 |
| Git/배포 | **PASS** | §9–§10. 이번 작업(`d9ceb91`)은 보고서, 평가 스크립트, 테스트만 바꿈. main push, 서버 checkout 이동, 런타임 코드 변경 없음, 재시작 없음. 배포 후 재검증 통과 |

**이번 회차는 운영 코드를 배포하지 않았습니다.** 운영은 이미 최신 코드 커밋(`99cfa1d`, 12-08 06:42 UTC 배포)을 실행 중이었습니다. 이번에 커밋한 것은 문서, 평가 스크립트(`scripts/llm_eval/`), 테스트뿐이고, 이미지에는 `scripts/`와 `tests/`가 들어가지 않습니다. 그래서 서버 checkout만 앞으로 옮겼고 컨테이너는 재시작하지 않았습니다(§9). 재시작하지 않았으므로 식품안전나라 추가 요청도 0건입니다.

## 1. 코드 버전(요청 §3)

| 확인 | 값 |
|---|---|
| GitHub main HEAD(점검 시) | `8e2d0d6`(문서). 그 앞의 최신 코드 커밋은 `99cfa1d` |
| 서버 checkout | `8e2d0d6`(= origin/main) |
| 앱 컨테이너 코드 | 컨테이너 안 `food_trends/`, `deploy/`, `static/`, `frontend/serve.py`, `frontend/public/`의 git blob SHA-1이 `8e2d0d6`·`99cfa1d` 트리와 214/214 같음. `0108221`과는 7개 파일이 다름 |
| 추세 작업기 컨테이너 코드 | 위와 같음(같은 이미지) |
| 이미지 | `d3480f2a789a`, 생성 2026-12-08 06:41:27 UTC |
| 컨테이너 시작 | 앱 06:41:32, 추세 작업기 06:42:04 UTC, 재시작 0회. Oracle은 12-02부터, Caddy는 12-01부터 실행 중 |
| 스키마 | target 10, tr 1, gt 1. 세 체크섬 모두 코드의 DDL과 같음 |

**"checkout이 최신이니 최신 코드가 돈다"고 판단하지 않았습니다.** 컨테이너 안의 파일 내용 해시를 커밋 트리와 직접 비교했습니다(`hash_tree.py`, `compare_tree.py`).

`8e2d0d6`은 `99cfa1d` 다음의 문서 전용 커밋이므로 둘의 런타임 트리는 같습니다.

### 환경과 기능 스위치(값은 허용 목록만, 비밀값은 출력하지 않음)

| 이름 | 값 |
|---|---|
| `AUTO_APPROVAL_ENABLED` | false |
| `LLM_ENABLED` | true |
| `LLM_PROVIDER` | nvidia |
| `LLM_PRIMARY_MODEL` | z-ai/glm-5.3-flash |
| `LLM_FALLBACK_MODEL` | nvidia/nemotron-3.5-lightning-30b-a3b |
| `LLM_MAX_RPM` | 10 |
| `LLM_TEMPERATURE` | 0 |
| `LLM_PUBLIC_USE_CONFIRMED` | 설정 안 됨 |
| `TREND_COLLECT_ENABLED` | true |
| `MZ_COLLECTION_MODE` | live |
| 운영 `tr_settings` | 0행(모든 알고리즘 값이 기본값) |
| 자동 승인 모드 | SHADOW(설정 기본값 SHADOW, 환경 스위치 false) |
| LLM 이용 범위 | EVALUATION_ONLY, `public_use=false` |

## 2. 기능별 점검(요청 §3)

| 기능 | 결과 | 근거 |
|---|---|---|
| 데이터 보존 | PASS | 94개 표 모두 백업(`integrity_20261207T183001Z`) 대비 행 수가 같거나 늘었음. 줄어든 표 0, 사라진 표 0 |
| 수집 | PASS | §3 |
| 발견 엔진 | PASS | 추세 작업기의 press, pipeline, scores(06:44:36), retention, explore 단계 오류 0. `tr_terms` 13,213 → 14,590(백업 대비) |
| LLM 대기열 | PASS(용량 부족 있음) | §4. 호출 40건 전부 성공, 예비 모델 0건. 24시간 진입 한도 300이 12-07 17시부터 12-08 08:48까지 다 차 있었음 |
| 임시 추적 등록 | PASS | 임시 추적 40개, 모두 정량 재평가가 돌았음(밀린 재검토 0) |
| 점수 | PASS | 48시간 동안 점수 실행 14회. 마지막 06:44 실행이 TERM 165행과 FOOD 5행을 씀(`99cfa1d`의 `tr_scores` 수정 확인) |
| 기존 음식 추적 | PASS | 승인 음식 5, 추적 대상 11, 별칭 6 그대로. Instagram·YouTube 작업 정상(§3) |
| API | PASS | §8 |
| 자동 재평가 | PASS | 임시 추적 재평가 6시간 간격, 밀린 것 0, 다음 재검토 08:32 UTC |
| 재시작 후 복구 | PASS | 06:41 배포 재시작 뒤 3분 안에 작업기 모든 단계가 다시 돌았고(점수 06:44:36), 스케줄러가 Instagram(08:00), YouTube(07:36), 급상승 RSS(08:17)를 이어 수집. 실패 작업 0 |
| 식품안전나라 영향 | PASS | 이번 회차 재시작 0회, 추가 요청 0건 |

## 3. 수집과 추적 상태(요청 §15)

| 출처 | 마지막 수집(UTC, 12-08) | 24시간 상태 |
|---|---|---|
| Instagram Graph(해시태그) | 08:00 | SUCCEEDED 24, LIMITED 96. LIMITED는 해시태그 요청 예산에 걸려 다음 회차로 미룬 것(설계대로) |
| YouTube | 07:36 | SUCCEEDED 6, LIMITED 14(쿼터 보호, 설계대로) |
| Google 급상승 RSS | 08:17 | 정상 |
| 전문지 RSS 6곳 | 약 120분 간격 | 모두 SUCCEEDED 또는 304. kfoodtimes·thinkfood는 12-07 08:45부터, 나머지 4곳은 12-07 16:40부터 |
| SPC 뉴스룸 | 1회 | 문서 10건(모두 홍보성으로 저장) |
| NAVER DataLab | 12-01 | 의도적으로 멈춤. 재개하지 않음 |
| 식품안전나라 | 기존 일정 | 이번 회차 추가 요청 없음 |

## 4. LLM 대기열(요청 §12)

시점은 12-08 08:28 UTC입니다. 09:00 UTC 내보내기 기준 값은 EMPIRICAL_EVALUATION.md §11에 있습니다(대기 264개).

| 항목 | 값 |
|---|---|
| 호출 수 | 40건(12-07 25건, 12-08 15건), 모두 SUCCEEDED, 모두 주 모델 GLM. 예비 모델 0건, 재시도 0건 |
| 지연 | 중앙값 15.2초, P90 28.1초, P95 31.4초, 최대 41.8초 |
| 배치 | 평균 4.3개, 최대 5개 |
| 토큰 | 프롬프트 평균 2,508, 응답 평균 735, 추론 토큰 0 |
| JSON 유효성 | 판정 172개 중 171개 유효(99.4%) |
| 판정 결과 | REJECT 128, PROVISIONAL 30, WATCHLIST 11, UNCERTAIN 2 |
| 음식 판정 | 음식 40, 비음식 131 |
| 유행 문맥 | UNKNOWN 100, UNRELATED 34, NEW_PRODUCT 16, NEUTRAL 14, POSITIVE 7 |
| 호출 한도 | 하루 200 요청(운영 설정). 실제로는 하루 15–25건 사용 |
| 대기열 진입 한도 | 24시간 300. 12-07에 300을 다 써서(08시 141, 09–12시 91, 14시 4, 16–17시 64) 12-07 17:27 이후 12-08 08:48까지 진입이 0이었음 |
| 대기 중 | 진입 가능한 후보 254개. 처음 본 시각이 1.9–23.8시간 전(중앙값 23.1시간) |
| 진입 대기(보류) | 전송 불가 1,261, 잡음 6,456, 우선순위 미달 4,909 |

**용량 판단.** 대기 후보가 약 15.5시간 사이에 254개 쌓였습니다(하루 약 390개 속도). 24시간 진입 한도 300보다 많습니다.
- 다만 254개 중 97개는 급상승 검색어에만 나온 이름입니다.
- 실제 음식 후보는 우선순위 덕분에 대체로 앞에 섭니다. 과일 찹쌀떡은 2위입니다. 그러나 볶음너구리는 125위입니다(09:00 내보내기에서는 각각 3위, 133위).

**12-07 08시 진입분의 낭비.** 141개 중 119개는 전송할 수 없는 이름(Instagram에만 나온 이름)이었고, LLM 호출 없이 WATCHLIST로 갔습니다. 이것은 고재현율 대기열 이전 코드(엄격 규칙, 전송 가능 여부를 보지 않음)에서 생긴 일입니다. 12-07 16시 이후 진입한 61개는 모두 전송 가능했고, 모두 판정을 받았습니다. 지금 코드에는 이 낭비가 없습니다.

**한도는 바꾸지 않았습니다.** 호출 한도(하루 200 요청)의 실제 사용률은 10% 남짓입니다. 병목은 호출 수가 아니라 대기열 진입 한도(300/24시간)입니다. 개선안은 EMPIRICAL_EVALUATION.md §9에 있으며, 검증 없이 한도를 올리지 않았습니다.

## 5. 서버 자원(요청 §15)

| 항목 | 값(12-08 08:28 UTC) |
|---|---|
| 부하 | load 0.43 |
| 메모리 | 7.9 GB 중 가용 4.2 GB |
| 디스크 | 25% |
| 컨테이너 메모리 | 추세 작업기 654 MiB/1 GiB, 앱 214 MiB, Oracle 2.41 GiB, Caddy 18 MiB |
| Docker | 이미지 회수 가능 7.96 GB, 볼륨 11.93 GB |
| Oracle 저장 | 스키마 1,697.5 MB, USERS 할당 4 GB 중 1.78 GB |
| 재시작 | 모든 컨테이너 0회 |
| 24시간 로그 | traceback 0, 오류 0, 비밀값 모양의 줄 0 |
| 공개 사전 영향 | `tr_lexicon` 30,372행. 점수 실행 시간과 메모리는 사전 적재 전후 모두 1 GiB 한도 안 |

**추세 작업기 메모리.** 654 MiB로 한도(1 GiB)의 64%입니다. 후보가 지금 속도(하루 약 1,400개 새 용어)로 늘면 여유가 줄어듭니다. 남은 결함 D3에 적었습니다.

## 6. Shadow Mode와 자동 승인(요청 §13)

| 항목 | 값 |
|---|---|
| 모드 | SHADOW/SHADOW(설정·실효) |
| `tr_decisions` | 0행. WOULD_APPROVE도 아직 0 |
| 임시 추적 40개의 미충족 게이트 | discovery_score 40, growth 40, provisional_hours 40, trend_context 36, diffusion 23, independent_docs 22, independent_sources 19, recent_evidence 11, advertisement_risk 7 |
| 실험 게이트 기록 | 임시 추적 40개 모두 아직 `no_search` 기록 없음(다음 재평가부터 기록) |

**WOULD_APPROVE가 0인 까닭.** 모든 후보가 growth와 discovery_score에서 막혔습니다. 장기 성장은 출처마다 기준 창에 관측일이 7일 이상 있어야 계산됩니다. 그런데 추세 작업기가 전문지를 읽은 지는 1–2일입니다. 그래서 12-14~21 전에는 어떤 후보도 growth 게이트를 통과할 수 없습니다. provisional_hours(24시간)는 12-08 09시 무렵부터 풀립니다.

**격리 환경.** 승인 흐름(LIMITED/ON → 실행기 → 정식 추적 등록)은 격리 E2E에서 검증했습니다(AUTO_APPROVAL_VALIDATION.md, BACKEND_ROUND_20261208.md §8). 운영에서는 켜지 않았습니다.

## 7. Oracle 무결성

| 항목 | 값 |
|---|---|
| 스키마 버전 | target 10, tr 1, gt 1. 체크섬이 코드와 같음 |
| 객체 | 표 94, 인덱스 307, LOB 73, 모두 VALID |
| 제약 | 1,179개, 모두 ENABLED·VALIDATED |
| 행 수 | 백업 대비 줄어든 표 0, 사라진 표 0 |
| 핵심 표 | `food_entities` 5, `tracking_targets` 11, `food_aliases` 6, `tr_lexicon` 30,372, `tr_terms` 14,590, `tr_decisions` 0 |
| 백업 | 매일 백업이 있고, 최근 것은 `integrity_20261207T183001Z` |

## 8. API(요청 §3)

### 공개 API(Caddy 경유)

| 경로 | 결과 |
|---|---|
| `/` | 200, 0.052초(VM 안에서) |
| `/api/v1/foods` | 200, 0.341초(VM 안에서) |
| `/api/v1/trends/lists?type=…`(8종) | 모두 200, 0.14–0.23초(PC에서) |
| `check_public.py` | 44/44 PASS. 설계대로 NAVER 온디맨드 요청 1건 포함 |

**공개 목록 내용(12-08 08:30 UTC).**
- popular: 5개. 모두 승인 음식이고, 근거가 부족해 생애주기는 INSUFFICIENT_DATA입니다.
- market: 5개.
- early_candidates: 30개.
- rising, trend, sustained, resurgent, new_candidates: 비어 있습니다.
- 빈 목록은 장기 관측일이 부족하기 때문이며, 결함이 아닙니다.
- LLM 판정은 공개 응답에 없습니다.

### 관리 API(VM 안 127.0.0.1)

| 경로 | 결과 |
|---|---|
| `/api/trend-admin/overview` | 200, 92 ms |
| `/api/trend-admin/candidates` | 200, 58 ms |
| `/api/trend-admin/worker` | 200 |
| `/api/trend-admin/policy` | 200 |
| `/api/execution/status` | 200, **16.2초**(느림, 남은 결함 D2) |

`/api/trend-admin/settings`는 404입니다. 이 경로는 원래 없습니다(설정은 overview와 policy에 들어 있음). 점검 스크립트가 잘못 짐작한 경로이며, 결함이 아닙니다.

## 9. 테스트, Git, 배포(요청 §16)

테스트 결과는 EMPIRICAL_EVALUATION.md §12에 적습니다. 이 회차의 배포 절차:
1. `feat/trend-upgrade`에 커밋하고 main에 fast-forward한 뒤 push합니다.
2. 서버 checkout을 새 main으로 옮깁니다. 런타임 파일은 바뀌지 않았으므로 재시작하지 않습니다.
3. 같은 읽기 전용 점검(`prod_final.sh`)을 한 번 더 돌려 결과를 §10에 적습니다.

**프론트엔드 전달 사항(요청 §2).**
- 이번 회차에는 API의 경로, 필드, 의미가 바뀌지 않았습니다. 화면 코드는 고칠 것이 없습니다.
- 화면이나 발표에 성능 수치를 쓸 때는 EMPIRICAL_EVALUATION.md §0의 값과 n, 신뢰구간을 함께 쓰십시오. 정책상 공개 가능한 집계는 `reports/trend-upgrade/data/empirical_summary_20261208.json`에 있습니다.
- 공개 `early_candidates`에는 업체명이 섞여 있습니다(D1). "유행 음식"이 아니라 "조기 후보"로 표시해 주십시오.

## 10. 배포 후 재검증

**배포.**
- 커밋 `d9ceb91`(보고서, 평가 스크립트, 테스트)을 `feat/trend-upgrade`와 main에 push했습니다.
- 서버 checkout을 `8e2d0d6`에서 `d9ceb91`로 옮겼습니다. 바뀐 13개 파일은 모두 `reports/`, `scripts/llm_eval/`, `tests/` 안에 있습니다(허용 경로 밖 0개).
- 컨테이너는 재시작하지 않았습니다. 따라서 식품안전나라 추가 요청도 0건입니다.

**점검(12-08 09:57 UTC, 같은 읽기 전용 스크립트, 결과는 `/srv/mzfoodtraker/audit/final-validation-20261208T095751Z/`).**

| 확인 | 결과 |
|---|---|
| checkout | `d9ceb91`, 변경 없음(dirty 0), origin/main과 같음 |
| 실행 코드 | 앱·추세 작업기 모두 `d9ceb91`·`99cfa1d` 트리와 214/214 같음 |
| 컨테이너 | 앱·추세 작업기 06:41–06:42 시작 그대로, 재시작 0회. 이미지 `d3480f2a789a` 그대로 |
| 환경 스위치 | §1과 같음(`AUTO_APPROVAL_ENABLED=false`, SHADOW/SHADOW, `public_use=false`) |
| 작업기 | press 09:57, pipeline 09:44, explore 09:50, 오류 0. scores는 6시간 간격이라 06:44 다음은 12:44 무렵 |
| 스케줄러 | 실행 중, 일시정지 아님, 마지막 tick 09:57 |
| 수집 | Instagram 09:00, 급상승 RSS 09:47, YouTube 07:36 |
| LLM | 7일 54건, 실패 0. 진입 한도가 08:48에 다시 열린 뒤 14건 호출. 24시간 진입 148/300, 대기 235 |
| 관리 API | overview 53 ms, candidates 56 ms, worker·policy 200. `/api/execution/status` 15.4초(D2 그대로) |
| 공개 API | `/` 200(평균 0.05초), `/api/v1/foods` 200(0.33초), 목록 8종 모두 200(PC에서 0.10–0.44초). `type` 없이 부르면 400(계약대로). 공개 응답에 LLM 필드 없음 |
| 자원 | load 0.31, 메모리 가용 4.2 GB, 디스크 25%, 추세 작업기 665 MiB/1 GiB(65%) |
| 24시간 로그 | traceback 0, 오류 0, 비밀값 모양 0 |
| Oracle | 표 94개 그대로. 핵심 표 변화 없음(`food_entities` 5, `tracking_targets` 11, `food_aliases` 6, `tr_decisions` 0, `tr_lexicon` 30,372). `tr_terms` 14,760 |

**백업 대비 줄어든 표 1개: `planner_commands` 94 → 75.** 결함이 아닙니다. 매 스케줄링 회차의 계획 미리보기(`SCHEDULE_*` 키)는 1시간만 보관하도록 정리 작업이 지웁니다(`food_trends/oracle_execution.py`의 `purge`). 이 표의 행 수는 시점에 따라 오르내립니다. 08:28 점검 때는 줄어들지 않았을 뿐입니다.

**09:00 이후 운영 변화(10:00 UTC 읽기 전용 내보내기).**
- 임시 추적 40 → 57개. 라벨 있는 29개 중 유행은 2개(머랭롤, 과일 찹쌀떡), 비음식은 5개입니다.
- **과일 찹쌀떡**(검증 사례):
  - 09:19 UTC에 판정을 받아 임시 추적에 올랐습니다. 용어 생성(12-07 08:47)부터 24.5시간 걸렸습니다.
  - 늦어진 까닭: 12-07 08:48의 첫 진입은 고재현율 대기열 이전 코드에서 판정 없이 WATCHLIST로 끝났고, 12-07 17:27부터 12-08 08:48까지는 24시간 진입 한도가 차 있었습니다.
  - 판정: 음식 90, 유행 문맥 NEW_PRODUCT 75, 광고 위험 LOW.
  - 격리 평가의 예측(NEW_PRODUCT 80, EMPIRICAL_EVALUATION.md §4.3)과 같습니다.
  - 미충족 게이트: trend_context(NEW_PRODUCT), discovery_score와 growth(계산 불가), diffusion 55.1, provisional_hours 0.8.
  - 성장이 계산되더라도 trend_context에서 멈춥니다. 공개 근거로는 유행이므로 이것은 놓침입니다(개선안 P6).
- 볶음너구리는 대기열 133위에서 74위로 올라왔고, 아직 판정 전입니다.
- 외부 라벨 유행 16개의 단계별 재현율: LLM 대기열 13→4로 늘었습니다(25%). 유행 문맥 통과는 여전히 1개(머랭롤)이고, 승인 판단은 0입니다.

EMPIRICAL_EVALUATION.md의 수치는 09:00 내보내기 기준이며, 이 변화를 반영해 다시 계산하지 않았습니다(같은 시점의 데이터만 비교하기 위해).

## 11. 남은 결함

| 번호 | 내용 | 영향 | 조치 |
|---|---|---|---|
| D1 | 공개 `early_candidates`의 규칙 경로에 업체명(사전 BRAND)이 들어감(예: 커피, 음료, 토스트, 도시락으로 끝나는 프랜차이즈명) | 공개 후보 30개 중 일부가 새 음식이 아님 | BRAND 이름을 일부러 막지 않은 설계(요아정처럼 가게 이름이 유행일 수 있음)와 부딪힘. 근거가 모일 때까지 기준을 바꾸지 않음. 개선안은 EMPIRICAL_EVALUATION.md §9 |
| D2 | `/api/execution/status` 응답 16초 | 관리 화면 지연(공개 API 아님) | 핵심 실행 모듈 소관. 다른 세션과 조율 필요 |
| D3 | 추세 작업기 메모리가 한도의 64% | 후보가 계속 늘면 여유 감소 | 보존 정책(retention)이 도는지 계속 관찰. **2026-12-09 원인 확인과 수정:** 보존 작업은 용어를 지우지 않으며, 워커가 모든 용어를 한꺼번에 읽어 최고값이 용어 수에 비례해 늘었습니다. 용어를 500개씩 읽고, 한도를 1.5 GiB로 올렸습니다([SIMPLE_ALGORITHM.md §11.6](SIMPLE_ALGORITHM.md#116-추세-워커-메모리665--878-mib)) |
| D4 | 대기열 진입 한도(300/24시간)보다 대기 후보가 많음 | 실제 음식 후보의 판정이 늦어짐(볶음너구리 125위) | EMPIRICAL_EVALUATION.md §9의 개선안. 한도는 올리지 않음 |
