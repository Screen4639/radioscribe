@echo off
REM Debug launcher: starts the transcription pipeline and dashboard, each in
REM its own VISIBLE console window (so you can watch their logs live / close
REM them individually), then opens the dashboard in your browser.
REM
REM Use this instead of RadioScribe.bat when troubleshooting -- normal
REM operation (RadioScribe.bat) runs with no console windows at all.
REM
REM Safe to double-click if RadioScribe is already running -- radioscribe.py
REM refuses to start a second live watcher and just prints an error in its
REM console window instead of launching a duplicate capture-tool instance.

cd /d "%~dp0"

REM See RadioScribe.bat for why this must be set here, before the process
REM starts, rather than inside radioscribe.py itself.
set HF_HUB_OFFLINE=1

start "RadioScribe Pipeline" cmd /k python radioscribe.py
ping -n 2 127.0.0.1 >nul

start "RadioScribe Dashboard" cmd /k python webapp.py
ping -n 3 127.0.0.1 >nul

REM Cloudflare Tunnel -- remote access at your configured tunnel hostname (see config.yml).
REM Skipped if already running (cloudflared has no instance guard of its own).
tasklist /FI "IMAGENAME eq cloudflared.exe" 2>NUL | find /I "cloudflared.exe" >NUL
if errorlevel 1 (
    start "RadioScribe Tunnel" cmd /k "%USERPROFILE%\OneDrive\Apps\Cloudflare\cloudflared.exe" tunnel --config "%USERPROFILE%\OneDrive\Apps\Cloudflare\config.yml" run
)

start "" http://localhost:8420
