@echo off
setlocal
cd /d "%~dp0"
set "BASIS_PYTHON=%~dp0..\.envs\env1.0\python.exe"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "%BASIS_PYTHON%" (
  echo Approved workspace Python missing: %BASIS_PYTHON%
  if /I not "%~1"=="--no-pause" pause
  exit /b 1
)
echo Running Basis extraction. Results are saved in outputs\basis.
"%BASIS_PYTHON%" -B "%~dp0report_outputs.py" basis -m basis.launch %*
set "BASIS_EXIT=%ERRORLEVEL%"
if not "%BASIS_EXIT%"=="0" (
  echo Basis extraction failed or was cancelled. See the error above.
) else (
  echo Basis extraction finished. Review the matching HTML, JSON and CSV files for data and reconciliation flags.
)
if /I not "%~1"=="--no-pause" pause
exit /b %BASIS_EXIT%
