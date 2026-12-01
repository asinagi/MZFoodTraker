# Google Cloud 배포 가이드 (14일 시연 운영)

GCP-DEPLOY-1. 브랜치 `deploy/gcp`. 실제 인증정보 값은 이 문서와 Git에 없습니다.

## 1. 구조

```
[브라우저] ──HTTPS(443)──> 34.64.236.178 (고정 IP)  https://34-64-236-178.sslip.io
   GCE VM mzfoodtraker (asia-northeast3-a, e2-standard-2 2 vCPU / 8 GB, Ubuntu 24.04 x86-64, pd-balanced 100 GB, 일반 VM)
     caddy   80/443만 공개. 인증서 자동 발급·갱신, HTTP→HTTPS
       └─> app (8080, 비공개)  gateway + 관리 서버 + B8 앱 API (deploy/app)
             └─> oracle (1521, 비공개 내부망, 인터넷 차단)  Oracle AI Database 26ai Free, MZ_APP, NOARCHIVELOG
     볼륨: oracle-data(DB), app-data(식품안전나라·승인 기록·수집 원장), caddy-data(인증서)
     백업: /srv/mzfoodtraker/backup (Data Pump + 무결성 스냅샷 + 앱 볼륨)
```

| 항목 | 값 |
| --- | --- |
| 프로젝트 | `mzfoodtraker-5622` (결제 계정: 무료 체험) |
| 방화벽 | `mz-allow-web` tcp:80,443 → 태그 `mz-web`; `default-allow-ssh` tcp:22; RDP 규칙 삭제. 1521·8000·8020·8080 규칙 없음 |
| 서비스 계정 | 없음(`--no-service-account`): VM에서 Google API 권한 없음 |
| 예산 알림 | `mzfoodtraker-50k` 50,000원, 50%·90%·100% 이메일 |
| 관리 화면 | `https://34-64-236-178.sslip.io/admin/` (HTTP Basic, HTTPS에서만; HTTP는 HTTPS로 이동) |

## 2. 관리 명령 (이 PC, PowerShell)

```powershell
$g = "$env:LOCALAPPDATA\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
& $g compute ssh mzfoodtraker --zone asia-northeast3-a --project mzfoodtraker-5622            # 접속
& $g compute ssh mzfoodtraker --zone asia-northeast3-a --project mzfoodtraker-5622 --command "cd /srv/mzfoodtraker/repo && deploy/vm/mz ps"
& $g compute scp <파일> mzfoodtraker:~/ --zone asia-northeast3-a --project mzfoodtraker-5622   # 파일 전송
```

서버의 명령은 모두 `/srv/mzfoodtraker/repo`에서 `deploy/vm/mz <docker compose 명령>`으로 실행합니다(`ps`, `logs --tail 50 app`, `up -d`, `restart app`).

## 3. 처음 배포 (수행 완료, 재현용)

```powershell
# 1) 프로젝트·결제·API
& $g projects create mzfoodtraker-5622 --name MZFoodTraker
& $g billing projects link mzfoodtraker-5622 --billing-account <결제 계정 ID>
& $g services enable compute.googleapis.com cloudbilling.googleapis.com billingbudgets.googleapis.com
# 2) 고정 IP, 방화벽, VM
& $g compute addresses create mz-ip --region asia-northeast3
& $g compute firewall-rules create mz-allow-web --network default --rules tcp:80,tcp:443 --source-ranges 0.0.0.0/0 --target-tags mz-web
& $g compute firewall-rules delete default-allow-rdp --quiet
& $g compute instances create mzfoodtraker --zone asia-northeast3-a --machine-type e2-standard-2 --provisioning-model STANDARD `
    --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud --boot-disk-size 100GB --boot-disk-type pd-balanced `
    --address 34.64.236.178 --tags mz-web --no-service-account --no-scopes --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring
# 3) 예산 알림
& $g billing budgets create --billing-account <결제 계정 ID> --display-name mzfoodtraker-50k --budget-amount 50000KRW `
    --filter-projects projects/mzfoodtraker-5622 --threshold-rule percent=0.5 --threshold-rule percent=0.9 --threshold-rule percent=1.0
