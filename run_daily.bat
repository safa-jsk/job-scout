@echo off
REM Daily run of both job scouts (Windows Task Scheduler). Uses .venv if present.
REM Reports: output\index.html (links both), output\corporate\report.html, output\lecturer\report.html
cd /d "%~dp0"
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
if not exist output\lecturer mkdir output\lecturer
if not exist output\corporate mkdir output\corporate
%PY% -m corporate_scout --render > output\corporate\last_run.log 2>&1
%PY% -m lecturer_scout --render --ocr > output\lecturer\last_run.log 2>&1
%PY% -m common.index >> output\corporate\last_run.log 2>&1
