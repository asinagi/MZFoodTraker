# 발견 수집원 확장 및 최종 품질 개선 (2026-12-02)

작업 브랜치 `feat/discovery-sources-quality` (worktree `D:\mz-wt-disc`, origin/main 693bbd6 기준). 운영 DB(MZ_APP)는 읽기 전용 확인만 했고, GCP 이전에 맞춰 이 PC의 자동 수집을 멈췄습니다(7장).

## 1. 실제 구현 내용

| 영역 | 내용 | 커밋 |
| --- | --- | --- |
| MZ_TEST 충돌 근본 수정 | 테스트 스키마 하나에 PC 전체 공용 OS 잠금(`tests/oracle_support.py`). 초기화(`reset_target_schema`) 전에 반드시 잠금을 잡고, 다른 프로세스가 쓰는 중이면 최대 1시간 기다린 뒤 보유자(pid·폴더·명령·시작 시각)를 보여 주며 중단. 남의 스키마를 초기화하지 않음. 전체 회귀(`run_offline.py`)는 시작 시 잠금을 잡고 끝까지 유지 | c6f5412 |
| 음식명 식별과 유행 판단 분리 | Instagram 공동 해시태그 발견 v2: 식별 점수에서 증가율을 뺌. 유행 판단 `trend()`는 별도: 그 태그를 찾은 모든 음식이 직전 7일 전체를 관측했을 때만 RISING/NOT_RISING, 아니면 INSUFFICIENT_DATA(관측 안 된 기간은 0이 아님). 후보 근거에 식별·유행·관측 시작·출처를 나눠 표시 | cfd6812 |
| 식품안전나라 발견 | 하루 1회 증분 조회(I1250 `CHNG_DT`, 약 3쪽, 기존 일일 50회 예산 공유). 허가일 7일 이내 신규 신고만, 제조사명·용량·포장어를 뺀 음식명, 제조사 3곳 이상이 쓴 이름만 관리자 목록에 표시. 후보를 자동으로 만들지 않음(신고 ≠ 유행). 다른 출처의 후보에는 신고 건수를 근거로 붙이되 게시물 수와 합산하지 않음 | cfd6812 |
| NAVER 뉴스·블로그 | 관리자 후보 화면의 "NAVER 뉴스·블로그 확인" 버튼: 누를 때만 뉴스 1회·블로그 1회 조회, NAVER가 준 총건수와 앞 3건(제목·링크·날짜)을 그대로 보여 주고 버림. 저장은 날짜·호출 수뿐(일 100회 한도). 본문에서 음식명을 뽑아 저장하지 않음(4장) | faf8a66 |
| Mock 응답 | Mock 서버에 YouTube 영상·NAVER 관심도 가상 응답(계약과 같은 모양, `provider.origin: "mock"`, 제목 `[MOCK]`, 조회수 null 포함). 실제 응답은 `origin: "live_api"`. 예시 3개·OpenAPI 갱신 | faf8a66 |
| RSS 재시작 중복 방지 | 백엔드 재시작 직후 RSS를 바로 다시 받지 않고 남은 주기만큼 기다림 | faf8a66 |
| 관리자 승인 → 추적 | 검토 양식에 "승인 후 Instagram 추적 시작" 선택. 승인(신규 음식·변형) 후 추적 대상 등록·활성화를 각각 기록. 자동 승인 없음, 거절 후보 재등록 없음(기존 동작) | 00751d0 |
| 운영 문서·스크립트 | RUN_GUIDE: 자동 수집, 유료 전환 시 중지 절차, 클라우드 이전 순서, MZ_TEST 잠금. `start-backend.ps1 -Collect`가 `data\ops-prod\run\collection-moved-to-cloud`가 있으면 거부(exit 3) | bcc4e4a, fd6aa5c |
| 관리자 화면 브라우저 검사 | `tests/admin_discovery_browser_check.py` (SQLite 대역·가짜 NAVER, 외부 호출 없음) | fe9567a |

시계열·순위(B8)는 기존 동작을 확인만 했습니다: 기간 값은 모든 날이 관측·완전해야 하고, 증감은 두 기간 모두 COMPLETE일 때만 계산하며 그 외에는 `CURRENT_PERIOD_INSUFFICIENT`/`PREVIOUS_PERIOD_INSUFFICIENT`/`COVERAGE_LIMITED`로 표시합니다(`food_trends/analytics_service.py` `change()`). 7일 순위와 전주 비교 조건은 따로 계산됩니다.

