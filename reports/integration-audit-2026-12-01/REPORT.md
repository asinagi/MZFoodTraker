# 통합 감사·회귀 검증·프론트엔드 인계 준비 (2026-12-01)

작업 브랜치 `docs/frontend-handoff` (기준 `origin/main` `a2c3eb8`), 별도 worktree `D:\mz-wt-handoff`에서 작업했다. 공유 작업 트리 `D:\mz 제조기`의 index와 파일은 건드리지 않았다.

**결론**
- 원격 브랜치 13개는 모두 `main`에 이미 포함되어 있어 병합 커밋이 필요 없다.
- 백엔드 회귀(오프라인 570개)와 앱 API 계약 HTTP 검증(37개)은 모두 통과했다. 운영 서버 비파괴 점검도 실패 0이다.
- 프론트엔드에서 P0 두 건을 찾아 최소 범위로 고쳤다. Mock 환경에서 상세 화면이 깨지던 문제와, 실제 데이터 흐름에서 가상 데이터가 열리던 문제다.
- 인계 문서 4개와 `frontend/README.md`를 작성했다.

## 1. 브랜치 통합 상태

조사 명령: `git fetch --all --prune`, 브랜치마다 `git rev-list --left-right --count origin/main...<branch>`, `git merge-base --is-ancestor <branch> origin/main`. 열린 PR은 확인하지 못했다(이 PC에 `gh` CLI 없음). 2026-12-01 GitHub 확인 기록에서는 열린 PR이 0개였다.

### 원격 브랜치 (origin, 13개)

| 브랜치 | HEAD | 최종 커밋일 | main 대비 behind/ahead | main 포함 | 처리 |
| --- | --- | --- | --- | --- | --- |
| `main` | `a2c3eb8` | 2026-12-01 | 0/0 | — | 기준 |
| `docs/project-development-audit` | `3194f58` | 2026-11-13 | 19/0 | 예 | 정리 가능 |
| `feat/b8-app-api` | `10e0d54` | 2026-11-05 | 52/0 | 예 | **유지 권장** (앱 개발자 안내 문서가 가리킴) |
| `feat/mobile-frontend` | `46b0e79` | 2026-11-23 | 18/0 | 예 | 정리 가능 (frontend/는 main에 있음) |
| `feat/oracle-backend-completion` | `2ff5b7a` | 2026-11-05 | 40/0 | 예 | 정리 가능 |
| `feat/oracle-cutover-prep` | `9f3bdb6` | 2026-11-05 | 46/0 | 예 | 정리 가능 |
| `feat/oracle-live-integration` | `1b848f9` | 2026-11-05 | 34/0 | 예 | 정리 가능 |
| `feat/oracle-live-verification-ready` | `88b2eaf` | 2026-11-07 | 25/0 | 예 | 정리 가능 |
| `feat/oracle-production-cutover` | `363ea0f` | 2026-11-08 | 20/0 | 예 | 정리 가능 |
| `feat/oracle-writer-release` | `98a2e24` | 2026-11-06 | 31/0 | 예 | 정리 가능 |
| `feature/foodsafety` | `f3c4c79` | 2026-11-23 | 18/0 | 예 | 정리 가능 |
| `fix/api-credential-verification` | `ba68b82` | 2026-11-30 | 13/0 | 예 | 정리 가능 |
| `fix/purge-expired-clock` | `1cc3928` | 2026-12-01 | 8/0 | 예 | 정리 가능 (worktree `D:\mz-wt-api-cred`가 체크아웃 중) |

모든 원격 브랜치의 HEAD가 `origin/main`의 조상이다(`merge-base --is-ancestor` 성공, ahead 0). **누락된 커밋·파일·기능은 없다.** 그래서 병합·충돌 해결을 하지 않았다. "정리 가능"은 권고일 뿐이며, 원격 브랜치는 삭제하지 않았다(소유자 결정).

### 로컬 전용 브랜치·작업 중인 브랜치

