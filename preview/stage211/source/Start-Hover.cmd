@echo off
cd /d "%~dp0"
python -X utf8 -B localfirst_server.py --port 8765 --open-browser
