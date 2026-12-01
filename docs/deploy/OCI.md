# Oracle Cloud(OCI) 배포 가이드 (14일 시연 운영, Always Free)

OCI-DEPLOY-1. 브랜치 `deploy/oci`. 실제 인증정보 값은 이 문서와 Git에 없습니다.

## 1. 구조

```
[브라우저] ──HTTPS(443)──> VM 공인 IP (Ampere A1, Ubuntu 24.04 aarch64)
                            caddy   80/443만 공개. 인증서 자동 발급·갱신, HTTP→HTTPS
                              └─> app (8080, 비공개)  Railway와 같은 이미지: gateway + 관리 서버 + B8 앱 API
                                    └─> oracle (1521, 비공개 내부망, 인터넷 차단)  Oracle AI Database 26ai Free, MZ_APP
                            볼륨: oracle-data(DB), app-data(식품안전나라·승인 기록), caddy-data(인증서)
                            백업: /srv/mzfoodtraker/backup (Data Pump + 무결성 스냅샷 + 앱 볼륨)
```

- Oracle은 로컬과 같은 공식 이미지 `container-registry.oracle.com/database/free`(26ai Free, 23.26.x)입니다. 이 이미지는 amd64와 arm64를 모두 제공합니다.
- 데이터는 Data Pump(논리 형식, CPU 아키텍처 무관)로만 옮깁니다. 데이터 파일은 복사하지 않습니다.
- 관리 화면은 `https://<주소>/admin/`(HTTP Basic 인증)입니다. DB 포트와 내부 앱 포트는 인터넷에 공개되지 않습니다.

## 2. OCI 콘솔에서 직접 하는 작업

화면 이름은 2026-12 기준입니다.

### 2-1. 가입 (Free Tier)
1. https://www.oracle.com/cloud/free/ → **Start for free**
2. 국가 `South Korea`, 이름·이메일 입력 → 이메일 인증
3. **Home Region**: `South Korea North (Chuncheon)` 또는 `South Korea Central (Seoul)`. 가입 후에는 바꿀 수 없고, Always Free VM은 홈 리전에만 만들 수 있습니다.
4. 카드 인증(본인 확인용 소액 승인 후 취소). 체험판 $300 크레딧(30일)이 함께 지급됩니다.
5. **Upgrade to Pay As You Go는 누르지 마세요.** 업그레이드하지 않으면 과금되지 않습니다.

### 2-2. 과금 알림(안전장치)
☰ → **Billing & Cost Management** → **Budgets** → **Create Budget** → 이름 `mz-guard`, 금액 `1`(USD), 알림 이메일 → **Create**

### 2-3. VM 만들기
1. ☰ → **Compute** → **Instances** → **Create instance**
2. Name `mzfoodtraker`
3. **Image and shape** → **Change image** → `Canonical Ubuntu` 24.04 → **Change shape** → **Ampere** → `VM.Standard.A1.Flex` → OCPU `2`, Memory `8` GB. "Always Free-eligible" 표시를 확인합니다.
4. **Networking**: Create new virtual cloud network(기본값) / **Assign a public IPv4 address** 체크
5. **Add SSH keys**: **Generate a key pair for me** → **Save private key**(`ssh-key-*.key` 저장. 잃어버리면 접속할 수 없음)
6. **Boot volume**: 기본값(약 47~50GB, Always Free 블록 스토리지 200GB 안)
7. **Create** → 상태가 RUNNING이 되면 **Public IP address**를 적어 둡니다(예: `203.0.113.10`).
   - "Out of capacity"가 나오면 다른 Availability Domain을 고르거나, 시간을 두고 다시 시도하거나, `1 OCPU / 6 GB`로 줄입니다.

### 2-4. 방화벽(보안 목록)
인스턴스 화면 → **Subnet** 링크 → **Security Lists** → `Default Security List…` → **Add Ingress Rules**:
- Source CIDR `0.0.0.0/0`, TCP, Destination port `80`
- Source CIDR `0.0.0.0/0`, TCP, Destination port `443`

22(SSH)는 기본으로 열려 있습니다. 가능하면 SSH 규칙의 Source를 내 IP(`x.x.x.x/32`)로 바꿉니다. **1521은 추가하지 마세요.**

