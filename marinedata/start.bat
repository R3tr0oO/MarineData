@echo off
REM MarineData — lancement Windows sans Docker (cree le venv au premier lancement)
cd /d "%~dp0"
if not exist .venv (
  echo [1/3] Creation de l'environnement virtuel...
  python -m venv .venv || (echo Python 3.11+ requis: https://python.org & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
echo [2/3] Installation des dependances...
pip install -q -r requirements.txt
echo [3/3] Demarrage — http://localhost:8000  (Ctrl+C pour arreter)
python run.py %*
pause
