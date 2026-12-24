@echo off
setlocal
cd /d "%~dp0"
python scripts\train_farm.py --run runs/irelia-farm-006 --workers 4 --remote-host 0.0.0.0 --remote-port 5176 %*
exit /b %errorlevel%
