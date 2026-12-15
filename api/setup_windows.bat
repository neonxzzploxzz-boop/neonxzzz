@echo off
REM ============================================================
REM Prepara el entorno de la API en Windows.
REM
REM   1) genera requirements-windows.txt a partir de requirements.txt
REM      SACANDO gunicorn (no instala en Windows: depende de fcntl,
REM      que es de Unix)
REM   2) crea el venv\
REM   3) instala las dependencias
REM
REM La API NO lee .env: lee solo variables de entorno (os.environ).
REM Los secrets (API_KEY, ADMIN_PASSWORD, SECRET_KEY) van en las
REM variables de entorno del sistema o del servicio de Task
REM Scheduler, no en un archivo.
REM ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

if not exist logs mkdir logs
set LOGFILE=logs\setup.log

if not exist "requirements.txt" (
    echo [ERROR] No existe requirements.txt en "%~dp0".
    >> "%LOGFILE%" echo [%date% %time%] [ERROR] Falta requirements.txt en "%~dp0"
    exit /b 1
)

REM --- Python ---
set PYEXE=python
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] "python" no esta en el PATH.
    echo [ERROR] Instalalo y marca "Add python.exe to PATH" en el instalador.
    >> "%LOGFILE%" echo [%date% %time%] [ERROR] python no esta en el PATH
    exit /b 1
)

REM --- Generar requirements-windows.txt sin gunicorn ---
echo Generando requirements-windows.txt (sin gunicorn)...
if exist "requirements-windows.txt" del "requirements-windows.txt"
findstr /V /B /I "gunicorn" "requirements.txt" > "requirements-windows.txt"
>> "%LOGFILE%" echo [%date% %time%] requirements-windows.txt regenerado

REM --- venv ---
if not exist "venv\Scripts\python.exe" (
    echo Creando venv...
    >> "%LOGFILE%" echo [%date% %time%] Creando venv
    "%PYEXE%" -m venv venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear el venv.
        >> "%LOGFILE%" echo [%date% %time%] [ERROR] fallo al crear el venv
        exit /b 1
    )
)

echo Instalando dependencias (mira logs\setup.log)...
"%PYEXE%" -m pip install --upgrade pip >> "%LOGFILE%" 2>&1
"%PYEXE%" -m pip install -r "requirements-windows.txt" >> "%LOGFILE%" 2>&1
if errorlevel 1 (
    echo [ERROR] Fallo la instalacion de dependencias. Mirá logs\setup.log
    >> "%LOGFILE%" echo [%date% %time%] [ERROR] fallo pip install
    exit /b 1
)

echo Listo. Para arrancar la API: start_api.bat
>> "%LOGFILE%" echo [%date% %time%] setup completado
exit /b 0
