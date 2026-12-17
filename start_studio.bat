@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto failed
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto failed
".venv\Scripts\python.exe" -m streamlit run app.py --server.address localhost
if errorlevel 1 goto failed
exit /b 0
:failed
echo Start fehlgeschlagen. Bitte Python und die obige Fehlermeldung pruefen.
pause
exit /b 1
