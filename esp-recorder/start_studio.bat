@echo off
REM Nani's Recording Studio - double-click to start, then open http://127.0.0.1:8100
REM Close the Arduino Serial Monitor first (it blocks the COM ports).
REM Uses NANI_PYTHON if set, otherwise "python" from PATH. Recordings go to ..\esp_recordings.
cd /d "%~dp0"
if not defined NANI_PYTHON set "NANI_PYTHON=python"
start "" http://127.0.0.1:8100
"%NANI_PYTHON%" recorder_server.py --out "%~dp0..\esp_recordings" %*
pause
