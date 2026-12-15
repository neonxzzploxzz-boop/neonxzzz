@echo off
REM ============================================================
REM Arranque de la API checker para Task Scheduler.
REM
REM Corre python EN PRIMER PLANO, nunca con "start", para que Task
REM Scheduler pueda detectar cuando el proceso muere y reiniciarlo.
REM
REM Antes de arrancar hace un preflight (archivo, python,
REM dependencias, secrets). Si algo falta, escribe el motivo en
REM logs\api.log y sale con codigo de error: Task Scheduler no
REM muestra la consola, asi que sin esto el error se pierde.
REM
REM OJO: la API NO lee .env, solo os.environ. Los secrets
REM (API_KEY, ADMIN_PASSWORD, SECRET_KEY) van en las variables de
REM entorno del sistema o del servicio, no en un archivo.
REM ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

if not exist logs mkdir logs
set LOGFILE=logs\api.log

REM --- Preflight: fallar rapido y con un mensaje claro ---
if not exist "cxc-checker-captcha-integrated.py" (
    echo [ERROR] No existe cxc-checker-captcha-integrated.py en "%~dp0".
    echo [ERROR] Falta el archivo de la API: copia el kit completo.
    >> "%LOGFILE%" echo [%date% %time%] [ERROR] Falta cxc-checker-captcha-integrated.py en "%~dp0"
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

"%PYEXE%" -c "import flask, requests" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Faltan dependencias (flask / requests).
    echo [ERROR] Instalalas con:
    echo [ERROR]   "%PYEXE%" -m pip install -r requirements-windows.txt
    >> "%LOGFILE%" echo [%date% %time%] [ERROR] Faltan dependencias: pip install -r requirements-windows.txt
    exit /b 1
)

REM --- Secrets: la API NO lee .env (solo os.environ). En produccion
REM (RENDER/RAILWAY_ENVIRONMENT/PRODUCTION) falla duro si falta una.
REM Aca avisamos y seguimos: en local la API autogenera una ---
REM que ademas cambia en cada arranque ---
if not defined API_KEY echo [AVISO] API_KEY no esta seteada en el entorno. En local se autogenera y cambia en cada arranque; en Render la API NO arranca sin ella.
if not defined ADMIN_PASSWORD echo [AVISO] ADMIN_PASSWORD no esta seteada en el entorno. En local se autogenera; en Render la API NO arranca sin ella.
if not defined SECRET_KEY echo [AVISO] SECRET_KEY no esta seteada en el entorno. En local se autogenera; en Render la API NO arranca sin ella.

REM --- Puerto: la API lo lee de PORT (default 5000) ---
if not defined PORT set PORT=5000

REM --- Rotacion simple del log. OJO: usa !LOGSIZE! (expansion retrasada),
REM no %LOGSIZE%: sin esto el script tira "No se esperaba ... en este
REM momento" y nunca llega a arrancar python.
if exist "%LOGFILE%" (
    for %%A in ("%LOGFILE%") do set LOGSIZE=%%~zA
    if !LOGSIZE! GTR 20971520 (
        if exist "logs\api.old.log" del "logs\api.old.log"
        ren "%LOGFILE%" "api.old.log"
    )
)

echo [%date% %time%] Arrancando API checker (puerto %PORT%)... >> "%LOGFILE%"
"%PYEXE%" cxc-checker-captcha-integrated.py >> "%LOGFILE%" 2>&1
echo [%date% %time%] API termino (exit code %ERRORLEVEL%) >> "%LOGFILE%"

REM Siempre salir con error (ver por que en start_api.bat).
exit /b 1