| 브랜치 | HEAD | main 대비 behind/ahead | 내용 | 처리 |
| --- | --- | --- | --- | --- |
| `main`(로컬), `feat/auto-collection-discovery` | `4a72d27` / `1de16ea` | 0/2, 0/3 | 승인된 자동 수집 켜기, 경로 따옴표 수정, Instagram 동시 해시태그 기반 신규 음식 발견 | **다른 세션이 진행 중**. 그 세션이 전체 회귀 후 푸시하기로 함. 건드리지 않음 |
| `deploy/oci` | `d9967ae` | 0/2 | 자동 수집 켜기(`1bafd16`, 위와 같은 커밋) + Railway 배포 | 보류. 신규 배포는 승인 필요 |
| `deploy/railway` | `36deed8` | 1/3 | Railway 배포 파일. `a2c3eb8`에서 "검토되지 않음"으로 main에서 되돌림 | 보류. 소유자 검토·승인 전 병합 금지 |
| `backup/main-before-pr1-pr2-20261130`, `chore/final-stabilization`, `feat/trending-and-manual-round`, `integrate/pr1-pr2-public-data` | — | ahead 0 | main에 포함됨 | 로컬 정리 가능 |
| `docs/frontend-handoff` | 이 작업 | — | 이번 산출물 | 원격 브랜치로 푸시. 병합은 아래 8절 |

### 작업 트리 (조사 시점)

- `D:\mz 제조기` (main): untracked 파일 `.dockerignore`, `Dockerfile`, `deploy/`, `railway.toml`, `tests/test_railway_deploy.py`, `reports/development-auto-collection-2026-12-01/` — 다른 세션의 Railway·자동 수집 작업물이다. staged 파일 없음. **포함하지 않았다.**
- 그 밖의 worktree 5개(`mz-wt-api-cred`, `mz-wt-main20`, `mz-wt-oci`, `mz-wt-railway`, `mz-wt-handoff`)에도 미커밋 변경이 없다(이 작업 제외).
- 충돌 위험: 자동 수집 세션이 `frontend/public/live-menus.js`에 새 구역(신규 음식 발견, YouTube 영상, NAVER 실시간 조회)을 추가하는 중이다. 이번 수정은 그 세션과 합의해 헬퍼 1개와 호출부 3곳으로 최소화했다.

## 2. 백엔드 회귀 검증

| 항목 | 명령 / 환경 | 결과 |
| --- | --- | --- |
| 백엔드 전체 (오프라인, 외부 접속·운영 DB 차단) | `.venv\Scripts\python.exe -B tests/run_offline.py --output reports/integration-audit-2026-12-01/offline` · Windows 11, Python 3.12.1, `a2c3eb8` | **570개: 통과 379, 실패 0, 오류 0, skip 191**(Oracle 전용 테스트), 외부 접속 시도 0, 497초 ([요약](offline/test-summary.json), [로그](offline/tests.txt)) |
| Oracle MZ_TEST 전체 | **이번에 실행하지 않음** | `food_trends/`는 마지막 전체 통과(`dc48aeb`, 757/757) 이후 변경이 없다(`git diff dc48aeb a2c3eb8 -- food_trends` 비어 있음). 변경은 `scripts/ops/live_round.py`와 그 테스트뿐이며 `ae5a98e` 보고서에 MZ_TEST 통과 기록이 있다. 같은 시각 자동 수집 세션이 전체 회귀를 돌리고 있어 Oracle 부하를 겹치지 않았다 |
| 운영 백엔드 비파괴 점검 | `scripts\ops\verify.ps1` (`-StateChange` 없음, 15:58 KST) · 관리 서버 :8000 + 앱 API :8020 | `failures: []`. 승인 음식 5, 후보 6. MZ_APP 행 수: food_entities 5, food_aliases 5, tracking_targets 7, source_items 861, food_mentions 256, metric_observations 926 등. 앱 API 응답은 OpenAPI v1로 검증 |

