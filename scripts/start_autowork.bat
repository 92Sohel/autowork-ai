@echo off
setlocal
set "ROOT=%~dp0.."
set "BACKEND=%ROOT%\backend"
set "LOG=%BACKEND%\data\autowork_server.log"

if not exist "%BACKEND%\data" mkdir "%BACKEND%\data"

REM Avoid starting a duplicate instance if port 8000 is already listening
netstat -ano | findstr ":8000 " | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL%==0 (
    exit /b 0
)

cd /d "%BACKEND%"
"%BACKEND%\.venv\Scripts\uvicorn.exe" app.main:app --host 127.0.0.1 --port 8000 >> "%LOG%" 2>&1
