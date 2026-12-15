$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

function Ok($t)   { Write-Host "[OK] $t" -ForegroundColor Green }
function Bad($t)  { Write-Host "[X]  $t" -ForegroundColor Red }
function Warn($t) { Write-Host "[!]  $t" -ForegroundColor Yellow }

Write-Host "=== Conectar el bot con la API en Render ===" -ForegroundColor Cyan
Write-Host ""

$svc = Read-Host "Nombre del servicio en Render (default: autoshopify-api)"
if (-not $svc) { $svc = "autoshopify-api" }
$svc = $svc.Trim().TrimEnd("/")

Write-Host "La API_KEY es la misma que definiste en Render > Environment."
$key = Read-Host "API_KEY"
if (-not $key) { Bad "Falta la API_KEY."; exit 1 }

$url = "https://$svc.onrender.com/process"
$envFile = Join-Path $PSScriptRoot ".env"

# Leer lo que haya (.env o .env.example) y preservar el resto de las variables
$base = @{}
foreach ($src in @($envFile, (Join-Path $PSScriptRoot ".env.example"))) {
    if (Test-Path $src) {
        Get-Content $src | ForEach-Object {
            if ($_ -match '^\s*([^#=]+?)\s*=\s*(.*)$') { $base[$matches[1]] = $matches[2] }
        }
        break
    }
}

$base["API_URL"] = $url
$base["API_KEY"] = $key

$lines = @(
    "# .env del bot. Generado por conectar-render.ps1",
    "# API_KEY tiene que ser identica a la de Render > Environment."
)
foreach ($k in @("BOT_TOKEN","API_ID","API_HASH","ADMIN_ID","API_URL","API_KEY")) {
    $v = $base[$k]
    if (-not $v) { $v = "" }
    $lines += "$k=$v"
}
Set-Content -Path $envFile -Value $lines -Encoding ASCII
Ok ".env escrito en $envFile"

$missing = @()
foreach ($k in @("BOT_TOKEN","API_ID","API_HASH","ADMIN_ID")) {
    if (-not $base[$k] -or $base[$k] -like "TU_*") { $missing += $k }
}
if ($missing.Count -gt 0) {
    Warn "Faltan completar en el .env: $($missing -join ', ')"
    notepad $envFile
    Write-Host "Guardalo y cerra el Bloc de notas."
    Write-Host ""
}

Write-Host "Panel   : https://$svc.onrender.com/admin" -ForegroundColor Cyan
Write-Host "API     : $url" -ForegroundColor Cyan
Write-Host "Health  : https://$svc.onrender.com/health" -ForegroundColor Cyan
Write-Host ""

$VenvPy = Join-Path $PSScriptRoot "venv\Scripts\python.exe"
if (Test-Path $VenvPy) {
    & $VenvPy -c "import telegram_bot_v2 as B; print('  API URL :', B.API_URL); print('  API Key :', 'SET' if B.API_KEY else 'FALTA'); print('  Sites   :', len(B.SHOPIFY_SITES)); print('  --- estado de la API ---'); B._check_api_reachable()"
} else {
    Warn "No encontre el venv. Primero: python -m venv venv"
    Warn "despues: .\venv\Scripts\python.exe -m pip install -r requirements.txt"
}
