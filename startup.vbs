' Windows startup script for keylogger + focus watchdog
' To use: place a shortcut to this file in your Startup folder
'   Win+R -> shell:startup -> paste shortcut
'
' Or create a Task Scheduler entry:
'   Trigger: At log on
'   Action: wscript.exe "C:\Users\carlu\keylogger\startup.vbs"
'   Run whether user is logged on or not: NO (needs desktop for notifications)

Set WshShell = CreateObject("WScript.Shell")

' Start WSL with the startup script (runs capture + watchdog)
WshShell.Run "wsl.exe -d Ubuntu -- bash -l -c 'source ~/keylogger/startup.sh'", 0, False
