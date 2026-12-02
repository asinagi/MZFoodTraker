# MZFoodTraker 최종 시스템 아키텍처

기준: `main` (2026-12-03), 운영 GCP VM `mzfoodtraker`(서울, e2-standard-2). 아래 그림은 **지금 실행되는 코드와 배포 파일**에서 옮긴 것이며, 각 상자 옆에 근거 파일을 적었다. 그림은 Mermaid(GitHub에서 그대로 보임)로 그렸다.

## 1. 전체 시스템 구성

```mermaid
flowchart LR
  subgraph EXT[외부 공개 데이터]
    RSS[Google Trends RSS<br/>trends.google.com/trending/rss?geo=KR]
    IG[Instagram Graph API<br/>graph.facebook.com 해시태그]
    YT[YouTube Data API v3<br/>search·videos]
    NDL[NAVER DataLab 검색어 트렌드<br/>API HUB search-trend]
    NS[NAVER 검색 뉴스·블로그·카페<br/>API HUB search/v1]
    FS[식품안전나라 OpenAPI<br/>I1250 품목제조보고·C002 원재료]
  end
  subgraph VM[GCP VM · Docker Compose]
    CADDY[Caddy<br/>HTTPS 80/443 유일 공개]
    subgraph APP[app 컨테이너 · deploy/app/supervisor.py]
      GW[gateway :8080<br/>deploy/app/gateway.py]
      ADMIN[관리자 서버 :8000<br/>food_trends --backend oracle-production<br/>B3 자동 수집 루프]
      API[앱 API :8020<br/>food_trends.app_api 읽기 전용]
      FILES[(/data 볼륨<br/>식품안전나라 음식별 JSON·일일 원장·로그)]
    end
    ORA[(Oracle 26ai Free<br/>스키마 MZ_APP 52개 테이블<br/>내부망 전용)]
  end
  USER[사용자 브라우저<br/>모바일 웹] -->|HTTPS| CADDY
  OPER[관리자] -->|HTTPS /admin/ + Basic 인증| CADDY
  CADDY --> GW
  GW -->|/ 정적 화면, /api/v1 GET 프록시| API
  GW -->|/admin/ 인증 후| ADMIN
  ADMIN -->|자동 수집| RSS & IG & YT
  ADMIN -->|하루 1회| FS
  ADMIN -->|관리자 후보 확인 시만| NS
  API -->|상세 화면 버튼 시만| NDL
  ADMIN <--> ORA
  API -->|SELECT| ORA
  ADMIN --> FILES
  API --> FILES
```

- 공개 포트는 Caddy의 80/443뿐이다. 관리자 서버(8000)·앱 API(8020)·Oracle(1521)은 컨테이너 내부 루프백/내부망에만 있다 (`deploy/vm/compose.yaml`의 `networks.internal.internal: true`).
- 관리자 화면은 `/admin/` 아래에서 HTTP Basic 인증(`MZ_ADMIN_USER`/`MZ_ADMIN_PASSWORD`, 16자 이상, 클라이언트별 5회·전체 30회 실패 시 15분 잠금) 뒤에만 열린다. 설정이 없으면 404(`deploy/app/gateway.py`).
- 사용자 화면은 앱 API의 GET 10개 경로만 쓴다(`docs/app-api/openapi.json`): `/health`, `/foods`, `/foods/{id}`, `/timeline`, `/metrics`, `/public-supply`, `/videos`, `/search-interest`, `/trends/rankings`, `/sources/status`.

## 2. 데이터 수집 흐름 (B3 자동 수집)

```mermaid
flowchart TB
  T[추적 대상 tracking_targets<br/>음식×출처, 주기, next_due_at] --> P[계획 planner_queries·plans<br/>해시태그·검색어 정규화]
  P --> Q[할당량 예약 quota_reservations<br/>Instagram 7일 신규 해시태그 28개, YouTube 하루 검색 40회]
  Q --> J[작업 execution_jobs<br/>임대 lease·최대 3회 시도]
  J --> C[호출 execution_calls<br/>HTTP 상태·반환 건수]
  C -->|성공| R[실행 결과 execution_runs<br/>SUCCEEDED·LIMITED·PARTIAL]
  C -->|401·403| B[execution_blocks<br/>계정 차단 → 해제까지 그 출처 중단]
  C -->|429·5xx·네트워크| RT[재시도 next_retry_at<br/>Retry-After 존중]
  R --> I[적재 ingest_runs → 정제·정규화 3절]
  RSSL[RSS 루프 30분마다<br/>food_trends.oracle_rss] --> RR[rss_runs·rss_observations] --> I
  FSD[식품안전나라 일일 갱신<br/>public_supply.daily_refresh] --> FJ[(by_food/*.json)]
```

