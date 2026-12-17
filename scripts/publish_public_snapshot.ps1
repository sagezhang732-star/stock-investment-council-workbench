$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot
$python = (Get-Command python).Source
& $python "scripts\build_static.py" *>> "runtime\publish.log"
if ($LASTEXITCODE -ne 0) {
    Add-Content -Path "runtime\publish.log" -Value "Static build failed with exit code $LASTEXITCODE."
    exit $LASTEXITCODE
}

function Invoke-WorkbenchPush {
    # Try the configured network first. If it fails, retry with GitHub edge addresses.
    # These options apply only to this git process and do not change the user's proxy settings.
    $attempts = @(
        @{ Name = "default"; Options = @("-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20") },
        @{ Name = "github-edge-1"; Options = @("-c", "http.proxy=", "-c", "https.proxy=", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20", "-c", "http.curloptResolve=github.com:443:140.82.114.3") },
        @{ Name = "github-edge-2"; Options = @("-c", "http.proxy=", "-c", "https.proxy=", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20", "-c", "http.curloptResolve=github.com:443:140.82.113.4") },
        @{ Name = "github-edge-3"; Options = @("-c", "http.proxy=", "-c", "https.proxy=", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20", "-c", "http.curloptResolve=github.com:443:140.82.112.4") },
        @{ Name = "github-edge-4"; Options = @("-c", "http.proxy=", "-c", "https.proxy=", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20", "-c", "http.curloptResolve=github.com:443:140.82.114.4") }
    )
    $previousErrorPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        foreach ($attempt in $attempts) {
            Add-Content -Path "runtime\publish.log" -Value "Pushing public snapshot ($($attempt.Name))..."
            $arguments = @($attempt.Options) + @("push", "origin", "main")
            & git @arguments *>> "runtime\publish.log"
            if ($LASTEXITCODE -eq 0) {
                return
            }
            Add-Content -Path "runtime\publish.log" -Value "Push attempt $($attempt.Name) failed with exit code $LASTEXITCODE."
        }
        throw "All public snapshot push attempts failed; local commit is preserved for the next run."
    } finally {
        $ErrorActionPreference = $previousErrorPreference
    }
}

git add data\exports data\source_health.json data\templates
if ($LASTEXITCODE -ne 0) { throw "git add failed" }
git diff --cached --quiet
$stageDiff = $LASTEXITCODE
if ($stageDiff -gt 1) { throw "git diff failed" }
if ($stageDiff -eq 1) {
    $snapshot = Get-Date -Format "yyyy-MM-dd HH:mm"
    & git commit -m "Update public market snapshot $snapshot" 2>&1 | Out-File -Append -Encoding utf8 "runtime\publish.log"
    if ($LASTEXITCODE -ne 0) { throw "git commit failed" }
}

# Push a previously committed snapshot even when this run produced no new files.
$ahead = [int](& git rev-list --count origin/main..HEAD)
if ($LASTEXITCODE -ne 0) { throw "git rev-list failed" }
if ($ahead -gt 0) {
    Invoke-WorkbenchPush
}

