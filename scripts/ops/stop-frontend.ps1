# Stop the mobile frontend (and the mock API if start-frontend.ps1 -Mock started it).
. "$PSScriptRoot\common.ps1"
foreach ($name in 'frontend', 'mock') {
    $id = Get-Pid $name
    if ($id) { Stop-Process -Id $id -Force; Write-Output "frontend: $name stopped (pid $id)" } else { Write-Output "frontend: $name not running" }
    Remove-Item -LiteralPath (Join-Path $RunDir ($name + '.pid')) -ErrorAction SilentlyContinue
}
