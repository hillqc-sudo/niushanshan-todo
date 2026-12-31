Option Explicit
Dim fso, sh, baseDir, htmlPath, psPath, miniTarget, profileDir, edge, candidates, i, c, rc

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
htmlPath = fso.BuildPath(baseDir, "todo-app.html")
psPath = fso.BuildPath(baseDir, "pin-note.ps1")

If Not fso.FileExists(htmlPath) Then
  MsgBox "Cannot find todo-app.html next to this launcher.", 16, "To-Do Note"
  WScript.Quit
End If

If fso.FileExists(psPath) Then
  rc = sh.Run("powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & psPath & """ -Mode off", 0, True)
  If rc = 0 Then WScript.Quit
End If

miniTarget = "file:///" & Replace(htmlPath, "\", "/") & "?mini=1"
profileDir = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\WorkBuddyTodoApp"

candidates = Array( _
  sh.ExpandEnvironmentStrings("%ProgramFiles(x86)%") & "\Microsoft\Edge\Application\msedge.exe", _
  sh.ExpandEnvironmentStrings("%ProgramFiles%") & "\Microsoft\Edge\Application\msedge.exe" _
)

edge = ""
For i = 0 To UBound(candidates)
  c = candidates(i)
  If Len(c) > 0 Then
    If fso.FileExists(c) Then
      edge = c
      Exit For
    End If
  End If
Next

If Len(edge) > 0 Then
  sh.Run """" & edge & """ --user-data-dir=""" & profileDir & """ --app=""" & miniTarget & """ --window-size=340,416", 1, False
Else
  On Error Resume Next
  sh.Run "msedge --user-data-dir=""" & profileDir & """ --app=""" & miniTarget & """ --window-size=340,416", 1, False
  If Err.Number <> 0 Then
    Err.Clear
    sh.Run """" & miniTarget & """", 1, False
    If Err.Number <> 0 Then
      MsgBox "Launch failed. Please double-click todo-app.html directly.", 16, "To-Do Note"
    End If
  End If
End If

If fso.FileExists(psPath) Then
  WScript.Sleep 2200
  sh.Run "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & psPath & """ -Mode on", 0, True
End If
