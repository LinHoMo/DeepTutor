' Run a PowerShell script with no console window (used by Task Scheduler tasks).
' Usage: wscript.exe //B //Nologo run_hidden.vbs "C:\path\to\script.ps1"
Option Explicit
Dim sh, scriptPath, cmd
Set sh = CreateObject("WScript.Shell")
If WScript.Arguments.Count < 1 Then WScript.Quit 2
scriptPath = WScript.Arguments(0)
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & scriptPath & """"
WScript.Quit sh.Run(cmd, 0, True)
