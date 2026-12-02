# 운영 안정화 점검과 발표용 데이터 (2026-12-02)

운영: Google Cloud VM `mzfoodtraker`(서울), https://34-64-236-178.sslip.io, 2026-12-01 18:41 UTC부터 운영 원본·유일한 수집기.
자료: [EVIDENCE.md](EVIDENCE.md)(발표용 실증 표), [metrics_2026-12-02.json](metrics_2026-12-02.json)(서버 지표 원본).

## 1. 남은 결함 점검

| 항목 | 결과 | 근거 |
| --- | --- | --- |
| NAVER DataLab 자동 추적 PAUSED | 결함 아님. 소유자 승인 작업으로 2026-12-01 06:58 UTC에 일시중지(사유: "화면에 쓰이지 않는 예약 호출 중단, 연동 후 재개"). NAVER 지수는 저장 금지(스키마 제약)라 예약 호출은 예산만 쓰고 남는 것이 없었음. 상세 화면 즉석 조회가 대체하며 정상(200, 30개 지점) | `tracking_events` PAUSE 1건, NAVER 작업 2건 모두 성공, 차단 0 |
| 프론트엔드 P1 통합·서버 반영 | 다른 세션(`feat/frontend-p1`)이 회귀 후 main에 병합 → 이 세션이 서버 반영 | 진행 상황은 최종 보고 참조 |
| 관리자 후보 승인 전체 흐름 | 최신 운영 백업 복구본에서 끝까지 확인: 승인(신규 음식) → 공개 API 목록에 즉시 노출, Instagram 추적 등록(인증정보 없는 복구본에서는 활성화가 BLOCKED로 안전 차단), 기존 음식 연결(별칭 병합) → 공개 검색이 연결 음식으로 해석, 거절 → REJECTED, 검수 이벤트·검수자 기록. 운영 DB의 실제 승인은 소유자 판단으로 남김 | 복구본(백업 20261202T013401Z) |
| 카테고리 기능 | 기획 문서(README, frontend/SERVICE_FLOW.md, docs/handoff)에 별도 카테고리 탐색 화면은 없음. 분류 체계는 음식 유형(요리·제품·재료·음식 개념)과 RSS 후보 분류(FOOD/REVIEW/NON_FOOD)이며 둘 다 구현됨: 유형은 화면 표시, API `kind` 필터 동작(현재 승인 음식 5개 모두 PRODUCT) | 공개 검수 `category filter` 4종 PASS |
| Oracle 전체 회귀 | main 코드 기준 다른 세션 회귀(799/0F/0E) + 이 세션 829개(절전으로 1건 DB 연결 오류 → 해당 모듈 단독 12/12 통과) | 최종 보고 참조 |
| 공개 주소 검수 스크립트 | `deploy/vm/check_public.py` 추가: 서버 수집 상태를 관리자 API에서 읽어 NAVER 즉석 조회 기대값을 정함. 운영 서버 34/34 | 2026-12-02 실행 |
| 최신 백업 무결성 | 전환 후 백업(20261202T013401Z)은 체크섬은 맞았지만, 덤프와 스냅샷을 다른 시점에 떠 수집 중 생긴 운영 기록 2개 테이블(PLANNER_COMMANDS, RUNTIME_PARTICIPANTS)이 달랐음 → `backup.sh`가 덤프와 스냅샷을 같은 SCN으로 만들도록 수정(`integrity_snapshot.py --as-of-scn`). 수정 후 백업(20261202T022251Z, SCN 2297032)을 PC에 복구한 결과 52개 테이블 69,830행 완전 일치 | 복구 훈련 2회 |

## 2. 일일 운영 지표

- 서버 `deploy/vm/metrics.sh`가 매일 23:55 KST에 `/srv/mzfoodtraker/metrics/metrics_<날짜>.json`을 남깁니다(DB는 읽기만, 운영 영향 없음). 수동 실행도 가능합니다.
- 기존에 기록되던 것은 그대로 씁니다: 요청(`execution_calls`, `rss_runs`), 작업 결과(`execution_jobs`), 원천·채택 레코드(`execution_runs`, `ingest_runs`), 품질 규칙(`quality_results`), 중복 제거(`run_items` 대비 `source_items` 최초 수집), 후보·검수(`food_candidates`, `food_events`), 연결·별칭(`food_mentions`, `food_aliases`), 음식별 관측(`metric_observations`), 보존 정리(`retention.jsonl`).
- 기록되지 않던 것만 보완했습니다: 일일 원장(NAVER 즉석 조회·식품안전나라·NAVER 후보 검색은 "오늘 횟수"만 남으므로 하루가 끝나기 직전에 저장), 테이블별 행 수·저장공간, 서버 디스크·메모리·부하·컨테이너 자원.
- 정책은 그대로입니다: NAVER 응답은 저장하지 않으므로 횟수만 남고, Instagram 캡션 30일 보관 등 보존 정리는 매시간 그대로 실행됩니다.

## 3. 발표 자료 추출

```bash
# 서버(SSH는 IAP): 오늘 지표를 지금 만들기
cd /srv/mzfoodtraker/repo && deploy/vm/metrics.sh
# PC로 받기 (gcloud compute scp --tunnel-through-iap mzfoodtraker:/srv/mzfoodtraker/metrics/metrics_<날짜>.json .)
python deploy/vm/metrics_report.py metrics_<날짜>.json --since 2026-12-01 --output EVIDENCE.md
```

`EVIDENCE.md`의 숫자는 세 가지로만 표기합니다: **[실측·원천]** 제공자가 돌려준 레코드·보낸 요청, **[실측·DB]** 파이프라인이 저장한 내부 행, **[계산]** 실측값의 산술. 추정치는 없습니다. 원천 레코드 수(반복 수집으로 같은 게시물이 다시 돌아온 횟수 포함)와 DB 행 수(신규 고유 항목, 관측 행)는 별도 열로 구분합니다.
