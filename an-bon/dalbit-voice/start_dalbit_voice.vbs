Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
ScriptDir = FSO.GetParentFolderName(WScript.ScriptFullName)
PythonW = ScriptDir & "\.venv\Scripts\pythonw.exe"
MainPy = ScriptDir & "\main.py"

If FSO.FileExists(PythonW) Then
    WshShell.CurrentDirectory = ScriptDir
    WshShell.Run """" & PythonW & """ """ & MainPy & """", 0, False
Else
    MsgBox "가상환경(.venv\Scripts\pythonw.exe)을 찾을 수 없습니다." & vbCrLf & ScriptDir, 16, "달빛 보이스"
End If
