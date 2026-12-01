# MZFoodTraker 실행 가이드

개발 지식 없이 이 PC에서 서비스를 켜고, 시연하고, 끄는 방법입니다. 명령은 **PowerShell**에서 저장소 폴더(`D:\mz 제조기`)를 열고 그대로 붙여 넣으세요.

## 1. 한 번에 켜기 (실제 데이터)

```powershell
cd "D:\mz 제조기"
powershell -ExecutionPolicy Bypass -File scripts\ops\start-all.ps1
```

순서대로 Oracle 컨테이너 → 운영 스키마 `MZ_APP` 연결 확인 → 관리자 백엔드 + B8 앱 API → 모바일 프론트엔드를 켭니다. 처음 켤 때는 Oracle 준비에 1~5분 걸립니다. 이미 켜진 부분은 건너뜁니다. **자동 수집과 수집기는 켜지지 않습니다.**

| 화면 | 주소 | 누가 쓰나 |
| --- | --- | --- |
| 사용자 화면(모바일) | http://127.0.0.1:8088 | 메뉴 검색·상세·검토. 휴대폰 크기로 보려면 브라우저 개발자 도구의 기기 모드(390px) |
| 관리자 화면 | http://127.0.0.1:8000 | 음식 등록·별칭 승인·추적·수집 상태. 관리 토큰은 `data\ops-prod\run\admin-token` 파일(다른 사람에게 보내지 마세요) |
| 앱 API(확인용) | http://127.0.0.1:8020/api/v1/health | 프론트엔드가 읽는 읽기 전용 API |

모든 주소는 이 PC 안에서만 열립니다(외부 공개 안 됨).

상태 확인: `powershell -ExecutionPolicy Bypass -File scripts\ops\status.ps1` — 컨테이너·스키마·각 서버가 200이면 정상입니다.

## 2. 끄기와 다시 켜기

```powershell
powershell -ExecutionPolicy Bypass -File scripts\ops\stop-all.ps1              # 프론트엔드 → 백엔드 → Oracle(정상 종료 최대 2분)
powershell -ExecutionPolicy Bypass -File scripts\ops\stop-all.ps1 -KeepOracle  # Oracle은 켜 둔 채 서버만 끄기
```

다시 켜기는 `start-all.ps1`을 다시 실행합니다. 데이터는 Oracle 영구 볼륨에 남아 있습니다. 부분만 다루려면 `start-oracle`·`start-backend`·`start-frontend`·`stop-frontend`·`stop-backend`·`stop-oracle.ps1`을 같은 방법으로 실행합니다.

PC가 절전에 들어가면 Oracle이 멈춘 것처럼 보일 수 있습니다. 시연 중에는 절전을 끄세요.

## 3. 시연 순서 (사용자 화면)

1. 시작 화면 → **메뉴 탐색 시작하기**: 승인된 음식 목록(실제 DB). 목록 위에 데이터 모드(“DB 관측 기록”)와 응답 시각.
2. **자료 안내 / 출처별 수집 상태**: 출처별 마지막 성공 수집 시각, YouTube·NAVER가 집계에 없는 이유.
3. 검색창에 `두쫀` → 결과 → 상세.
4. 상세 **출처별 관측 기록**: 7일/30일/90일. 숫자는 확인된 게시물·트렌드 항목 수, `—`는 미관측(0과 다름). 출처끼리 합산하지 않습니다.
5. 상세 **공공데이터 신고 제품**: 두쫀쿠는 2026-12-01에 조회한 식품안전나라 기록(신고 제품 42건, 월별 신고, 자주 기재된 원재료, 최근 신고 제품)이 보입니다. 신고 건수는 판매량이 아닙니다. 아직 조회하지 않은 음식은 “아직 조회하지 않았어요 (0건과 다름)”으로 보입니다.
6. **내 검토**: 저장한 메뉴·메모는 이 브라우저에 남습니다. 로그인은 **시안**이며 실제 인증이 아닙니다(예시 정보만 입력).
7. 서버를 끄면(`stop-all.ps1 -KeepOracle`) 화면은 “B8 서버에 연결하지 못했습니다”와 다시 시도를 보여 주고, 가짜 수치를 보여 주지 않습니다.

## 4. Oracle 없이 보기 (가상 데이터, 다른 팀원 PC)

운영 DB·인증정보는 Git에 없습니다. GitHub에서 받은 PC에서는 **가상(Mock) 데이터**로 화면을 확인합니다.

```powershell
git clone https://github.com/asinagi/MZFoodTraker.git
cd MZFoodTraker
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File scripts\ops\start-frontend.ps1 -Mock
```

http://127.0.0.1:8088 에서 `[MOCK]` 음식이 보입니다(화면에 “Mock · 가상 관측 데이터” 표시). 끄기: `scripts\ops\stop-frontend.ps1`.
이미 받은 저장소는 `git switch main` → `git pull`로 최신화합니다.

## 5. 실제 데이터 수집 (승인 필요)

**자동 수집(2026-12-01 승인)**: `powershell -ExecutionPolicy Bypass -File scripts\ops\start-all.ps1 -Collect`. RSS 30분, Instagram 1시간(음식당 3쪽), YouTube 6시간, 식품안전나라 하루 1회(50회 상한), 1시간마다 보존 정리와 신규 음식 발견. NAVER는 상세 화면·관리자 화면에서 누를 때만 조회합니다. `-Collect` 없이 켜면 수집기 없이 조회만 합니다.

