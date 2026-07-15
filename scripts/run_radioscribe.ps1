# Restart-on-exit supervisor for the RadioScribe transcription pipeline.
# Registered as a Scheduled Task action by install_autostart.ps1 -- if
# radioscribe.py exits for any reason (crash, unhandled error), this loop
# relaunches it after a short delay instead of leaving the pipeline down.

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$logDir = Join-Path $root "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$supervisorLog = Join-Path $logDir "supervisor_radioscribe.log"

while ($true) {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        "$(Get-Date -Format o) python not found on PATH -- retrying in 60s" | Add-Content -Path $supervisorLog
        Start-Sleep -Seconds 60
        continue
    }

    "$(Get-Date -Format o) starting radioscribe.py" | Add-Content -Path $supervisorLog
    python radioscribe.py --config config.yaml
    "$(Get-Date -Format o) radioscribe.py exited with code $LASTEXITCODE -- restarting in 5s" | Add-Content -Path $supervisorLog
    Start-Sleep -Seconds 5
}
