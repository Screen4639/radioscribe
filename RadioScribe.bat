@echo off
REM Double-click launcher: starts the transcription pipeline, dashboard, and
REM Cloudflare Tunnel (remote access) with NO visible console windows
REM (pythonw.exe -- a GUI-subsystem Python that never allocates a console;
REM the tunnel runs hidden via PowerShell), then opens the dashboard in your
REM browser. Startup/runtime failures still land in logs\radioscribe_app.log
REM and logs\webapp_app.log even with no console attached.
REM
REM For troubleshooting with visible consoles instead, use
REM RadioScribe-debug.bat, or flip the console toggle in the dashboard's
REM Preferences page (that toggle only affects actions launched *from* a
REM running dashboard, e.g. Restart/Scan -- not this initial launch).
REM
REM Safe to double-click if RadioScribe is already running -- radioscribe.py
REM refuses to start a second live watcher and just prints an error to its
REM log instead of launching a duplicate capture-tool instance. The tunnel
REM start below is similarly guarded (skipped if cloudflared.exe is already
REM running) since cloudflared has no such check of its own.

cd /d "%~dp0"

REM RadioScribe never needs the internet after the Whisper model has been
REM downloaded once (see: python radioscribe.py --download-model) -- this
REM must be set here, before the process starts, not inside radioscribe.py,
REM since huggingface_hub reads it into a module-level constant at import
REM time and a later os.environ assignment would be too late to matter.
set HF_HUB_OFFLINE=1

start "" pythonw.exe radioscribe.py
ping -n 2 127.0.0.1 >nul

start "" pythonw.exe webapp.py
ping -n 3 127.0.0.1 >nul

REM Cloudflare Tunnel -- remote access at your configured tunnel hostname (see config.yml).
REM Runs hidden via PowerShell (cloudflared.exe is a console app, so a plain
REM "start" would pop a visible window); logs to cloudflared.log/.err.log
REM next to the exe.
tasklist /FI "IMAGENAME eq cloudflared.exe" 2>NUL | find /I "cloudflared.exe" >NUL
if errorlevel 1 (
    start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%USERPROFILE%\OneDrive\Apps\Cloudflare\cloudflared.exe' -ArgumentList 'tunnel','--config','%USERPROFILE%\OneDrive\Apps\Cloudflare\config.yml','run' -WorkingDirectory '%USERPROFILE%\OneDrive\Apps\Cloudflare' -WindowStyle Hidden -RedirectStandardOutput '%USERPROFILE%\OneDrive\Apps\Cloudflare\cloudflared.log' -RedirectStandardError '%USERPROFILE%\OneDrive\Apps\Cloudflare\cloudflared.err.log'"
)

start "" http://localhost:8420
