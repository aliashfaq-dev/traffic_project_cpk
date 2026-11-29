@echo off
setlocal
cd /d "%~dp0"
py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
set /p DATABASE_URL="DATABASE_URL (hidden input not supported): "
> .env echo DATABASE_URL=%DATABASE_URL%
python tools\verify_db.py