## 2. 검증 결과

| 검증 | 결과 |
| --- | --- |
| 전체 Oracle 회귀 (MZ_TEST, 잠금 보유 상태로 처음부터 끝까지 1회) | **799개 / 실패 0 / 오류 0 / 건너뜀 0**, 외부 호출 0, 운영 DB 차단 (`oracle-test/test-summary.json`) |
| 전체 오프라인 회귀 (Oracle 없이) | **601개 / 실패 0 / 오류 0**, 건너뜀 198(Oracle 전용, 위 799개에 포함 = 601+198), 외부 호출 0 (`offline/test-summary.json`) |
| 프론트엔드 | data-core 33/33, test_server 17/17, product-dom 12, live-dom 12, B8 Mock 검사 통과, 실제 Chrome 320·390px 흐름 통과 |
| API 계약 | `app_contract --check` 최신(stale 없음) |
| 관리자 화면(브라우저) | 8개 검사 모두 통과: NAVER 확인 = 요청 2회·결과 그대로·저장 없음(기록은 날짜·횟수), 링크 `noopener noreferrer`, 식품안전나라 목록 "유행 지표가 아닙니다" 표시, "후보로 등록" → 후보만 생기고 음식은 0개, 추적 선택지 표시, 페이지 오류·외부 요청 없음 (`e2e/`) |
| 새 수집원 실제 응답 (작업 중 1회씩) | NAVER 뉴스 HTTP 200 총 21,976건 · 블로그 HTTP 200 총 899,683건(기존 키로 인증됨). 식품안전나라 `CHNG_DT` 하루치 2,539행(기존 제품 변경 포함 → 허가일로 신규만 거름) |
| 운영 DB 무결성 (MZ_APP, 읽기 전용) | 작업 전 52표·49,544행 → 수집기 정지 후 49,500행. 차이는 PLANNER_COMMANDS(1시간 정리 −44)와 RUNTIME_PARTICIPANTS(정지 시 등록 해제)뿐 (`integrity/`) |
| 운영 DB 용량 | 전체 215MB. 예약 명령 111행 유지(시간당 41~60건 정리). 예약 명령 LOB 136MB는 수정 전 증가분으로, 공간은 재사용되며 더 늘지 않음. Oracle 컨테이너 메모리 594MB, 디스크 7% |
| 보안 | `origin/main..HEAD` 추가 줄에서 키·토큰·비밀번호·이메일 패턴 0건. 커밋 파일에 `.env`·토큰·운영 데이터 없음. 매 커밋 직전 staged 목록 확인, `git add .` 미사용 |

## 3. 운영에서 하지 않은 확인 (이유)

- 운영 화면에서 NAVER 확인 버튼·식품안전나라 발견을 실제로 누르는 확인은 하지 않았습니다. GCP 이전 담당 세션이 최종 내보내기를 시작한 뒤에는 클라우드가 기준 DB이므로, 이 PC에서 추가 호출·기록을 하지 않기로 했습니다. 화면 동작은 2장의 브라우저 검사로, 실제 응답 모양은 작업 중 1회 실제 호출로 확인했습니다.
- 식품안전나라 발견의 첫 실제 목록은 클라우드 수집기의 첫 일일 갱신 뒤 관리자 화면 "추적 실행 관리"에서 확인합니다(목록은 메모리에만 있고 재시작하면 다음 날 다시 만듦).

## 4. 정책상 제한

