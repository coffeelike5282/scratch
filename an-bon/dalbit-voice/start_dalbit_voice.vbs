Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
ScriptDir = FSO.GetParentFolderName(WScript.ScriptFullName)
PythonW = ScriptDir & "\.venv\Scripts\pythonw.exe"
MainPy = ScriptDir & "\main.py"

If FSO.FileExists(PythonW) Then
    WshShell.CurrentDirectory = ScriptDir
    WshShell.Run Chr(34) & PythonW & Chr(34) & " " & Chr(34) & MainPy & Chr(34), 0, False
Else
    MsgBox "Virtual environment not found (.venv\Scripts\pythonw.exe):" & vbCrLf & ScriptDir, 16, "Dalbit Voice"
End If
