' ==============================================================================
' EdgeMind - Silent Unified Dashboard Starter (Backend + Frontend + Browser)
' Executes start_edgemind_dashboard.ps1 with SW_HIDE (0) so no terminal window
' flashes during startup.
' ==============================================================================
Option Explicit

Dim fso, scriptDir, psScript, wshShell, cmd

Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
psScript = fso.BuildPath(scriptDir, "start_edgemind_dashboard.ps1")

If Not fso.FileExists(psScript) Then
    MsgBox "EdgeMind dashboard launcher script not found: " & psScript, vbCritical, "EdgeMind Error"
    WScript.Quit 1
End If

Set wshShell = CreateObject("WScript.Shell")
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & psScript & """ -Silent"
wshShell.Run cmd, 0, False
