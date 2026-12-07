# MZFoodTraker

MZ 유행 음식의 발견, 음식 개체 정규화, 여러 플랫폼의 추적을 목표로 개발하는 로컬 MVP입니다. Google Trends RSS에서 음식 후보를 분류하고, Instagram·NAVER·YouTube를 각각 조회하거나 추적합니다. 공통 FOOD_ID·정확 별칭 승인·수동 등록과 B1~B2 추적 대상·검색 요청 계획을 구현했습니다. B3에서 Outbox·Lease/Fencing 기반 실행기를 기존 출처 클라이언트·저장소에 연결했고, B4~B5에서 네 출처의 공통 스테이징·품질 검사와 FOOD_ID 중심 검색 근거·음식 언급·지표 모델을 구현했습니다. B8에서는 이 관측을 읽기 시 집계하는 모바일 앱용 읽기 전용 데이터 API(`/api/v1`, OpenAPI 명세·Mock 서버)를 추가했고, SQLite와 개발용 Oracle 테스트 스키마에서 같은 응답을 내는지 확인했습니다. ORACLE-CUTOVER-PREP-1에서는 음식 등록·별칭 승인·추적 명령까지 Oracle에서 실행해 백엔드 전체를 Oracle 단독으로 검증하고, 운영 DB 격리 사본의 Oracle 이관 리허설과 Oracle→SQLite 역방향 복구를 구현했습니다(운영 전환은 미실행). ORACLE-BACKEND-COMPLETION-1에서는 Google RSS 발굴·후보 가져오기와 관리 웹 서버까지 Oracle에 연결해, RSS 발굴부터 관리자 승인·추적·Mock 수집·B8 조회까지 SQLite 없이 하나의 Oracle 백엔드로 동작함을 개발용 Oracle에서 검증했습니다(운영 전환·Live 수집은 미실행). ORACLE-LIVE-INTEGRATION-1에서는 Oracle에서 수집한 RSS 발굴 기록을 SQLite로 되돌리는 복구와, 기존 RSS·Instagram·YouTube·NAVER 수집기를 Oracle 런타임에 연결하는 Live 경로(기본 비활성, 승인 게이트 전부 통과 시에만)를 구현하고 가짜 전송으로 격리 검증했습니다(실제 외부 호출·운영 전환은 미실행). ORACLE-WRITER-RELEASE-1에서는 Oracle로 넘긴 수집원별 Writer를 안전하게 철회하고, Oracle 기간 API 사용량을 기존 SQLite 수집기의 호출 기록으로 인계하며, 기존 수집기를 다시 켜도 되는지 판정하는 기능을 구현해 개발용 Oracle에서 검증했습니다(실제 외부 호출·수집기 재활성화는 미실행). ORACLE-LIVE-VERIFICATION-READY-1에서는 운영 DB의 격리 v11 사본과 개발용 Oracle로 실제 Live 소량 검증의 전 과정(Writer 이전·가짜 전송 Live·철회·사용량 인계·복구·재개 판정)을 리허설하고, 그때 드러난 실행 차단 결함(Instagram Writer 이전 불가, 인계 뒤 복구 갱신 누락)을 고쳐 실행 절차서를 확정했습니다(실제 외부 호출·운영 전환은 미실행, 승인 대기). **ORACLE-PRODUCTION-CUTOVER-1에서 운영 전환을 실행했습니다**: 개발용 `MZ_TEST`와 분리된 영구 Oracle 운영 스키마 `MZ_APP`를 만들고, 검증된 백업 뒤 원본을 보존한 채 기존 SQLite 데이터를 이관했으며, 명시적 운영 접근(선언된 운영 스키마 + 승인 기록) 아래 관리 서버·앱 API·수집 런타임을 운영 스키마에서 실행하고, 사용자가 승인한 실제 API 소량 요청(7회)의 결과가 Oracle에 저장되는 것과 재시작 후 영속성을 확인했습니다. 지속 자동 수집은 별도 승인 전이라 꺼져 있습니다(CONFIGURED_NOT_ENABLED). 개발 환경의 기본은 Mock 전용입니다.

아래 구현 구분은 통합 감사, [A1~A3 개발 결과](reports/development-a1-a3-2026-10-27/REPORT.md), [A4~A5 개발 결과](reports/development-a4-a5-2026-10-27/REPORT.md), [B1~B2 개발·API·이관·B3 인수 계약](reports/development-b1-b2-2026-10-27/REPORT.md), [B3 실행 전달 개발·인수 검증](reports/development-b3-2026-10-27/REPORT.md), [B3 보완·B4~B5 개발 결과](reports/development-b4-b5-2026-10-28/REPORT.md), [B6~B7 Oracle 이관 준비](reports/development-b6-b7-2026-11-02/REPORT.md), [ORACLE-RUNTIME-1 Oracle 실행 연결](reports/development-oracle-runtime-1-2026-11-03/REPORT.md), [ORACLE-RUNTIME-2 Oracle 계획·스케줄·소유권·예산](reports/development-oracle-runtime-2-2026-11-04/REPORT.md), [PARALLEL-B8-API 앱 데이터 API](reports/development-b8-app-api-2026-11-04/REPORT.md), [B8-INTEGRATION-1 통합·Oracle 동등성](reports/development-b8-integration-2026-11-05/REPORT.md), [ORACLE-CUTOVER-PREP-1 전환 준비·실데이터 이관 검증](reports/development-oracle-cutover-prep-2026-11-05/REPORT.md), [ORACLE-BACKEND-COMPLETION-1 RSS·관리 서버 Oracle 연결](reports/development-oracle-backend-completion-2026-11-05/REPORT.md), [ORACLE-LIVE-INTEGRATION-1 Oracle Live 연결·RSS 역방향 복구](reports/development-oracle-live-integration-2026-11-05/REPORT.md), [ORACLE-WRITER-RELEASE-1 Writer 철회·사용량 인계](reports/development-oracle-writer-release-2026-11-05/REPORT.md), [ORACLE-LIVE-VERIFICATION-READY-1 실제 검증 준비](reports/development-oracle-live-verification-ready-2026-11-06/REPORT.md), [ORACLE-PRODUCTION-CUTOVER-1 운영 전환](reports/development-oracle-production-cutover-2026-11-07/REPORT.md)을 반영합니다. 현재 코드의 명시적 SQLite migration 버전은 **11**, Oracle 대상 스키마 버전은 **10**입니다. 운영 데이터의 주 저장소는 Oracle 운영 스키마 `MZ_APP`(대상 v10)이고, 운영 SQLite 원본(`data/trends.sqlite3`, v0)은 바꾸지 않고 보관합니다(이관 원본은 검증된 v11 사본 `data/ops-prod/production-source-v11.sqlite3`).

