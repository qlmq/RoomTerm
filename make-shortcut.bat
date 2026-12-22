@echo off
rem Create a shortcut here (and, if you answer y, on the desktop and in the
rem Start menu) that starts RoomTerm without a console window. Double-click
rem this file; run it again after moving the folder or recreating the venv.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\make_shortcut.ps1"
pause