- 주기: RSS 30분, Instagram 1시간(음식당 최대 3쪽), YouTube 6시간, 식품안전나라 하루 1회(하루 50회 이내), 보존 정리·신규 음식 발견 1시간마다. 근거: `deploy/app/supervisor.py` `APPROVED_BUDGET`, `food_trends/execution_runtime.py`.
- 같은 키로 두 곳에서 수집하지 않도록: 운영 소유권(`runtime_ownership`)·출처별 작성자(`execution_source_ownership`)를 한 런타임만 잡고, 이 PC는 `data/ops-prod/run/collection-moved-to-cloud` 표시 파일로 `-Collect` 시작을 거부한다.
- NAVER DataLab 지수는 스키마 단계에서 저장이 막혀 있다(`metric_observations.source_code IN ('google_trends_rss','instagram_graph')`).

## 3. 정제·정규화 흐름

```mermaid
flowchart LR
  RAW[원본 응답<br/>RSS XML · Instagram JSON · YouTube JSON] --> ENV[봉투 contracts.py<br/>출처·버전·정책·요청 맥락<br/>인증정보 키 차단]
  ENV --> QC[품질 규칙 16종 quality_results<br/>필수 키·형식·시간·단위·정책]
  QC -->|통과·경고| SI[source_items 고유 항목<br/>UNIQUE source_code+external_key]
  QC -->|실패| REJ[rejected_items 계수]
  SI --> SN[item_snapshots<br/>payload_hash로 변경 시에만]
  SI --> RI[run_items 회차별 등장<br/>multiplicity = 중복 횟수]
  SN --> SC[source_contents<br/>캡션 30일·YouTube 29일 후 비움]
  SI --> CL[RSS 분류 rss_classifications<br/>FOOD·REVIEW·NON_FOOD + 근거]
  RI --> QM[item_query_matches<br/>검색어로 찾았다는 사실만 SEARCH_ONLY]
  SC --> FM[food_mentions<br/>승인 별칭과 정확 일치만<br/>HASHTAG·FIELD·TEXT]
  FM --> MO[metric_observations<br/>음식×출처×일 고유 게시물 수<br/>coverage COMPLETE·LIMITED]
```

자세한 매핑·건수는 [CLEANING.md](CLEANING.md).

## 4. 음식 발견·승인·추적 흐름

```mermaid
flowchart TB
  IGT[Instagram 캡션 해시태그<br/>30일 창] --> D[발견 v2 discovery.py<br/>공동 해시태그, 필터: 장소·일반어·잡음·기존 음식]
  RSSC[RSS 분류 FOOD·REVIEW] --> CAND
  FSR[식품안전나라 신규 신고 음식명<br/>제조사 3곳 이상] -->|관리자가 후보로 등록 버튼| CAND
  D -->|식별 점수 + 유행 판단 분리| CAND[food_candidates NEEDS_REVIEW<br/>근거: 식별·유행·출처]
  CAND --> REV{관리자 검토<br/>NAVER 뉴스·블로그·카페 확인}
  REV -->|신규 음식| FE[food_entities + food_aliases<br/>FOOD_ID 발급]
  REV -->|기존 음식 별칭| AL[food_aliases 추가 → 과거 항목 재연결<br/>entity_change_effects]
  REV -->|거절| RJ[REJECTED · 같은 이름 재등록 없음]
  FE -->|승인 후 Instagram 추적 시작 선택| TT[tracking_targets ACTIVE] --> COL[2절 자동 수집]
```

- 자동 승인은 없다. 모든 승인·거절은 `food_events`에 검토자·사유·전후 값과 함께 남는다.
- 식품안전나라 신규 신고는 유행 지표가 아니므로 후보를 자동으로 만들지 않는다.

## 5. Oracle ERD (외래 키 그대로)

