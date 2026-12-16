$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot
$python = (Get-Command python).Source
& $python "scripts\build_static.py" *>> "runtime\publish.log"
git add data\exports data\source_health.json data\templates
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
    $snapshot = Get-Date -Format "yyyy-MM-dd HH:mm"
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    git commit -m "Update public market snapshot $snapshot" 2>&1 | Out-File -Append -Encoding utf8 "runtime\publish.log"
    if ($LASTEXITCODE -ne 0) { throw "git commit failed" }
    git push origin main 2>&1 | Out-File -Append -Encoding utf8 "runtime\publish.log"
    if ($LASTEXITCODE -ne 0) { throw "git push failed" }
    $ErrorActionPreference = $previousPreference
}

