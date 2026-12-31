@echo off
cd /d "%~dp0"
python -I -X utf8 -B ..\verify_source.py
if errorlevel 1 (
  echo Source verification failed. Extract the exact complete source ZIP into a new folder. No server started.
  pause
  exit /b 1
)
python -I -X utf8 -B hover_preview_launcher.py --open-browser
if errorlevel 1 (
  echo Preview could not start or cleanup was not confirmed. Review the message above.
  pause
)
