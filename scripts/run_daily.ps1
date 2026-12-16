$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot
if (-not (Test-Path "runtime")) {
    New-Item -ItemType Directory -Path "runtime" | Out-Null
}
$python = (Get-Command python).Source
& $python "run_daily.py" *>> "runtime\daily.log"
$runExitCode = $LASTEXITCODE
if ($runExitCode -eq 2) {
    Add-Content -Path "runtime\daily.log" -Value "Non-trading day: screening and publishing skipped."
    exit 0
}
if ($runExitCode -ne 0) {
    exit $runExitCode
}
try {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\publish_public_snapshot.ps1" *>> "runtime\daily.log"
} catch {
    Add-Content -Path "runtime\daily.log" -Value "Public snapshot publish failed: $($_.Exception.Message)"
}