스키마 `MZ_APP`, 테이블 52개. 아래는 사용자·분석에 쓰이는 핵심 관계만(외래 키 열 58개·테이블 쌍 56개 전체 목록은 `gcp/data_audit.json`의 `foreign_keys`).

```mermaid
erDiagram
  food_entities ||--o{ food_aliases : "food_id"
  food_entities ||--o{ food_mentions : "food_id"
  food_aliases ||--o{ food_mentions : "alias_id"
  food_entities ||--o{ food_relations : "from/to"
  food_entities ||--o{ tracking_targets : "food_id"
  food_candidates ||--o{ tracking_targets : "candidate_id"
  food_entities ||--o{ food_candidates : "resolved_food_id"
  food_commands ||--o{ food_events : "request_key"
  food_events ||--o| entity_change_effects : "food_event_id"
  tracking_targets ||--o{ planner_query_targets : "target_id"
  planner_queries ||--o{ planner_plans : "query_id"
  planner_plans ||--o{ execution_jobs : "plan_id"
  execution_jobs ||--o{ execution_calls : "job_id"
  execution_jobs ||--o{ execution_runs : "job_id"
  execution_jobs ||--o{ ingest_runs : "job_id"
  ingest_runs ||--o{ run_items : "ingest_run_id"
  source_items ||--o{ run_items : "item_key"
  source_items ||--o{ item_snapshots : "item_key"
  item_snapshots ||--o{ run_items : "snapshot_id"
  run_items ||--o{ item_query_matches : "run+item"
  source_items ||--o{ food_mentions : "item_key"
  ingest_runs ||--o{ quality_results : "ingest_run_id"
  ingest_runs ||--o{ metric_observations : "ingest_run_id"
  food_entities ||--o{ metric_observations : "food_id"
  rss_runs ||--o{ rss_observations : "run_id"
```

| 영역 | 테이블 |
| --- | --- |
| 음식 등록부 | food_entities, food_aliases, food_relations, food_candidates, food_events, food_commands, entity_change_effects, aggregate_invalidations |
| 추적·계획 | tracking_targets, tracking_events, tracking_commands, tracking_slots, planner_queries, planner_query_targets, planner_plans, planner_plan_targets, planner_commands |
| 실행·할당량 | execution_jobs, execution_calls, execution_runs, execution_results, execution_mappings, execution_leases, execution_checkpoints, execution_item_receipts, execution_outbox, execution_blocks, execution_source_ownership, quota_reservations, quota_charges, quota_accounts, quota_usage_ledger |
| 적재·정제 | ingest_runs, source_items, item_snapshots, run_items, quality_results, source_contents |
| 연결·지표 | item_query_matches, food_mentions, metric_observations |
| RSS | rss_runs, rss_observations, rss_classifications, rss_classification_history |
| 운영 | runtime_ownership, runtime_participants, writer_transfer_events, target_schema_migrations, migration_batches, migration_rejections, legacy_key_map, shadow_settings, shadow_outbox, shadow_applied |

## 6. 백엔드 API 구조

| 서버 | 경로 | 쓰임 |
| --- | --- | --- |
| 앱 API (읽기 전용, 공개) | `GET /api/v1/{health, foods, foods/{id}, foods/{id}/timeline, metrics, public-supply, videos, search-interest, trends/rankings, sources/status}` | 사용자 화면. 계약 `docs/app-api/openapi.yaml`, 응답 `meta.data_mode`로 Mock·실제 구분 |
| 관리자 서버 (`/admin/`, 인증) | `/api/foods*`, `/api/food-candidates*`, `/api/food-events` | 음식 등록·검토·별칭 |
| | `/api/tracking/*` | 추적 대상 등록·활성화·일시 중지 |
| | `/api/planner/*`, `/api/execution/*` | 계획 미리보기, 실행 상태, 자동 수집 일시 중지·재개, 보존 정리, 발견, NAVER 후보 확인, 식품안전나라 신고 음식명 |
| | `/api/status`, `/api/trends`, `/api/collect` | RSS 상태·목록·수동 수집 |

모든 쓰기 요청은 관리자 페이지가 심은 토큰(`X-MZ-Admin-Token`)이 있어야 한다(`food_trends/api.py`).

## 7. 프론트엔드 화면 구조 (모바일 웹, `frontend/public`)

