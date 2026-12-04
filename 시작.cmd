@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
  set "RESEARCH_PYTHON=.venv\Scripts\python.exe"
) else (
  set "RESEARCH_PYTHON=python"
)
"%RESEARCH_PYTHON%" -c "import fastapi,uvicorn,requests,bs4,fastjsonschema,pypdf,yaml" >nul 2>&1
if errorlevel 1 (
  python -m venv .venv
  if errorlevel 1 goto failed
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto failed
  goto local
)
"%RESEARCH_PYTHON%" -m service --open
if errorlevel 1 goto failed
exit /b 0
:local
".venv\Scripts\python.exe" -m service --open
if errorlevel 1 goto failed
exit /b 0
:failed
echo Startup failed. Check Python 3.11+ and the messages above.
pause
exit /b 1
