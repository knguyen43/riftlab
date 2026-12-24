@echo off
cd /d "%~dp0"
python scripts\train_headless.py %*
