# Railway 배포 가이드 (14일 시연 운영)

RAILWAY-DEPLOY-1. 브랜치 `deploy/railway`. 실제 인증정보 값은 이 문서와 Git 어디에도 없습니다.

## 1. 배포 구조

```
[브라우저] ──HTTPS──> Railway 공개 도메인 ──> app 서비스 (컨테이너 1개, Dockerfile)
                                              ├─ gateway        0.0.0.0:$PORT   유일한 공개 리스너
                                              │    /            모바일 프론트엔드 (frontend/serve.py, 읽기 전용)
                                              │    /api/v1/*    → B8 앱 API (읽기 전용 경로만)
                                              │    /admin/*     → 관리 서버 (HTTP Basic 인증 후에만)
                                              │    /healthz     Railway 헬스체크
                                              ├─ admin server   127.0.0.1:8000  python -m food_trends --backend oracle-production
                                              ├─ B8 app API     127.0.0.1:8020  python -m food_trends.app_api --store oracle-production
                                              └─ (선택) 식품안전나라 동기화, 자동 수집 스케줄러 (기본 꺼짐)
                                              볼륨 /data: data/foodsafety (식품안전나라 기록), run/ (승인 기록·registry)
                                     ──비공개 네트워크──> Oracle (운영 스키마 MZ_APP)
```

- 기존 서버 코드는 바꾸지 않았습니다. 관리 서버와 앱 API는 지금처럼 루프백에만 바인딩되고, 게이트웨이만 외부에 열립니다.
- 관리 화면(`static/`)의 절대 경로(`/api/...`, `/app.js`)는 게이트웨이가 `/admin/` 아래로 바꿔 전달합니다. 로컬 실행 방식(`scripts/ops/*.ps1`)은 그대로입니다.
- 실행 진입점: `deploy/railway/supervisor.py`. 프로세스 하나가 죽으면 컨테이너가 비정상 종료되고 Railway가 재시작합니다(최대 5회).

## 2. 환경변수 (Railway → app 서비스 → Variables)

`deploy/railway/make_variables.py`가 이 PC의 비밀 파일에서 붙여넣기용 파일 `data\deploy-railway\railway-variables.env`를 만듭니다. 값은 화면에 출력하지 않습니다. 이 파일은 Git에 올라가지 않으며, 메신저로 보내지 마세요.

| 변수 | 필수 | 설명 |
| --- | --- | --- |
| `PORT` | 필수 | `8080` (공개 도메인의 대상 포트와 같아야 함) |
| `ORACLE_DSN` | 필수·비밀 | Railway Oracle 주소. 같은 프로젝트면 `${{oracle.RAILWAY_PRIVATE_DOMAIN}}:1521/FREEPDB1` |
| `ORACLE_USER` / `ORACLE_PRODUCTION_SCHEMA` | 필수 | `MZ_APP` |
| `ORACLE_PASSWORD` | 필수·비밀 | Railway Oracle의 `MZ_APP` 비밀번호 |
| `ORACLE_PRODUCTION_APPROVAL_JSON` | 필수 | `data\oracle-prod\production-approval.json` 내용(한 줄) |
| `MZ_ADMIN_USER` / `MZ_ADMIN_PASSWORD` | 필수·비밀 | 관리 화면 로그인. 비밀번호는 16자 이상이어야 하며, 짧으면 관리 화면이 닫힘(404) |
| `MZ_PUBLIC_HOSTS` | 선택 | 사용자 지정 도메인(쉼표 구분). Railway 기본 도메인은 자동 인식(`RAILWAY_PUBLIC_DOMAIN`) |
| `MZ_COLLECTION_MODE` | 선택 | `off`(기본) / `live` |
| `MZ_EXECUTION_REGISTRY_JSON` | live에 필수 | `data\ops-prod\registry.json` 내용(검토된 수집원 승인) |
| `B3_LIVE_ENABLED` / `B3_EXCLUSIVE_SOURCES` / `B3_AUTOMATIC_ENABLED` | live에 필수 | 기존 Live 게이트 그대로 |
| `MZ_FOODSAFETY_AUTO` / `MZ_FOODSAFETY_INTERVAL_HOURS` | 선택 | 식품안전나라 승인 음식 동기화(기본 꺼짐, 24시간) |
| `INSTAGRAM_ACCESS_TOKEN`, `INSTAGRAM_USER_ID`, `FACEBOOK_PAGE_ID`, `INSTAGRAM_GRAPH_API_VERSION`, `META_APP_ID`, `META_APP_SECRET` | 수집 시 | Instagram 장기 토큰(만료 2027-01-29) |
| `NAVER_DATALAB_CLIENT_ID`, `NAVER_DATALAB_CLIENT_SECRET` | 수집 시 | NAVER DataLab |
| `YOUTUBE_DATA_API_V3_KEY` | 수집 시 | YouTube |
| `FOODSAFETY_API_KEY` | 수집 시 | 식품안전나라 공통키(I1250·C002 공용, 서비스별 키가 있으면 그것이 우선) |
| 예산 변수 (`INSTAGRAM_MAX_PAGES`, `INSTAGRAM_SEARCH_SOFT_LIMIT`, `NAVER_DATALAB_DAILY_LIMIT`, `YOUTUBE_DAILY_SEARCH_LIMIT` 등) | 선택 | 로컬 `.env` 값을 그대로 옮김. 없으면 코드 기본값 |