## 현재 구현 현황

| 기능 | 구현 범위와 한계 |
| --- | --- |
| Google Trends RSS 후보 탐지 | 한국 급상승 RSS 수집, 원본·회차별 관측 보존, 규칙 기반 FOOD / REVIEW / NON_FOOD 분류, 검색·상세·내보내기 |
| 음식 개체 식별 및 별칭 정규화 | 영속 FOOD_ID, 범위별 정확 별칭, 공통 후보·사람 승인·이력, 브랜드/매장 gate, 파생/연관 관계, 별칭 취소·복구, 제한된 사람 승인 병합, 수동 등록 UI/API 구현. 일반적인 split/unmerge와 자동 추적 연결은 미구현 |
| 공통 추적 관리·요청 계획 | 승인 FOOD_ID별 상태·세대·주기·다음 예정, 공유 spec/다대다 매핑, 출처별 serializer·로컬 예산 판단·명시적 예약 계약, 계획 UI/API. 미리보기/계획 저장은 HTTP·예산 예약을 만들지 않음 |
| 신뢰성 있는 실행 전달 (B3) | 계획 → Outbox·Job → Lease/Fencing claim → 요청 전 예산 예약·시도 기록 → 기존 NAVER·YouTube·Instagram 클라이언트/파서/저장소 → 페이지별 체크포인트. 늦은 소유자 쓰기 차단, 전송 후 중단은 원격 중복 불명으로 기록하고 예산을 환불하지 않음. 격리 Mock에서만 검증했으며 Live·자동 실행은 기본 비활성이고 출처별 기존 writer 소유권 이전과 별도 운영 승인이 필요. RSS는 기존 스케줄러 소유 |
| Instagram 해시태그 추적 | 사용자가 승인한 태그의 공식 Graph API 수집, 중복 방지, 캡션 해시태그 추출, 공동 출현 및 시간·일별 관측 집계 구현. 자동 음식 발굴은 미구현 |
| NAVER DataLab 관심도 추적 | FOOD 후보 및 사용자 지정 검색어의 7/30/90일 상대 관심도 조회·그래프. 응답 본문과 지수는 DB에 저장하지 않으며 사용자 지정 조회는 공통 음식 등록이 아님 |
| YouTube 영상 데이터 추적 | 설정 검색어 및 RSS FOOD 후보 기반 검색, 영상 상세·조회수 등 저장, 호출 예산·재시도·출처 구분·29일 TTL 구현. 영상에서 음식을 추출하는 파생 분석은 비활성화 |
| 공통 Ingestion·품질 (B4) | 네 출처를 A2 Source Envelope → 정책 게이트 → 스테이징(회차·콘텐츠·Snapshot 해시·회차 관계) → 품질 결과로 처리. 원문은 기존 저장소에만 두고 참조만 기록. NAVER 값은 메모리 전용. legacy 출처 불명 행은 표시된 논리 회차 |
| 음식 중심 관측 (B5) | 검색 근거(SEARCH_ONLY), 승인 정확 별칭 기반 음식 언급(RSS 검색어·뉴스 제목, Instagram 캡션 해시태그), 허용 지표(RSS 표시값, Instagram 관측 게시물 수). YouTube 언급·지표와 NAVER 저장은 정책상 차단. 별칭·병합·분리 재처리와 B8 무효화 계약 |
| Oracle 대상·이관 (B6~B7) | 같은 명세로 Oracle/SQLite 대상 DDL 생성, `python-oracledb` Thin 어댑터, 이식 SQL Repository, SQLite→대상 단계 이관·대조, 기본 비활성 Shadow(SQLite 변경 기록→멱등 전달). 개발용 Oracle AI Database 26ai Free(23.26.3, WSL2 컨테이너)에서 계약·이관·Shadow 검증 통과([G-OPS-0](reports/development-g-ops-0-2026-11-02/REPORT.md)), 운영 전환은 승인 게이트 대상 |
| Oracle 실행 연결 (ORACLE-RUNTIME-1) | B3 실행(Outbox·Lease/Fencing·`FOR UPDATE SKIP LOCKED` claim·예산·재시도), B4 스테이징·DQ, B5 검색 근거·언급·지표·재처리를 대상 스키마에서 실행. SQLite 경로와 같은 Mock 입력의 논리 결과를 표 단위로 대조해 실제 Oracle(MZ_TEST)에서 일치 확인. Mock 전용, `--runtime-status sqlite\|oracle-test\|oracle-production`으로 저장소를 명시 선택(운영 Oracle은 비활성). 계획 수립·Live·역방향 복구는 후속 과제 |
| Oracle 계획·스케줄·소유권·예산 (ORACLE-RUNTIME-2) | Oracle 런타임이 SQLite 계획기 없이 계획 수립(Preview 읽기 전용·Commit 멱등) → 예정 슬롯(`tracking_slots`) → 실행 → Mock 수집 → 정제 → 관측을 단독 수행, SQLite 경로와 논리 결과 일치. Shadow·런타임 동시 쓰기를 대상 DB의 소유 모드(IDLE·SHADOW·RUNTIME_TEST, RUNTIME_PRODUCTION 불허)와 임대로 차단. 레거시 호출 사용량을 근거·불확실성과 함께 원장으로 옮기고, 외부 사용량을 확인하지 못한 계정 범위는 실행 차단. Mock 전용, 운영 전환·Live·역방향 복구는 후속 과제 |
| Oracle 전환 준비 (ORACLE-CUTOVER-PREP-1) | B7이 만료된 B5 근거를 내용 없는 `EXPIRED` 묘비로 옮겨 Oracle에서도 `EVIDENCE_EXPIRED` 유지. 음식 제출·검토·별칭·관계·병합과 추적 대상 명령을 Oracle 서비스로 실행(`runtime_storage.oracle_backend`, 대상 v7 `tracking_commands/events`). 운영 DB 격리 사본 리허설(`tests/rehearse_cutover.py`, 개발 Oracle에 15,671행·29개 표 해시 일치), 역방향 복구(`--recovery plan\|apply`), 적재 CLI(`--target-load`). 운영 Oracle 쓰기·Live는 BLOCKED([절차서](reports/development-oracle-cutover-prep-2026-11-05/CUTOVER_RUNBOOK.md)). RSS 발굴 Oracle 저장·관리 서버 연결은 아래 ORACLE-BACKEND-COMPLETION-1에서 해소 |
| Oracle 백엔드 완성 (ORACLE-BACKEND-COMPLETION-1) | Google RSS 발굴 결과를 Oracle에 직접 기록(대상 v8 `rss_runs`·`rss_observations`; 항목 번호·후보 키·B4 키가 SQLite와 같음)하고 FOOD/REVIEW 항목을 Oracle 검토 후보로 가져옴(브랜드·매장은 유형 게이트에서 차단, FOOD 0건도 정상 결과). 관리 웹 서버를 `--backend oracle-test`로 Oracle 서비스에 연결(관리 토큰·Origin·루프백 보호 그대로, 레거시 직접 수집기는 503, 수집원별 수집·실패·예산 요약 추가)하고 Oracle 유지보수(`--backend oracle-test --maintenance`) 추가. RSS Mock 수집 → 후보 → 승인 → 별칭 → 추적 → 계획 → Mock 수집 → B4·B5 → B8 조회를 HTTP로 SQLite 연결 0건 검증 |
| Oracle Live 연결·RSS 역방향 복구 (ORACLE-LIVE-INTEGRATION-1) | 역방향 복구가 Oracle에서 수집한 RSS 회차·항목·관측(대상 v9가 관측 본문을 보관)·분류·이력을 SQLite에 같은 번호로 되돌림(다른 시점의 SQLite가 같은 번호를 쓰면 충돌로 남기고 연결하지 않음). 기존 수집기(GraphClient·YouTubeClient·NaverClient·RSS collector)를 Oracle 런타임의 Live 경로에 연결(`oracle_live`): Live 스위치·전용 수집원·검토된 registry·자격 증명·기존 SQLite 스케줄러 정지·Writer 이전(`--writer-transfer`, 최근 15분 사용량 가져오기 후)·차단 없음·운영 아님을 모두 만족해야 하며 요청 직전마다 다시 확인. Instagram 고유 태그 사전 확인 이식, RSS 30분 예약 실행(승인된 Live만)·중단 회차 복구. 가짜 전송으로 RSS부터 B8·SQLite 복구까지 검증. 실제 외부 호출·운영 전환은 미실행 |
| Writer 철회·사용량 인계 (ORACLE-WRITER-RELEASE-1) | `--writer-release`: 계정 행 잠금 아래 철회 표시로 그 수집원의 큐 등록·작업 시작·요청·RSS 수집을 즉시 막고, 진행 중 요청이 끝나면(그동안 `DRAINING`) 남은 작업을 `WRITER_RELEASED`로 닫아 `IMPORTED`로 복귀. 만료 Lease의 `SENT` 호출은 `UNKNOWN`으로 계속 집계. 대상 v10 `writer_transfer_events`(추가 전용 이력), `--writer-status`. `--writer-handover`: Oracle 기간의 열린 창 사용량을 `youtube_calls`·`naver_calls`·`instagram_searches`에 인계(멱등, 결과 불명도 집계). `--legacy-resume-check`: 철회·인계·차단·RSS 복구·SQLite 소유권을 확인해 기존 수집기 재개 가부 판정. 실제 외부 호출·수집기 재활성화는 미실행 |
| Live 실제 검증 준비 (ORACLE-LIVE-VERIFICATION-READY-1) | `--isolate-database`: 운영 DB를 읽기 전용 백업으로 복사해 격리 표시 후 사본만 v11·스테이징·보존 정리(운영 경로·기존 파일 거부). `--isolated-database`: 적재·인계·복구·재개 판정을 그 사본으로(표시 없는 파일·운영 DB 거부, 운영 승인 스위치 불필요). `--target-load`가 설정된 Instagram 계정의 사용량도 확인 기록(이전 불가 결함 수정), 인계가 SQLite 파일 지문을 앞뒤로 기록해 인계 뒤 복구의 mutable 갱신 허용(누락 결함 수정). 리허설 `tests/rehearse_live_cycle.py`, 준비도 점검 `tests/audit_source_readiness.py`, [실행 절차서](reports/development-oracle-live-verification-ready-2026-11-06/LIVE_PILOT_RUNBOOK.md). 실제 외부 호출은 승인 대기 |
| Oracle 운영 전환 (ORACLE-PRODUCTION-CUTOVER-1) | 운영 스키마 `MZ_APP`(MZ_TEST와 별도, 최소 권한, 영속 볼륨). `production_access`: `ORACLE_ALLOW_PRODUCTION`은 접속만 열고, 선언된 운영 스키마(`ORACLE_PRODUCTION_SCHEMA`, `*_TEST`·테스트·시스템 계정 거부)와 승인 기록(`ORACLE_PRODUCTION_APPROVAL`, G-OPS-1/2/3/6 근거)이 있어야 SHADOW·RUNTIME_PRODUCTION 사용, 운영에서 RUNTIME_TEST·Mock 실행 거부. `--backend oracle-production`(관리 서버·유지보수·Writer 명령), 앱 API `--store oracle-production`, 운영 스크립트 `scripts/ops/`(시작·정지·상태·점검), 실제 소량 검증 하네스 `scripts/ops/live_pilot.py`(수집원별 상한 초과 요청을 보내기 전에 거부). 이관 15,671행·실제 요청 7회·재시작 영속성 검증([보고서](reports/development-oracle-production-cutover-2026-11-07/REPORT.md)) |
| 앱 데이터 API (B8) | 모바일 앱용 읽기 전용 `/api/v1` 7개 엔드포인트(연결 상태, 음식 목록·검색, 상세, 일·주 추이, 기간 통계, 출처별 순위, 수집 상태)와 OpenAPI 3.0 명세·예시 32개·Mock 서버([앱 개발자 가이드](docs/app-api/README.md)). B5 관측의 읽기 시 집계: 확인된 언급의 고유 콘텐츠 수, 미관측은 `null`(0 아님), 출처별 순위만 제공, 종합 점수 없음. 저장소는 `--store sqlite\|oracle-test`로 명시 선택하고(운영 Oracle 거부), Oracle은 요청마다 읽기 전용 트랜잭션. 루프백 전용 개발 서버이며 외부 공개 배포는 별도 과제 |
| 추이 분석 및 시각화 | 출처별 상태·그래프·관계 표 구현. 음식별 일·주·기간 집계(B8)는 앱 데이터 API의 읽기 시 집계로 제공(저장 집계는 설계만). 통합 유행 점수는 미구현 |
| 데이터 확장 (DATA-EXPANSION-1) | 저장된 데이터에서 읽을 때 계산: Instagram 게시물 유형·요일×시간(KST)·음식 해시태그·함께 확인되는 음식(`/instagram-insights`, 30일 근거만), 식품안전나라 제조사 집중도(HHI)·유형·생산 상태·원재료 쌍(`public-supply`의 `market`, 같은 응답의 필드 추가 보관). Google 트렌드 Explore 수동 CSV 가져오기(관리자 화면, 가져오기마다 독립 상대값, `/trends-explore`). NAVER 180일·1년·기기·성별·연령 실시간 조회(저장 안 함). GDELT는 검증 후 연동 안 함. 후속: Explore 조회 계획(승인 음식·별칭으로 22개 조회, 파일 대조·이름 정리), 함께 쓴 태그를 음식 단위로 묶기, 식품안전나라 Oracle·API·화면 대조. [보고서](reports/data-expansion-2026-12-07/REPORT.md) · [후속](reports/data-expansion-2026-12-07/FOLLOWUP.md) |

