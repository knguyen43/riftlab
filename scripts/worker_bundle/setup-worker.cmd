@echo off
setlocal
cd /d "%~dp0"
set "RIFTLAB_SETUP_PYTHON=python"
if not "%~1"=="" set "RIFTLAB_SETUP_PYTHON=%~1"
"%RIFTLAB_SETUP_PYTHON%" -c "import sys,struct; assert sys.version_info[:3] == @@PY_TUPLE@@ and struct.calcsize('P') == 8, 'Use 64-bit Python @@PY_VERSION@@ to match the trainer'"
if errorlevel 1 goto failed
where git >nul 2>nul
if errorlevel 1 (
  echo Install Git for Windows, reopen this terminal, and run setup again.
  goto failed
)
if not exist ".venv\Scripts\python.exe" "%RIFTLAB_SETUP_PYTHON%" -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info[:3] == @@PY_TUPLE@@, 'This .venv uses the wrong Python. Extract a fresh folder and rerun setup with Python @@PY_VERSION@@.'"
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-worker.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" scripts\bootstrap_zero.py
if errorlevel 1 goto failed
".venv\Scripts\python.exe" scripts\check_worker.py
if errorlevel 1 goto failed
echo.
echo Setup complete. Read WORKER-README.txt, copy your private token.txt, then run start-worker.cmd.
exit /b 0
:failed
echo.
echo Setup did not complete. Check the message above. See WORKER-README.txt.
exit /b 1
