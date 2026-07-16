@echo off
REM Double-click launcher: starts the transcription pipeline and dashboard
REM with NO visible console windows (pythonw.exe -- a GUI-subsystem Python
REM that never allocates a console), then opens the dashboard in your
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
REM log instead of launching a duplicate capture-tool instance.

cd /d "%~dp0"

start "" pythonw.exe radioscribe.py
ping -n 2 127.0.0.1 >nul

start "" pythonw.exe webapp.py
ping -n 3 127.0.0.1 >nul

start "" http://localhost:8420
