# Start the mobile frontend with its read-only proxy (local address only). By default it reads the real B8 app API on
# :8020 (start-backend.ps1 first). -Mock starts the synthetic mock API (:8030, no database) and connects to it instead.
param([int]$Port = 8088, [int]$AppPort = 8020, [switch]$Mock)
. "$PSScriptRoot\common.ps1"
if (Get-Pid 'frontend') { Write-Output "frontend: already running (pid $(Get-Pid 'frontend')); not started twice"; exit 2 }
if (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) { Write-Output "frontend: port $Port is in use"; exit 2 }
if ($Mock) {
    $AppPort = 8030
    if (-not (Get-Pid 'mock')) {
        $mockProcess = Start-Process -FilePath $Python -ArgumentList '-B', '-m', 'food_trends.app_mock', '--port', "$AppPort" -WorkingDirectory $Root `
            -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $LogDir 'mock.log') -RedirectStandardError (Join-Path $LogDir 'mock.err.log')
        Set-Content -LiteralPath (Join-Path $RunDir 'mock.pid') -Value $mockProcess.Id
    }
} elseif ((Test-Http "http://127.0.0.1:$AppPort/api/v1/health") -ne 200) {
    Write-Output "frontend: the B8 app API on :$AppPort is not answering (run start-backend.ps1 first, or use -Mock)"; exit 2
}
$web = Start-Process -FilePath $Python -ArgumentList '-B', 'frontend\serve.py', '--port', "$Port", '--api-port', "$AppPort" -WorkingDirectory $Root `
    -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $LogDir 'frontend.log') -RedirectStandardError (Join-Path $LogDir 'frontend.err.log')
Set-Content -LiteralPath (Join-Path $RunDir 'frontend.pid') -Value $web.Id
$deadline = (Get-Date).AddSeconds(90)
do {
    Start-Sleep -Seconds 2
    $code = Test-Http "http://127.0.0.1:$Port/api/v1/health"
} until ($code -eq 200 -or (Get-Date) -gt $deadline -or -not (Get-Pid 'frontend'))
if ($code -ne 200) { Write-Output "frontend: NOT HEALTHY (proxy -> :$AppPort answered $code; see data\ops-prod\logs)"; exit 2 }
$mode = if ($Mock) { 'Mock 가상 데이터' } else { '실제 데이터 (MZ_APP)' }
Write-Output "frontend: http://127.0.0.1:$Port  ($mode, API :$AppPort)"
