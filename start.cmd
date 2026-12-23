@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto :fail
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail
echo Open http://127.0.0.1:5000 - press Ctrl+C to stop.
".venv\Scripts\python.exe" app.py serve
if errorlevel 1 goto :fail
exit /b 0
:fail
echo Setup or server failed. Ensure Python 3.10+ is installed and on PATH.
pause
exit /b 1
