@echo off
REM ============================================================
REM Arranque del bot de Telegram para Task Scheduler.
REM
REM Corre python EN PRIMER PLANO, nunca con "start", para que Task
REM Scheduler pueda detectar cuando el proceso muere y reiniciarlo.
REM
REM Antes de arrancar hace un preflight (archivo, .env, python,
REM dependencias). Si algo falta, escribe el motivo en logs\bot.log
REM y sale con codigo de error: Task Scheduler no muestra la consola,
REM asi que sin esto el error se pierde.
REM ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

if not exist logs mkdir logs
set LOGFILE=logs\bot.log

REM --- Preflight: fallar rapido y con un mensaje claro ---
if not exist "telegram_bot_v2.py" (
    echo [ERROR] No existe telegram_bot_v2.py en "%~dp0".
    echo [ERROR] Falta el archivo del bot: copia el kit completo.
    >> "%LOGFILE%" echo [%date% %time%] [ERROR] Falta telegram_bot_v2.py en "%~dp0"
    exit /b 1
)

if not exist ".env" (
    echo [ERROR] No existe .env en "%~dp0".
    echo [ERROR] Copia .env.example a .env y completa los valores:
    echo [ERROR]   copy .env.example .env
    echo [ERROR] Necesarios: BOT_TOKEN, API_ID, API_HASH, ADMIN_ID, API_KEY.
    >> "%LOGFILE%" echo [%date% %time%] [ERROR] Falta .env en "%~dp0"
    exit /b 1
)

REM --- Python: preferir el venv de la carpeta, si existe ---
set PYEXE=python
if exist "venv\Scripts\python.exe" set PYEXE=venv\Scripts\python.exe
if not exist "venv\Scripts\python.exe" (
    where python >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] "python" no esta en el PATH.
        echo [ERROR] Instalalo y marca "Add python.exe to PATH" en el instalador.
        >> "%LOGFILE%" echo [%date% %time%] [ERROR] python no esta en el PATH
        exit /b 1
    )
)

"%PYEXE%" -c "import pyrogram, requests" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Faltan dependencias (pyrogram / requests).
    echo [ERROR] Instalalas con:
    echo [ERROR]   "%PYEXE%" -m pip install -r requirements.txt
    >> "%LOGFILE%" echo [%date% %time%] [ERROR] Faltan dependencias: pip install -r requirements.txt
    exit /b 1
)

REM --- Rotacion simple del log. OJO: usa !LOGSIZE! (expansion retrasada), no
REM %LOGSIZE% -- ver el comentario completo en start_api.bat (probado:
REM sin esto el script tira "No se esperaba ... en este momento" y nunca
REM llega a arrancar python).
if exist "%LOGFILE%" (
    for %%A in ("%LOGFILE%") do set LOGSIZE=%%~zA
    if !LOGSIZE! GTR 20971520 (
        if exist "logs\bot.old.log" del "logs\bot.old.log"
        ren "%LOGFILE%" "bot.old.log"
    )
)

echo [%date% %time%] Arrancando bot de Telegram... >> "%LOGFILE%"
"%PYEXE%" telegram_bot_v2.py >> "%LOGFILE%" 2>&1
echo [%date% %time%] Bot termino (exit code %ERRORLEVEL%) >> "%LOGFILE%"

REM Siempre salir con error (ver por que en start_api.bat).
exit /b 1