검사 범위: 위 오프라인 스위트가 Google Trends RSS 수집·후보 탐지, Instagram·NAVER·YouTube 연동(가짜 전송), 식품안전나라, 정제·중복 제거, 음식 개체·별칭 정규화, 후보 승인·추적 등록, 수집 작업 상태·예산·오류 처리, `/api/v1` 계약, 관리자 API를 검사한다(Oracle 저장 경로는 MZ_TEST 스위트).

## 3. 앱 API 데이터 무결성 (HTTP)

`python -B reports/integration-audit-2026-12-01/http_checks.py --mock http://127.0.0.1:8030 --real http://127.0.0.1:8020` — Mock 서버(`python -m food_trends.app_mock`)와 운영 앱 API(**GET만**, POST 1건은 Mock에만 보내 405를 확인).

**37개 중 37 통과** ([결과](http-checks.json), [스크립트](http_checks.py)).

| 규칙 | 확인 내용 |
| --- | --- |
| `null` ≠ `0` | 관측 0은 `value:0`+`OBSERVED`, 미관측은 `value:null`+`NOT_OBSERVED`. Mock 전 음식 30일 480점, 실제 5개 음식 300점 모두 "값이 숫자 ⇔ OBSERVED" |
| 미수집 ≠ 0 | 공공데이터 미조회는 `NOT_COLLECTED`+`counts:null`. 실제: 두쫀쿠만 AVAILABLE(42건), 나머지 4개 NOT_COLLECTED |
| Mock ≠ 실제 | Mock: `data_mode=mock`, 안내문, `[MOCK]`·`FOOD_MOCK_`. 실제: `database`/`live_api`, 안내문 null, Mock 음식 없음 |
| NAVER | `NOT_STORED`, 포인트 없음, 순위 요청 422. 검색량(volume)으로 표현하는 필드 없음 |
| 출처 합산 금지 | 순위 `source` 필수(없으면 400), `basis.scope=SINGLE_SOURCE`, YouTube·NAVER 순위 422 |
| YouTube 제외 | `POLICY_BLOCKED`, 포인트 없음 |
| `food_id` ≠ 품목보고번호 | `report_no`가 `FOOD_` 형식이 아님 |
| 신고 건수 ≠ 판매량 | 공급 응답에 판매·생산·물량 필드 없음. "판매량·생산량이 아님" 문구는 화면이 표시함(프론트 테스트로 확인). API `notes`에는 이 문구가 없다는 점을 확인했다 |
| 병합·별칭 | 병합 ID → 대상 음식 + `redirect`, 별칭 검색 → 대표 음식, 병합 ID는 목록에 없음 |
| 엄격한 입력·읽기 전용 | 모르는 파라미터 400, 깨진 커서 400, 101자 검색 400, 없는 음식 404, 관리 토큰 헤더 거부, POST 405 |
| 페이지네이션 | `limit=3` 커서 순회로 8개 음식을 중복 없이 모두 받음 |

실제 데이터의 Instagram 7일 순위는 항목 0개다(`excluded.not_observed=5`). 7일 연속 관측이 없어서이며, 0으로 순위를 매기지 않는다.

## 4. 프론트엔드 검증

| 구분 | 명령 | 결과 |
| --- | --- | --- |
| 단위 | `node --test frontend/tests/data-core.test.cjs` | 31/31 (수정 전 30 + `serverToday` 1) |
| 프록시 | `python -B frontend/tests/test_server.py` | 17/17 |
| DOM (jsdom 31.0.1) | `product-dom.cjs`, `live-dom.cjs` | 각 12검사 통과. `live-dom`에 end_date·관측 패널 출처 회귀 검사 추가 |
| 브라우저 (Chrome) | `product-flow.cjs` | 통과 (320·390px, 페이지 오류 0) |
| 실제 브라우저 Mock | `browser_check.cjs mock` (Chrome 158, Playwright 1.63) | **52/53**. 실패 1 = FE-P1-01 |
| 실제 브라우저 실제 데이터 | `browser_check.cjs real` (읽기 전용 :8020) | **43/44**. 실패 1 = FE-P1-01 |

