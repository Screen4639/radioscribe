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

start "RadioScribe Pipeline" cmd /k python radioscribe.py
ping -n 2 127.0.0.1 >nul

start "RadioScribe Dashboard" cmd /k python webapp.py
ping -n 3 127.0.0.1 >nul

start "" http://localhost:8420
