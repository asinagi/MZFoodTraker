# PR #1·#2 통합과 실제 데이터 연결 (2026-11-30)

기준: `main` 3194f58 (백업 브랜치 `backup/main-before-pr1-pr2-20261130`). 통합 브랜치 `integrate/pr1-pr2-public-data`에서 검증 후 `main`에 병합.

## 1. 병합한 변경

| 순서 | 대상 | SHA | 병합 커밋 | 충돌 |
| --- | --- | --- | --- | --- |
| 1 | PR #2 `feature/foodsafety` (식품안전나라 public-supply) | f3c4c79 | 8708c08 | 없음 |
| 2 | PR #1 `feat/mobile-frontend` (모바일 프론트엔드) | 46b0e79 | ff2bab7 | 없음 |
| 3 | 통합 작업(프론트 실제 데이터 연결·공공데이터 보강) | 344377e, 1c778fb, 이 보고서 커밋 | — | — |
| 4 | API 인증정보 검증 세션 `fix/api-credential-verification` | ba68b82 | ebbefbd | 없음 |

텍스트 충돌은 없었다. 의미 충돌로 본 것과 처리:

- **미수집과 오류 혼동**: 깨진·다른 버전·다른 음식의 public-supply 기록을 `NOT_COLLECTED`(아직 조회 안 함)로 답했다 → 503 `DATA_UNAVAILABLE`(`public_supply_record_unreadable`·`_version`·`_food_mismatch`)로 구분.
- **제품 식별자 부재**: 최근 신고 제품에 품목보고번호가 없어 화면에서 후보를 저장할 때 FOOD_ID와 섞일 위험 → `recent_products[].report_no`(nullable, 이전 기록은 null) 추가. OpenAPI·예시 재생성(`--check` 최신).
- **프록시 허용 경로**: PR #1 프록시가 `/public-supply`를 막았고 B8 오류 코드(FOOD_NOT_FOUND 등)를 버렸다 → 경로 허용, B8 JSON 오류 본문만 전달(그 외 본문은 차단).
- **localStorage 유실 위험**: 홈 메뉴를 FOOD_ID로 바꾸면 기존 복원 코드가 `butter`·`cookie` 외 키를 버렸다 → 모든 기존 기록 보존(알 수 없는 항목도 그대로 다시 저장).

## 2. 수정·추가 파일 (PR 원본 대비)

- 백엔드: `food_trends/public_supply.py`, `app_api.py`, `app_contract.py`, `app_mock.py`, `tests/test_public_supply.py`, `docs/app-api/openapi.{json,yaml}`, `docs/app-api/examples/food-public-supply.json`, `docs/app-api/README.md`, `docs/FOODSAFETY.md`
- 프론트엔드: `frontend/public/live-menus.js`(신규), `live.css`(신규), `app.js`, `mobile-app.js`, `data-core.js`, `index.html`, `frontend/serve.py`, `README.md`, `SERVICE_FLOW.md`
- 테스트: `frontend/tests/live-dom.cjs`(신규), `data-core.test.cjs`, `test_server.py`, `product-flow.cjs`(Windows용 `PYTHON` 지정)
- 운영 점검: `scripts/ops/integrity_snapshot.py`(신규, READ ONLY 트랜잭션으로 스키마 무결성 스냅샷)
- API 검증 세션: `.env.example`(식품안전나라 키 자리), `tests/test_env_template.py`

## 3. 화면별 실제 데이터 연결

| 화면 | 상태 | 근거 |
| --- | --- | --- |
| 홈 메뉴 목록 | **연결** | `GET /foods?sort=-last_observed_at`. 하드코딩 메뉴 제거, 사진 없음 → 이름 카드 |
| 검색 | **연결** | `GET /foods?q=` |
| 상세 `#/menus/{FOOD_ID}` | **연결** | `/foods/{id}`(병합 ID는 대상으로 이동), `/timeline`, `/metrics`, `/public-supply` |
| 상세의 제품별 원재료 비교 | **미지원 표시** | API에 원재료 원문 없음. 계약안: `frontend/SERVICE_FLOW.md` |
| 제품 자료(파일 가져오기) | 기존 유지 | 식품안전나라 JSON 파일 |
| 내 검토 | 브라우저 저장 유지 | 기존 기록 보존 확인(테스트) |
| 로그인·가입 | 시안 | "실제 인증이 아닙니다" 표시. 비밀번호 저장·전송 없음 |
| `developer.html` | 기존 시안 그대로 | 동작 변경 없음 확인 |

데이터 의미: 미관측 null은 "—"/"미관측", 관측 0은 0. `NOT_COLLECTED`는 "0건과 다릅니다". SNS 관측 기록과 품목제조보고 신고 건수는 별도 섹션이며 합산하지 않음. 신고 건수에 "판매량·생산량이 아닙니다". 제공기관·데이터셋·조회일·데이터 모드(Mock/DB)를 목록·상세·출처 시트에 표시. 조회 실패 시 오류와 다시 시도만 보이고 예시 수치로 대체하지 않음.

## 4. Oracle MZ_APP 무결성

`scripts/ops/integrity_snapshot.py`(SET TRANSACTION READ ONLY)로 작업 전후 비교: [integrity/mz_app-before.json](integrity/mz_app-before.json) · [integrity/mz_app-after.json](integrity/mz_app-after.json)

