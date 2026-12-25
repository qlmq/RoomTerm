@echo off
rem Add RoomTerm to the right-click menu of folders in Explorer, or remove it
rem again. Double-click this file; run it again after moving the folder.
if not exist "%~dp0.venv\Scripts\python.exe" echo Create the venv first:  uv sync
if exist "%~dp0.venv\Scripts\python.exe" "%~dp0.venv\Scripts\python.exe" -P -m roomterm.explorer_menu
pause
