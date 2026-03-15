' BBOT GUI Launcher
' Сохраните как BBOT_GUI.vbs

Dim objShell, objFSO, scriptPath, pythonCmd, windowStyle

Set objShell = CreateObject("WScript.Shell")
Set objFSO = CreateObject("Scripting.FileSystemObject")

' Получаем путь к текущей папке
scriptPath = objFSO.GetParentFolderName(WScript.ScriptFullName)

' Команда для запуска
pythonCmd = "cmd.exe /c cd /d """ & scriptPath & """ && python app.py"

' Запускаем скрытое окно (0 = скрыто, 1 = нормально, 3 = максимизировано)
windowStyle = 0
objShell.Run pythonCmd, windowStyle, False

' Ждем 3 секунды для запуска сервера
WScript.Sleep 3000

' Открываем браузер
objShell.Run "http://127.0.0.1:5050"

' Показываем сообщение - ИСПРАВЛЕННЫЙ СИНТАКСИС
MsgBox "BBOT Ultimate GUI started!" & vbCrLf & "Server: http://127.0.0.1:5050" & vbCrLf & vbCrLf & "Close this window to stop server.", vbInformation, "BBOT Ultimate Scanner"

' Ждем закрытия окна сообщения
WScript.Sleep 100

' Останавливаем сервер при закрытии сообщения
objShell.Run "taskkill /F /IM python.exe", 0, True