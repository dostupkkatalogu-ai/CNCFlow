@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" "glass\preview.py"
if errorlevel 1 pause
