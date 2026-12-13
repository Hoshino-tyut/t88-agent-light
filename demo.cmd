@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
  python t88_studio.py --demo
) else (
  py -3 t88_studio.py --demo
)
if errorlevel 1 pause
