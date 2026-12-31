Option Explicit
Dim fso, sh, baseDir, htmlPath, target, edge, candidates, i, c, profileDir

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
htmlPath = fso.BuildPath(baseDir, "todo-app.html")

If Not fso.FileExists(htmlPath) Then
  MsgBox "Cannot find todo-app.html next to this launcher.", 16, "To-Do"
  WScript.Quit
End If

target = "file:///" & Replace(htmlPath, "\", "/")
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
  sh.Run """" & edge & """ --user-data-dir=""" & profileDir & """ --app=""" & target & """ --window-size=1280,860", 1, False
Else
  On Error Resume Next
  sh.Run "msedge --user-data-dir=""" & profileDir & """ --app=""" & target & """ --window-size=1280,860", 1, False
  If Err.Number <> 0 Then
    Err.Clear
    sh.Run """" & target & """", 1, False
    If Err.Number <> 0 Then
      MsgBox "Launch failed. Please double-click todo-app.html directly.", 16, "To-Do"
    End If
  End If
End If
