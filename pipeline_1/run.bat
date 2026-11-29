@echo off
setlocal
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python main.py --check
if errorlevel 1 exit /b %errorlevel%
python main.py %*
