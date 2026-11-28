@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import playwright" >nul 2>&1
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto failed
)
start "" ".venv\Scripts\pythonw.exe" "app.py"
exit /b 0
:failed
echo Setup failed. Please install Python 3.10+ and check your network connection.
pause
exit /b 1