2026-10-27 A1~A3 개발 검증에서는 기존 97개와 신규 17개를 합친 114개 자동화 테스트가 통과했습니다. 2026-10-26 통합 감사의 최신 RSS 표본은 FOOD 0건이어서 실제 음식 양성의 전 출처 자동 연결은 검증되지 않았습니다. 테스트 통과는 탐지 정확도나 이용약관 준수의 인증이 아닙니다. 과거 실제 호출 결과와 제약은 [통합 감사](reports/integrated-audit-2026-10-26/REPORT.md)를 참고하세요.

B1~B2 검증은 기존 141개 + B1 18개 + B2 40개 = **199개 통과**였고, B3 245개를 거쳐 B4~B5 280개, 실제 Oracle 포함 전체 **356개 통과(skip 0)**, Oracle 없는 기본 환경에서는 324개 통과·Oracle 32개 skip이었습니다. ORACLE-RUNTIME-1 이후 기본 환경 373개 통과·Oracle 74개 skip, 실제 Oracle 포함 447개 통과(skip 0)였습니다. ORACLE-RUNTIME-2 이후 기본 환경 403개 통과·Oracle 104개 skip입니다. 실제 Oracle 포함 전체 회귀는 마지막 소유권 임대 보완 전 코드에서 505개 통과했고, 보완 후에는 영향받는 10개 모듈 178개(실제 Oracle 88개 포함)를 다시 실행해 통과했습니다([ORACLE-RUNTIME-2 보고서](reports/development-oracle-runtime-2-2026-11-04/REPORT.md)). B8 앱 데이터 API 통합(B8-INTEGRATION-1) 이후 최종 코드에서 기본 환경 456개 통과·Oracle 120개 skip, 실제 Oracle 포함 전체 576개 통과(skip 0)였습니다. ORACLE-CUTOVER-PREP-1 이후 최종 코드에서 기본 환경 490개 통과·Oracle 153개 skip, 실제 Oracle 포함 전체 643개 통과(skip 0)였습니다([ORACLE-CUTOVER-PREP-1 보고서](reports/development-oracle-cutover-prep-2026-11-05/REPORT.md)). ORACLE-BACKEND-COMPLETION-1 이후 최종 코드에서 기본 환경 503개 통과·Oracle 166개 skip, 실제 Oracle 포함 전체 669개 통과(skip 0)였습니다([ORACLE-BACKEND-COMPLETION-1 보고서](reports/development-oracle-backend-completion-2026-11-05/REPORT.md)). ORACLE-LIVE-INTEGRATION-1 이후 전체 691개(기본 환경 514개 통과·Oracle 177개 skip)였고, ORACLE-WRITER-RELEASE-1 이후 711개(기본 환경 524개 통과·Oracle 187개 skip, 실제 Oracle 711개 통과)였고, ORACLE-LIVE-VERIFICATION-READY-1 이후 최종 코드에서 전체 **717개**: 기본 환경 529개 통과·Oracle 188개 skip, 실제 Oracle 포함 716개 통과·오류 1(인스턴스 크래시 복구 직후 첫 스키마 초기화의 환경 일시 오류, 해당 모듈 재검증 8/8 통과)·skip 0이었고, ORACLE-PRODUCTION-CUTOVER-1 이후 최종 코드에서 전체 **723개**: 기본 환경 534개 통과·Oracle 189개 skip, 실제 Oracle(MZ_TEST) 포함 **723개 통과(실패·오류·skip 0)**입니다([ORACLE-PRODUCTION-CUTOVER-1 보고서](reports/development-oracle-production-cutover-2026-11-07/REPORT.md)). 앱 API는 SQLite와 실제 Oracle(MZ_TEST)에서 같은 응답을 내며 계약 예시 32개를 그대로 재현합니다([B8-INTEGRATION-1 보고서](reports/development-b8-integration-2026-11-05/REPORT.md)). 로컬 서버의 상태 변경 POST에는 서버 프로세스별 관리 토큰이 필요하며 화면이 자동으로 붙입니다(스크립트 사용 시 `MZ_ADMIN_TOKEN`). Live 준비 점검은 `--execution-readiness <registry>`(읽기 전용), 스테이징 보충은 `--ingest-pending`/`--ingest-legacy`(API 호출 없음)입니다. 운영 DB를 쓰지 않는 화면 검토는 `py -3.12 -B -m food_trends.food_demo --mock-tracking --port 8010`으로 실행합니다. `.env`를 읽지 않고 별도 `data/food-identity-demo.sqlite3`를 사용하며, 음식·계획 관리 외 실제 수집 POST를 차단합니다. 기본 live 계정은 정책·권한 미확인으로 차단되어 있으며 Mock 표시가 실제 연결 성공을 의미하지 않습니다.

