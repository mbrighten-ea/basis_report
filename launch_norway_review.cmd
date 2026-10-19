@echo off
setlocal
cd /d "%~dp0"
set "REVIEW_PYTHON=%~dp0..\.envs\env1.0\python.exe"
set "PYTHONDONTWRITEBYTECODE=1"
set "TEMP=%~dp0.agent\test-tmp"
set "TMP=%TEMP%"
if not exist "%TEMP%" mkdir "%TEMP%"
if not exist "%REVIEW_PYTHON%" (
  echo Workspace Python missing: %REVIEW_PYTHON%
  echo Restore the approved repos\.envs\env1.0 environment. No other Python is used.
  pause
  exit /b 1
)
"%REVIEW_PYTHON%" -c "import streamlit, openpyxl, plotly, pandas"
if errorlevel 1 (
  echo Required dashboard libraries unavailable in the approved environment.
  echo Ask the environment owner to check requirements-norway.txt before installing packages.
  pause
  exit /b 1
)
"%REVIEW_PYTHON%" -m streamlit run "%~dp0norway_dashboard.py" --server.address 127.0.0.1 --server.headless false --browser.gatherUsageStats false
if errorlevel 1 (
  echo Dashboard failed. Check the error above and whether the local port is already occupied.
  pause
  exit /b 1
)
