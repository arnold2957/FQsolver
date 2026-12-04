@echo off
chcp 65001 >nul
cd /d "%~dp0"
python web_app.py --open
if errorlevel 1 pause
