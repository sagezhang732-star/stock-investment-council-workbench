$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot
$python = (Get-Command python).Source
& $python "scripts\build_static.py" *>> "runtime\publish.log"
git add data\exports data\source_health.json data\templates
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
    $snapshot = Get-Date -Format "yyyy-MM-dd HH:mm"
    git commit -m "Update public market snapshot $snapshot" *>> "runtime\publish.log"
    git push origin main *>> "runtime\publish.log"
}

