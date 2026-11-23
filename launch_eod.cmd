@echo off
setlocal
cd /d "%~dp0"
set "EOD_PYTHON=%~dp0..\.envs\env1.0\python.exe"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "%EOD_PYTHON%" (
  echo Approved workspace Python missing: %EOD_PYTHON%
  if /I not "%~1"=="--no-pause" pause
  exit /b 1
)
echo Running EOD for today's London date. Results are saved in outputs\eod.
"%EOD_PYTHON%" -B "%~dp0report_outputs.py" eod -c "from datetime import datetime; from zoneinfo import ZoneInfo; import runpy, sys; sys.argv = ['eod', datetime.now(ZoneInfo('Europe/London')).date().isoformat(), *[a for a in sys.argv[1:] if a.lower() != '--no-pause']]; runpy.run_module('eod', run_name='__main__')" %*
set "EOD_EXIT=%ERRORLEVEL%"
if not "%EOD_EXIT%"=="0" (
  echo EOD extraction failed. See the error above.
) else (
  echo EOD extraction finished. Check the JSON quality flags for missing or stale data.
)
if /I not "%~1"=="--no-pause" pause
exit /b %EOD_EXIT%
