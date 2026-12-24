@echo off
cd /d "%~dp0"
echo The current run uses 128 games per iteration. The existing benchmark supports only 16-game batches.
echo Training is unchanged. Keep the selected 16 self-play workers and 2 Elo workers.
exit /b 2