```

서버 준비(SSH):

```bash
curl -fsSL https://raw.githubusercontent.com/asinagi/MZFoodTraker/deploy/gcp/deploy/vm/bootstrap.sh -o bootstrap.sh
sudo bash bootstrap.sh --site 34-64-236-178.sslip.io
sudo install -m 640 -o root -g "$(id -gn)" ~/app.env /etc/mzfoodtraker/app.env && rm ~/app.env          # 이 PC에서 deploy/app/make_variables.py로 만든 파일
cd /srv/mzfoodtraker/repo
deploy/vm/mz up -d oracle
deploy/vm/import.sh /srv/mzfoodtraker/backup/<덤프>.dmp /srv/mzfoodtraker/backup/integrity-source.json   # 마지막 줄 "equal": true
deploy/vm/mz build app && deploy/vm/mz up -d
```

## 4. 운영 데이터 전환 (사용자 승인 후)

현재 서버에는 리허설 덤프(2026-12-01 07:35 UTC)가 들어 있습니다. 운영 전환은 최신 데이터를 **새 볼륨**에 넣으므로, 리허설 DB를 지우지 않습니다.

1. 로컬 자동 수집 중지: 관리 화면 → 추적 실행 관리 → 자동 수집 일시 중지 → 진행 중 작업이 없을 때까지 확인 → `scripts\ops\stop-backend.ps1`
2. 이 PC에서 최신 스냅샷과 덤프(읽기 전용):
   ```powershell
   .venv\Scripts\python.exe -B scripts\ops\integrity_snapshot.py --env-file data\oracle-prod\oracle-prod.env --output data\deploy-gcp\integrity-source.json
   wsl -d Ubuntu-24.04 -u root -- bash "/mnt/d/mz 제조기/deploy/vm/export-local.sh"
   ```
3. 전송: `gcloud compute scp data\deploy-gcp\mz_app_<시각>.dmp data\deploy-gcp\integrity-source.json mzfoodtraker:~/` → 서버에서 `/srv/mzfoodtraker/backup/`로 옮김
4. 서버: 앱 정지 → 새 볼륨으로 Oracle 시작 → 가져오기·검증 → 앱 시작
   ```bash
   deploy/vm/mz stop app
   echo MZ_ORACLE_VOLUME=mzfoodtraker_oracle-prod | sudo tee -a /etc/mzfoodtraker/compose.env
   deploy/vm/mz up -d oracle
   deploy/vm/import.sh /srv/mzfoodtraker/backup/mz_app_<시각>.dmp /srv/mzfoodtraker/backup/integrity-source.json
   deploy/vm/mz up -d
   ```
5. 식품안전나라 파일: `gcloud compute scp --recurse data\foodsafety mzfoodtraker:~/foodsafety` → `deploy/vm/mz run --rm --no-deps -v ~/foodsafety:/src:ro app sh -c 'cp -a /src/. /data/foodsafety/'`
6. 원본 보존: 로컬 Oracle `MZ_APP`은 그대로 둡니다. 실패하면 `compose.env`에서 `MZ_ORACLE_VOLUME` 줄을 지워 리허설 볼륨으로 되돌리거나, 로컬 `start-all.ps1`로 돌아갑니다.

## 5. 자동 수집 활성화 (별도 승인 후)

로컬 자동 수집이 꺼진 것을 먼저 확인합니다(한쪽만 수집).

```bash
sudo nano /etc/mzfoodtraker/app.env     # MZ_COLLECTION_MODE=live, B3_LIVE_ENABLED=true, B3_AUTOMATIC_ENABLED=true
deploy/vm/mz up -d app
deploy/vm/mz logs --tail 30 app | grep supervisor   # collection_mode live-automatic / 제외된 수집원과 사유
```

예산은 `start-backend.ps1 -Collect`와 같습니다(RSS 30분, Instagram 음식당 3페이지·7일 신규 해시태그 28개, YouTube 하루 40회, NAVER 하루 100회, 식품안전나라 하루 50회). 상세 화면의 NAVER 즉석 조회도 이때 켜집니다. 일시 중지는 관리 화면 → 추적 실행 관리에서 합니다.

## 6. 업데이트·롤백·백업·종료

```bash
deploy/vm/update.sh              # 최신 origin/deploy/gcp로 빌드·재시작, 비정상이면 이전 커밋으로 자동 복귀
deploy/vm/update.sh <commit>     # 특정 커밋으로 되돌리기
deploy/vm/backup.sh              # 덤프 + 스냅샷 + 앱 볼륨, 최근 7세트
```

종료 순서:
1. 자동 수집 끄기 → `deploy/vm/backup.sh`
2. 이 PC로 받기: `gcloud compute scp "mzfoodtraker:/srv/mzfoodtraker/backup/*_<시각>*" D:\mz-backup\ --zone asia-northeast3-a` → `SHA256SUMS` 확인
3. 백업을 확인한 뒤에만:
   ```powershell
   & $g compute instances delete mzfoodtraker --zone asia-northeast3-a --delete-disks all
   & $g compute addresses delete mz-ip --region asia-northeast3
   ```
   (선택) 프로젝트 전체 종료: `& $g projects delete mzfoodtraker-5622`. 이 단계는 되돌릴 수 없습니다.
