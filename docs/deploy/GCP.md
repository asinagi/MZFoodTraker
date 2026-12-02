# Google Cloud 운영 가이드 (14일 시연 운영)

GCP-DEPLOY-1. 운영 코드는 `main`. 실제 인증정보 값은 이 문서와 Git에 없습니다.
2026-12-01 18:41 UTC부터 이 서버가 운영 원본(system of record)이며 자동 수집도 여기서만 실행합니다. 로컬 PC의 수집은 `data\ops-prod\run\collection-moved-to-cloud` 표지 파일로 막혀 있습니다(`start-backend.ps1 -Collect` → exit 3).

## 1. 구조

```
[브라우저] ──HTTPS(443)──> 34.64.236.178 (고정 IP)  https://34-64-236-178.sslip.io
   GCE VM mzfoodtraker (asia-northeast3-a, e2-standard-2 2 vCPU / 8 GB, Ubuntu 24.04 x86-64, pd-balanced 100 GB, 일반 VM)
     caddy   80/443만 공개. Let's Encrypt 인증서 자동 발급·갱신, HTTP→HTTPS, gzip
       └─> app (8080, 비공개)  gateway + 관리 서버 + B8 앱 API + 자동 수집 (deploy/app)
             └─> oracle (1521, 비공개 내부망, 인터넷 차단)  Oracle AI Database 26ai Free, MZ_APP, NOARCHIVELOG
     볼륨: mzfoodtraker_oracle-prod (운영 DB) · mzfoodtraker_oracle-data (리허설 사본, 보존) · app-data (식품안전나라·원장) · caddy
     백업: /srv/mzfoodtraker/backup (매일 03:30 KST Data Pump) + 디스크 스냅샷 (매일 04:00 KST, 7일 보관, VM 밖)
```

| 항목 | 값 |
| --- | --- |
| 프로젝트 | `mzfoodtraker-5622` (무료 체험 결제 계정) |
| 방화벽 | `mz-allow-web` tcp:80,443(전체) · `default-allow-ssh` tcp:22(Google IAP 35.235.240.0/20만) · 1521·8000·8020·8080 규칙 없음 · RDP 규칙 삭제 |
| 서비스 계정 | 없음(VM에서 Google API 권한 없음) |
| 예산 알림 | `mzfoodtraker-50k` 50,000원, 50%·90%·100% 이메일 |
| 관리 화면 | `https://34-64-236-178.sslip.io/admin/` HTTP Basic(HTTPS에서만), 5회 실패 시 15분 잠금 |
| 관리자 계정 | `mzadmin` / 비밀번호는 이 PC의 `data\deploy-gcp\app.env`와 서버 `/etc/mzfoodtraker/app.env`의 `MZ_ADMIN_PASSWORD` |

## 2. 관리 명령 (이 PC, PowerShell)

```powershell
$g = "$env:LOCALAPPDATA\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
& $g compute ssh mzfoodtraker --zone asia-northeast3-a --project mzfoodtraker-5622 --tunnel-through-iap   # 접속(IAP 전용)
& $g compute scp --tunnel-through-iap <파일> mzfoodtraker:~/ --zone asia-northeast3-a --project mzfoodtraker-5622
```

PowerShell 한 번 실행에 gcloud를 두 번 부르면 두 번째가 실패하므로 명령마다 따로 실행합니다. 서버의 명령은 `/srv/mzfoodtraker/repo`에서 `deploy/vm/mz <docker compose 명령>`(`ps`, `logs --tail 50 app`, `restart app`)입니다.

SSH는 IAP 터널로만 열려 있습니다(IP가 바뀌어도 접속 가능). 직접 접속이 꼭 필요하면: `& $g compute firewall-rules update default-allow-ssh --source-ranges "<내 IP>/32,35.235.240.0/20"`

## 3. 운영 전환 기록 (2026-12-01, 완료)

1. 로컬 자동 수집 일시중지 → 진행 중 작업 0 확인 → `stop-backend.ps1` (18:23 UTC) → 표지 파일 생성
2. 원본 스냅샷 + Data Pump 내보내기 + 직후 스냅샷: 52개 테이블 49,500행, 전후 차이 없음 (`mz_app_20261201T182458Z.dmp`)
3. 파일 데이터 묶음(`app-data_20261201T182458Z.tar.gz`: 식품안전나라 기록·캐시, 일일 원장) 전송, SHA-256 확인
4. 서버: 앱 정지 → 새 볼륨 `mzfoodtraker_oracle-prod`(compose.env의 `MZ_ORACLE_VOLUME`) → `import.sh`(NOARCHIVELOG 전환 + impdp) → `verify.sh`: `equal: true` → 파일 묶음 풀기 → 앱 시작
5. 공개 주소 검증 32/32 → 자동 수집 활성화(`MZ_COLLECTION_MODE=live`, `B3_LIVE_ENABLED=true`, `B3_AUTOMATIC_ENABLED=true`)

되돌리기: 로컬 원본(`MZ_APP`)과 리허설 볼륨은 그대로 있습니다. 서버 수집을 끄고(`B3_AUTOMATIC_ENABLED=false`), 로컬로 돌아갈 때는 서버 백업을 로컬로 가져온 뒤 표지 파일을 지웁니다(소유자 판단).

## 4. 자동 수집

