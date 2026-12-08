# 유행 탐지 알고리즘 최종 명세

작성 2026-12-08 · 대상: MZFoodTraker 개발자, 프론트엔드 담당자, 발표 자료 작성자
기준 코드: main `99cfa1d`(운영 실행 중; 확인 방법은 PRODUCTION_FINAL_VALIDATION.md §1).
이 문서는 운영에서 실제로 도는 값만 적습니다. 운영 `tr_settings`에 덮어쓴 값은 없습니다(2026-12-08 08:28 UTC 확인, 0행). 따라서 아래 기본값이 곧 운영값입니다.

## 0. 버전

| 부분 | 버전 | 코드 |
|---|---|---|
| 음식명 추출 | `kiwi-rules-v2` | `term_extract.py` |
| 공공 식품명 사전 | `food-lexicon-v1`(운영 30,372행) | `food_lexicon.py`, `lexicon_loader.py` |
| 후보 필터 | `candidate-filter-v1`(STRICT·HIGH_RECALL 두 가지를 함께 계산) | `candidate_filter.py` |
| LLM 프롬프트 | `food-llm-v3`(운영 호출 40건 중 v2 21건, v3 19건) | `llm_judge.py` |
| 점수 | `trend-score-v2`(v1 장기 점수 + 조기 발견 v1 + 단기 모멘텀 v1) | `trend_scoring.py`, `trend_settings.py` |
| 세 갈래 추세 | `tracks-v1` | `trend_tracks.py` |
| 실험(기록만, 적용 안 함) | `early-v2-experimental`, `early-gates-v0`, `no-search-gates-v1` | 같은 파일 |
| 스키마 | target 10, tr 1, gt 1 | `target_schema.py`, `trend_schema.py`, `gt_schema.py` |

## 1. 흐름

```
수집(GCP만)  →  음식명 추출(Kiwi+규칙)  →  규칙 판정(음식 확신도, 일반어, 사전)
   →  고재현율 필터(명백한 비음식만 제거)  →  LLM 대기열(우선순위, 24시간 300개)
   →  LLM 판정(음식 여부·유형·유행 문맥·광고 위험; 입력은 전송 허용분만)
   →  상태: REJECTED / WATCHLIST / PROVISIONAL_TRACKING / MERGED
   →  정량 재평가(6시간마다): 게이트 12개
   →  SHADOW: WOULD_APPROVE 기록과 PENDING_APPROVAL(승인 안 함)
      LIMITED/ON(운영에서 꺼짐): AUTO_APPROVED → 실행기가 정식 추적 등록
```

- 30분마다 `pipeline` 단계가 추출, 필터, 대기열, LLM, 정량 재평가를 돕니다.
- 6시간마다 `scores` 단계가 점수와 공개 목록을 만듭니다(`trend_worker.py`).

## 2. 데이터

| 출처 | 쓰임 | LLM에 보내는 것(`source_policy.LLM_TRANSFER`) |
|---|---|---|
| Google 급상승 검색어 RSS | 후보 발견, 언급 | 검색어 문자열만(피드 안 기사 제목은 안 보냄) |
| 식품 전문지 RSS 6곳(한국외식신문 `press_kfoodtimes`, 식품음료신문 `press_thinkfood`, 식품저널 `press_foodnews`, 푸드투데이 `press_foodtoday`, 푸드아이콘 `press_foodicon`, 식품외식경제 `press_foodbank`) | 후보 발견, 언급, 확산 | 로컬에서 추출한 음식명과 자체 집계만(기사 제목은 안 보냄) |
| 상미당(SPC) 뉴스룸 RSS `press_smdnewsroom` | 출시일 기록. 회사 자체 매체라 모든 글을 홍보성으로 저장하며, 언급이나 확산으로 세지 않음 | 위와 같음 |
| Instagram 해시태그(승인 음식 기준 공동 태그) | 후보 발견, 언급 | 보내지 않음(Instagram에만 나온 이름은 대기열에 들어가지 않음) |
| 식품안전나라 품목제조보고 | 시장 확장(갈래 C) | 제품명, 건수, 식품유형만 |
| Google Trends 검색 시계열 | 장기 성장(갈래 A) | 해당 없음. 운영에서는 후보 이름의 시계열을 자동으로 수집하지 않음(`NO_TERM_BATCH:AUTOMATIC_COLLECTION_OFF`) |
| YouTube, NAVER | 승인 음식 추적만 | 신규 음식 추출과 점수 학습에 쓰지 않음 |

## 3. 구성값과 공식

모든 점수는 0–100입니다. `tanh_score(x, s) = 50 + 50·tanh(x/s)`, `g = ln((최근+α)/(기준+α))`입니다.

