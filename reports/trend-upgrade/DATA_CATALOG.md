# 데이터 카탈로그: 추세 업그레이드 반영판 (2026-12-07)

대상: MZFoodTraker 운영자·개발자

이 문서는 [2026-12-03 카탈로그](../final-audit-2026-12-03/DATA_CATALOG.md)에 추세 업그레이드로 생긴 데이터를 더한 것입니다.
- 기존 수집원(§2.1–2.6)의 수집 방식, 약관, 보존 기한은 바뀌지 않았습니다. 그 내용은 원래 문서를 그대로 봅니다.
- 이 문서는 새로 생긴 데이터셋과, 기존 데이터를 새로 읽는 방식만 적습니다.
- 운영 행 수는 배포 후 측정값이며 [OPERATIONAL_VALIDATION.md](OPERATIONAL_VALIDATION.md)에 있습니다.

## 1. 저장 방식 구분(갱신)
| 저장 방식 | 데이터 |
|---|---|
| **Oracle 저장**(`MZ_APP`, 기존 52개 테이블) | 변화 없음 |
| **Oracle 저장**(`MZ_APP`, 새 `tr_*` 17개 + `tr_schema_migrations`) | 업계지 RSS 문서 메타데이터, 후보어와 근거, LLM 호출 기록과 판정, 자동 승인 결정, 점수·순위·생애주기, 백필 작업 대기열, 설정 변경 이력 |
| **JSON 파일**(`/data/foodsafety/by_food/`) | 식품안전나라 음식별 요약. 레코드 v2부터 `market` 요약(제조사 수, 식품유형)이 붙습니다. 추세 점수가 이것을 읽기만 합니다. |
| **JSON 파일**(`/data/google_trends/explore/GTX_*.json`) | 관리자가 올린 Google 트렌드 Explore CSV(수동). 추세 점수가 읽기만 합니다. |
| **실시간 조회만** | 변화 없음(NAVER DataLab·검색). 추세 업그레이드는 NAVER 응답을 저장하지 않고 LLM에도 보내지 않습니다. |

새 `tr_*` 테이블은 핵심 스키마(버전 10, 52개 테이블)와 따로 버전을 매깁니다. 그래서 핵심 수집기의 스키마 확인에 영향을 주지 않습니다.

## 2. 새 데이터셋

### 2.7 식품 업계지 RSS(발견 수집원)
| 항목 | 내용 |
|---|---|
| 제공 | 식품외식 전문지 공개 RSS 2곳: 한국외식신문(kfoodtimes), 식품음료신문(thinkfood) |
| URL | `https://www.kfoodtimes.com/rss/allArticle.xml`<br>`https://www.thinkfood.co.kr/rss/allArticle.xml`, `/rss/S1N8.xml`(신제품) |
| 수집 방식 | GCP 추세 작업자만 수집합니다(`TREND_COLLECT_ENABLED=true`). 피드마다 2시간 간격, 하루 24·30회 상한, 요청 사이 10초 이상, 정직한 User-Agent 하나. 로컬은 수집하지 않습니다. |
| 원천 형식 | RSS 2.0 XML |
| 저장 필드 | 링크, 발행 시각, 언론사·기자명, 제목. 제목은 30일 뒤 비우며 관리자 화면에서만 봅니다. 기사 요약(description)과 본문은 읽지도 저장하지도 않습니다. |
| 중복 처리 | 같은 링크는 문서 1건입니다. 같거나 거의 같은 제목(통신 기사, 보도자료)은 한 묶음으로 세어 독립 근거 1건으로 봅니다. 광고·보도자료 표시가 있으면 `promo=1`로 표시하고 독립 출처로 세지 않습니다. |
| 약관 | 두 매체 모두 저작권 정책상 승낙 없는 전송·배포를 금지합니다. 그래서 제목은 LLM에 보내지 않습니다(`TERM_AND_FEATURES`). 공개 화면에는 언론사·날짜·링크만 나옵니다. |
| 수집하지 않는 곳 | 식품외식경제(피드 없음, UNREACHABLE), Google 뉴스 검색 RSS(BLOCKED_POLICY) |
| 테이블 | `tr_runs`(수집 회차), `tr_documents`(문서) |

### 2.8 후보어·근거
| 테이블 | 내용 | 보존 |
|---|---|---|
| `tr_terms` | 뽑아낸 이름. 정규형, 분류, 규칙·LLM 확신도, 상태(OBSERVED → … → AUTO_APPROVED·MERGED·REJECTED), 다음 검토 시각, 관문 결과 | 기한 없음. 승인 음식과 추적 이력은 건드리지 않습니다. |
| `tr_evidence` | 후보어 × 문서(또는 신호) 한 행. 출처, 관측 시각, 묶음 키 | Instagram에서 온 근거는 캡션 보존 기한(30일)과 함께 EXPIRED |
| `tr_lexicon` | 공공·자체 식품 어휘와 라이선스 메모 | 기한 없음 |

