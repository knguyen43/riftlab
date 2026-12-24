@echo off
cd /d "%~dp0"
python scripts\train_farm.py %*
