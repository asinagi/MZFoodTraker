# One command for a demo on real data: Oracle -> admin server + B8 app API -> mobile frontend. No collector, no scheduler.
# Each step stops here if it fails. Already running parts are reported and left as they are.
param([switch]$Collect)  # -Collect: also turn on the approved automatic collection
. "$PSScriptRoot\common.ps1"
& "$PSScriptRoot\start-oracle.ps1"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if ((Get-Pid 'admin') -and (Get-Pid 'app')) { Write-Output 'backend: already running' }
else { & "$PSScriptRoot\start-backend.ps1" -Collect:$Collect; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }
if (Get-Pid 'frontend') { Write-Output 'frontend: already running' }
else { & "$PSScriptRoot\start-frontend.ps1"; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }
Write-Output ''
Write-Output '사용자 화면(모바일):  http://127.0.0.1:8088'
Write-Output '관리자 화면:          http://127.0.0.1:8000  (관리 토큰: data\ops-prod\run\admin-token)'
Write-Output '앱 API:               http://127.0.0.1:8020/api/v1/health'
Write-Output '종료: powershell -ExecutionPolicy Bypass -File scripts\ops\stop-all.ps1'
