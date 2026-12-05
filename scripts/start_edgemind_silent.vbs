' ==============================================================================
' EdgeMind - Silent Background Starter (API + Dashboard Frontend)
' Executes start_edgemind_api.ps1 and start_edgemind_web.ps1 with SW_HIDE (0)
' so no terminal window appears during startup or login.
' ==============================================================================
Option Explicit

Dim fso, scriptDir, psApiScript, psWebScript, wshShell, apiCmd, webCmd

Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
psApiScript = fso.BuildPath(scriptDir, "start_edgemind_api.ps1")
psWebScript = fso.BuildPath(scriptDir, "start_edgemind_web.ps1")

If Not fso.FileExists(psApiScript) Then
    MsgBox "EdgeMind startup script not found: " & psApiScript, vbCritical, "EdgeMind Error"
    WScript.Quit 1
End If

Set wshShell = CreateObject("WScript.Shell")
apiCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & psApiScript & """ -Silent"
wshShell.Run apiCmd, 0, False

If fso.FileExists(psWebScript) Then
    webCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & psWebScript & """ -Silent"
    wshShell.Run webCmd, 0, False
End If
