# Installs AutoWork AI to start silently in the background whenever Windows signs in.
$ErrorActionPreference = "Stop"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbsPath = Join-Path $scriptDir "start_autowork.vbs"
$startupDir = [Environment]::GetFolderPath("Startup")
if ([string]::IsNullOrWhiteSpace($startupDir)) {
    $startupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
}
$shortcutPath = Join-Path $startupDir "AutoWork AI.lnk"

$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($shortcutPath)
$shortcut.TargetPath = "wscript.exe"
$shortcut.Arguments = "`"$vbsPath`""
$shortcut.WorkingDirectory = $scriptDir
$shortcut.Description = "Start AutoWork AI silently in the background on login"
$shortcut.Save()

Write-Host "Auto-start installed: $shortcutPath"
Write-Host "AutoWork AI will now launch silently at http://127.0.0.1:8000 every time you sign in."
Write-Host "Server logs: backend\data\autowork_server.log"