## 디렉터리 구조

```text
.
├── food_trends/               # Python 애플리케이션
│   ├── __main__.py            # CLI, 서비스와 로컬 서버 실행
│   ├── config.py              # .env 로더와 출처별 설정
│   ├── collector.py           # Google Trends RSS HTTP·파싱
│   ├── classifier.py          # 문맥 규칙 기반 후보 분류
│   ├── storage.py             # RSS SQLite 저장·관측·분류 이력
│   ├── contracts.py           # 출처·단위·origin·제공 필드 메타데이터
│   ├── migrations.py         # 명시적 버전 마이그레이션
│   ├── migration_definitions.py # 기존 추가형 스키마 정의
│   ├── execution*.py          # B3 Outbox·Lease 실행기, 출처 어댑터, 소유권, Mock 전송
│   ├── ingestion*.py, data_quality.py # B4 공통 스테이징·품질 검사
│   ├── food_observation*.py   # B5 검색 근거·음식 언급·지표·재처리
│   ├── target_*.py, shadow*.py # B6~B7 Oracle 대상 스키마·Repository·이관·Shadow
│   ├── oracle_*.py, runtime_storage.py # B3~B5 서비스의 Oracle 실행 계층·저장소 선택
│   ├── analytics_*.py, app_*.py, observation_writer.py # B8 읽기 시 집계·앱 API·계약·Mock 데이터셋
│   ├── service.py             # RSS 수집·잠금·스케줄
│   ├── api.py                 # 로컬 HTTP API
│   ├── audit.py               # 저장 데이터 감사
│   ├── instagram_*.py         # Graph API·저장·분석·토큰·검증
│   ├── naver_*.py             # DataLab 요청·서비스·검증
│   └── youtube*.py            # 영상 API·저장·서비스·검증
├── static/                    # HTML / CSS / JavaScript 화면
├── docs/app-api/              # 앱 개발자 가이드, OpenAPI(yaml·json), 데이터 사전, 오류 코드, 예시 응답
├── tests/                     # unittest 및 별도 브라우저 검증 스크립트
├── reports/
│   ├── development-a1-a3-2026-10-27/ # A1~A3 개발·검증 결과
│   └── integrated-audit-2026-10-26/
│       ├── REPORT.md          # 현황·위험·감사 결과
│       ├── ORACLE_MODEL.md    # Oracle 목표 모델 (미구현)
│       ├── TRACKING_DESIGN.md # 탐지→추적 계약 제안
│       ├── ROADMAP.md         # 선행 의존성과 인수 기준
│       └── *.json            # 비밀값 없는 감사 증거·검증 요약
├── data/                      # 로컬 DB·수집·검증 자료 (Git 제외)
├── .env                       # 실제 로컬 설정 (Git 제외)
├── .env.example               # 공개 가능한 설정 템플릿
├── .gitignore
├── run.ps1                    # Windows 실행 도우미
├── README.md
└── *_INTEGRATION.md 등        # 출처별 연동·검증 보고서
```