### 2-5. 접속 주소
도메인이 없으면 `<IP의 점을 하이픈으로>.sslip.io`를 씁니다(예: `203-0-113-10.sslip.io`). 별도 가입 없이 IP로 풀리는 이름이며, Caddy가 이 이름으로 HTTPS 인증서를 받습니다. 자기 도메인이 있으면 A 레코드를 VM IP로 지정하고 그 이름을 씁니다.

## 3. 이 PC에서 준비 (PowerShell)

운영 데이터를 옮길 때는 먼저 로컬 자동 수집을 멈춥니다(관리 화면 → 추적 실행 관리 → 자동 수집 일시 중지). 내보낸 뒤 로컬에 새로 쌓이는 행은 서버로 넘어가지 않기 때문입니다.

```powershell
cd "D:\mz 제조기"
$site = "203-0-113-10.sslip.io"     # 2-5의 주소
.venv\Scripts\python.exe -B deploy\railway\make_variables.py --target oci --public-host $site   # data\deploy-oci\app.env
.venv\Scripts\python.exe -B scripts\ops\integrity_snapshot.py --env-file data\oracle-prod\oracle-prod.env --output data\deploy-oci\integrity-source.json
wsl -d Ubuntu-24.04 -u root -- bash "/mnt/d/mz 제조기/deploy/oci/export-local.sh"   # → data\deploy-oci\mz_app_<시각>.dmp (읽기 전용)
```

`app.env`에는 관리자 비밀번호(`MZ_ADMIN_PASSWORD`, 새로 생성)와 API 키가 들어 있습니다. 메신저로 보내지 말고 `scp`로만 옮기세요.

파일 전송(Windows 기본 OpenSSH):

```powershell
$key = "C:\Users\<사용자>\Downloads\ssh-key-2026-12-01.key"
$ip = "203.0.113.10"
scp -i $key data\deploy-oci\app.env data\deploy-oci\integrity-source.json data\deploy-oci\mz_app_<시각>.dmp ubuntu@${ip}:~/
scp -i $key -r data\foodsafety ubuntu@${ip}:~/foodsafety
ssh -i $key ubuntu@$ip
```

## 4. SSH 접속 후 실행 명령

```bash
# 1) 서버 준비 (Docker, 방화벽 80/443, SSH 키 전용, 로그 제한, 코드 받기)
curl -fsSL https://raw.githubusercontent.com/asinagi/MZFoodTraker/deploy/oci/deploy/oci/bootstrap.sh -o bootstrap.sh
sudo bash bootstrap.sh --site 203-0-113-10.sslip.io
exit                                   # docker 그룹 적용을 위해 한 번 재접속
ssh -i <key> ubuntu@<ip>

# 2) 설정과 이전 파일 배치
sudo install -m 600 ~/app.env /etc/mzfoodtraker/app.env
sudo install -m 640 -g ubuntu ~/mz_app_<시각>.dmp ~/integrity-source.json /srv/mzfoodtraker/backup/
cd /srv/mzfoodtraker/repo

# 3) DB 시작 → 가져오기 → 검증 (첫 시작은 DB 생성에 수 분)
deploy/oci/mz up -d oracle
deploy/oci/import.sh /srv/mzfoodtraker/backup/mz_app_<시각>.dmp /srv/mzfoodtraker/backup/integrity-source.json
#   마지막 줄 {"tables": 52, ..., "equal": true, "differences": []} 이어야 합니다. MZ_APP이 이미 있으면 거부(exit 3).

# 4) 식품안전나라 기록을 앱 볼륨으로
deploy/oci/mz build app
deploy/oci/mz run --rm --no-deps -v ~/foodsafety:/src:ro app sh -c 'mkdir -p /data/foodsafety && cp -a /src/. /data/foodsafety/'

# 5) 전체 시작
deploy/oci/mz up -d
deploy/oci/mz ps
deploy/oci/mz logs --tail 20 app       # {"gateway": "listening" ...}, collection_mode off
```

재부팅하면 Docker가 세 컨테이너를 자동으로 다시 시작합니다(`restart: unless-stopped`).

## 5. 접속과 검증