예산·주기는 `start-backend.ps1 -Collect`와 같습니다(`deploy/app/supervisor.py` `APPROVED_BUDGET`): RSS 30분, Instagram 음식당 3페이지·7일 신규 해시태그 28개, YouTube 하루 40회·1페이지, NAVER DataLab 하루 100회, 식품안전나라 하루 50회, NAVER 후보 검색 하루 100회. 상세 화면 NAVER 즉석 조회도 켜져 있습니다(저장 안 함). 일일 원장: `/data/run/*.json`, 매시간 보존 정리 기록: `/data/logs/retention.jsonl`.

- 일시 중지: 관리 화면 → 추적 실행 관리 → 자동 수집 일시 중지
- 끄기: `sudo nano /etc/mzfoodtraker/app.env`에서 `B3_AUTOMATIC_ENABLED=false` → `deploy/vm/mz up -d app`
- 상태: `deploy/vm/mz logs --tail 50 app | grep supervisor` (수집원별 제외 사유가 있으면 `collection_sources_excluded`)

## 5. 업데이트·롤백

```bash
deploy/vm/update.sh              # 최신 origin/main으로 빌드·재시작, 비정상이면 이전 커밋으로 자동 복귀
deploy/vm/update.sh <commit>     # 특정 커밋으로 되돌리기
```

## 6. 백업과 복구

- 매일 03:30 KST(18:30 UTC): 로그인 사용자 `crontab`의 `cd /srv/mzfoodtraker/repo && deploy/vm/backup.sh` (로그 `/srv/mzfoodtraker/backup/cron.log`). 덤프와 무결성 스냅샷을 같은 SCN으로 만들어, 수집 중에도 복구본이 스냅샷과 정확히 일치해야 합니다 → `/srv/mzfoodtraker/backup/` (덤프 + 무결성 스냅샷 + 앱 볼륨 + `SHA256SUMS-<시각>`, 최근 7세트)
- 매일 04:00 KST: 디스크 스냅샷 일정 `mz-daily-snapshot`(7일 보관, VM 밖 Google 스토리지). 그날 새벽 덤프가 함께 담깁니다.
- 이 PC로 받기: 서버에서 `tar -cf /tmp/b.tar <세트 파일들>` → `& $g compute scp mzfoodtraker:/tmp/b.tar C:\mzbackup\` (PuTTY는 원격 파일 1개씩만)
- 복구 검증(2026-12-02): 서버 백업 `20261201T183842Z`을 이 PC로 받아(SHA-256 일치) 빈 Oracle에 가져온 결과, 서버의 같은 시각 스냅샷과 52개 테이블 49,500행 일치(`equal: true`)
- 복구: 빈 Oracle에 `deploy/vm/import.sh <덤프> <같은 시각 integrity_*.json>` → `equal: true` 확인. 디스크가 통째로 망가졌으면 콘솔 → Compute Engine → 스냅샷 → 디스크 만들기 → 새 VM에 연결

## 7. 일일 운영 지표와 발표 자료

- 매일 23:55 KST(14:55 UTC): 로그인 사용자 `crontab`의 `deploy/vm/metrics.sh` → `/srv/mzfoodtraker/metrics/metrics_<KST 날짜>.json` (언제든 수동 실행 가능, DB는 읽기만)
  - `days`: KST 날짜별 수집원별 요청 수·성공/실패, 작업 성공률, 원천 레코드 수, 정제 전후(검증 통과·탈락), 중복 제거, 신규 후보, 검수(승인·거절), 별칭·연결, 음식별 관측 증가
  - `db_snapshot`: 테이블별 행 수와 저장공간, 추적 대상, 음식 · `files_snapshot`: 일일 원장(NAVER 즉석 조회·식품안전나라·NAVER 후보 검색의 당일 횟수), 마지막 보존 정리 · `host`: 디스크·메모리·부하·컨테이너
- 발표 자료: `python deploy/vm/metrics_report.py metrics_<날짜>.json --since 2026-12-02 --output EVIDENCE.md` ([실측·원천] / [실측·DB] / [계산] 구분, 추정치 없음)
- 공개 주소 검수: `python deploy/vm/check_public.py --env data\deploy-gcppp.env` (서버 수집 상태를 읽어 NAVER 즉석 조회의 기대값을 정함)

## 8. 운영 종료 (사용자)

1. 서버 수집 끄기(4절) → `deploy/vm/backup.sh` → 이 PC로 받기(6절) → `SHA256SUMS-<시각>` 확인
2. 확인한 뒤에만 유료 자원 삭제(되돌릴 수 없음):
   ```powershell
   & $g compute instances delete mzfoodtraker --zone asia-northeast3-a --delete-disks all --project mzfoodtraker-5622
   & $g compute snapshots list --project mzfoodtraker-5622        # 남은 스냅샷 확인 후
   & $g compute snapshots delete <이름들> --project mzfoodtraker-5622
   & $g compute resource-policies delete mz-daily-snapshot --region asia-northeast3 --project mzfoodtraker-5622
   & $g compute addresses delete mz-ip --region asia-northeast3 --project mzfoodtraker-5622
   ```
   프로젝트 전체 종료(남은 것까지 한 번에): `& $g projects delete mzfoodtraker-5622`
3. 로컬로 돌아갈 때만: 받은 덤프를 로컬 Oracle에 가져오는 것은 로컬 원본을 바꾸는 일이므로 별도 판단 후 진행