`data/`와 `.env`는 기존 로컬 환경에만 존재하며 clone에 포함되지 않습니다. 로그·DB·원본 수집 파일도 업로드 대상에서 제외합니다. 보고서의 로컬 증거 파일 링크 중 일부는 공개 저장소에서 열리지 않을 수 있습니다.

## 기술 스택

- Python 3.11 이상, 표준 라이브러리 `urllib`, `http.server`, `sqlite3`, `threading`, `unittest`
- SQLite와 직접 작성한 SQL; ORM 없음
- HTML / CSS / JavaScript 기반 정적 UI
- Google Trends RSS, Instagram Graph API, NAVER API HUB DataLab, YouTube Data API v3

기본 실행과 단위 테스트에 별도 Python 패키지 설치가 필요하지 않습니다. 브라우저 검증 스크립트는 별도 도구·실행 서버가 필요한 선택 검사입니다. SQLite는 명시적 버전 마이그레이션을 사용하며 Oracle 저장소·드라이버 연동은 향후 개발 항목입니다.

## 로컬 실행

SQLite를 포함한 정상 Python 설치를 사용하세요. 저장소 루트에서 실행합니다.

```powershell
# 새 환경에서만 템플릿 복사: 기존 .env는 덮어쓰지 않습니다.
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}

# 새 환경의 빈 DB에만 최초 스키마 준비
py -3.12 -B -m food_trends --migrate

# 자동 외부 수집 없이 UI 실행
powershell -ExecutionPolicy Bypass -File .\run.ps1 --no-schedulers
```

http://127.0.0.1:8000 에 접속하고 Ctrl+C로 종료합니다. 기본 DB 경로는 `data/trends.sqlite3`입니다. 스키마가 준비되지 않으면 서버는 마이그레이션을 안내하고 종료합니다. **기존 DB는 구버전 writer 종료와 백업 후 명시적으로 마이그레이션해야 합니다.** 실행 중인 구버전 서버의 DB를 동시에 업그레이드하지 마세요. 자세한 절차는 [A1~A3 개발 보고서](reports/development-a1-a3-2026-10-27/REPORT.md)를 따릅니다. `--no-schedulers`도 로컬 만료 관리를 실행하므로 읽기 전용 감사 명령이 아닙니다.

정상 Python을 직접 선택해 `python -m food_trends --no-schedulers`로 실행할 수도 있습니다. `run.ps1`은 Python Launcher가 있으면 `py -3`, 없으면 사용자 Anaconda, 그다음 PATH의 `python`을 사용합니다. 번들 Python이 SQLite를 제공하지 않는 경우 정상 Python 경로를 명시하세요.