| 확인 | 방법 | 기대값 |
| --- | --- | --- |
| HTTPS·헬스 | `https://203-0-113-10.sslip.io/healthz` | `{"status": "ok"}`, 자물쇠 표시 |
| 홈·검색·상세 | `/` → 메뉴 탐색 → `두쫀` → 상세 30일 | 실제 음식 목록, 출처별 관측 |
| 출처별 상태 | 자료 안내 | RSS·Instagram 마지막 성공 시각, YouTube 정책 비활성, NAVER 비저장 |
| 식품안전나라 | 두쫀쿠 → 공공데이터 신고 제품 | 42건 |
| 관리 | `/admin/` | 로그인 창 → `app.env`의 `MZ_ADMIN_USER`/`MZ_ADMIN_PASSWORD` |
| 비공개 확인 | 내 PC에서 `Test-NetConnection <ip> -Port 1521` | 실패해야 정상 |
| 데이터 일치 | `deploy/oci/verify.sh /srv/mzfoodtraker/backup/integrity-source.json` | `equal: true`(수집을 켜기 전) |

## 6. 자동 수집 활성화 (사용자 승인 후)

이 서버와 로컬 PC가 같은 계정으로 동시에 수집하면 안 됩니다. 로컬 수집을 끈 상태에서 진행합니다.

```bash
sudo nano /etc/mzfoodtraker/app.env
#   MZ_COLLECTION_MODE=live
#   B3_LIVE_ENABLED=true
#   B3_AUTOMATIC_ENABLED=true        # 먼저 false로 두면 live-manual(요청이 자동으로 나가지 않음)
#   MZ_FOODSAFETY_AUTO=true          # 선택: 승인 음식마다 1회 조회 후 캐시
deploy/oci/mz up -d app
deploy/oci/mz logs --tail 30 app | grep supervisor   # collection_mode live-automatic, 제외된 수집원과 사유
```

- 예산과 주기는 코드와 `app.env`의 값 그대로입니다(RSS 30분, Instagram 7일 신규 해시태그 28개, YouTube·NAVER 일일 한도).
- 일시 중지: 관리 화면 → 추적 실행 관리 → 자동 수집 일시 중지.
- 끄기: `B3_AUTOMATIC_ENABLED=false` 후 `deploy/oci/mz up -d app`.

## 7. 업데이트와 롤백

```bash
cd /srv/mzfoodtraker/repo
deploy/oci/update.sh               # GitHub의 최신 deploy/oci로 빌드·재시작. 헬스체크 실패 시 이전 커밋으로 자동 복귀
deploy/oci/update.sh <commit>      # 특정 커밋으로 되돌리기
```

데이터는 볼륨에 있어 업데이트나 롤백의 영향을 받지 않습니다. GitHub Actions 자동 배포는 검토했지만 채택하지 않았습니다. 14일 운영에는 서버 SSH를 GitHub 러너 전체 IP에 열어야 하는 위험이 이점보다 큽니다.

## 8. 백업, 운영 종료

```bash
deploy/oci/backup.sh               # /srv/mzfoodtraker/backup 에 mz_app_<시각>.dmp, integrity_<시각>.json, app-data_<시각>.tgz (최근 7세트 유지)
```

매일 자동 백업(선택): `crontab -e` → `30 18 * * * /srv/mzfoodtraker/repo/deploy/oci/backup.sh >> /srv/mzfoodtraker/backup/cron.log 2>&1`(매일 03:30 KST)

종료 순서:
1. 자동 수집 끄기(6절) → `deploy/oci/backup.sh`
2. 이 PC로 받기: `scp -i $key "ubuntu@${ip}:/srv/mzfoodtraker/backup/*_<시각>*" D:\mz-backup\`, `SHA256SUMS`로 확인
3. (선택) 로컬 Oracle로 되돌릴 때는 별도 승인 후 진행합니다. 로컬 `MZ_APP`을 바꾸는 작업입니다.
4. 백업을 확인한 뒤에만: `deploy/oci/mz down`(컨테이너만 제거) → OCI 콘솔 → Instance → **More actions → Terminate** → "Permanently delete the attached boot volume" 체크. 이 단계는 되돌릴 수 없습니다.
