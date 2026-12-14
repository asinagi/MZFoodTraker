# 배포 기록 (F10)

운영: GCP VM `mzfoodtraker`(asia-northeast3-a), https://34-64-236-178.sslip.io. 구성은 Caddy + app(게이트웨이·API) + trend 워커 + Oracle 26ai Free(MZ_APP)이다. 새 서버, 인프라, 인증 정보는 만들지 않았다. 비밀정보는 이 문서에 적지 않는다.

## 1. 절차

VM에서 gjgjs 계정으로 `sg docker`를 써서 실행했다. sudo는 쓰지 않았다. 스크립트는 `/tmp/v2_deploy.sh`이며 증거 폴더는 `/srv/mzfoodtraker/audit/v2-deploy-<UTC>`다.

1. 자원 상태와 관리자 실행 상태(메모리에만 있는 값)를 기록한다.
2. `deploy/vm/backup.sh`로 백업한다. MZ_APP Data Pump 덤프와 무결성 스냅숏을 같은 SCN에서 뜨고, 앱 볼륨 tar와 SHA256을 남긴다.
3. `deploy/vm/update.sh`로 origin/main을 배포한다. 이미지를 빌드하고 app과 trend를 다시 만든다. `/healthz`가 실패하면 직전 커밋으로 스스로 되돌린다.
4. trend 워커가 시작하면서 trend 스키마 v2 → v3 이관을 적용한다(추가만 함: 새 테이블 4개, 기존 테이블·데이터 변경 없음).
5. 첫 주기의 `v2` 단계가 끝나면 상태 파일(`/data/run/trend-worker.json`)에서 결과를 확인한다.
6. 공개 API, 삭제한 후보 경로, 관리자 인증, 배포된 정적 파일의 해시가 저장소와 같은지 확인한다.
7. 공개 화면(390/1280)을 캡처한다.

## 2. 결과

### 2-1. 배포

| 배포 | 시각(UTC) | 결과 | 되돌리기 | 증거(서버 `audit/`) |
|---|---|---|---|---|
| 1차 `59e37ab` (`e81a212`에서) | 2026-12-14 17:27:52 시작, 백업 17:28:48, update 17:32:27, app 17:33:04 시작, trend 17:33:35 시작 | `update: healthy at 59e37ab`, checkout 변경 파일 0 | `deploy/vm/update.sh e81a212…` + §3 스키마 처리 | `v2-deploy-20261214T172752Z` |
| 2차 `160e385` (상세 "최근 업데이트" 시각) | 2026-12-14 18:17:35 시작, 백업 18:18:17, app 18:21:25·trend 18:21:27 시작 | `update: healthy at 160e385`, checkout 변경 파일 0, 재시작 0, 공개 경로 응답 1차와 같음, `live-menus.js` 해시 일치 | `deploy/vm/update.sh 59e37ab…`(스키마 같음, 추가 처리 없음) | `v2-deploy-20261214T181735Z` |

- 2차 배포 뒤 새 워커(18:21:34Z 시작)의 첫 `v2` 단계는 18:30:04Z에 성공했다. 결과는 음식 5개 모두 `up_to_date`, 스냅숏 `unchanged`(같은 `TRTOP_3f65…`)였다. 재시작해도 이미 평가한 날을 다시 쓰지 않음(멱등)을 운영에서 확인했다. 배포 스크립트의 배포 직후 관리 실행 상태 조회는 앱 시작 부하로 60초 시간 초과됐다(기능 영향 없음).
- 배포 전 백업은 두 번 모두 `backup.sh`로 떴다(Data Pump 덤프 + 같은 SCN 무결성 스냅숏 + 앱 볼륨 tar).
- 금지 시간(14:50~16:30Z) 밖에서 배포했다.
- 컨테이너 재시작과 OOM은 없었다. oracle·caddy는 그대로다(oracle은 12-02부터 가동).
- 1차 배포 뒤 자원: trend 765 MiB / 1.5 GiB, app 220 MiB, VM 가용 메모리 약 3.9 GiB, 디스크 36%.

