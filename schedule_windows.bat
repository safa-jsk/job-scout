@echo off
REM Registers a daily 9:00 AM run of the job scouts in Windows Task Scheduler.
cd /d "%~dp0"
schtasks /Create /TN "JobScout" /TR "\"%~dp0run_daily.bat\"" /SC DAILY /ST 09:00 /F
if %errorlevel%==0 (echo Scheduled: Job Scouts run daily at 9:00. Reports: %~dp0output\index.html) else (echo Scheduling failed - try running this file as Administrator.)
pause
