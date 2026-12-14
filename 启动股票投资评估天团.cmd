@echo off
setlocal
cd /d "%~dp0"
if not exist "runtime" mkdir "runtime"
where pythonw.exe >nul 2>nul
if errorlevel 1 (
  start "" /min python.exe "%~dp0launcher.py"
) else (
  start "" /min pythonw.exe "%~dp0launcher.py"
)
endlocal

