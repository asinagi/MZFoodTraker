# LLM 통합 — NVIDIA NIM 음식 의미 판별

작성 2026-12-07 · 대상: MZFoodTraker 운영자·개발자 · 코드: `llm_client.py`, `llm_judge.py`, `trend_pipeline.py`, `trend_admin.py`, `trend_http.py`, `static/trend_admin.js`

## 1. 구성
| 항목 | 값(환경변수, 기본값) |
|---|---|
| 제공자 | `LLM_PROVIDER=nvidia`(기본, 사용 중). `cloudflare`, `groq`는 등록만 되어 있음(2026-12-08, 계정 없음). 그 밖의 값은 `PROVIDER_NOT_SUPPORTED`. 목록과 약관 범위는 `llm_client.PROVIDERS` |
| 주소 | 제공자별 기본값(NVIDIA `https://integrate.api.nvidia.com/v1`). `LLM_BASE_URL`로 바꿔도 https이고 그 제공자의 호스트가 아니면 호출하지 않음 |
| 주 모델 / 대체 모델 | `LLM_PRIMARY_MODEL=z-ai/glm-5.3-flash` / `LLM_FALLBACK_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b` |
| 생성 설정 | `LLM_TEMPERATURE=0`(0–0.3만 허용), `LLM_MAX_TOKENS=1500`, `LLM_TIMEOUT_SECONDS=90` |
| 예산 | `LLM_MAX_RPM=10`(1–40), `LLM_DAILY_REQUEST_LIMIT=200`(1–5000). `tr_llm_calls`에서 세므로 재시작해도 초기화되지 않음 |
| 스위치 | `LLM_ENABLED`(LLM 호출), `AUTO_APPROVAL_ENABLED`(실제 자동 승인). 운영값은 `LLM_ENABLED=true`, `AUTO_APPROVAL_ENABLED=false` |
| 키 | 제공자별 환경변수(`NVIDIA_API_KEY`, `CLOUDFLARE_API_TOKEN`과 `CLOUDFLARE_ACCOUNT_ID`, `GROQ_API_KEY`). 서버 `app.env`에만 둠. 화면·API에는 `key_configured: true/false`만 보이고 계정 ID도 가려짐 |
| 배포 종류 | `TREND_ENVIRONMENT`. 추세 워커는 저장소로 정함(`oracle-production`이면 언제나 `production`, `oracle-test`는 `isolated-test`). 값이 없으면 `production` |
| 공개 사용 | 운영 배포의 LIMITED/ON과 `TREND_LLM_OUTPUT_PUBLIC`은 제공자 약관이 공개 사용을 허용할 때만 동작. NVIDIA 체험 키는 `EVALUATION_ONLY`라 열리지 않음. 소유자가 구독 등으로 확인한 뒤 `LLM_PUBLIC_USE_CONFIRMED=<제공자>`를 넣어야 함(DISCOVERY_FOLLOWUP.md 1절) |

## 2. 요청 형식
- OpenAI 호환 `/chat/completions`로 보냅니다.
- 응답은 `response_format: json_schema(strict)`로 묶습니다. 스키마는 `llm_judge.JUDGEMENT_SCHEMA`입니다.
- 추론은 `nvext.max_thinking_tokens=0`으로 끕니다. 2026-12-07 시험 호출에서 두 모델 모두 이 값을 받았습니다.
- 한 요청에 후보 5개를 보내고, 후보당 근거는 6개까지입니다. 시스템 프롬프트는 한국어 12개 규칙이며 버전은 `food-llm-v3`입니다.
- 요청에는 기준 날짜 `as_of`(KST)와 근거별 `days_ago`가 들어갑니다. 유행 문맥(trend_context) 판단에 필요합니다. 두 값은 입력 해시에 넣지 않으므로, 날이 바뀌었다는 이유만으로 같은 후보를 다시 보내지 않습니다.
- 후보마다 돌려받는 값:
  - 이름: `candidate_id`, `candidate_name`, `canonical_name`, `aliases`
  - 판정: `entity_type`, `is_food`, `food_confidence`(0–100), `category`, `existing_food_id`, `decision`
  - 유행 문맥: `trend_context`, `trend_context_confidence`, `advertisement_risk`
  - 근거와 설명: `evidence_ids`, `reason`

