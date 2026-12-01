# Start the admin server and the B8 app API on the production schema (local addresses only, no collector, no scheduler).
# -Collect: owner-approved continuous collection (RSS every 30 min, due tracking targets, budgets below). Without it: no collector.
param([int]$AdminPort = 8000, [int]$AppPort = 8020, [switch]$Collect)
. "$PSScriptRoot\common.ps1"
if ($Collect) {
    # After the cloud cutover the same keys must never collect from two places: this marker blocks -Collect here for good.
    $moved = Join-Path $RunDir 'collection-moved-to-cloud'
    if (Test-Path -LiteralPath $moved) {
        Write-Output 'backend: collection now runs on the cloud server (data\ops-prod\run\collection-moved-to-cloud). Not starting a local collector.'
        Write-Output 'backend: start without -Collect for a read-only local view; remove the marker only if the owner moves collection back.'
        exit 3
    }
}
Import-ProductionEnv
$adminArgs = @('-B', '-m', 'food_trends', '--backend', 'oracle-production', '--no-schedulers')
if ($Collect) {
    $registry = Join-Path $OpsDir 'registry.json'
    if (-not (Test-Path -LiteralPath $registry)) { Write-Output 'backend: data\ops-prod\registry.json (live approval) is missing'; exit 2 }
    # The approved operating budget (2026-12-01). Lower a value here to tighten it; the providers' own limits always win.
    $env:B3_LIVE_ENABLED = 'true'; $env:B3_AUTOMATIC_ENABLED = 'true'
    $env:B3_EXCLUSIVE_SOURCES = 'google_trends_rss,instagram_graph,youtube,naver_datalab'
    $env:COLLECT_INTERVAL_SECONDS = '1800'          # RSS every 30 minutes
    $env:INSTAGRAM_MAX_PAGES = '3'                  # per food and run
    $env:INSTAGRAM_SEARCH_SOFT_LIMIT = '28'         # new unique hashtags per 7 days (provider limit 30)
    $env:YOUTUBE_DAILY_SEARCH_LIMIT = '40'; $env:YOUTUBE_MAX_PAGES = '1'
    $env:NAVER_DATALAB_DAILY_LIMIT = '100'
    $env:FOODSAFETY_LEDGER = (Join-Path $RunDir 'foodsafety-daily.json'); $env:FOODSAFETY_DAILY_LIMIT = '50'  # daily refresh of every approved food
    $env:NAVER_SEARCH_LEDGER = (Join-Path $RunDir 'naver-search-daily.json'); $env:NAVER_SEARCH_DAILY_LIMIT = '100'  # admin-only candidate check, nothing stored
    $env:MZ_RETENTION_LOG = (Join-Path $LogDir 'retention.jsonl')  # hourly retention runs: counts, reason, retention days, basis time
    $adminArgs = @('-B', '-m', 'food_trends', '--backend', 'oracle-production', '--execution-mode', 'live', '--execution-registry', ('"{0}"' -f $registry), '--execution-automatic')  # quoted: the path may hold a space
}
foreach ($name in 'admin', 'app') { if (Get-Pid $name) { Write-Output "backend: $name already running (pid $(Get-Pid $name)); not started twice"; exit 2 } }
foreach ($port in $AdminPort, $AppPort) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) { Write-Output "backend: port $port is in use"; exit 2 }
}
$status = Get-ProductionStatus
if (-not ($status -and $status.ready)) { Write-Output 'backend: production schema not ready (run start-oracle.ps1)'; exit 2 }
$tokenFile = Join-Path $RunDir 'admin-token'
if (-not (Test-Path -LiteralPath $tokenFile)) { Set-Content -LiteralPath $tokenFile -Value ([guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')) }
$env:MZ_ADMIN_TOKEN = (Get-Content -LiteralPath $tokenFile)
$env:PORT = [string]$AdminPort
$admin = Start-Process -FilePath $Python -ArgumentList $adminArgs -WorkingDirectory $Root `
    -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $LogDir 'admin.log') -RedirectStandardError (Join-Path $LogDir 'admin.err.log')
Set-Content -LiteralPath (Join-Path $RunDir 'admin.pid') -Value $admin.Id
$appArgs = @('-B', '-m', 'food_trends.app_api', '--store', 'oracle-production', '--port', "$AppPort")
if ($Collect) { $appArgs += '--naver-ondemand' }  # the detail screen's NAVER button (no storage, daily limit)
$app = Start-Process -FilePath $Python -ArgumentList $appArgs `
    -WorkingDirectory $Root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $LogDir 'app.log') -RedirectStandardError (Join-Path $LogDir 'app.err.log')
Set-Content -LiteralPath (Join-Path $RunDir 'app.pid') -Value $app.Id
$deadline = (Get-Date).AddSeconds(90)
do {
    Start-Sleep -Seconds 2
    $codes = @((Test-Http "http://127.0.0.1:$AdminPort/api/status"), (Test-Http "http://127.0.0.1:$AppPort/api/v1/health"))
} until (($codes[0] -eq 200 -and $codes[1] -eq 200) -or (Get-Date) -gt $deadline -or -not (Get-Pid 'admin') -or -not (Get-Pid 'app'))
if ($codes[0] -ne 200 -or $codes[1] -ne 200) { Write-Output ('backend: NOT HEALTHY admin={0} app={1} (see data\ops-prod\logs)' -f $codes[0], $codes[1]); exit 2 }
Write-Output "backend: admin http://127.0.0.1:$AdminPort  app http://127.0.0.1:$AppPort/api/v1  (production schema $($env:ORACLE_PRODUCTION_SCHEMA))"
if ($Collect) { Write-Output 'backend: AUTOMATIC COLLECTION ON (RSS 30 min, Instagram 1 h x 3 pages, YouTube 6 h). Pause/resume: admin screen, execution panel' }