컨테이너가 직접 정하므로 넣지 않는 변수: `ORACLE_ENVIRONMENT`(production 고정), `ORACLE_ALLOW_PRODUCTION`(true 고정), `ORACLE_TEST_*`·`DATABASE_PATH`(제거), `INSTAGRAM_COLLECTION_ENABLED`·`YOUTUBE_COLLECTION_ENABLED`·`NAVER_DATALAB_ENABLED`(false 고정, 기존 SQLite 수집기는 실행하지 않음).

## 3. Railway에서 직접 하는 작업 (앱 서비스)

Railway 화면 이름은 바뀔 수 있습니다. 아래는 2026-12 기준입니다.

1. https://railway.com → **Login** → **Continue with GitHub** → 저장소 접근 허용(`asinagi/MZFoodTraker`만 선택해도 됨).
2. 대시보드 → **New Project** → **Deploy from GitHub repo** → `MZFoodTraker` 선택.
   - 이 순간 `main` 기준으로 첫 빌드가 시작될 수 있습니다. 변수가 없으면 컨테이너는 `configuration_refused`를 남기고 멈추며, 공개 도메인이 없으므로 외부에는 노출되지 않습니다.
3. 생성된 서비스 카드 클릭 → **Settings** → **Source** → **Branch**를 `deploy/railway`로 변경. main 병합 후에는 `main`으로 되돌립니다.
4. 서비스 이름을 `app`으로 변경(Settings → 맨 위 이름).
5. 볼륨 추가: 프로젝트 캔버스에서 `app` 카드 오른쪽 클릭(또는 `Ctrl+K` → "Volume") → **Attach Volume** → Mount path `/data`.
6. **Variables** 탭 → **Raw Editor** → 이 PC에서 아래 명령으로 만든 파일 내용을 그대로 붙여넣기 → **Update Variables**.
   ```powershell
   cd "D:\mz 제조기"
   .venv\Scripts\python.exe -B deploy\railway\make_variables.py
   notepad data\deploy-railway\railway-variables.env
   ```
   `ORACLE_DSN`·`ORACLE_PASSWORD`는 Oracle 서비스가 준비된 뒤 실제 값으로 바꿉니다(4절).
7. **Deploy** 버튼(또는 상단 "Apply changes") → **Deployments** 탭 → 로그에 `{"gateway": "listening"...}`이 보이고 Healthcheck가 성공하면 배포 완료입니다.
8. **공개(사용자 승인 후)**: Settings → **Networking** → **Generate Domain** → 포트 `8080`. 이 단계 전까지는 외부에서 접속할 수 없습니다.

## 4. Oracle 서비스

Oracle 처리 방안은 사용자 결정이 필요합니다(보고서 참조). 권장안인 "같은 Railway 프로젝트에 Oracle 서비스 추가"는 Hobby 플랜(유료)이 필요합니다. 결정이 나면 아래 절차를 리허설로 검증한 뒤 이 절을 확정합니다.

1. 로컬 운영 스키마의 무결성 기준값 기록(`scripts\ops\integrity_snapshot.py`) + 전체 백업(`podman volume export` 또는 Data Pump)
2. Railway: **+ Create** → **Docker Image** → `container-registry.oracle.com/database/free:latest`(로컬과 같은 26ai Free) → 볼륨 `/opt/oracle/oradata` → `ORACLE_PWD` 변수
3. `MZ_APP` 계정을 같은 권한(`CREATE SESSION`, `CREATE TABLE`, 테이블스페이스 할당량)으로 생성
4. Data Pump로 `MZ_APP` 스키마만 이전(52개 테이블) → 무결성 스냅샷 비교(행 수와 열별 해시가 같아야 함)
5. app 서비스의 `ORACLE_DSN`·`ORACLE_PASSWORD` 교체 → 재배포

