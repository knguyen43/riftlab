@echo off
cd /d "%~dp0"
if not exist ".venv-directml\Scripts\python.exe" (
  echo Run setup-gpu.cmd first.
  exit /b 1
)
if exist "runs\irelia-learner-020\latest-actor-ready.json" (
  ".venv-directml\Scripts\python.exe" scripts\train_latest_actor.py --workers 16 %*
) else if exist "runs\irelia-learner-020\two-action-ready.json" (
  ".venv-directml\Scripts\python.exe" scripts\train_two_action.py --workers 16 %*
) else if exist "runs\irelia-learner-020\quick-fourth-ready.json" (
  ".venv-directml\Scripts\python.exe" scripts\train_fourth.py --workers 16 %*
) else if exist "runs\irelia-learner-020\rune-scan-ready.json" (
  ".venv-directml\Scripts\python.exe" scripts\train_rune_scan.py --workers 16 %*
) else if exist "runs\irelia-learner-020\observation-ready.json" (
  ".venv-directml\Scripts\python.exe" scripts\train_observation.py --workers 16 %*
) else if exist "runs\irelia-learner-020\clone-ready.json" (
  ".venv-directml\Scripts\python.exe" scripts\train_clone.py --workers 16 %*
) else if exist "runs\irelia-learner-020\efficient-ready.json" (
  ".venv-directml\Scripts\python.exe" scripts\train_efficient.py --workers 16 %*
) else if exist "runs\irelia-learner-020\learner-budget-ready.json" (
  ".venv-directml\Scripts\python.exe" scripts\train_learner_budget.py --workers 16 %*
) else (
  ".venv-directml\Scripts\python.exe" scripts\train_learner.py --workers 16 %*
)
