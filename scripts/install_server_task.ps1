$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonw = (Get-Command pythonw.exe).Source
$entry = Join-Path $projectRoot "run_workbench.py"
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction `
    -Execute $pythonw `
    -Argument "`"$entry`"" `
    -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Days 30)
Register-ScheduledTask `
    -TaskName "StockInvestmentWorkbenchServer" `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Start the local stock workbench server at user logon." `
    -Force | Out-Null
Write-Host "Registered StockInvestmentWorkbenchServer at user logon."
