$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot
if (-not (Test-Path "runtime")) {
    New-Item -ItemType Directory -Path "runtime" | Out-Null
}
$python = (Get-Command python).Source
& $python "run_workbench.py" *> "runtime\server.log"

