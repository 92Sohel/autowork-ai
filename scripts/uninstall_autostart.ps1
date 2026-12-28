# Removes AutoWork AI from Windows Startup.
$startupDir = [Environment]::GetFolderPath("Startup")
$shortcutPath = Join-Path $startupDir "AutoWork AI.lnk"
if (Test-Path $shortcutPath) {
    Remove-Item $shortcutPath -Force
    Write-Host "Removed auto-start shortcut: $shortcutPath"
} else {
    Write-Host "No auto-start shortcut found at: $shortcutPath"
}