- 일시 중지·재개: 관리자 화면 → 추적 실행 관리 → "자동 수집 일시 중지/재개" (수동 실행은 계속 가능).
- 신규 음식 후보: 관리자 화면 → 음식 검토 목록. 근거(음식명 식별·유행 판단·출처)를 보고 승인/거절. "NAVER 뉴스·블로그 확인"으로 독립 출처를 실시간 확인(저장 안 함), "승인 후 Instagram 추적 시작"으로 바로 추적. 거절한 후보는 다시 등록되지 않습니다.
- 식품안전나라 신규 신고 음식명: 실행 관리 패널 목록(제조사 3곳 이상). 신고는 유행 지표가 아니라 자동 등록하지 않고 "후보로 등록"을 눌러야 대기열에 올라갑니다.

**유료 전환·약관 변경 공지가 오면(특히 NAVER API HUB "한시적 무료")**: 그 수집원의 호출을 즉시 멈춥니다.
1. 관리자 화면 → 추적 대상에서 그 수집원의 대상을 모두 "일시 중지".
2. NAVER: `.env`의 `NAVER_DATALAB_CLIENT_ID`/`SECRET`을 비우고 `stop-backend.ps1` → `start-backend.ps1 -Collect`(다른 수집은 유지, 상세 화면 조회·후보 확인만 "인증 정보 없음"). 모든 수집을 멈추려면 `-Collect` 없이 켭니다.
3. 식품안전나라: `FOODSAFETY_DAILY_LIMIT=0`. YouTube·Instagram: 해당 추적 대상 일시 중지(무료 한도 초과 시에는 과금이 아니라 차단됨).

**클라우드 서버로 옮길 때(배포 담당 세션 진행, 단계마다 사용자 승인)**: 같은 키로 두 곳이 동시에 수집하면 안 됩니다.
1. 이 PC의 자동 수집 일시 중지 → `stop-backend.ps1`(마지막 수집 시각 기록).
2. 운영 DB 내보내기(Data Pump) → 클라우드에 가져오기.
3. 클라우드 수집기 시작, 이 PC는 `-Collect` 없이만 켬. `data\ops-prod\run\collection-moved-to-cloud` 파일이 있으면 `start-backend.ps1 -Collect`(`start-all.ps1 -Collect` 포함)가 거부합니다. 수동 소량 수집(`live_pilot.py`)도 이 PC에서는 하지 않습니다. 일일 예산 기록(`data\ops-prod\run\*.json`)은 날짜·횟수만 들어 있으니 같은 날 전환하면 함께 옮겨 한도를 이어 갑니다.

수동 소량 수집도 가능합니다(아래).

- 음식 등록·별칭 승인: 관리자 화면(외부 API 호출 없음).
- 수동 소량 수집(RSS 1·Instagram 5·YouTube 2·NAVER 1회 상한): `reports\development-oracle-production-cutover-2026-11-07\PRODUCTION_RUNBOOK.md` 4절의 `live_pilot.py` 명령.
- 인증 실패(401·403)가 나면 그 수집원 계정만 차단되고 다른 수집원은 계속 동작합니다. 토큰을 바꾼 뒤 다시 승인 실행합니다.
- 식품안전나라: `.env`의 `FOODSAFETY_API_KEY`로 승인 후 실행합니다. `.venv\Scripts\python.exe -m food_trends.public_supply --store oracle-production --food <FOOD_ID>`(음식 1개당 최소 2회 호출, 결과는 `data\foodsafety\`에만 저장되고 운영 DB는 바꾸지 않음). 이 파일은 Git에 올라가지 않으므로 다른 PC에서는 다시 조회해야 합니다.

인증정보(`.env`, `data\oracle-prod\oracle-prod.env`, 관리 토큰)는 Git·메신저·보고서에 올리지 마세요.

## 6. 지원 기능과 미지원 기능

| 기능 | 상태 |
| --- | --- |
| 음식 목록·검색·상세(실제 DB) | 지원 |
| 출처별 관측 그래프(Instagram·Google 트렌드 RSS), 미관측/0 구분 | 지원 |
| 출처별 수집 상태 | 지원(사용자 화면 자료 안내, 관리자 화면) |
| 공공데이터(식품안전나라) 화면 | 지원. 두쫀쿠 1개 실제 조회(2026-12-01, 42건). 갱신은 승인 후 수동 |
| 제품별 원재료 비교 | 앱 API 미지원 — 제품 자료 화면에서 JSON 파일로만 |
| 검토 저장 | 브라우저 저장만(기기 간 동기화 없음) |
| 로그인·가입 | 시안(실제 인증 없음) |
| YouTube 음식 지표 | 정책상 비활성 |
| NAVER 검색 지수 | 저장하지 않음(집계 제외) |
| 자동(지속) 수집 | 꺼짐 — 별도 승인 필요 |
| Instagram 수집 | 장기 토큰 유효(만료 2027-01-29, 그 전에 갱신). 수집은 승인 후 수동 |
| 외부 공개 배포 | 없음(이 PC에서만 접속) |

## 7. 문제 해결

| 증상 | 확인 |
| --- | --- |
| 테스트가 "Oracle test schema is in use by another process"로 멈춤 | 다른 세션이 MZ_TEST로 회귀 중입니다(보유자 pid·폴더 표시). 끝날 때까지 기다리며, 남의 스키마를 초기화하지 않습니다. 잠금 파일: `%LOCALAPPDATA%\MZFoodTraker\oracle-test-MZ_TEST.lock` |
| `start-all`이 Oracle에서 오래 멈춤 | 처음 켤 때 최대 5분. `status.ps1`에서 `ready=True`인지 확인 |
| 사용자 화면에 “연결하지 못했습니다” | `status.ps1`에서 `app /api/v1/health: 200`인지. 아니면 `start-all.ps1` 다시 실행 |
| “port 8088 is in use” | 이미 켜져 있음. `status.ps1` 확인 후 필요하면 `stop-frontend.ps1` |
| 로그 | `data\ops-prod\logs\` (admin·app·frontend·oracle) |