```powershell
# RSS 및 설정에서 활성화한 출처의 스케줄러 실행
powershell -ExecutionPolicy Bypass -File .\run.ps1

# RSS 1회 수집 (외부 호출 및 로컬 저장)
python -m food_trends --collect-once

# NAVER 사용자 지정 검색어 실시간 조회 (인증 필요)
python -m food_trends --naver-keyword '두쫀쿠' --naver-days 30

# 개발용 Oracle 테스트 스키마(ORACLE_TEST_*)에서 관리 서버 실행: SQLite를 열지 않고 RSS는 Mock 응답만 수집
python -m food_trends --backend oracle-test --rss-mock-file <로컬 RSS XML>

# 위 Oracle 스키마의 보존 정리와 별칭·병합 변경 재처리 (API 호출 없음)
python -m food_trends --backend oracle-test --maintenance

# Oracle Live 준비 점검(읽기 전용) → 수집원별 Writer 이전(G-OPS 승인 후) → Live 관리 서버(승인된 수집원만, 기본 수동 실행)
python -m food_trends --backend oracle-test --execution-readiness <registry.json>
python -m food_trends --backend oracle-test --writer-transfer instagram_graph --execution-registry <registry.json>
python -m food_trends --backend oracle-test --execution-mode live --execution-registry <registry.json> --no-schedulers

# Writer 되돌리기(수집원마다): 철회(진행 중 요청이 있으면 DRAINING, 다시 실행) → 사용량 인계 → 필요 시 --recovery → 재개 판정
python -m food_trends --backend oracle-test --writer-status
python -m food_trends --backend oracle-test --writer-release youtube --execution-registry <registry.json> [--release-wait 120]
python -m food_trends --writer-handover youtube --recovery-target oracle
python -m food_trends --legacy-resume-check youtube --recovery-target oracle

# 운영 DB를 바꾸지 않는 격리 v11 사본(읽기 전용 백업·격리 표시) → 적재·인계·복구·재개 판정을 그 사본으로
python -m food_trends --isolate-database data/ops-pilot/isolated.sqlite3
python -m food_trends --target-load oracle --isolated-database data/ops-pilot/isolated.sqlite3
python -m food_trends --writer-handover youtube --recovery-target oracle --isolated-database data/ops-pilot/isolated.sqlite3

# 운영(Oracle MZ_APP): Oracle 시작 → 관리 서버 :8000 + 앱 API :8020 → 상태·비파괴 점검 → 정지 (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\ops\start-oracle.ps1
powershell -ExecutionPolicy Bypass -File scripts\ops\start-backend.ps1
powershell -ExecutionPolicy Bypass -File scripts\ops\status.ps1
powershell -ExecutionPolicy Bypass -File scripts\ops\verify.ps1
powershell -ExecutionPolicy Bypass -File scripts\ops\stop-backend.ps1
powershell -ExecutionPolicy Bypass -File scripts\ops\stop-oracle.ps1
```

`--backend oracle-test`는 관리 서버 실행, `--maintenance`, Live 점검, Writer 이전·철회·상태 조회에만 쓰며 다른 SQLite 명령과 함께 쓸 수 없습니다(`oracle-production`은 승인 전이라 연결 전에 거부). Oracle 모드는 RSS를 실제로 수집하지 않고(`--rss-mock-file`이 없으면 수집 요청 거부), YouTube·NAVER·Instagram 레거시 직접 수집 패널은 연결하지 않아 503으로 표시됩니다. 추적·계획·실행(Mock)과 앱 API `--store oracle-test`가 같은 Oracle 데이터를 씁니다. Live는 `B3_LIVE_ENABLED=true`, `B3_EXCLUSIVE_SOURCES`, 검토된 registry 승인, 자격 증명, 기존 SQLite 스케줄러 정지(`*_ENABLED=false`), Writer 이전이 모두 갖춰져야 열리며 운영 Oracle은 계속 거부됩니다. Writer 철회(`--writer-release`)는 그 수집원의 새 요청을 즉시 막고 진행 중 요청이 끝나면 남은 작업을 `WRITER_RELEASED`로 닫습니다. Oracle 기간 API 사용량은 `--writer-handover`로 기존 수집기의 호출 기록에 넣어 기존 예산 코드가 그대로 세게 하며, 기존 SQLite 수집기는 `--legacy-resume-check`가 `ready`일 때만 다시 켭니다(인계 전에는 사용량 창이 끝날 때까지 거부, 운영 DB는 `--allow-operational-database` 승인 후만). 실제 Live 소량 검증은 [요청서](reports/development-oracle-live-integration-2026-11-05/LIVE_VERIFICATION_REQUEST.md)의 별도 승인 후에만 실행합니다(선행 개발 조건은 ORACLE-WRITER-RELEASE-1에서 해결). 경로 전수 점검은 [관리 API 점검](reports/development-oracle-backend-completion-2026-11-05/ADMIN_API_INVENTORY.md)을 참고하세요.

서버는 루프백에 바인딩하며 실행 중에만 스케줄러가 동작합니다. RSS 기본 주기는 30분입니다. 기존 서버·DB를 유지하려면 별도 포트와 DB 경로를 지정하세요. `--reanalyze` 등 유지 관리 명령은 저장 결과를 변경하므로 각 보고서를 확인한 뒤 실행하세요.

## 환경변수

루트 `.env`를 자동으로 읽으며 **프로세스 환경변수가 파일보다 우선**합니다. `.env.example`은 빈 인증값과 가상 계정 ID를 제공하며 선택 API 수집을 기본 비활성화합니다. 실제 계정 ID와 비밀값은 로컬 `.env`에서만 설정하세요.