### 3.1 규칙 판정(LLM 아님)
- `term_class`는 FOOD, FOOD_PRODUCT, INGREDIENT, UNCERTAIN 또는 비음식 분류입니다.
- `food_confidence`(규칙 음식 확신도)는 요리 머리말(dish head), 사전 일치, 문맥 단어로 정합니다.
- `generic`은 일반 요리명 하나뿐인 이름(케이크, 김밥)을 뜻합니다.
- 사전 범주 BRAND(업체명)는 음식 근거가 아닙니다. BRAND 일치만으로 이름을 버리지도 않습니다(요아정처럼 가게 이름이 유행일 수 있음).

### 3.2 고재현율 필터와 대기열 우선순위(`candidate_filter.py`)

**필터.** 제거하는 것:
- 규칙 비음식 분류;
- 요리 머리말 없이 숫자가 든 이름;
- 라틴 문자만 쓴 구;
- 요리 머리말과 인용 없이 3단어 이상인 헤드라인 구;
- 음식 단어 없이 사건·분야 단어로 끝나거나 그런 단어를 포함한 이름;
- 고유명사·인용·희귀어가 아닌 짧은 일반 명사;
- 더 긴 이름의 일부로만 나온 이름.

그 밖의 이름은 모두 남깁니다.

**우선순위** `p`(0–100):
- 기본: `p = 0.55·조기 발견 점수 + 0.20·규칙 음식 확신도`.
- 가점: 고유명사 +10, 희귀어 +6, 인용 +8, 머리말이 붙은 복합어 +6, 출처 2개 이상 +6, 유행 문맥 +5.
- 감점: 일반 요리명 −30, 홍보 문서만 있음 −20.
- 급상승 검색어에만 나왔고 음식 신호가 없으면 `p`를 절반으로 줄입니다.

**대기열 진입**(`_route_high_recall`). 모두 만족해야 합니다:
- 필터를 통과했습니다.
- 전송 가능한 출처가 하나 이상 있습니다(`sendable`).
- `p ≥ 25`이고, 문서 군집이 1개뿐이면 `p ≥ 45`입니다.

**한도.** 최근 24시간 LLM_PENDING 진입 수 300, 한 번에 30개까지입니다. 남은 후보는 기다릴 뿐 버리지 않습니다.

### 3.3 LLM 판정(`llm_judge.py`, `food-llm-v3`)

**모델.** NVIDIA NIM `z-ai/glm-5.3-flash`(temperature 0, 한 번에 5개)입니다. 예비 모델은 `nemotron-3.5-lightning-30b-a3b`이며, 운영에서 예비 모델 사용은 0건입니다.

**출력.** `decision`, `entity_type`, `is_food`, `food_confidence`, `canonical_name`, `trend_context`(POSITIVE·NEUTRAL·NEW_PRODUCT·PROMOTIONAL·RETROSPECTIVE·UNRELATED·UNKNOWN), `trend_context_confidence`, `advertisement_risk`입니다. 출력은 스키마, 근거 id, 필드 일관성, 이름 근거(grounding)를 검사한 뒤에만 씁니다.

**상태 결정.**
- 음식이 아니거나 REJECT이면 REJECTED입니다.
- PROVISIONAL·WATCHLIST 결정이면서 음식 확신도가 80 이상이면 PROVISIONAL_TRACKING입니다.
- 그 밖에는 WATCHLIST입니다.
- 근거가 확인된 MERGE_EXISTING이면 MERGED입니다.

LLM 점수는 진입 조건일 뿐이며 어떤 점수에도 더하지 않습니다.

### 3.4 조기 발견 점수 early-v1(장기 이력 불필요)

`early = 0.25·food + 0.25·burst + 0.20·spread + 0.15·newness + 0.15·context`

- **food**: 규칙 음식 확신도(LLM 값 아님).
- **burst**: `100·(1−exp(−n/3))`. n은 최근 72시간의 홍보성이 아닌 독립 문서 군집 수입니다.
- **spread**: `100·(1−exp(−(출처 수 + 0.5·(매체 수−1, 최대 4))/2.5))`, 최근 7일입니다.
- **newness**: 처음 본 뒤 24시간까지는 시작값 그대로이고, 그 뒤 96시간 시간상수로 줄어듭니다. 시작값은 일반어 30, 사전 일치 50, 그 밖 100입니다.
- **context**: `100·(1−exp(−(유행 단서 + 0.5·제품 단서 + 0.5·인용 문서)/1.5))`.

7일 동안 홍보성이 아닌 근거가 없으면 점수가 없습니다(PROMO_ONLY 또는 NO_RECENT_EVIDENCE).

