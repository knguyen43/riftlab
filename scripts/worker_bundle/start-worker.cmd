@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup-worker.cmd first.
  exit /b 1
)
".venv\Scripts\python.exe" scripts\check_worker.py
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" scripts\start_worker.py %*
exit /b %errorlevel%
