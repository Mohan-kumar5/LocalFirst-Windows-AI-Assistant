@echo off
setlocal
cd /d "%~dp0"
python -B "%~dp0seyvi_native_capture.py"
if errorlevel 1 pause
endlocal
