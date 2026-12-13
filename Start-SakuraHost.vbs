Option Explicit
Dim fso, sh, root, script, powerShell, command
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
script = root & "\Start-Coop.ps1"
powerShell = fso.BuildPath(fso.GetSpecialFolder(1), "WindowsPowerShell\v1.0\powershell.exe")
If Not fso.FileExists(powerShell) Then powerShell = "powershell.exe"
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = root
command = """" & powerShell & """ -NoProfile -ExecutionPolicy Bypass -File """ & script & """ -SakuraMode"
On Error Resume Next
sh.Run command, 0, False
If Err.Number <> 0 Then
    MsgBox "Sakura host launcher did not start: " & Err.Description, 16, "Blood Root"
End If
On Error GoTo 0