### 2-2. 실행 확인 (1차 배포 직후)

| 항목 | 결과 |
|---|---|
| trend 스키마 | 워커 로그 `trend schema version 3` (v2 → v3 이관, 새 테이블 4개) |
| 첫 `v2` 단계 | 17:42:37Z 성공. 음식 5, 평가일 88(소급), 이벤트 8, 확정일 12-13, 오류 0 |
| 첫 스냅숏 | `TRTOP_3f65c5980ad947bcacf56bfc5f707e31`: 급상승 EMPTY, 지속 OK 3(두쫀쿠 390, 피자설기 155, 버터떡 71) |
| 수집 | 자동 수집 실행 중(일시정지 아님, 17:34:48Z tick) |
| 삭제·제한 경로 | `/trends/candidates/TERM_X` 404, `lists?type=new_candidates`·`candidate_rising` 400, `lists?type=popular` 200(승인 음식, deprecated), 공개 `/api/trend-admin/v2` 404, `/admin/` 401 |
| 상세 v2 | 두쫀쿠 `v2`: SUSTAINED, ACTIVE, posts_7d 390, days 36 |
| 배포 파일 = 저장소 | `index.html`, `live-menus.js`, `trend-v2.css`, `data-core.js` 해시 일치 |

### 2-3. 원천 대조 (F02, 읽기 전용 one-off 컨테이너, `SET TRANSACTION READ ONLY`)

| 음식 | 12-11 저장 / 원천 | 12-12 | 12-13 | 12-13 P · D · 공개 |
|---|---|---|---|---|
| 두쫀쿠 | 61 / 61 | 54 / 54 (전체 검색 55) | 55 / 55 (전체 검색 56) | 86.4 · 56.7 · SUSTAINED |
| 버터떡 | 12 / 12 | 12 / 12 | 9 / 9 | 61.9 · 61.6 · SUSTAINED |
| 약과 | 8 / 8 | 7 / 7 | 5 / 5 | 58.3 · 40.9 · NONE |
| 탕후루 | 9 / 9 | 14 / 14 | 14 / 14 | 62.5 · 69.3 · NONE |
| 피자설기 | 23 / 23 | 23 / 23 | 19 / 19 | 73.1 · 54.1 · SUSTAINED |

- "저장"은 `tr_food_days.posts`, "원천"은 그 음식 자기 검색이 읽은 게시물을 게시 시각(KST)으로 센 `COUNT(DISTINCT)`다. 15/15 일치했다.
- "전체 검색"은 다른 음식 검색까지 포함한 값으로, 계약상 세지 않는다.
- 탕후루는 P 62.5지만 지속 목록에 없다. P ≥ 60이 12-12·12-13 이틀뿐이라 3일 진입 조건을 아직 못 채웠다(12-11 P 59.5).
- 증거: `audit/v2-crosscheck-20261214T181033Z`.

### 2-4. 역할별 접근 (F08)

| 역할 | 요청 | 결과 |
|---|---|---|
| 비로그인·일반회원(서버는 같은 요청) | 공개 `/trends/top`, `/foods?q=` | 200 |
| 〃 | 후보 상세·후보 목록 | 404 · 400 |
| 〃 | `/api/trend-admin/*`(공개 쪽), `/admin/`, `/admin/api/trend-admin/v2` | 404 · 401 · 401 |
| 〃 | POST 설정(공개 쪽 / 관리 쪽 인증 없이) | 405 / 401 |
| 관리자(Basic) | `/admin/` 페이지(v2 패널, `trend_v2_admin.js`), v2 요약(음식 5: 모두 VERIFIED·ACTIVE, 두쫀쿠·피자설기·버터떡 SUSTAINED, 에피소드 1), 후보 목록(개수만 확인) | 200 |
| 관리자 | `candidate-lists?limit=abc` | 400 |
| 관리자 | POST, Origin 없음 / Origin만 있고 관리 토큰 없음 | 403(게이트웨이) / 401(관리 서버) |
| 관리자 | 잘못된 가중치(합 0.9) | 400 "가중치 합은 1이어야 합니다", 이력 0건, 저장값 기본값 그대로 |