브라우저 점검 항목: 360·375·390·430·768·1280px에서 첫 방문·홈·상세·검색·검토·로그인 화면과 가로 넘침을 본다. 그 밖에 새로고침 복원, 7/30/90일 전환, 여러 음식 연속 조회, 뒤로 가기, 검색 결과 없음, 100자 초과, 없는 ID, 키보드 탐색, 기본 접근성, 검토 저장→수정→새로고침 복원을 점검했다. Mock에서는 API 장애→복구, 503, 3초 지연, 무응답(10초 타임아웃), 빈 목록, 페이지네이션, 60자 이름, 빠른 음식 전환도 시험했다. 장애·지연은 브라우저 안에서 요청을 가로채 만들었으며 서버는 바꾸지 않았다. 결과·캡처는 [browser/](browser/)에 있다.

처음 실행한 스크립트에는 결함이 있었다. 장애 시나리오가 첫 페이지 로드 뒤에 요청 가로채기를 걸어 실제로는 아무것도 시험하지 못했다. 이를 고친 뒤의 결과가 위 수치다.

### 발견해서 고친 P0 (최소 수정)

| ID | 문제 | 수정 파일 |
| --- | --- | --- |
| FE-P0-01 | Mock 환경에서 상세 "출처별 관측 기록"이 항상 `400 INVALID_PARAMETER`였다. `end_date`를 기기 날짜로 보내는데 Mock 시계는 2026-11-03 고정이기 때문이다. 수정 전 브라우저 점검에서 7개 폭 모두 실패했다([로그](browser/before-fix/browser-mock-before-fix.txt)) | `data-core.js` `serverToday(meta)` 추가. `live-menus.js` 호출부 3곳 |
| FE-P0-02 | 실제 데이터 상세에서 "이 메뉴의 관측 기록 보기"를 누르면 저장소의 Mock 예시 파일(`[MOCK] 약과`)이 열렸다 | `mobile-app.js` 2줄, `integration.js` 1줄 |

P1·P2 목록과 재현 절차는 [docs/handoff/FRONTEND_AUDIT.md](../../docs/handoff/FRONTEND_AUDIT.md)와 [FRONTEND_TASKS.md](../../docs/handoff/FRONTEND_TASKS.md)에 있다. 가장 중요한 P1은 FE-P1-01이다. 미리보기 주소(`?session=member` 등)를 열면 저장한 검토 기록이 시안 기록으로 바뀐다.

## 5. 운영 DB·수집 설정·비밀정보

- 이 작업이 운영 서버에 보낸 요청은 앱 API(:8020) GET과 `verify.ps1`(읽기 전용, `-StateChange` 없음)뿐이다. 외부 API 실호출, MZ_APP 쓰기, 백엔드·Oracle 재시작, 배포는 하지 않았다.
- **수집 설정 변화**: 작업 도중 다른 세션이 소유자 승인을 받아 MZ_APP 대상 자동 수집을 켰다(RSS 30분, Instagram 1시간, 음식 5개; 관리 서버 `start-backend.ps1 -Collect`). 이 작업이 바꾼 것이 아니다. 따라서 MZ_APP 행 수는 위 15:58 스냅숏 이후 수집으로 늘어난다.
- 비밀정보: 커밋 파일은 문서·테스트·프론트엔드 JS·검증 결과다. `.env`, 토큰, 접속 정보는 포함하지 않았다. 검증 결과의 `food_id`는 식별자일 뿐 비밀이 아니다. 테스트 로그에서 secret 관련 문자열은 테스트 이름 2줄뿐이다.

## 6. 인계 산출물