| 용도 | 변수 |
| --- | --- |
| 서버·RSS | `PORT`, `DATABASE_PATH`, `COLLECT_INTERVAL_SECONDS`, `RSS_TIMEOUT_SECONDS` |
| Instagram 연결 | `INSTAGRAM_GRAPH_API_VERSION`, `INSTAGRAM_ACCESS_TOKEN`, `INSTAGRAM_USER_ID`, `FACEBOOK_PAGE_ID` |
| Instagram 토큰 검사·교환 | `META_APP_ID`, `META_APP_SECRET` |
| Instagram 수집·보존 | `INSTAGRAM_COLLECTION_ENABLED`, `INSTAGRAM_COLLECTION_INTERVAL_MINUTES`, `INSTAGRAM_TIMEOUT_SECONDS`, `INSTAGRAM_MAX_PAGES`, `INSTAGRAM_SEARCH_SOFT_LIMIT`, `INSTAGRAM_CAPTION_RETENTION_DAYS` |
| NAVER 인증 | `NAVER_DATALAB_CLIENT_ID`, `NAVER_DATALAB_CLIENT_SECRET` |
| NAVER 수집 | `NAVER_DATALAB_ENABLED`, `NAVER_DATALAB_INTERVAL_SECONDS`, `NAVER_DATALAB_DAILY_LIMIT`, `NAVER_DATALAB_TIMEOUT_SECONDS` |
| YouTube 인증 | `YOUTUBE_API_KEY` 또는 `YOUTUBE_DATA_API_V3_KEY` (대체 변수) |
| YouTube 수집 | `YOUTUBE_COLLECTION_ENABLED`, `YOUTUBE_INTERVAL_SECONDS`, `YOUTUBE_DISCOVERY_QUERIES`, `YOUTUBE_QUERIES_PER_RUN`, `YOUTUBE_MAX_PAGES`, `YOUTUBE_DAILY_SEARCH_LIMIT`, `YOUTUBE_DAILY_VIDEO_LIMIT`, `YOUTUBE_TIMEOUT_SECONDS` |

`YOUTUBE_DISCOVERY_QUERIES`는 JSON 문자열 배열입니다. 선택 출처를 사용할 때는 인증·권한·사용 조건을 확인한 뒤 해당 `*_ENABLED` 값을 `true`로 설정합니다. API 키·토큰·쿠키·인증 JSON·인증서·실제 응답·DB는 커밋하지 마세요. `.gitignore`는 이미 추적 중인 파일이나 과거 커밋을 지우지 않으므로 이후 커밋도 별도로 검토해야 합니다.

## 데이터 출처와 해석

- Google Trends: 한국 급상승 RSS `https://trends.google.com/trending/rss?geo=KR`. 제공 뉴스 링크만 사용하며 기사 본문은 수집하지 않습니다. RSS 트래픽 표시는 정확한 전체 검색량이나 음식 유행 확정값이 아닙니다.
- Instagram: 공식 Graph API의 승인 해시태그 관측입니다. 그래프는 API에서 관측한 고유 게시물의 최초 관측 시각 기준이며 전체 Instagram 게시량이 아닙니다. 검색 예산·권한·토큰 만료를 확인해야 합니다. 캡션 TTL 구현과 별개로 장기 파생 데이터 보존 권한은 통합 감사에서 미확인으로 남았습니다.
- NAVER: 현재 코드는 NAVER API HUB의 DataLab 검색 트렌드 엔드포인트를 사용합니다. 인증은 API HUB 발급값을 사용합니다. 지수는 요청의 기간·그룹·필터에 상대적이며 서로 다른 요청의 지수를 그대로 합치거나 비교할 수 없습니다. 응답 본문·지수의 DB 저장과 캐시는 제공하지 않습니다.
- YouTube: Data API v3의 검색 및 공개 영상 상세를 사용합니다. 검색 일치가 해당 음식의 실제 언급이라는 뜻은 아닙니다. 기존 API 데이터의 로컬 TTL은 29일이며 음식 추출·통합 점수 등 파생 분석은 비활성화되어 있습니다.

이 문서는 현재 코드와 기존 감사 결과를 설명하며, 제공자의 현행 사용 조건을 새로 검증한 문서는 아닙니다. 실제 수집·재배포 전에는 해당 API의 권한·보존·표시·삭제 조건을 확인하세요. 출처별 단위와 관측 범위가 달라 수치를 합산한 통합 점수는 제공하지 않습니다. 미관측·실패를 정상 0건으로 해석해서는 안 됩니다.

## API와 검증

대표 RSS API는 `GET /api/status`, `GET /api/trends`, `GET /api/trends/{id}`, `POST /api/collect`, `GET /api/export`입니다. 내보내기에는 로컬 RSS 원본이 포함되므로 공개 업로드 대상에 넣지 마세요. 출처별 API와 관리 CLI는 아래 연동 보고서에 설명되어 있습니다.

```powershell
# 외부 접속과 운영 DB를 차단하고 합성 응답·임시 DB로 검증
py -3.12 -B tests/run_offline.py --output data/publication-tests
```

모바일 앱용 읽기 전용 API는 `py -3.12 -m food_trends.app_api --database <v11 DB>`(포트 8020, `--store oracle-test`로 개발용 Oracle 테스트 스키마 선택) 또는 가상 데이터 Mock 서버 `py -3.12 -m food_trends.app_mock`(포트 8030)로 실행합니다. 계약은 [앱 개발자 가이드](docs/app-api/README.md)와 [OpenAPI 명세](docs/app-api/openapi.yaml)를 따르며, 관리 API와 경로·프로세스가 분리되어 관리 토큰을 받지 않습니다.

| 저장소 | 스키마 | 용도 |
| --- | --- | --- |
| 운영 SQLite (`data/trends.sqlite3`) | v0 (마이그레이션 전) | 기존 수집·관리 서버. 앱 API는 최신 스키마가 아니라서 열지 않음. 마이그레이션은 승인 게이트 G-OPS-3 |
| 개발·테스트 SQLite (테스트 임시 DB, 데모 DB) | v11 | 자동화 테스트, 앱 API `--store sqlite` |
| 개발용 Oracle 테스트 스키마 (MZ_TEST, WSL2 컨테이너) | 대상 v10 | Oracle 런타임·관리 서버 `--backend oracle-test`·이관·앱 API `--store oracle-test` 검증. 테스트가 매번 초기화하는 폐기용 스키마 |
| 운영 Oracle | 없음 | 운영 전환(G-OPS-6) 승인 전. 앱 API와 런타임 모두 코드에서 거부 |

`*_browser_check.py`, `*_verify` 명령은 별도 검증이며 실행 중인 서버·실제 API·로컬 데이터에 접근할 수 있습니다. 단위 테스트와 구분해서 실행하세요. A3 이후 생성자는 스키마 버전만 확인하며 데이터 조회는 읽기 전용 연결을 사용합니다. 마이그레이션·만료 정리·대상 동기화·재분류는 명시적 쓰기 경로로 분리했습니다. 백그라운드 수집·유지관리가 실행 중이면 해당 작업은 DB를 변경할 수 있습니다.

