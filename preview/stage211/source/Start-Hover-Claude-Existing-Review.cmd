@echo off
cd /d "%~dp0"
python -I -X utf8 -B hover_claude_existing_launcher.py
if errorlevel 1 pause
