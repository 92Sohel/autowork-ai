' Silent background launcher for AutoWork AI (zero PowerShell / VS Code window)
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
batPath = fso.BuildPath(scriptDir, "start_autowork.bat")
WshShell.Run Chr(34) & batPath & Chr(34), 0, False
