@echo off
cd /d "%~dp0"
if not exist ".venv-directml\Scripts\python.exe" python -m venv .venv-directml
if errorlevel 1 exit /b 1
".venv-directml\Scripts\python.exe" -m pip install -r requirements-gpu-directml.txt
