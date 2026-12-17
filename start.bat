@echo off
cd /d "%~dp0"
python -c "import requests" 2>nul || python -m pip install -r requirements.txt
python -c "import requests;requests.get('http://127.0.0.1:8799/', timeout=1).raise_for_status()" 2>nul
if not errorlevel 1 (
 start "" http://127.0.0.1:8799/
 exit /b
)
python server.py
pause
