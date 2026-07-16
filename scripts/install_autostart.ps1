# Registers Scheduled Tasks that launch RadioScribe's transcription pipeline
# and web dashboard at logon, with zero manual steps after that. Each task
# runs a supervisor script (run_radioscribe.ps1 / run_webapp.ps1) that
# restarts its process if it ever exits, so a crash recovers on its own.
#
# The capture tool (e.g. SDRTrunk) itself is not registered here -- if you set
# capture.auto_launch: true and the correct executable path in config.yaml,
# radioscribe.py already launches and restarts it itself (see ProcessLauncher).
#
# Run this once, normally: powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1

$root = Split-Path -Parent $PSScriptRoot
$pipelineScript = Join-Path $root "scripts\run_radioscribe.ps1"
$webappScript = Join-Path $root "scripts\run_webapp.ps1"

$commonArgs = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File"
$action1 = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "$commonArgs `"$pipelineScript`""
$action2 = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "$commonArgs `"$webappScript`""

$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

try {
    Register-ScheduledTask -TaskName "RadioScribe Pipeline" -Action $action1 -Trigger $trigger -Settings $settings `
        -Description "Watches capture-tool recordings and transcribes calls (RadioScribe)." -Force -ErrorAction Stop | Out-Null

    Register-ScheduledTask -TaskName "RadioScribe Dashboard" -Action $action2 -Trigger $trigger -Settings $settings `
        -Description "Local web dashboard for RadioScribe." -Force -ErrorAction Stop | Out-Null
} catch {
    Write-Host "FAILED to register scheduled tasks: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Try running this script from a normal (non-elevated is usually fine) PowerShell window"
    Write-Host "opened directly on this PC, rather than through a remote/automation session."
    exit 1
}

Write-Host "Installed. Both tasks will start automatically at your next login."
Write-Host ""
Write-Host "To start them right now without logging out:"
Write-Host "  Start-ScheduledTask -TaskName 'RadioScribe Pipeline'"
Write-Host "  Start-ScheduledTask -TaskName 'RadioScribe Dashboard'"
Write-Host ""
Write-Host "To remove auto-start later:"
Write-Host "  powershell -ExecutionPolicy Bypass -File scripts\uninstall_autostart.ps1"