| 파일 | 내용 |
| --- | --- |
| [docs/handoff/FRONTEND_HANDOFF.md](../../docs/handoff/FRONTEND_HANDOFF.md) | 저장소·구조·스택·Windows/macOS 실행·Mock/실제 연결·검증 명령·API 요약·미지원 기능·표시 규칙·문제 해결 |
| [docs/handoff/FRONTEND_AUDIT.md](../../docs/handoff/FRONTEND_AUDIT.md) | 화면별 구현 현황(완료/부분/시안/미구현), 발견 문제 P0~P2와 재현 |
| [docs/handoff/FRONTEND_TASKS.md](../../docs/handoff/FRONTEND_TASKS.md) | 작업 ID별 대상·문제·목표·요구사항·API 의존성·난이도·우선순위·검증·완료 조건 |
| [docs/handoff/TEAM_WORKFLOW.md](../../docs/handoff/TEAM_WORKFLOW.md) | 역할·작업 경계·브랜치·PR·병합 전 검증·API 변경 요청·동시 수정·비밀정보 |
| [frontend/README.md](../../frontend/README.md) | 실행(Mock 기본)·화면별 데이터·검증 명령 최신화 |

인계 검증: 문서에 적은 Mock 실행 명령(`python -m food_trends.app_mock`, `frontend/serve.py --api-port 8030`)으로 띄운 화면이 위 브라우저 점검 대상이었다. 운영 DB 정보나 토큰 없이 동작한다. 새 clone에서 처음부터 실행해 보는 검증은 하지 않았다(같은 커밋의 worktree에서 실행).

## 7. 백엔드 담당이 할 일

1. `docs/frontend-handoff`를 `main`에 병합한다. 자동 수집 세션이 자기 커밋을 푸시한 뒤 병합하기로 했다.
2. 팀원을 GitHub 저장소 협업자로 초대하고 `main` 브랜치 보호(PR 필수)를 검토한다.
3. `deploy/railway`·`deploy/oci`의 배포 여부를 결정한다(현재 보류).
4. 앱 API 개선 후보를 검토한다: 제품별 원재료 API(`public-supply/products`), public-supply `notes`에 "신고 건수는 판매량이 아님" 명시, 다른 음식의 식품안전나라 조회(외부 호출 승인).
5. 정리 가능한 원격 브랜치를 삭제할지 결정한다(`feat/b8-app-api`는 유지 권장).
6. 자동 수집이 켜진 뒤 Oracle MZ_TEST 전체 회귀 결과를 확인한다(자동 수집 세션 담당).

## 8. Git 반영

- 브랜치 `docs/frontend-handoff`에 커밋해 `origin`에 푸시했다(커밋 SHA는 푸시 결과 참조). `main`에는 직접 푸시하지 않았다. 자동 수집 세션이 로컬 `main`에 푸시 전 커밋 2~3개를 갖고 있고, 그 세션이 전체 회귀 후 이 브랜치를 병합하기로 했다.
- 병합 전 `origin/main`: `a2c3eb8`. **병합 후 `origin/main`: `7de3297`**. 자동 수집 세션이 자기 작업과 함께 푸시했고, 이 작업의 커밋 `d0c0356`(인계·P0 수정), `6ce703c`(YouTube·NAVER 계약 반영), `a259b1a`(FE-P1-11 해결 표시)가 모두 포함됐다.
- `7de3297`에서 다시 확인한 프론트엔드 테스트: `data-core.test.cjs` 33/33, `test_server.py` 17/17, `live-dom.cjs`·`product-dom.cjs` 각 12검사, `product-flow.cjs`(Chrome) 통과. 백엔드 전체 회귀는 자동 수집 세션이 같은 트리에서 실행했다. 그 세션 보고 기준으로 오프라인 590개는 실패·오류 0이다. MZ_TEST 787개에서는 오류 18이 났는데, 다른 세션의 동시 MZ_TEST 실행 때문이며 해당 3개 모듈(73개)은 단독 실행에서 통과했다. 이 수치는 그 세션이 보고한 것이고 이 작업에서 다시 실행하지 않았다.