- 운영 설정을 실제로 바꾸는 요청(정상 저장·되돌리기·수동 생애주기)은 운영에서 보내지 않았다. 이 경로는 Oracle 테스트 스키마에서 검증했다(TEST_REPORT).
- 관리자 비밀번호는 컨테이너 환경에서 임시 netrc로만 읽고 출력하지 않았다.
- 증거: `audit/v2-roles-20261214T181143Z`.
- 첫 실행(`…T181049Z`)은 스크립트가 `Origin` 헤더를 빠뜨려 잘못된 가중치 요청이 게이트웨이에서 403으로 막혔다. 그래서 두 번째 실행으로 다시 확인했다.

### 2-5. 화면

- 운영 화면 390/1280 캡처는 `reports/frontend-redesign/screens/after/`에 있다.
- 캡처 중 API 요청 21종에 4xx·5xx가 없었다. NAVER 조회와 `/search-interest`는 호출하지 않았다(캡처 스크립트가 경로를 차단).
- 화면 글자에는 승인 음식 5개 이름만 나왔다.
- 1차 배포 화면에서 상세 상단에 "최근 업데이트"만 남고 시각이 빠진 것을 발견했다. 2차 배포(`160e385`)로 고쳤다.

## 3. 되돌리기

| 상황 | 방법 |
|---|---|
| 새 앱이 건강하지 않음 | `update.sh`가 자동으로 직전 커밋 재배포 |
| 코드만 되돌리기 | `deploy/vm/update.sh <직전 SHA>` **후** 아래 스키마 처리 필요 |
| 스키마 | 이전 워커는 trend 스키마 버전이 자기보다 높으면 `trend_schema_newer_than_application`으로 시작을 거부한다. 코드 되돌리기 전에 one-off 앱 컨테이너(운영 승인 파일 사용)에서 `DELETE FROM tr_schema_migrations WHERE version=3`을 실행한다. v3 테이블 4개(`tr_food_days`, `tr_food_state`, `tr_food_episodes`, `tr_top_snapshots`)는 이전 코드가 읽지 않으므로 그대로 둔다(데이터 보존). 다시 v2.0으로 올리면 이관은 "없는 것만 만든다" 규칙으로 버전 행만 다시 기록한다 |
| 검색 주기 변경만 끄기 | 관리자 설정 `v2_lifecycle.mode = SHADOW`: 상태는 계산·기록하되 COOLING·DORMANT 음식의 검색 간격을 늘리지 않는다 |
| 평가 멈추기(코드 유지) | `v2_lifecycle.mode = OFF`: v2 단계가 계산을 멈춘다. 마지막 스냅숏은 그대로 공개된다 |
| 데이터 복구 | 2번 백업(덤프 + 같은 SCN 무결성 스냅숏)으로 복원한다. 절차는 `docs/deploy/GCP.md` |

## 4. 보존한 것

- Oracle 운영 데이터: 삭제·초기화 없음. 새 테이블만 추가했다.
- 인증, 사용자 데이터, 배포 스크립트, 컨테이너 구성: 변경 없음.
- 수집 예산: 배포로 인한 외부 호출 추가 없음. v2 단계는 이미 저장된 관측만 읽는다. 재시작 첫 주기의 후보 파이프라인은 평소와 같은 일일 예산 안에서 돈다.
- NAVER DataLab 저장 금지, Google Trends Explore 자동 수집 금지, YouTube 합산·순위 미사용, NVIDIA NIM 평가 전용(자동 승인 SHADOW)은 그대로 유지했다.