발견 신호는 다음에서 옵니다.
- 업계지 RSS(§2.7)
- 기존 Google 트렌드 급상승 RSS
- 기존 Instagram 공동 해시태그(이미 저장된 행에서 파생, 추가 요청 없음)
- 기존 식품안전나라 신규 신고

YouTube와 NAVER 원천은 발견·점수 학습에 쓰지 않습니다.

### 2.9 LLM 판별 기록(NVIDIA NIM)
| 항목 | 내용 |
|---|---|
| 제공 | NVIDIA API Catalog(`integrate.api.nvidia.com/v1`). 주 모델 GLM, 대체 모델 Nemotron. 체험 약관상 평가 용도라서 섀도 모드로만 씁니다. |
| 보내는 것 | 후보 이름, 규칙 분류, 비슷한 승인 음식 목록, 자체 집계(문서·매체 수, 날짜), 출처별로 허용된 값(Google 트렌드 급상승 검색어 문자열, 식품안전나라 제품명·건수·식품유형). 업계지 제목·링크·기자명, Google 트렌드 피드의 뉴스 제목, Instagram 캡션, YouTube·NAVER 데이터, 개인정보, 키는 보내지 않습니다. 자세한 기준은 [LLM_DATA_POLICY.md](LLM_DATA_POLICY.md)에 있습니다. |
| `tr_llm_calls` | 호출 1건 한 행: 모델, 상태, 지연, 토큰, 후보·유효 항목 수, 오류 종류. 요청·응답 본문은 저장하지 않습니다. 180일 뒤 삭제합니다. |
| `tr_llm_judgements` | 후보별 검증된 판정: 음식 여부, 확신도, 유형, 기존 음식 병합 제안과 근거 여부, 입력 해시, 프롬프트 버전. 재판정하면 이전 행에 `superseded_at`을 기록합니다. |
| `tr_decisions` | 자동 승인 관문 결과: WOULD_APPROVE, APPROVED, HELD 등, 관문별 통과 여부, 요청 키 |
| 공개 | LLM 결과는 관리자 화면에만 나옵니다(`TREND_LLM_OUTPUT_PUBLIC` 꺼짐). |

### 2.10 점수·순위·생애주기
| 테이블 | 내용 |
|---|---|
| `tr_scores` | 계산 시각, 대상(음식·후보), 점수 종류, 구성 요소별 값, 정규화 기준, 알고리즘 버전 |
| `tr_rank_history` | 순위 스냅숏(인기, 급상승, 유행, 지속, 재유행, 시장, 새 후보). 이전 순위와 변동 포함 |
| `tr_lifecycle` | 대상별 현재 생애주기(새로 등장, 상승, 정점, 지속, 하락, 휴면, 재유행) |
| `tr_events` | 후보·음식·설정의 상태 변화 감사 기록 |
| `tr_settings` | 관리자가 바꾼 가중치·임계값(기본값은 코드 `trend_settings.py`) |

점수 계산 방법은 [SCORING_ALGORITHM.md](SCORING_ALGORITHM.md)에 있습니다.

### 2.11 검색 관심도 백필
| 테이블 | 내용 |
|---|---|
| `tr_jobs` | 백필 작업(TS_90D, TS_12M, TS_5Y, RELATED, REGION). 임대, 재시도, 상태. 승인된 자동 제공자가 없으므로 `WAITING_PROVIDER`로 기다립니다. |
| `tr_query_batches` | 검색 관심도 요청 1건: 검색어, 비교 기준어, 지역, 기간, 해상도, 정규화 방식 |
| `tr_series_points` | 한 요청의 점(0–100 상대값). 기본 키는 `(batch_id, keyword, point_key)`이고 `point_key`는 UTC ISO 문자열입니다. 요청끼리 이어 붙이지 않습니다. |
| `tr_related_queries` | 한 요청의 관련·급상승 검색어 |

- 현재 자동 제공자는 없습니다. trendspyg는 BLOCKED_POLICY이고 공식 Google Trends API는 알파 신청이 필요합니다.
- 그래서 위 세 테이블은 비어 있고, 수동 Explore CSV 파일(§1)만 점수에 쓰입니다.
- 자세한 내용은 [BACKFILL_REPORT.md](BACKFILL_REPORT.md)와 [TRENDSPYG_INTEGRATION.md](TRENDSPYG_INTEGRATION.md)에 있습니다.

## 3. 새 API와 화면
| 경로 | 내용 |
|---|---|
| `GET /api/v1/trends/lists` | 인기·급상승·새 후보·지속·재유행 목록. 저장된 값만, 구성 요소와 기준 포함 |
| `GET /api/v1/foods/{food_id}/trend` | 음식 하나의 점수 구성, 생애주기, 백필 상태, 언론 근거(언론사·날짜·링크) |
| `/api/trend-admin/*` | 관리자 전용: 후보, LLM 판정, 관문, 결정, 사용량, 모드 전환, 수동 조치 |

- 모바일 웹은 홈 목록 슬롯과 상세의 점수 영역에 이 값을 보여 줍니다.
- 추세 저장소가 없는 환경이나 Mock 모드에서는 503을 받고 해당 영역을 숨깁니다. 가상 점수는 표시하지 않습니다.