- **NAVER 검색 API**: API HUB 약관 7.3③은 검색 결과의 무단 저장(캐시 포함)·가공·재배포를, 검색 서비스 약관 2.1은 결과 변경을 금지합니다. 그래서 뉴스·블로그 본문에서 음식명을 뽑아 쌓는 발견 수집원으로 쓰지 않고, 관리자가 후보를 검토할 때 누르는 독립 확인으로만 씁니다(결과를 그대로 보여 주고 저장하지 않음). NAVER API HUB는 현재 "한시적 무료"(월 검색 77.5만·데이터랩 5만 회)이므로 유료 전환 공지 시 RUN_GUIDE §5 절차로 즉시 끕니다.
- **식품안전나라**: 신규 품목제조보고는 판매량·인기 지표가 아니므로 유행 판단·순위·후보 자동 생성에 쓰지 않습니다.
- **YouTube**: 영상별 표시만, 합산·점수화 없음, 통계 30일 보존 한도(기존).
- 서로 다른 단위(게시물 수·검색 결과 수·신고 건수·상대 관심도)는 합산하지 않고 출처별 근거로만 나란히 둡니다.
- 테스트 스키마를 세션마다 따로 두려면 DBA 권한으로 사용자를 만들어야 해서, 이번에는 PC 공용 잠금으로 충돌을 막았습니다.

## 5. 사용자 추가 조치

1. GCP 이전은 배포 담당 세션이 진행합니다(내보내기 → 가져오기 검증 → 클라우드 수집기 시작). 클라우드 설정에 `NAVER_SEARCH_LEDGER`, `NAVER_SEARCH_DAILY_LIMIT=100`, `FOODSAFETY_LEDGER`, `FOODSAFETY_DAILY_LIMIT=50`이 들어가는지 확인하세요.
2. 이 PC에서는 `start-all.ps1 -Collect`를 쓰지 마세요(표시 파일 때문에 거부됨). 조회만 필요하면 `start-all.ps1`(옵션 없이).
3. 클라우드에서 첫 하루가 지나면 관리자 화면에서 식품안전나라 목록과 새 후보(근거: 식별·유행·출처)를 보고 직접 승인·거절하세요. 승인 때 "승인 후 Instagram 추적 시작"을 고르면 바로 추적됩니다(신규 고유 해시태그 7일 28개 한도).
4. (선택) 예약 명령 LOB 136MB를 줄이려면 DBA가 `ALTER TABLE planner_commands MODIFY LOB (result_json) (SHRINK SPACE)`를 실행할 수 있습니다. 필수는 아닙니다.

## 6. 남은 제약

- 식품안전나라 목록은 서버 메모리에만 있어 재시작하면 사라지고 다음 일일 갱신 때 다시 만들어집니다.
- 발견 v2의 유행 판단은 추적 시작 후 2주가 지나야 RISING/NOT_RISING이 나옵니다(그 전에는 INSUFFICIENT_DATA).
- 세션별 테스트 스키마는 DBA 작업이 필요해 하지 않았습니다.

## 7. 클라우드 이전 협조

- 2026-12-01 18:22 UTC 관리자 API로 자동 수집 일시 중지 → 진행 중 작업 없음 확인(작업 76개 모두 종료 상태) → 18:23 UTC `stop-backend.ps1`. 남은 수집 프로세스 없음. 자동 시작 항목(작업 스케줄러·시작 프로그램·Run 레지스트리) 없음.
- `data\ops-prod\run\collection-moved-to-cloud` 생성(커밋 안 됨). 이후 이 PC에서 `-Collect` 시작은 거부됩니다.
- 배포 담당 세션(mz-68)에 정지 시각과 main SHA를 전달했습니다. 배포 자체는 그 세션의 업무입니다.

## 8. 커밋 SHA

origin/main 693bbd6 위에 다음 순서로 쌓았고, main에는 fast-forward로 반영합니다(별도 병합 커밋 없음).

- `c6f5412` test: one machine-wide lock on the disposable Oracle test schema
- `cfd6812` feat: discovery separates 'is it a dish' from 'is it trending'; 식품안전나라 new-report names as an independent signal
- `faf8a66` feat: NAVER news/blog as an admin-only candidate check; mock YouTube/NAVER answers; no RSS fetch on restart
- `00751d0` feat: admin review can start Instagram tracking right after approving a candidate (two recorded decisions, one form)
- `bcc4e4a` docs: run guide covers automatic collection, the paid-switch stop, the cloud cutover order and the MZ_TEST lock
- `fd6aa5c` ops: start-backend -Collect refuses once collection has moved to the cloud server (marker in data/ops-prod/run)
- `fe9567a` test: browser check of the admin NAVER candidate check, the 식품안전나라 report list and the approve+track option (stand-in, fake NAVER)
- 이 보고서 커밋 (main의 최종 SHA = 이 커밋. 원격 push 후 배포 담당 세션에 전달)
