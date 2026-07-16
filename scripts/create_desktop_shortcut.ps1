# One-time setup: creates a "RadioScribe" shortcut on your Desktop pointing
# at RadioScribe.bat, so day-to-day you never need PowerShell again -- just
# double-click the desktop icon.
#
# Run once: powershell -ExecutionPolicy Bypass -File scripts\create_desktop_shortcut.ps1

$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $root "RadioScribe.bat"
$desktop = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktop "RadioScribe.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $target
$shortcut.WorkingDirectory = $root
$shortcut.Description = "Launch RadioScribe (transcription pipeline + web dashboard)"
$shortcut.Save()

Write-Host "Created desktop shortcut: $shortcutPath"
