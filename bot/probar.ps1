$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

function Step($t) { Write-Host "" -ForegroundColor Cyan; Write-Host "=== $t ===" -ForegroundColor Cyan }
function Ok($t)   { Write-Host "[OK] $t" -ForegroundColor Green }
function Bad($t)  { Write-Host "[X]  $t" -ForegroundColor Red }
function Warn($t) { Write-Host "[!]  $t" -ForegroundColor Yellow }

Step "0) Entorno"
Write-Host "    PowerShell $($PSVersionTable.PSVersion)"
$psMajor = $PSVersionTable.PSVersion.Major
if ($psMajor -lt 5) { Warn "Este script espera PowerShell 5.1 o superior." }

Step "1) Python"
$pyCmd = $null
$pyVer = ""
foreach ($c in @("py", "python", "python3")) {
    if (Get-Command $c -ErrorAction SilentlyContinue) {
        $v = (& $c --version) 2>&1
        if ($v -match "^Python 3\.") { $pyCmd = $c; $pyVer = $v; break }
    }
}
if (-not $pyCmd) {
    Bad "No encontre un Python usable en el PATH."
    Write-Host "    Instalalo (3.11 o 3.12) desde https://python.org/downloads/windows/"
    Write-Host "    y marca 'Add python.exe to PATH' en el instalador."
    Write-Host "    Si tenes el alias de la Tienda de Windows, desactivalo en"
    Write-Host "    Configuracion > Aplicaciones > Alias de ejecucion de la aplicacion."
    exit 1
}
Write-Host "    $pyVer  ($pyCmd)"
if ($pyVer -notmatch "3\.(1[1-9]|[2-9][0-9])") {
    Warn "Recomendado Python 3.11 o 3.12."
    Warn "tgcrypto 1.2.5 no tiene wheel para 3.13+: la instalacion puede fallar."
    Warn "El bot funciona igual sin tgcrypto, solo un poco mas lento."
}

Step "2) Entorno virtual y dependencias"
$VenvPy = Join-Path $PSScriptRoot "venv\Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host "    Creando venv..."
    & $pyCmd -m venv venv
}
if (-not (Test-Path $VenvPy)) { Bad "No se pudo crear el venv."; exit 1 }
Ok "venv en venv\"

& $VenvPy -m pip install --quiet --upgrade pip
& $VenvPy -m pip install --quiet -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Warn "La instalacion completa fallo (tgcrypto suele ser el culpable en 3.13+)."
    Write-Host "    Reintentando sin tgcrypto:"
    & $VenvPy -m pip install --quiet pyrogram==2.0.106 requests==2.31.0
}
& $VenvPy -c "import pyrogram, requests" 2>$null
if ($LASTEXITCODE -ne 0) { Bad "Faltan pyrogram/requests. No se puede seguir."; exit 1 }
Ok "Dependencias OK"

Step "3) Configuracion (.env)"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Warn "Cree .env desde .env.example. Completalo y guardalo."
    Write-Host ""
    Write-Host "    BOT_TOKEN  = el token de @BotFather"
    Write-Host "    API_ID     = de my.telegram.org"
    Write-Host "    API_HASH   = de my.telegram.org"
    Write-Host "    ADMIN_ID  = tu id numerico de Telegram (@userinfobot)"
    Write-Host "    API_KEY    = la misma que en api\.env"
    Write-Host ""
    Read-Host "    Presiona Enter para abrirlo con el Bloc de notas"
    notepad ".env"
    Write-Host "    Guardalo y cerra el Bloc de notas."
}
if (-not (Test-Path ".env")) { Bad "No hay .env."; exit 1 }
Ok ".env presente"

Step "4) Smoke test (sin tocar Telegram)"
$smoke = Join-Path $PSScriptRoot "_smoke_test.py"
$smokeLines = @(
    "import telegram_bot_v2 as B",
    "print('  API URL    :', B.API_URL)",
    "print('  API Key    :', 'SET' if B.API_KEY else 'FALTA')",
    "print('  Admin ID   :', B.ADMIN_ID)",
    "print('  Sites      :', len(B.SHOPIFY_SITES))",
    "print('  Limite/dia :', B.DAILY_CHECK_LIMIT)",
    "print('  Plans      :', ', '.join(B.PLANS.keys()))",
    "print('  --- estado de la API ---')",
    "B._check_api_reachable()"
)
Set-Content -Path $smoke -Value $smokeLines -Encoding ASCII
& $VenvPy $smoke
$smokeExit = $LASTEXITCODE
Remove-Item $smoke -ErrorAction SilentlyContinue
if ($smokeExit -ne 0) { Bad "El bot no importa. Revisa el .env."; exit 1 }
Ok "El bot importa bien"

Step "5) Como arrancarlo"
Write-Host "  Consola a la vista (primera vez, recomendado):"
Write-Host "    .\venv\Scripts\python.exe telegram_bot_v2.py"
Write-Host ""
Write-Host "  Como servicio de Windows (Task Scheduler):"
Write-Host "    .\start_bot.bat"
Write-Host ""
Write-Host "  API + bot en ventanas minimizadas:"
Write-Host "    ..\start_all_manual.bat"
Write-Host ""
Write-Host "  Sin la API (shopify-checker-main) el bot arranca igual, pero los"
Write-Host "  checks fallan: eso te lo dice el smoke test de arriba."
