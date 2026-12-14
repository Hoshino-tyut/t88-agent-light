@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>&1
  if errorlevel 1 (
    python -m venv .venv
  ) else (
    py -3 -m venv .venv
  )
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import hid, pystray, PIL, pythoncom, win32com.shell.shell" >nul 2>&1
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install -r studio\requirements.txt
  if errorlevel 1 goto failed
)
start "" ".venv\Scripts\pythonw.exe" "t88_studio.py"
exit /b 0
:failed
echo Setup failed. Check Python 3.13 and your package index connection.
pause
exit /b 1