## 5. 배포 후 확인

| 확인 | 방법 | 기대값 |
| --- | --- | --- |
| 헬스체크 | `https://<도메인>/healthz` | `{"status": "ok"}` |
| 홈·검색·상세 | `https://<도메인>/` → 메뉴 탐색 → `두쫀` 검색 → 상세 | 실제 음식(두쫀쿠), 출처별 관측 기록 7/30/90일 |
| 출처별 수집 상태 | 자료 안내 | RSS·Instagram 마지막 성공 시각, YouTube 정책상 비활성, NAVER 비저장 |
| 식품안전나라 | 두쫀쿠 상세 → 공공데이터 신고 제품 | 신고 제품 42건(2026-12-01 조회) |
| 관리 화면 | `https://<도메인>/admin/` | 로그인 창 → `MZ_ADMIN_USER`/`MZ_ADMIN_PASSWORD` → 음식 검수 화면 |
| 보호 | 로그인 없이 `/admin/`, 다른 사이트에서 POST | 401, 403 |
| 영속성 | Deployments → 최신 배포 **⋮** → **Redeploy** 후 식품안전나라 화면 | 그대로 42건 |

## 6. 자동 수집 활성화 (사용자 승인 후)

1. 먼저 수동(live-manual) 모드: Variables에서 `MZ_COLLECTION_MODE=live`, `B3_LIVE_ENABLED=true` → 재배포. 로그의 `collection_mode`가 `live-manual`이면 준비 완료입니다. 이 모드에서는 아무 요청도 자동으로 나가지 않습니다.
   - 준비되지 않은 수집원은 `collection_sources_excluded`에 이유 코드와 함께 남고 제외됩니다. 나머지 수집원은 계속 동작합니다.
2. 자동: `B3_AUTOMATIC_ENABLED=true` → 재배포 → 로그 `live-automatic`. 기존 주기와 예산(RSS 1800초, Instagram 7일 해시태그 예산, NAVER·YouTube 일일 한도)은 코드와 변수 그대로입니다.
3. 식품안전나라: `MZ_FOODSAFETY_AUTO=true`. 승인된 음식마다 한 번 조회해 캐시하고, 이미 조회한 음식은 다시 호출하지 않습니다.
4. 끄기: `B3_AUTOMATIC_ENABLED=false`(또는 `MZ_COLLECTION_MODE=off`) → 재배포.

로컬 PC에서 같은 DB로 수집기를 동시에 켜지 마세요(Railway 하나만 수집).

## 7. 비용과 과금 방지

- 체험판(Trial): $5 1회 크레딧, 30일. 카드 등록이 없으면 크레딧이 소진되거나 만료될 때 서비스가 멈출 뿐, 청구되지 않습니다.
- Hobby로 올렸다면 Workspace **Settings → Usage → Usage Limits**에서 **Hard limit**을 설정하세요(예: $15). 이 한도에 도달하면 서비스가 중지됩니다.
- app 서비스 실측(로컬 컨테이너): RSS 합계 약 175MB(cgroup 약 105MB), 유휴 CPU 1% 미만, 이미지 163MB.

## 8. 롤백

- 배포 실패: 헬스체크(`/healthz`, 최대 300초)를 통과하지 못한 배포는 Failed로 표시됩니다. 볼륨이 붙은 서비스는 데이터 보호를 위해 두 배포가 동시에 볼륨을 쓰지 못하므로, 재배포 중 잠시 중단될 수 있습니다.
- 되돌리기: Deployments → 이전 성공 배포 **⋮** → **Redeploy**(같은 이미지로 다시 실행, 볼륨 데이터는 그대로).
- 즉시 비공개: Settings → Networking → 도메인 삭제.

## 9. 운영 종료와 백업

1. Variables `MZ_COLLECTION_MODE=off` → 재배포(수집 중지)
2. DB 백업: Oracle 방안에 따라 Data Pump 내보내기 → 이 PC로 내려받기(4절 확정 시 명령 추가)
3. 식품안전나라 파일: `railway ssh --service app` → `/data/foodsafety` 압축 → 내려받기
4. 백업 검증(행 수 비교) 후: 도메인 삭제 → 서비스 삭제 → 볼륨 삭제 → 프로젝트 삭제(Settings → Danger). 볼륨 삭제는 되돌릴 수 없으므로 백업 확인 뒤에만 합니다.
