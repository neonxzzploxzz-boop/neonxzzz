@echo off
REM ============================================================
REM SOLO para pruebas manuales en la RDP (NO lo use Task Scheduler).
REM Abre la API y el bot cada uno en su propia ventana minimizada, para
REM poder ver los logs en vivo mientras se prueba el deploy a mano.
REM
REM Layout esperado, en la raiz de este kit:
REM   <raiz>\bot\telegram_bot_v2.py
REM   <raiz>\api\cxc-checker-captcha-integrated.py
REM ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist "bot\telegram_bot_v2.py" (
    echo [ERROR] No existe bot\telegram_bot_v2.py.
    echo [ERROR] El kit deberia verse asi:
    echo [ERROR]   <raiz>\bot\telegram_bot_v2.py
    echo [ERROR]   <raiz>\api\cxc-checker-captcha-integrated.py
    exit /b 1
)

if not exist "bot\.env" (
    echo [ERROR] No existe bot\.env.
    echo [ERROR] Copia bot\.env.example a bot\.env y completa los valores.
    exit /b 1
)

REM La API local arranca si esta el archivo. OJO: la API NO lee .env
REM (solo os.environ), asi que no hace falta ningun .env para que levante.
set APIOK=0
if exist "api\cxc-checker-captcha-integrated.py" set APIOK=1

REM Si el bot ya apunta a una API remota (Render/Railway), la local no
REM hace falta: se avisa y se sigue solo con el bot.
set BOTAPIURL=
if exist "bot\.env" (
    for /f "usebackq tokens=2 delims==" %%A in (`findstr /B "API_URL=" "bot\.env"`) do set "BOTAPIURL=%%A"
)
if defined BOTAPIURL (
    echo !BOTAPIURL! | findstr /I "onrender.com railway.app" >nul
    if not errorlevel 1 (
        echo [INFO] El bot apunta a una API remota: !BOTAPIURL!
        echo [INFO] No hace falta arrancar la API local.
        set APIOK=0
    )
)

if "!APIOK!"=="1" (
    echo Arrancando API checker, ventana minimizada "API Checker"...
    start "API Checker" /min cmd /k "cd /d ""%~dp0api"" && set PYTHONIOENCODING=utf-8&& set PYTHONUTF8=1&& python cxc-checker-captcha-integrated.py"
    echo Esperando 3s a que la API levante antes de arrancar el bot...
    timeout /t 3 /nobreak >nul 2>&1 || ping -n 4 127.0.0.1 >nul
) else (
    echo [AVISO] La API checker no esta disponible:
    echo [AVISO]   falta api\cxc-checker-captcha-integrated.py
    echo [AVISO] Falta el codigo de la API. Se arranca solo el bot.
    echo [AVISO] Revisa api\README.md: el kit ya trae la API en api\.
)

echo Arrancando bot de Telegram, ventana minimizada "Telegram Bot"...
start "Telegram Bot" /min cmd /k "cd /d ""%~dp0bot"" && set PYTHONIOENCODING=utf-8&& set PYTHONUTF8=1&& python telegram_bot_v2.py"

if "!APIOK!"=="1" (
    echo Listo. Ventanas minimizadas: "API Checker" y "Telegram Bot".
) else (
    echo Listo. Ventana minimizada: "Telegram Bot".
)
echo Para apagar: cerra las ventanas, o Ctrl+C adentro de cada una.
echo Para produccion de verdad, usa Task Scheduler con api\start_api.bat y bot\start_bot.bat
echo Ver DEPLOY_RDP.md.
pause
