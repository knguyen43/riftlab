@echo off
cd /d "%~dp0"
if not exist ".venv-directml\Scripts\python.exe" (
  echo Run setup-gpu.cmd first.
  exit /b 1
)
".venv-directml\Scripts\python.exe" scripts\track_elo.py --run runs/irelia-learner-020 --simulations 32 --workers 2 --pairs 4 --random-pairs 4 --champion-only --confirm-promotions %*
