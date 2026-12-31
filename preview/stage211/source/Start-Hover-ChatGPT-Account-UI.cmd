@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
 echo Existing verified isolated Python required. No download requested.
 pause
 exit /b 2
)
python -I -B hover_siwc_ui_launcher.py
set "RESULT=%errorlevel%"
echo Account UI exited with code %RESULT%.
pause
exit /b %RESULT%
