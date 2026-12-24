@echo off
cd /d "%~dp0"
".venv-directml\Scripts\python.exe" scripts\learner_campaign.py %*
