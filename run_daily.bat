@echo off
REM Daily run for Windows Task Scheduler. Uses .venv if present.
REM Phase 6 adds the corporate scout here.
cd /d "%~dp0"
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
if not exist output\lecturer mkdir output\lecturer
%PY% -m lecturer_scout --render --ocr > output\lecturer\last_run.log 2>&1