## 9. 후속 (같은 날)

- 자동 수집 세션이 `docs/frontend-handoff`(`d0c0356`)를 자기 브랜치에 병합했다(병합 커밋 `fa3a57c`). `serverToday` 수정은 유지됐고, FE-P1-02(`/metrics`의 `end_date`)도 그 세션이 고쳤다.
- 그 세션은 이어서 `3da8800`까지 다음을 추가했다:
  - 앱 API `GET /api/v1/foods/{id}/videos`(YouTube 최근 영상, 영상별 값)
  - `GET /api/v1/foods/{id}/search-interest`(NAVER 실시간 조회, 버튼을 눌렀을 때만)
  - 상세 화면의 두 구역
  - 공공데이터 "1,000건 이상" 표시
- 인계 문서는 브랜치 `docs/handoff-api-update`(기준 `3da8800`)에서 새 계약에 맞춰 갱신했다. 그 커밋에서 프론트 테스트를 다시 돌려 통과했다(32/17/12/12). Mock 화면에서 새 구역도 확인했다([FRONTEND_AUDIT.md 4절](../../docs/handoff/FRONTEND_AUDIT.md)).
- 새로 찾은 문제:
  - FE-P1-11: NAVER 실패 사유가 모두 "데이터 저장소를 지금 읽을 수 없어요"로 표시된다.
  - Mock에 영상·NAVER 데이터가 없어, 데이터가 있는 상태를 Mock으로 개발할 수 없다. 백엔드에 Mock 데이터를 요청했다.
- `docs/app-api/README.md`의 "아직 제공하지 않는 기능" 표에는 "NAVER … 앱 API로 실시간 조회도 제공하지 않습니다"가 아직 남아 있다. 이 파일은 백엔드 영역이라 고치지 않고 백엔드 세션에 알렸다.

## 10. 후속 (2026-12-02, `bb7a731`)

- 자동 수집 세션이 Mock 서버에 가상 YouTube 영상과 NAVER 응답을 넣었다(`main` `bb7a731`). 영상은 두쫀쿠·약과만 5개이고, NAVER는 모든 음식에 가상 상승 그래프를 준다(외부 호출 없음). 실제 응답에는 `provider.origin`이 붙는다. 이제 팀원이 Mock만으로 두 구역의 "데이터가 있는 상태"를 개발할 수 있어, 인계 문서의 합성 응답 안내를 지우고 Mock 사용법으로 바꿨다.
- `bb7a731`에서 확인한 내용:
  - Mock 응답을 직접 호출해 봤다(영상 4개 음식, NAVER 7/30/90일, 잘못된 기간 400).
  - 프론트 테스트 33/17/12/12 통과.
  - Chrome 360·390px에서 영상 5개, `null` 값은 "비공개"로 표시됐다. 가로 넘침과 페이지 오류는 없었다.
- 새로 찾은 문제 FE-P1-12: 영상·NAVER 구역이 `provider.origin`을 쓰지 않는다. 그래서 Mock NAVER 머리글이 "실제 조회"라고 쓰고, 가상 표시는 맨 아래에만 있다. NAVER 30·90일 그래프의 가로 스크롤은 FE-P1-08에 포함했다.
- 수집은 GCP 서버로 옮겨 가는 중이다(배포 세션 담당). 로컬 `start-backend.ps1 -Collect`는 `data\ops-prod\run\collection-moved-to-cloud` 표시 파일 때문에 막혀 있다. 프론트엔드 개발 환경(Mock)에는 영향이 없다.
- FE-P1-12는 자동 수집 세션이 `ba566be`에서 고쳤다(머리글 Mock 배지, "실제 조회" → "조회 시각"). 이 작업에서 같은 커밋의 프론트 테스트와 Chrome 화면으로 확인했다. 남은 P1은 FE-P1-01, 03~10이다(FE-P1-02·11·12는 해결).