| 경로 | 화면 | API |
| --- | --- | --- |
| `#/home` | 홈: 지금 뜨는 음식(Instagram 7일 순위 또는 최근 관측 목록), 승인 음식 목록, 출처별 수집 상태 | `trends/rankings`, `foods`, `timeline`, `sources/status` |
| `#/search` | 음식 검색(대표명·승인 별칭, 100자 제한, 50개씩 더 보기) | `foods?q=` |
| `#/menus/{FOOD_ID}` | 상세: 이름·모드·출처별 최근 관측 요약 → 출처별 관측 그래프(7/30/90일) → 공공데이터 신고 제품·원재료 → YouTube 영상 → NAVER 검색어 트렌드(버튼) | `foods/{id}`, `timeline`, `metrics`, `public-supply`, `videos`, `search-interest` |
| `#/reviews` | 내 검토(브라우저 저장) + 같은 음식의 저장 근거 | 없음(localStorage) |
| `#/observations`, `#/product-evidence`, `#/evidence-reviews` | 자료 화면: 관측 기록 표, 식품안전나라 JSON 제품 비교, 저장한 근거 | `foods`, `timeline` / 파일 |

공통 모듈 `data-core.js`: 코드→한국어, KST 시각, 그래프(`chartHtml`), null/0 구분, API 오류 문구.

## 8. GCP 배포 구성

```mermaid
flowchart LR
  DNS[34-64-236-178.sslip.io] --> VMIP[고정 IP 34.64.236.178]
  subgraph GCP[Google Cloud 프로젝트 · asia-northeast3-a]
    VMIP --> FW[방화벽: 80·443 공개, 22는 IAP만]
    FW --> VM2[VM e2-standard-2 · Ubuntu 24.04 · pd-balanced 100GB]
    VM2 --> DC[Docker Compose: caddy · app · oracle]
    DC --> VOL[(볼륨 mzfoodtraker_oracle-prod · app-data · caddy-data)]
    VM2 --> BK[백업 cron 18:30 UTC: Data Pump 덤프 + 스냅숏 + 앱 볼륨, 같은 SCN, SHA256SUMS]
    VM2 --> SNAP[디스크 스냅숏 19:00 UTC, 7일 보관]
  end
  DEV[개발 PC] -->|git push main| GH[GitHub origin/main] -->|deploy/vm/update.sh 끌어오기·재빌드·헬스체크·자동 되돌림| VM2
```

근거: `deploy/vm/compose.yaml`, `deploy/vm/update.sh`, `deploy/vm/backup.sh`, `docs/deploy/GCP.md`, 배포 세션 보고 `reports/operations-2026-12-02`.

## 9. 자동 수집과 장애 처리

| 상황 | 처리 | 근거 |
| --- | --- | --- |
| 인증 실패 401·403 | 그 출처·계정을 `execution_blocks`에 기록하고 해제 전까지 예약하지 않음 | `execution.py` |
| 호출 제한 429·5xx·네트워크 | 최대 3회, `next_retry_at`(Retry-After 존중) | `execution.py`, `retry_after.py` |
| 쪽수·예산 상한 | 결과는 저장하고 `LIMITED`, 관측 coverage `LIMITED`(화면 "n건 이상") | `execution.py`, `analytics_service.py` |
| 프로세스 중단 | supervisor가 나머지를 멈추고 컨테이너 종료 → `restart: unless-stopped`로 재시작, 임대(lease) 만료 후 작업 재개 | `deploy/app/supervisor.py` |
| Oracle 재시작 | 앱이 DB 준비를 기다린 뒤 시작, 데이터는 볼륨에 영속 | `compose.yaml` healthcheck |
| 재시작 직후 RSS 중복 | 남은 주기만큼 기다린 뒤 수집 | `oracle_rss.py` `first_wait` |
| 보존 기간 | 매시간: Instagram 캡션 30일, YouTube 29일 후 비우고 연결·지표 만료 처리, 예약 명령 1시간 후 삭제 | `execution_maintenance.py`, `retention.jsonl` |
| 유료 전환 | 해당 출처 추적 일시 중지, NAVER 키 제거, `FOODSAFETY_DAILY_LIMIT=0` | `RUN_GUIDE.md` §5 |