실험인 early-v2(기록만)는 v1에서 두 가지를 바꿉니다:
- newness에 `min(1, 처음 보기 전 출처 관측일/14)`를 곱합니다.
- context에서 제품 단서를 뺍니다.

### 3.5 단기 모멘텀 momentum-v1

- 창은 24시간 대 직전 24시간, 72시간 대 직전 72시간, 완료된 KST 3일 대 직전 3일입니다.
- 출처마다 두 창이 모두 빈틈 없이 읽혔을 때만 합칩니다. 빈틈 기준은 문서 6시간, Instagram 24시간입니다.
- 두 창 합계가 3건 미만이면 값이 없습니다(TOO_FEW_EVENTS).
- 값은 `tanh_score(ln((최근+1)/(직전+1)), 0.7)`입니다.
- 대표값은 72시간, 없으면 3일, 없으면 24시간 순으로 고릅니다.

### 3.6 장기 발견 점수 discovery_score(v1, 게이트가 쓰는 점수)

`discovery = 0.30·food + 0.25·growth + 0.20·evidence + 0.15·recency + 0.10·novelty`

- **growth**: `tanh_score(g, 0.7)`. 최근 7일 대 그 앞 23일을 비교하며, 최근 관측일 5일 이상, 기준 관측일 7일 이상이 필요합니다. 출처별로 계산해 가장 강한 값을 씁니다.
- **evidence**: `100·(1−exp(−e/4))`. `e = 독립 문서 + 2·(출처 수−1) + 0.5·[식품안전나라]`.
- **recency**: `100·exp(−시간/72)`.
- **novelty**: 처음 본 뒤 14일까지는 시작값 그대로이고, 그 뒤 30일 시간상수로 줄어듭니다.

growth나 recency가 없으면 점수도 없습니다. 0으로 채우거나 가중치를 다시 나누지 않습니다.

### 3.7 확산도(게이트)

`diffusion = 100·(1−exp(−(출처 수 + 0.5·(매체 수−1, 최대 4))/2.5))`, 최근 7일, 홍보성 제외입니다.

### 3.8 세 갈래 추세(tracks-v1, 화면·기록용)

- **A 검색**: 후보 자체의 검색 시계열이 있을 때만 계산합니다(짧은 성장, 장기 성장, 지속성). 운영에서는 전부 없습니다.
- **B 언급**: 7일 문서, 출처, 새 근거 일수, 최다 출처 비중, 모멘텀입니다.
- **C 시장**: 품목제조보고 건수와 제조사 수입니다. 신고는 판매나 유행이 아니므로 통과 조건으로 쓰지 않습니다.

### 3.9 승인 음식의 점수

승인 음식의 인기, 성장, 가속도, 확산도, 최근성, 지속성, 유행 점수, 시장 확장 공식은 SCORING_ALGORITHM.md §2에 있으며 이번에 바뀐 것이 없습니다.

## 4. 결측 처리

- 관측하지 않은 날, 창, 출처는 "모름"(None)입니다. 0이 아닙니다.
- 점수마다 빠진 이유를 남깁니다:
  - `NOT_ENOUGH_OBSERVED_DAYS`, `WINDOW_NOT_OBSERVED`, `TOO_FEW_EVENTS`;
  - `NO_TERM_BATCH:AUTOMATIC_COLLECTION_OFF`, `PROMO_ONLY`.
- 빠진 구성값이 있으면 합성 점수를 만들지 않습니다(장기 발견 점수, 유행 점수).
- 게이트는 값이 없으면 실패로 봅니다.
- 오늘(KST)은 수집 중이므로 장기 창에서 뺍니다.

## 5. 게이트(`trend_pipeline.gates`, 운영값)

| 게이트 | 조건 |
|---|---|
| llm_food_confidence | LLM 음식 확신도 ≥ 80 |
| llm_primary_model | 판정한 모델이 주 모델(GLM)일 것. 예비 모델의 판정은 통과 불가 |
| trend_context | POSITIVE이고 신뢰도 ≥ 60 |
| advertisement_risk | LOW 또는 MEDIUM |
| discovery_score | 장기 발견 점수 ≥ 75 |
| growth | 장기 성장 ≥ 65 |
| diffusion | ≥ 60 |
| recent_evidence | 최근 72시간 언급 > 0 |
| independent_docs | 독립 문서 군집 ≥ 3 |
| independent_sources | 최근 7일 출처 ≥ 2 |
| not_existing_food | 승인 음식명, 별칭과 겹치지 않음 |
| provisional_hours | 임시 추적 24시간 이상 |

**한도.** 하루 승인 최대 10입니다. LIMITED는 기준마다 +5 여유를 두고 하루 2건까지입니다.

