Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "H:\KINI_AI"
WshShell.Run """C:\Python314\pythonw.exe"" ""H:\KINI_AI\tools\service_24_7.py""", 0, False
