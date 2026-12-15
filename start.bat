@echo off
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

start "Holo Brain Server" cmd /k ""%PY%" run_server.py"
timeout /t 3 /nobreak >nul
start "Holo Discord Bot" cmd /k ""%PY%" run_bot.py"
