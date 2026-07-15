# Restart-on-exit supervisor for the RadioScribe web dashboard.
# Registered as a Scheduled Task action by install_autostart.ps1.

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$logDir = Join-Path $root "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$supervisorLog = Join-Path $logDir "supervisor_webapp.log"

while ($true) {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        "$(Get-Date -Format o) python not found on PATH -- retrying in 60s" | Add-Content -Path $supervisorLog
        Start-Sleep -Seconds 60
        continue
    }

    "$(Get-Date -Format o) starting webapp.py" | Add-Content -Path $supervisorLog
    python webapp.py --config config.yaml
    "$(Get-Date -Format o) webapp.py exited with code $LASTEXITCODE -- restarting in 5s" | Add-Content -Path $supervisorLog
    Start-Sleep -Seconds 5
}
