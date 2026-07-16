@echo off
REM Double-click launcher: starts the transcription pipeline and dashboard,
REM each in its own console window (so you can see their logs / close them
REM individually), then opens the dashboard in your browser.
REM
REM Safe to double-click if RadioScribe is already running -- radioscribe.py
REM refuses to start a second live watcher and just prints an error in its
REM console window instead of launching a duplicate SDRTrunk instance.

cd /d "%~dp0"

start "RadioScribe Pipeline" cmd /k python radioscribe.py
ping -n 2 127.0.0.1 >nul

start "RadioScribe Dashboard" cmd /k python webapp.py
ping -n 3 127.0.0.1 >nul

start "" http://localhost:8420