- 52개 테이블, 18,263행, 객체 179개, 권한 `CREATE SESSION`·`CREATE TABLE` — 전후 **차이 0**(테이블별 행 수와 열별 해시 합, 객체 DDL 시각, 권한 모두 동일).
- 이번 작업은 MZ_APP에 쓰지 않았다(앱 API 읽기 전용만 사용). API 검증 세션도 MZ_APP·MZ_TEST·`data/trends.sqlite3`에 쓰지 않았다고 인계(sha256 동일).

## 5. 공공데이터 수집·저장·조회

- `.env`와 Windows 환경변수에 `FOODSAFETY_*` 키가 없다 → **실제 수집·저장 0건**, 외부 호출 0회(이 세션). `data/foodsafety/` 없음.
- 실제 서버 조회: 승인 음식 1개(두쫀쿠)의 `/public-supply` = `NOT_COLLECTED`(200, 계약 위반 0).
- `AVAILABLE` 경로는 Mock 서버(가상 기록, "[MOCK]"·"가상 데이터" 표시)와 오프라인 테스트로 검증.
- 수집 시 예상 호출 수(승인 후 실행): 음식 1개 × (대표명+별칭 이름 수 1) × (I1250 + C002) × 페이지(검색어당 최대 5,000행 ÷ 1,000) = 최소 2회, 최대 10회. 명령: `python -m food_trends.public_supply --store oracle-production --food FOOD_3007c29a43654e0fb9571c2a2c8c1c86` (결과는 파일에만 저장, MZ_APP 변경 없음).
- API 검증 세션은 공개 sample 키로 2회만 시험(C002 정상, I1250 ERROR-503 호출 제한).

## 6. 테스트

| 항목 | 명령 | 결과 |
| --- | --- | --- |
| 백엔드 전체(오프라인) | `.venv\Scripts\python.exe -B tests/run_offline.py` | 560개: 통과 342, **실패 28, 오류 1**, skip 189, 외부 접속 시도 0 ([offline](offline/test-summary.json)) |
| Oracle MZ_TEST 전체 | 위 명령 + `data/oracle-dev/oracle-test.env` | 749개: 통과 694, **실패 53, 오류 2**, skip 0 ([oracle-test](oracle-test/test-summary.json)) |
| 영향 모듈(최종 트리) | `unittest test_app_contract test_app_api test_public_supply test_foodsafety test_food_analytics test_env_template test_paths` | 72 통과 |
| OpenAPI 문서 | `python -m food_trends.app_contract --docs docs/app-api --check` | 최신 |
| 프론트 단위 | `node --test frontend/tests/data-core.test.cjs` | 27 통과 |
| 프록시 보안·경로·오류 | `python -B frontend/tests/test_server.py` | 16 통과 |
| DOM(jsdom) | `product-dom.cjs`, `live-dom.cjs` | 12/12, 12/12 |
| 브라우저(Chrome) | `product-flow.cjs` (320·390px) | 통과, 페이지 오류 0 |
| 실제 API → 프론트 E2E | Chrome 390px → `serve.py :8088` → 앱 API `:8020`(MZ_APP) | 통과. 모든 응답 OpenAPI 위반 0, 콘솔 오류 0(의도한 404 제외) ([e2e](e2e/)) |
| Mock E2E | 같은 경로, Mock 서버 `:8030` | 통과 ([e2e](e2e/)) |

**실패 원인(이번 변경과 무관, 기존 main에서도 재현)**: `food_trends/instagram_analysis.py`의 `purge_expired()`가 실제 시계를 쓰는데 테스트는 2026-10-27 고정 시계를 쓴다. 캡션 보존 30일이 지난 2026-11-26부터 픽스처 캡션이 저장 즉시 만료돼 `expired != provided` 등으로 실패한다. 모든 실패가 같은 모듈(ingestion·food_observations·shadow·target_migration·oracle_* 대응 클래스)에 있다.
- 재현: `unittest test_ingestion.IngestionTests.test_field_states_and_lifecycle_states_are_distinct` (main 3194f58 깨끗한 worktree에서도 실패).
- 확인: 해당 함수의 시계만 2026-10-27로 고정하면 오프라인 해당 모듈 88개, 실제 Oracle 해당 클래스 62개 전부 통과.
- 수정 여부: **수정하지 않음**(수집 코드의 보존 정책이라 범위 밖). 권장: `purge_expired`에 주입 시계(`clock`)를 받게 해 테스트가 고정 시계를 쓰도록 하거나, 테스트 픽스처 날짜를 상대값으로.

## 7. 남은 문제와 사용자 작업

1. Instagram 토큰 만료(2026-11-30 13:00 KST, 단기 토큰) → 장기 토큰 재발급 후 `.env` 갱신. 그 전까지 자동 수집 금지.
2. 식품안전나라 `FOODSAFETY_I1250_KEY`·`FOODSAFETY_C002_KEY`(또는 `FOODSAFETY_API_KEY`) 발급·설정 후, 위 예상 호출 수로 1회 수집 승인.
3. 위 시계 결함 수정(별도 작업).
4. 제품별 원재료 비교 API(`/public-supply/products`) 계약 합의·구현.
5. 정적 배포본에는 API 프록시가 없음 → 공개 읽기 API(HTTPS·인증) 결정 전까지 배포본은 오류 상태로 보임.
6. 로그인·계정·기기 간 검토 동기화는 실제 인증·쓰기 API가 필요(현재 시안·브라우저 저장).
