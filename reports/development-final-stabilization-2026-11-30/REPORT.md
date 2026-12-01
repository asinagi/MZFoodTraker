# 최종 안정화 및 운영 검증 (2026-11-30 ~ 12-01)

기준: `main` 3a26fd8 (PR #1·#2 통합). 작업 브랜치 `chore/final-stabilization`, 날짜 결함 수정은 API 검증 세션(`mz-57`)이 `fix/purge-expired-clock`에서 작성하고 이 세션이 검토·병합했다. 실행 방법은 [RUN_GUIDE.md](../../RUN_GUIDE.md).

## 1. 날짜 결함의 근본 원인과 수정

- **원인**: `InstagramStorage.finish_run()`은 행을 그 수집 회차의 관측 시각(운영: `execution.now()`/`utcnow()`, 테스트: 고정 시계 2026-10-27)으로 기록하는데, 같은 트랜잭션 안의 `HashtagAnalysis.purge_expired()`는 보존 기준을 **실제 시계** `datetime.now()`로 계산했다. 2026-11-26(고정 시계 + 캡션 보존 30일)부터 테스트가 저장한 캡션이 저장 즉시 만료돼 오프라인 29건(실패 28·오류 1), MZ_TEST 55건(실패 53·오류 2)이 실패했다.
- **수정**(1cc3928): `purge_expired(db, now=None)` — 기준 시각과 `caption_purged_at` 기록이 같은 시계를 쓰고, 시간대 없는 시각은 거부. `finish_run`은 자기 관측 시각을 넘긴다. 기본값은 실제 시계라 유지보수 경로(`--maintenance`, `InstagramService.maintenance`, `--instagram-reanalyze`, cutover 보존)는 그대로다.
- **운영 정책 불변**: 운영에서 `finish_run`의 관측 시각은 실제 시계이므로 30일 보존은 바뀌지 않는다. 테스트 데이터를 오늘 날짜로 바꾸거나 테스트를 건너뛰지 않았다.
- **추가 테스트** `tests/test_caption_retention_clock.py`(6개, 2020년 날짜 사용 → 옛 코드는 오늘 날짜와 무관하게 실패): 30일-1초 보존, 정확히 30일 보존(엄격한 `<`), 30일+1초 삭제, `first_seen` 대체, 실제 시계 기본값, 시간대 없는 시각 거부.

## 2. 수정 파일과 커밋

| 커밋 | 내용 |
| --- | --- |
| 1cc3928 (병합 08e90bf) | `food_trends/instagram_analysis.py`, `food_trends/instagram_storage.py`, `tests/test_caption_retention_clock.py` |
| 9cdd028 | `scripts/ops/start-all.ps1`·`stop-all.ps1`·`start-frontend.ps1`·`stop-frontend.ps1`(신규), `status.ps1`, `frontend/public/live-menus.js`(출처별 수집 상태), `live.css`, `frontend/tests/live-dom.cjs`, `RUN_GUIDE.md`, `requirements.txt` |
| 5b557df | 공공데이터 제목 옆 숫자를 표시 목록 수(5)가 아니라 전체 신고 제품 수(42)로 |
| 이 보고서 커밋 | 보고서, 실행 가이드 공공데이터 상태 갱신, 최종 E2E·무결성 증거 |

## 3. 전체 테스트 (병합 후 최종 트리)

| 항목 | 명령 | 결과 |
| --- | --- | --- |
| 백엔드 전체(오프라인) | `.venv\Scripts\python.exe -B tests/run_offline.py` | **568개: 통과 379, 실패 0, 오류 0, skip 189**(Oracle 전용, 아래에서 실행), 외부 접속 시도 0 ([offline](offline/test-summary.json)) |
| Oracle MZ_TEST 전체 | 위 명령 + `data/oracle-dev/oracle-test.env` | **757개: 통과 757, 실패 0, 오류 0, skip 0** ([oracle-test](oracle-test/test-summary.json)) |
| 프론트 단위·프록시·DOM·브라우저 | `node --test frontend/tests/data-core.test.cjs`, `frontend/tests/test_server.py`, `product-dom.cjs`, `live-dom.cjs`, `product-flow.cjs` | 27 / 16 / 12 / 12 / 통과(320·390px) |

이전 기준(main 3a26fd8): 오프라인 실패 28·오류 1, MZ_TEST 실패 53·오류 2 → 모두 해소.

## 4. 실제 데이터 연동(브라우저 E2E, Chrome 390px)

`start-all.ps1`로 Oracle → 관리자 백엔드(:8000) → B8 앱 API(:8020) → 프론트엔드(:8088)를 켠 상태에서 확인 ([e2e](e2e/)).

| 기능 | 결과 |
| --- | --- |
| 음식 목록·검색 | MZ_APP 승인 음식 1개(두쫀쿠), “두쫀” 검색 1건. 데이터 모드 “DB 관측 기록” 표시 |
| 상세 관측 그래프(30일) | RSS·Instagram 관측 1일 + 미관측 29일(“—”). YouTube 정책 비활성, NAVER 저장 안 함 사유 표시 |
| 출처별 수집 상태 | 마지막 성공 수집 2026-11-07, 최근 7일 실행 0회(자동 수집 꺼짐) |
| 공공데이터 | **실제 조회 기록 표시**: 42건(음식 자체 29·파생 13), 조회 2026-12-01 05:26 UTC, 월별 8개월, 원재료 “함량 아님”, 최근 제품 5개와 품목보고번호. 관측 섹션에 섞이지 않음 |
| 제품 후보 저장 | 시안 로그인 요청 후 저장, `report_no`를 FOOD_ID와 별도로 보관 |
| 기존 검토 기록 | 기존 시안 기록·실제 음식 기록·데이터 검토함 모두 보존 |
| 관리자 화면 | http://127.0.0.1:8000 200 (조회만, 조작 없음) |
| 서버 연결 실패 | 백엔드 중지 시 “B8 서버에 연결하지 못했습니다”와 다시 시도. 예시 메뉴·가짜 수치 0 |
| 미수집 표시 | 기록 없는 음식은 “아직 조회하지 않았어요 (0건과 다름)”(Mock·jsdom 테스트로 확인) |

페이지 오류 0. 공공데이터 API `/public-supply`: 200, OpenAPI 위반 0, `AVAILABLE`, `origin=live_api`.

## 5. 운영 DB(MZ_APP) 무결성

`scripts/ops/integrity_snapshot.py`(READ ONLY 트랜잭션): [작업 전](integrity/mz_app-before.json) → [서비스 실행 후](integrity/mz_app-after-service-run.json) → [최종](integrity/mz_app-final.json)

- 52개 테이블, 18,263행, 객체 179개, 권한 `CREATE SESSION`·`CREATE TABLE` — **차이 0**(행 수·열별 해시 합·DDL 시각·권한 동일). 관리자 백엔드 실행, 공공데이터 조회(MZ_APP 읽기만), 회귀 테스트(MZ_TEST만 초기화) 모두 운영 DB를 바꾸지 않았다.
- 공공데이터 기록은 Git 제외 파일 `data/foodsafety/`에만 저장. 인증정보는 Git·보고서에 없음(기록 파일에 키·URL 없음 확인).

## 6. API별 상태 (실제 호출은 API 검증 세션이 담당, 중복 호출 없음)

| 수집원 | 상태 | 근거 |
| --- | --- | --- |
| NAVER DataLab | **정상** | 실제 호출 200 (`mz-57`, 2026-11-30). 응답은 저장하지 않음(정책) |
| YouTube | **정상** | search·videos 200, 약 101 할당량 단위. 음식 지표는 정책상 비활성 |
| Google 트렌드 RSS | **정상** | 200 |
| Instagram | **정상(장기 토큰)** | 2026-11-30 15:19 KST 장기 토큰으로 교체, 만료 2027-01-29(그 전에 갱신). 같은 날 실시간 확인: 유효·필요 권한 3개. #두쫀쿠 재수집 통과(요청 20, 반환 60, 중복 제거 43, 신규 17, 7일 고유 해시태그 검색 1/30). 이 재수집은 API 검증 세션의 임시 SQLite에 저장 — MZ_APP의 Instagram 관측은 여전히 2026-11-07까지 |
| 식품안전나라 | **정상(1개 음식 실제 수집)** | 사용자 키로 I1250 1 + C002 1회(각 42건, 품목보고번호 42/42 연결). 0건 상태 확인 2회, 잘못된 키 확인 1회(INFO-100 → 기록 안 씀) |

- 인증 실패(401·403) 시 그 수집원 계정만 `execution_blocks`에 차단되고 작업은 `BLOCKED`, 다른 수집원은 계속 동작(`test_authentication_blocks_entire_account`, `test_authentication_blocks_the_account` 통과). 자격 증명은 실행 상태에 남지 않음.
- 식품안전나라 조회 실패 시 기존 기록은 유지되고 새 기록을 쓰지 않으며, 기록이 없으면 화면은 미수집으로 보인다(API에 별도 실패 상태 없음 — sync 종료 코드 1로만 알림).
- 지속 자동 수집은 켜지 않았다(CONFIGURED_NOT_ENABLED 유지).

## 7. 실행 명령과 주소

```powershell
powershell -ExecutionPolicy Bypass -File scripts\ops\start-all.ps1   # Oracle → 백엔드 → 프론트엔드
powershell -ExecutionPolicy Bypass -File scripts\ops\status.ps1
powershell -ExecutionPolicy Bypass -File scripts\ops\stop-all.ps1    # 종료(-KeepOracle: Oracle 유지)
powershell -ExecutionPolicy Bypass -File scripts\ops\start-frontend.ps1 -Mock   # Oracle 없는 PC(가상 데이터)
```

사용자 화면 http://127.0.0.1:8088 · 관리자 화면 http://127.0.0.1:8000 · 앱 API http://127.0.0.1:8020/api/v1/health (모두 이 PC 안에서만).

## 8. 남은 미구현·보류

1. Instagram 장기 토큰 만료(2027-01-29) 전 갱신. 새 관측을 MZ_APP에 넣으려면 승인된 수동 수집(RUN_GUIDE 5절)이 필요.
2. 지속 자동 수집: 별도 승인·예산 필요(현재 꺼짐).
3. 공공데이터: 두쫀쿠 외 음식은 미수집. 갱신은 승인 후 수동 실행. 기록 파일은 Git에 없어 다른 PC에서는 재조회 필요.
4. 제품별 원재료 비교 API(계약안: `frontend/SERVICE_FLOW.md`) 미구현 — 제품 자료 화면의 JSON 파일로만 비교.
5. 로그인·계정·기기 간 검토 동기화 없음(시안, 브라우저 저장).
6. 외부 공개 배포 없음(HTTPS·인증 미결정).
