# GCP 운영 최종 감사 (§3 운영 점검 · §6 신규 발견 수치 · §8 서버 쪽 화면)

- 대상: Google Cloud VM `mzfoodtraker`(asia-northeast3-a), https://34-64-236-178.sslip.io. 2026-12-01 18:41 UTC부터 운영 원본이자 유일한 수집기.
- 기준 시각: 서버 감사 2026-12-02 16:32 UTC(12-03 01:32 KST), 상태 재수집 17:29 UTC. 이때 서버 코드는 main `02906ea`.
- 수집 방법: 모두 읽기 전용.
  - `deploy/vm/audit_gcp.sh`: 컨테이너, Oracle, 관리자 상태, 백업 정보.
  - `deploy/vm/audit_db.py`: 하나의 READ ONLY 트랜잭션. 신규 발견은 분석만 하고 제출하지 않음.
  - `deploy/vm/data_audit.py`: 다른 세션 작성, 이 세션 검토 후 서버에서 실행.
  - 관리자 화면 캡처: GET 이외 요청은 브라우저에서 차단.
- 수치 표기:
  - **[실측·원천]** 제공자 응답·요청 수
  - **[실측·DB]** 운영 DB 행
  - **[실측·서버]** 서버·컨테이너 상태
  - **[계산]** 실측값의 산술
  - 추정치는 비용 한 줄뿐이며 그렇게 표시합니다. 남아 있지 않은 값은 "기록 없음"이라고 씁니다.
- 원자료: [server-audit-20261202T163233Z/](server-audit-20261202T163233Z/), [status-20261202T172913Z.json](status-20261202T172913Z.json), [captures/](captures/)
- 비밀정보: 출력에 없음. 검사한 항목은 URL, 토큰, 비밀번호, 키 형식. Instagram 계정 ID는 화면에 표시되지 않았음.

## §3 운영 점검