## 3. 실패 처리
| 상황 | 동작 |
|---|---|
| 주 모델 전송 오류·5xx·429·해석 불가 응답 | 대체 모델을 한 번만 시도. 주 모델 답이 정상이면 대체 모델은 부르지 않음 |
| HTTP 429 | Retry-After만큼 기다림(없으면 60초부터 두 배씩, 최대 30분). 대기 중에는 대체 모델도 부르지 않음 |
| 연속 5회 실패 | 30분 동안 회로를 엶 |
| 분당·하루 예산 초과 | 호출하지 않고 후보를 대기열에 둠(`unavailable:BUDGET`) |
| 스키마 위반, 없는 근거 id, 모순된 판정, 이름 불일치 | 그 후보의 판정을 무효로 기록(`tr_llm_judgements.valid=0`, 오류 목록)하고 재시도 대기. 같은 입력으로 3회 실패하면 WATCHLIST(사유 INVALID_RESPONSES)로 옮겨 관리자 검토 |
| 키 없음, LLM 꺼짐 | 호출 없이 규칙 판별로 관리자 검토 목록 |

## 4. 판정을 백엔드가 받아들이는 방식(`interpret`)
- **id 바꾸기:** 대체 id를 실제 근거 신호와 음식 id로 바꿉니다.
- **근거 확인:** 대표 이름·별칭이 입력에 실제로 나온 이름인지(`grounded`) 표시합니다. 근거 없는 별칭은 저장하지 않습니다(`good_aliases`).
- **합치기 확인:** 기존 음식과 합치는 판정(MERGE)은 다음 중 하나일 때만 믿습니다. 그 밖에는 합치지 않고 WATCHLIST에 두어 관리자가 판단하게 합니다.
  - 띄어쓰기만 다른 같은 이름
  - 제목에서 두 이름이 같은 것으로 나란히 적힘(동격)
  - 함께 나온 이름의 줄임말
- **LLM 확신도의 쓰임:** 진입 게이트로만 씁니다(80 이상). 다른 점수에 더하지 않습니다.

## 5. 관리자 화면(`/admin/` → "유행 후보 자동 판별·승인" 영역)
- **읽기:**
  - 현재 모드와 게이트
  - 상태별 후보 수
  - 모델별 호출 수·성공률·평균 지연·토큰·오류 종류, 오늘 남은 예산
  - 후보 목록: 규칙 확신도, LLM 판정, 게이트 통과 여부, 다음 재평가 시각
  - 후보 상세: 판정 이력, 결정, 이벤트, 최근 31일 근거, 백필 작업
  - 출처 정책과 전송 등급, 워커 상태
- **작업:** 승인, 거절, 승인 취소, 합치기 취소, 판정 덮어쓰기, LLM 재요청, 설정 변경. 모든 작업에 처리자와 사유가 필요하고 `tr_events`에 남습니다. 동시 처리 충돌은 revision으로 막습니다(409).
- **POST 보호:** 기존 관리자 토큰, loopback 확인, 크기 제한, JSON 확인을 거칩니다(테스트 `test_reads_need_no_secret_and_actions_are_guarded_and_audited`).
- **평가 라벨 내보내기:** `/api/trend-admin/labels`가 관리자 결정을 이름과 라벨만으로 내보냅니다. 원문은 포함하지 않습니다.

## 6. 배포 형태
- 같은 GCP VM에서 `trend` 컨테이너가 돕니다. 이미지는 app과 같고 진입점은 `deploy/app/trend_entry.py`입니다.
- 자원 상한은 메모리 1GB, CPU 0.75입니다.
- 주기:
  - 전문지 수집: 출처 주기(2시간)
  - 파이프라인: 30분
  - 점수·순위: 6시간
  - 보존: 24시간
- 워커 상태 파일 `data/run/trend-worker.json`을 관리자 서버가 읽습니다.
- 승인 실행(음식 생성·추적 등록)은 관리자 런타임의 `trend_bridge`가 합니다. 기존 검토·추적 명령을 요청 키와 함께 부르므로 재시작해도 중복되지 않습니다.
