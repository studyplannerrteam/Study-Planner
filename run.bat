@echo off
cd /d "%~dp0"
if not exist .venv (
  echo Creez mediul virtual...
  python -m venv .venv
  call .venv\Scripts\activate
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate
)
if not exist .env copy .env.example .env >nul
start "" http://127.0.0.1:5000
python app.py
pause
