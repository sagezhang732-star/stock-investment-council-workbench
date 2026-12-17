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
    -Description "Stock investment workbench: trigger daily at 22:00; execute only on Shanghai trading days. Run the full chain and refresh Overview, Expert Screening, Composite Scoring, Paper Tracking, Process Info, CSVs and the public snapshot." `
    -Force | Out-Null
Write-Host "Registered StockInvestmentWorkbenchDaily: trigger daily at 22:00; execute the full workbench chain only on trading days."