**실험 게이트(기록만).**
- `early-gates-v0`: 의미 게이트는 같고, 수량 쪽을 다음으로 바꿉니다. 조기 발견 ≥70, 모멘텀 ≥65, 72시간 문서 ≥3, 출처 ≥2, 근거 일수 ≥2.
- `no-search-gates-v1`: 갈래 B를 씁니다. 7일 문서 ≥3, 출처 ≥2, 새 근거 일수 ≥2, 최다 출처 비중 ≤0.75, 모멘텀 ≥50.

## 6. 상태 전이

| 출발 | 도착 | 조건 |
|---|---|---|
| NLP_FILTERED / DISCOVERED | LLM_PENDING | §3.2의 대기열 진입 조건 |
| WATCHLIST(판정 없음) | LLM_PENDING | 같은 조건 |
| LLM_PENDING | WATCHLIST | 전송 불가(판정 없이), 또는 잘못된 응답 3회 |
| LLM_PENDING | REJECTED / WATCHLIST / PROVISIONAL_TRACKING / MERGED | §3.3 |
| PROVISIONAL_TRACKING | PENDING_APPROVAL | 게이트를 모두 통과하고 모드가 SHADOW: WOULD_APPROVE 기록, 승인 안 함 |
| PROVISIONAL_TRACKING | AUTO_APPROVED | 게이트를 모두 통과하고 모드가 LIMITED·ON이며 `AUTO_APPROVAL_ENABLED=true`(운영 false) |
| PENDING_APPROVAL | PROVISIONAL_TRACKING | 다음 재평가에서 게이트 미달 |
| PROVISIONAL_TRACKING | WATCHLIST | 14일 이상 지났고 7일 언급 0 |
| WATCHLIST | PROVISIONAL_TRACKING | LLM 확신도 ≥80, 72시간 언급 있음, 발견 점수 ≥40 |
| WATCHLIST | DORMANT | 30일 넘게 7일 언급 없음 |

- 재평가 간격은 임시 추적 6시간, 관찰 24시간, 저빈도 168시간입니다.
- 재판정 조건:
  - 입력이 바뀌었습니다.
  - 마지막 호출에서 24시간이 지났습니다.
  - 근거가 2개 이상 늘었거나 근거 상한(6)에 처음 닿았습니다.
- REJECTED는 14일 동안 재판정하지 않습니다.

## 7. 공개 목록

- 승인 음식 목록은 popular, rising, trend, sustained, resurgent, market입니다.
- 후보 목록은 new_candidates, early_candidates입니다. 규칙 경로만 씁니다:
  - FOOD·FOOD_PRODUCT 분류;
  - 일반어 아님, 사전 음식 일치 아님;
  - 규칙 확신도 ≥60;
  - 문서 군집 ≥2.
- LLM 경로는 `LLM_PUBLIC_USE_CONFIRMED`가 없으면 닫힙니다(운영 닫힘). LLM 판정은 공개 응답에 나오지 않습니다.
- `verified`는 근거 신뢰도 HIGH·MEDIUM입니다.

## 8. 실증 근거

EMPIRICAL_EVALUATION.md에 있습니다(운영 데이터, 2026-12-08). 요점은 그 문서 §0에 있습니다.

## 9. 한계

- **승인 게이트 통과 불가.** 장기 성장은 출처별 관측 7일 이상의 기준 창이 있어야 합니다.
  - 추세 작업기는 전문지 6곳을 12-07부터 읽기 시작했습니다(SPC 뉴스룸은 12-08). 12-08 08:35 UTC 현재 완전히 관측한 날은 출처마다 0–1일입니다.
  - 급상승 RSS는 8일치가 있지만 거의 모든 주제를 다룹니다.
  - 후보의 검색 시계열이 없습니다.
  - 그래서 운영에서는 12-14~21 전에는 어느 후보도 growth 게이트를 통과할 수 없습니다(PRODUCTION_FINAL_VALIDATION.md §6).
- **newness**: 수집 시작 직후 처음 본 이름은 오래된 이름일 수 있습니다(왼쪽 절단). early-v2가 이를 기록합니다.
- **spread와 diffusion**: 같은 기사가 여러 매체에 실리면 매체 수로 부풀 수 있습니다. 출처는 1개로 세고 매체는 최대 5로 자릅니다.
- **Instagram에만 나온 이름**은 정책상 LLM에 갈 수 없어 대기열에 들어가지 않습니다. 이 때문에 놓친 실제 유행이 있습니다(EMPIRICAL_EVALUATION.md §3).
- **LLM의 `food_confidence`**는 모델이 스스로 매긴 값입니다. 보정된 확률이 아닙니다.
