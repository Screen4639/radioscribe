# Removes the Scheduled Tasks created by install_autostart.ps1.

Unregister-ScheduledTask -TaskName "RadioScribe Pipeline" -Confirm:$false -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName "RadioScribe Dashboard" -Confirm:$false -ErrorAction SilentlyContinue

Write-Host "Removed RadioScribe auto-start tasks (if they existed)."