| 항목 | 결과 | 근거 |
| --- | --- | --- |
| 접속 | 공개 화면과 `/admin/`이 HTTPS(Caddy, Let's Encrypt)로 응답. 관리자는 HTTP Basic + 잠금(클라이언트별 15분 5회, 전체 30회). 관리자 화면 GET 200, 페이지 오류 0 | [실측·서버] `captures/captures.json` |
| 서비스 | 컨테이너 3개 모두 재시작 0회.<br>• app: healthy, 16:31:40Z 배포로 재생성<br>• oracle: healthy, 12-02 01:25:47Z 장애 훈련 후 재기동<br>• caddy: 12-01 13:03Z부터 가동<br>app 안에서 supervisor가 관리 서버, 앱 API, 게이트웨이 3개 프로세스를 실행 | [실측·서버] `services.txt` |
| Oracle 영속성 | Oracle AI Database 26ai Free. 볼륨과 상태:<br>• `mzfoodtraker_oracle-prod` 4.656 GB, NOARCHIVELOG, FREEPDB1 READ WRITE<br>• 리허설 볼륨 `mzfoodtraker_oracle-data`(4.393 GB)는 원본 보존용으로 남김<br>• 디스크 19/96 GB(20%), 메모리 2,963/7,934 MB 사용 | [실측·서버] `oracle.txt`, `services.txt` |
| 수집기 | 모드 `live-automatic`, 출처 4개(google_trends_rss, instagram_graph, youtube, naver_datalab). running=true, paused=false.<br>마지막 점검 17:29:04Z. 루프는 60초마다 돌고, 대상은 1시간(Instagram)·6시간(YouTube) 간격 | [실측·서버] `status-20261202T172913Z.json` |
| 출처별 최근 성공 | • Instagram: 마지막 SUCCEEDED 16:01:00Z. 다음 예정 16:26–16:44Z(5개 음식)<br>• YouTube: 마지막 SUCCEEDED 13:35:45Z. 다음 예정 19:35Z<br>• Google Trends RSS: 24시간 48회 중 48회 성공, 마지막 16:13:37Z<br>• NAVER DataLab: 마지막 성공 12-01 06:45Z. 이후 소유자 결정으로 PAUSED(결함 아님, 12-02 보고서 §1). 즉석 조회는 비저장으로 정상 | [실측·DB] `db.json` tracking_targets, rss_runs_24h |
| `LIMITED`의 의미 | 승인 예산의 페이지 상한(Instagram 3쪽, YouTube 1쪽)에 닿아 끝난 작업. 받은 데이터는 저장됨.<br>`tracking_targets.last_success_at`은 상한에 닿지 않은 SUCCEEDED만 기록. 그래서 일부 대상은 값이 비어 있어도 LIMITED로 수집되고 있음 | `food_trends/execution.py` coverage 정의 |
| 호출량(24시간) | • Instagram: 호출 576회 모두 HTTP 200. 작업 SUCCEEDED 24, LIMITED 96<br>• YouTube: 호출 40회 모두 HTTP 200. 작업 SUCCEEDED 8, LIMITED 12<br>• RSS: 48회<br>• NAVER DataLab: 0회(PAUSED)<br>7일: Instagram 794, YouTube 74, NAVER 1 | [실측·원천] `db.json` calls_by_source_* |
| 누적 호출 | • Instagram: 795회 HTTP 200, 원천 레코드 6,029. 응답 상태 기록 없는 시도(UNKNOWN) 2회<br>• YouTube: 76회 HTTP 200, 3,522<br>• NAVER DataLab: 2회 HTTP 200, 2<br>• RSS: 66회 모두 성공, 항목 660, 신규 232 | [실측·원천] `data_audit.json` execution_calls, rss_runs |
| 남은 예산 | • Instagram 고유 해시태그: 7일 창(12-01 06:45Z–12-08 06:45Z)에서 5/28 사용, 23 남음. 제공자 한도 30<br>• YouTube 검색: 오늘 5/40, 35 남음<br>• NAVER: 0/100<br>예산 상태는 모두 READY_LOCAL, 차단(execution_blocks) 0 | [실측·DB] `status-*.json` budget, `db.json` |
| 인증정보 만료 | • Instagram 토큰(Graph debug_token 1회): 유효, USER 유형. 만료 2027-01-29 02:49Z, 데이터 접근 만료 2027-02-28 06:19Z. 필수 권한 3종과 앱 일치를 확인. 발표·운영 기간(약 14일) 안에는 갱신 불필요<br>• YouTube·NAVER API 키: 만료 개념 없음. 최근 정상 응답(YouTube 24시간 40회 200, NAVER DataLab 12-01 200)으로 확인<br>• 식품안전나라: 12-02 01:20Z 갱신, 승인 음식 5개 모두 성공 | [실측·원천] `db.json` instagram_token, `data_audit.json` files |
| 재시작 복구 | • 배포 재시작(12-02 16:31:40Z): DB 대기 후 서버 3개 시작. 5초 뒤 보존 정리, 32초 뒤 첫 점검. 재시작 0회<br>• DB 장애 훈련(12-02 01:25Z, Oracle 약 60초 정지): 공개 첫 화면 200 유지. `/healthz`는 503, 앱 API는 구조화된 INTERNAL_ERROR 응답(내부 문자열 미노출). Oracle 재기동 12초 뒤 `/healthz` 200, 음식 5개 정상, app 재시작 0회<br>• 그 훈련의 "복구 후 행 수" 쿼리는 스크립트 오류(CDB 루트에서 실행)로 측정하지 못함. 데이터 보존은 아래 백업 복구 일치로 확인<br>• 모든 컨테이너 `restart: unless-stopped` | [실측·서버] `status-*.json` last_maintenance, 12-02 훈련 출력 |
| 백업·복구 | • 매일 18:30 UTC `backup.sh`: 덤프와 무결성 스냅샷을 같은 SCN으로 만들고, 세트별 SHA256을 남기며 7세트 보관<br>• 체크섬 3세트 모두 OK<br>• 디스크 스냅샷: 매일 19:00 UTC, 7일 보관<br>• 복구 훈련(12-02): 52개 테이블 69,830행 완전 일치<br>• 이번 감사: 같은 백업(20261202T022251Z)을 PC 컨테이너에 두 번 복구, 가져오기 45–48초 성공. §8 캡처를 이 복구본으로 진행<br>• crontab 재설치 후 첫 예약 실행(12-02 18:30 UTC)이 정상 완료됨(아래 "반영 후 확인") | [실측·서버] `backups.txt` |
| 비용 | 무료 등급(always-free) 범위가 아니라 **무료 체험 크레딧**(₩403,070, 2027-03-02 만료)으로 운영. 유료 계정 전환 없음.<br>e2-standard-2, 100 GB pd-balanced, 고정 IP, 스냅샷 기준 14일 약 ₩56,000(**[추정]** 공개 단가 기반 계산). 예산 알림 ₩50,000.<br>실제 청구 누계는 콘솔 결제 보고서에서만 볼 수 있어 이 감사에는 **기록 없음** | 12-02 보고서, 예산 `mzfoodtraker-50k` |
| 중복 수집 방지 | • PC: `data\ops-prod\run\collection-moved-to-cloud` 표식이 있음. `start-backend.ps1 -Collect`는 종료 코드 3으로 거부<br>• 서버: supervisor가 수집기 하나만 실행. 출처별 할당 계정 4개 모두 EXCLUSIVE(`quota_accounts`) | [실측·서버/DB] |
| 보안 | • 호스트 수신 포트: 80, 443, 22, localhost 전용 포트<br>• Oracle 1521: 내부 Docker 네트워크(`internal: true`)에만 있고 호스트에 공개하지 않음. 관리 서버·앱 API 포트도 컨테이너 내부 전용<br>• 방화벽: `mz-allow-web` 80/443, SSH는 IAP 대역(35.235.240.0/20)만<br>• 비밀정보는 `/etc/mzfoodtraker`(750/640)에 있고 저장소에는 없음 | [실측·서버] `services.txt`, `gcloud compute firewall-rules list` |

### 이번 감사에서 찾은 문제

| 문제 | 영향 | 처리 |
| --- | --- | --- |
| 식품안전나라 일일 갱신이 KST 하루를 건너뜀(`food_trends/public_supply.py` `daily_refresh`). 신선도는 UTC 날짜로, 실행 기록은 KST 날짜로 판단함 | KST 00–09시에 돈 갱신은 같은 UTC 날 받은 기록을 "신선"으로 보고 아무것도 받지 않음. 그런데도 그 KST 날을 처리 완료로 기록해 다시 시도하지 않음. 서버 증거: `last_supply = {day: 2026-12-03, refreshed: [], requests: 0}`, 기록은 12-02 01:20Z. 결과적으로 이틀에 한 번 갱신됨. 공개 품목 보고 자료라 화면 오류는 없고 최신성만 늦어짐 | 수정: 다른 세션 커밋 `aed8518`. 기록의 `fetched_at`을 KST 날짜로 바꿔 실행 날짜와 비교하고 회귀 테스트를 추가함. 이 세션이 검토함. 서버 반영 결과는 아래 "반영 후 확인"에 기록 |
| Oracle 실행 상태 API의 `live_enabled`·`automatic_enabled`가 항상 false(`oracle_execution.py`) | 관리자 화면은 이 값을 쓰지 않음(`automatic.configured/running`은 true). 원시 API를 읽을 때만 오해 소지 | 알려진 표시 한계로 기록(다른 세션 §7) |
| 관리자 화면의 Instagram·NAVER·YouTube 패널이 "서비스 미연결" | Oracle 백엔드에서 의도된 503(레거시 SQLite 수집기 화면). 운영 수집은 추적 실행 관리 패널이 담당 | 기존 문서: `reports/development-oracle-backend-completion-2026-11-05/ADMIN_API_INVENTORY.md`, `reports/project-development-audit-2026-11-13/BACKEND_FRONTEND_AUDIT.md` §3.1. 캡처에서 제외 |

## §6 신규 음식 발견 수치

| 항목 | 값 | 표기 |
| --- | --- | --- |
| 최근 자동 발견 실행(17:01:00Z, Instagram 수집 직후) | 분석 게시물 256, 태그 856, 제안 0, 한도 초과 0 | [실측·서버] `automatic.last_discovery` |
| 같은 실행의 탈락 사유 | 게시물 수 부족 526, 잡음 문자열 89, 지명 접두 59, 일반어 40, 잡음 접미 36, 기호·숫자 34, 이미 후보 29, 지명 23, 길이 8, 음식어 없음 7, 기존 음식 5 | [실측·서버] |
| 지금 시점 재분석(16:32Z, 제출 없음) | 게시물 284, 고유 태그 897, 태그 출현 1,618, 제안 0. 탈락 사유 분포는 위와 같음. 설정: 7일 창, 최소 게시물 3, 최소 점수 5.0, 1회 최대 10건 | [실측·DB] `db.json` discovery_now |
| 실행별 수치 이력 | **기록 없음.** 실행 결과는 메모리에 최근 1회만 있고 DB에는 남지 않음. 16:31Z 배포 재시작으로 그 전 값이 사라졌고, 17:01Z 실행에서 다시 채워진 값을 수집함 | — |
| 누적 후보(DB) | • Instagram 공동 해시태그: NEEDS_REVIEW 33(모두 PRODUCT)<br>• Google Trends RSS: NEEDS_REVIEW 1<br>• 사용자 입력: RESOLVED 5, REJECTED 1 | [실측·DB] `db.json` candidates_by_source_status |
| 검수 이벤트(DB) | 후보 SUBMITTED 40, NEEDS_REVIEW 40, RESOLVED 5, REJECTED 1. 음식 CREATED 5, 별칭 APPROVED 5. 첫 기록 2026-11-07, 마지막 후보 제출 12-02 14:01Z | [실측·DB] `db.json` review_events |
| 운영 DB 승인 음식 | 5개(두쫀쿠, 피자설기, 버터떡, 약과, 탕후루), 별칭 5개. 운영 DB에서의 실제 승인은 소유자 판단으로 남겨 둠 | [실측·DB] |
| 식품안전나라 신규 품목보고 발견(16:31:45Z) | 최근 7일 변경 2,733행 중 신규 보고 992건, 요청 3회. 기존 후보명별 보고 수(머랭롤 3, 티라미수·마카롱·파블로바 각 2 등). 판매량·유행 지표가 아니며 게시물 수와 합산하지 않음 | [실측·원천] `automatic.last_report_discovery` |

## §8 서버 쪽 화면(비밀정보 가림)

운영 관리자 화면은 GET만 허용한 상태로 캡처했습니다(차단된 비GET 요청 0, 페이지 오류 0).

- [captures/admin-summary.png](captures/admin-summary.png), [captures/admin-recent-summary.png](captures/admin-recent-summary.png): 수집 요약
- [captures/admin-execution-overview.png](captures/admin-execution-overview.png): 추적 실행 관리. 자동 수집 실행 중, 출처별 작업 수, 마지막 성공, 차단 없음, 예산. 위쪽 2,200 px만 담음(아래는 작업별 상세 목록)
- [captures/admin-food-registry.png](captures/admin-food-registry.png): 신규 발견 후보 검토 목록과 승인 음식

승인 흐름은 운영 DB를 바꾸지 않도록 **최신 서버 백업(20261202T022251Z)의 복구본**(PC, 127.0.0.1:1523)에서 실제 관리자 화면 버튼으로 진행했습니다. 기록: [approval-flow.json](captures/approval-restored-copy/approval-flow.json).

1. [restore-01-candidates.png](captures/approval-restored-copy/restore-01-candidates.png): 검토 대기 후보 21개
2. [restore-02-approve-create-form.png](captures/approval-restored-copy/restore-02-approve-create-form.png): `머랭롤` 신규 음식 승인
3. [restore-03-link-existing-form.png](captures/approval-restored-copy/restore-03-link-existing-form.png): `두바이쫀득쿠키`를 기존 `두쫀쿠`에 별칭으로 연결
4. [restore-04-reject-form.png](captures/approval-restored-copy/restore-04-reject-form.png): `인스타툰` 거절(음식명이 아닌 해시태그)
5. [restore-05-after-review.png](captures/approval-restored-copy/restore-05-after-review.png): 처리 뒤 목록
6. [restore-06-candidate-history.png](captures/approval-restored-copy/restore-06-candidate-history.png): 검수 이력. 자동 발견 제출 → 검토자 승인, 사유와 검토자가 남음

결과:
- 후보 상태: 머랭롤 RESOLVED, 두바이쫀득쿠키 RESOLVED, 인스타툰 REJECTED
- 공개 앱 API: 승인 음식이 5개에서 6개로 늘었고 `머랭롤`이 목록에 즉시 나옴. `두바이쫀득쿠키` 검색은 `두쫀쿠`로 해석됨
- 복구본은 확인 후 삭제했음

## 재현

```bash
# 서버(SSH는 IAP). 결과: /srv/mzfoodtraker/audit/<UTC>/
cd /srv/mzfoodtraker/repo && sg docker -c 'bash deploy/vm/audit_gcp.sh'
```

## 반영 후 확인 (main `6463108`, 2026-12-02 18:16 UTC)

다른 세션의 회귀 결과(같은 코드: `aed8518` + 문서): Oracle MZ_TEST 839개(실패 0, 오류 0, 건너뜀 1), 오프라인 641개(실패 0, 오류 0, 건너뜀 199), 프론트엔드 검사 통과.

| 확인 | 결과 |
| --- | --- |
| 배포 | `update.sh`로 반영, 정상 판정(되돌릴 지점: `02906ea`). 서버 = main = `6463108`. 배포 전 메모리 상태는 먼저 보관함(`/srv/mzfoodtraker/audit/status-20261202T181435Z.json`) |
| 공개 검수 | `deploy/vm/check_public.py` 34/34. 1521·8000·8020·8080·3389 외부 차단, 관리자 HTTPS 강제, 로그인 없는 POST 401 |
| 수집기 | configured·running true, paused false. 마지막 점검 18:16:29Z. Instagram 마지막 성공 18:00:16Z, RSS 18:13:40Z. 차단 없음. 컨테이너 3개 healthy |
| 식품안전나라 일일 갱신(수정 확인) | 재시작 직후 KST 12-03 갱신: 5개 음식 모두 refreshed, 실패 0, 요청 10회(하루 한도 50). 기록 파일 5개의 갱신 시각 18:15:26–18:16:03Z. 수정 전 같은 KST 날에는 `refreshed: []`, 요청 0 |
| 예약 백업 첫 실행(crontab 재설치 후) | cron 18:30:01Z `backup.sh` 정상. Data Pump 1분 10초 완료(ORA 오류 없음). 덤프와 무결성 스냅샷이 같은 SCN 2508127이며, 스냅샷은 52개 테이블 103,169행. SHA256 3개 파일 모두 OK. 보관 세트 6개 |
| 원자료 | [status-20261202T181627Z-after-deploy.json](status-20261202T181627Z-after-deploy.json) |
