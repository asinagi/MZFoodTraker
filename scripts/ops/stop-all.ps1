# Stop everything start-all.ps1 started, in reverse order (frontend -> backend -> Oracle, clean 120 s shutdown).
param([switch]$KeepOracle)
. "$PSScriptRoot\common.ps1"
& "$PSScriptRoot\stop-frontend.ps1"
& "$PSScriptRoot\stop-backend.ps1"
if (-not $KeepOracle) { & "$PSScriptRoot\stop-oracle.ps1" }