## 향후 개발

[개발 로드맵](reports/integrated-audit-2026-10-26/ROADMAP.md)의 순서와 인수 기준을 따릅니다.

1. A1 후보 연결 보존, A2 출처 계약 메타데이터, A3 읽기 조회·마이그레이션 분리를 구현했습니다. 출처별 보존·파생 분석 권한 확인과 운영 배포 검증은 계속 필요합니다.
2. 공통 음식 개체·정확 별칭·승인·매핑 이력, 수동 음식 등록의 공통 진입 구현
3. 공통 추적 대상·쿼리 계획·예산·outbox·lease/fencing·관측 및 품질 모델 구현
4. Oracle repository와 명시적 마이그레이션·이관·대조·복구 검증(B6~ORACLE-LIVE-VERIFICATION-READY-1), **운영 전환 완료**(ORACLE-PRODUCTION-CUTOVER-1: 운영 스키마 `MZ_APP`, 실데이터 이관, 실제 소량 수집). 남은 과제: 지속 자동 수집 승인, 외부 공개(TLS·인증), DML 전용 실행 계정 분리. 실제 Live 소량 검증은 요청서의 별도 승인 후 [실행 절차서](reports/development-oracle-live-verification-ready-2026-11-06/LIVE_PILOT_RUNBOOK.md)대로, 운영 전환은 G-OPS 승인과 운영 Oracle 잠금 해제 경로 개발 후
5. 승인된 출처별 일 집계와 커버리지 표시(B8 읽기 시 집계·앱 API로 구현, 저장 집계는 설계만), 독립 사람 라벨 기반 정확도 평가, 정책이 허용하는 범위의 발굴·기간 집계 확장

통합 유행 점수의 공식·가중치는 확정하지 않았습니다. 정책상 허용이 확인되지 않은 경로의 자동 수집·저장·파생 기능은 공통 설계의 완료로 간주하지 않습니다.

## 관련 문서

- [통합 감사](reports/integrated-audit-2026-10-26/REPORT.md), [Oracle 모델](reports/integrated-audit-2026-10-26/ORACLE_MODEL.md), [탐지→추적 설계](reports/integrated-audit-2026-10-26/TRACKING_DESIGN.md), [로드맵](reports/integrated-audit-2026-10-26/ROADMAP.md)
- [A1~A3 개발·마이그레이션·검증 결과](reports/development-a1-a3-2026-10-27/REPORT.md)
- [ORACLE-RUNTIME-1 Oracle 실행 연결·동등성 검증](reports/development-oracle-runtime-1-2026-11-03/REPORT.md)
- [ORACLE-RUNTIME-2 Oracle 계획·스케줄·소유권·예산 검증](reports/development-oracle-runtime-2-2026-11-04/REPORT.md)
- [앱 데이터 API 개발자 가이드](docs/app-api/README.md), [OpenAPI 명세](docs/app-api/openapi.yaml), [데이터 사전](docs/app-api/DATA_DICTIONARY.md), [오류 코드](docs/app-api/ERRORS.md)
- [PARALLEL-B8-API 앱 데이터 API·계약](reports/development-b8-app-api-2026-11-04/REPORT.md), [B8-INTEGRATION-1 통합·Oracle 동등성 검증](reports/development-b8-integration-2026-11-05/REPORT.md)
- [ORACLE-CUTOVER-PREP-1 전환 준비·실데이터 이관·역방향 복구](reports/development-oracle-cutover-prep-2026-11-05/REPORT.md), [운영 전환 절차서](reports/development-oracle-cutover-prep-2026-11-05/CUTOVER_RUNBOOK.md)
- [ORACLE-BACKEND-COMPLETION-1 RSS 발굴·관리 서버 Oracle 연결·E2E](reports/development-oracle-backend-completion-2026-11-05/REPORT.md), [관리 API 점검](reports/development-oracle-backend-completion-2026-11-05/ADMIN_API_INVENTORY.md)
- [ORACLE-LIVE-INTEGRATION-1 Oracle Live 연결·RSS 역방향 복구](reports/development-oracle-live-integration-2026-11-05/REPORT.md), [Live 소량 검증 요청서](reports/development-oracle-live-integration-2026-11-05/LIVE_VERIFICATION_REQUEST.md)
- [ORACLE-WRITER-RELEASE-1 Writer 철회·사용량 인계](reports/development-oracle-writer-release-2026-11-05/REPORT.md)
- [ORACLE-PRODUCTION-CUTOVER-1 운영 전환](reports/development-oracle-production-cutover-2026-11-07/REPORT.md), [운영 절차서](reports/development-oracle-production-cutover-2026-11-07/PRODUCTION_RUNBOOK.md), [앱 인계](reports/development-oracle-production-cutover-2026-11-07/APP_HANDOFF.md), [최종 인수](reports/development-oracle-production-cutover-2026-11-07/FINAL_ACCEPTANCE.md)
- [ORACLE-LIVE-VERIFICATION-READY-1 실제 검증 준비](reports/development-oracle-live-verification-ready-2026-11-06/REPORT.md), [실행 절차서](reports/development-oracle-live-verification-ready-2026-11-06/LIVE_PILOT_RUNBOOK.md), [GO/NO-GO](reports/development-oracle-live-verification-ready-2026-11-06/GO_NO_GO.md), [수집원 준비도](reports/development-oracle-live-verification-ready-2026-11-06/SOURCE_READINESS.md)
- [RSS 검증](VERIFICATION.md), [분류 감사](AUDIT_REPORT.md)
- [Instagram 연동](INSTAGRAM_INTEGRATION.md), [해시태그 분석](INSTAGRAM_HASHTAG_ANALYSIS.md), [실환경 검증](INSTAGRAM_LIVE_VERIFICATION.md), [토큰 적용 검증](INSTAGRAM_TOKEN_APPLICATION.md)
- [NAVER 연동](NAVER_DATALAB_INTEGRATION.md), [실환경 검증](NAVER_LIVE_VERIFICATION.md)
- [YouTube 연동](YOUTUBE_INTEGRATION.md), [검증](YOUTUBE_VERIFICATION.md)
