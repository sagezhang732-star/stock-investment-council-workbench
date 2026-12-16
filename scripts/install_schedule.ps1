$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$scriptPath = Join-Path $projectRoot "scripts\run_daily.ps1"
$powershellPath = (Get-Command powershell.exe).Source
$action = New-ScheduledTaskAction `
    -Execute $powershellPath `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$scriptPath`""
$trigger = New-ScheduledTaskTrigger -Daily -At "22:00"
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopIfGoingOnBatteries `
    -AllowStartIfOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3)
Register-ScheduledTask `
    -TaskName "StockInvestmentWorkbenchDaily" `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Stock investment workbench: run at 22:00 only when the Shanghai trading calendar says today is a trading day." `
    -Force | Out-Null
Write-Host "Registered StockInvestmentWorkbenchDaily at 22:00."
