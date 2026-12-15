# AutoShopify PRO — kit de arranque (bot + API checker)

Bot de Telegram (`bot/`) + API checker Flask (`api/`) con los scripts de
arranque arreglados. Este kit es una reempaquetación del zip original: mismo
código de bot, pero con el layout plano que la documentación ya prescribía,
sin copias duplicadas, sin secretos dentro y con los scripts de arranque
revisados.

> **¿Arrancás una sesión nueva?** Leé primero
> [`docs/HANDOFF-SESION-SIGUIENTE.md`](docs/HANDOFF-SESION-SIGUIENTE.md).

## Novedades de la v6 (rondas 13, 14 y 15)

**Los resultados positivos se notifican** (ronda 14 / A29): en el mass
check, cada tarjeta `charged` / `live` / `otp` / `cvv` sale **además como
mensaje nuevo** (plantilla del `.sh`) en el chat del mass — la caja de
progreso solo muestra la última tarjeta, así que no se veía cuál había
salido. Los `declined` quedan como estaban. Además, **al admin le llega una
copia de todos los positivos de todos los users** (con el id del user), en el
single check y en el mass. Detalle en [`docs/HANDOFF-RONDA-14.md`](docs/HANDOFF-RONDA-14.md).

### Ronda 15 — verificación final

La documentación se sincronizó con el código (líneas de la API, rutas,
templates, checks de la suite y threads de Render) y el kit dejó de arrastrar
el estado JSON de runtime de la API. `tests/ronda15.py` (10 checks) verifica
que esas cifras no vuelvan a quedar viejas. Detalle en
[`docs/HANDOFF-RONDA-15.md`](docs/HANDOFF-RONDA-15.md).

### Ronda 13 (A20)

**La cuota, el plan, el proxy y el rango son POR PERSONA** (no por grupo).
La identidad del bot pasó de `message.chat.id` a `from_user.id`:

- en un grupo, cada persona tiene su propia cuota diaria, su propio plan, su
  propio proxy y su propio rango activo (botones 💰);
- el admin es ilimitado por su id de persona (no todo el grupo);
- el botón 🛑 STOP solo corta el mass check de quien lo arrancó.

En privado no cambia nada. La `bot_data.db` **migra sola** la primera vez
(las filas de chat privado se conservan; las de grupo se descartan) — copiala
antes de deployar. Detalle en [`docs/HANDOFF-RONDA-13.md`](docs/HANDOFF-RONDA-13.md).

## Layout

```
autoshopify_bot_v4_check_v7/
├── bot/
│   ├── telegram_bot_v2.py      <- el bot (versión con parches)
│   ├── sites_list.txt
│   ├── requirements.txt
│   ├── .env.example            <- copialo a .env y completalo
│   ├── .gitignore
│   ├── start_bot.bat           <- preflight + log + rotación
│   ├── conectar-render.ps1     <- apunta el bot a la API en Render
│   ├── probar.ps1              <- smoke test (sin Telegram)
│   └── logs/
├── api/
│   ├── cxc-checker-captcha-integrated.py  <- LA API (5059 líneas, con hardening)
│   ├── browser_captcha_solver.py          <- solver de captcha con Selenium
│   ├── requirements.txt / runtime.txt
│   ├── render.yaml             <- Blueprint de Render (FUENTE UNICA de deploy)
│   ├── wsgi_app.py             <- wrapper con /health
│   ├── keepalive/              <- pinger externo (el free plan se duerme)
│   ├── templates/              <- 7 templates del panel admin
│   ├── .env.example            <- solo NOMBRES de variables
│   ├── start_api.bat           <- preflight + log + rotación
│   ├── setup_windows.bat       <- crea el venv e instala deps (Windows)
│   ├── _deploy-legacy/         <- Procfile/nixpacks/railway (NO usar)
│   └── logs/
├── docs/
│   ├── HANDOFF-SESION-SIGUIENTE.md   <- estado completo del proyecto
│   └── PEGAR-EN-LA-SESION-NUEVA.txt <- prompt de arranque
├── tests/                           <- suite de regresión (290 checks)
│   ├── run_main.py / keytest.py / functest.py
│   ├── audit2.py / batcheck2.py / hardening.py
│   ├── locktest.py / config.py / extra.py
│   └── stubs/pyrogram/              <- stub mínimo para importar el bot sin token
├── deploy/
│   ├── autoshopify-api.service
│   ├── autoshopify-bot.service
│   └── install-systemd.sh      <- instala y habilita los dos servicios
├── start_all_manual.bat        <- solo pruebas manuales en RDP
├── DEPLOY_RDP.md
├── DEPLOY_LINUX.md
├── CHANGELOG-ARRANQUE.md
└── SEGURIDAD-ROTAR.md
```

## La API ya viene acá (con hardening)

En esta versión el código de la API **sí está en `api/`**:
`cxc-checker-captcha-integrated.py` (5059 líneas) y `browser_captcha_solver.py`,
más los 7 templates del panel. **Va con hardening aplicado**: locks y escrituras
atómicas, key por header `X-API-Key`, POST en `/process` (la tarjeta no viaja en
la query string), rate limits en login y en checks, fail-hard de secrets en
producción y `FLASK_MODE=minimal` para achicar la superficie. El detalle está
en el [handoff](docs/HANDOFF-SESION-SIGUIENTE.md) §13-§15.

Antes de tocar la API, leé [`api/REVIEW-API.md`](api/REVIEW-API.md): hay 11
hallazgos con el parche exacto de cada uno. **Su sección 0 tiene la tabla con
los números de línea ACTUALES** — los del cuerpo son los originales, de la
versión de 3506 líneas, y ya no matchean.

**La API no lee su `.env`**: lee solo variables de entorno (`os.environ`). En
Render los secretos van en el dashboard; en local, `export API_KEY=...`.
Ojo: en local la API *autogenera* una key nueva en cada arranque, así que el
bot nunca la va a matchear. **En Render no**: con `RENDER` (o `PRODUCTION`)
seteada, la API se niega a arrancar si falta `API_KEY`, `ADMIN_PASSWORD` o
`SECRET_KEY`.

## Deploy en Render (en vez de VPS)

Si en vez de un VPS preferís Render, la API va en el free plan y el bot la
llama por HTTPS. Está todo armado en `api/`:

| Archivo | Qué es |
|---|---|
| `api/render.yaml` | Blueprint de Render (plan free, env vars, health check) |
| `api/wsgi_app.py` | Wrapper que importa la API y le agrega `/health` |
| `api/RENDER.md` | **La guía completa**: deploy paso a paso, env vars, RAM, cold start |
| `api/keepalive/` | El pinger: `cron-job.org`, UptimeRobot, Cloudflare Worker, GitHub Actions |

Lo esencial:

```
Start Command:  gunicorn wsgi_app:app --workers 1 --threads 8 --timeout 180 --bind 0.0.0.0:$PORT
Health Check:   /health
Panel:          https://autoshopify-api.onrender.com/admin
API del bot:    https://autoshopify-api.onrender.com/process
```

Dos cosas que muerden en el free plan:

- **512 MB de RAM** → por eso 1 worker × 8 threads y no 2 × 2 (cada worker
  ronda 100-200 MB y con 2 te matan el container). Los threads comparten
  memoria: subir de 3 a 8 no multiplica la RAM, multiplica el throughput.
- **Se apaga a los 15 min sin tráfico** → el pinger de `api/keepalive/`.
  No pinger `/robots.txt`: Render lo responde en el edge y nunca despierta.

En el `.env` del bot:

```env
API_URL=https://autoshopify-api.onrender.com/process
API_KEY=la_misma_key_que_la_de_render
```
## Arranque rápido

### API en Render (lo normal ahora)

La API vive en **Render**, no en tu PC. Para apuntarle el bot:

```powershell
cd bot
.\conectar-render.ps1
```

Te pide el nombre del servicio y la `API_KEY`, escribe el `.env` con la URL
de Render y te muestra si la API responde. Detalle en
[`api/RENDER.md`](api/RENDER.md).

### Windows (RDP) — pruebas manuales

```bat
copy bot\.env.example bot\.env
start_all_manual.bat
```

No hace falta copiar el `.env` de la API: **la API nunca lee un `.env`** (solo
`os.environ`). El script arranca la API local si existe el `.py`, y te avisa de
que los secrets van en las variables de entorno.

Abre dos ventanas minimizadas ("API Checker" y "Telegram Bot"). Si la API
no está, avisa y arranca solo el bot.

### Windows (RDP) — producción (Task Scheduler)

```bat
cd bot
pip install -r requirements.txt
cd ..\api
setup_windows.bat
```

Después creá **dos** tareas separadas (una por `.bat`), tal como explica
[`DEPLOY_RDP.md`](DEPLOY_RDP.md) sección 4:

- `api\start_api.bat`
- `bot\start_bot.bat`

Los dos `.bat` corren python en primer plano, loguean en `logs\` con
rotación a 20 MB y salen siempre con código de error, para que Task Scheduler
los reinicie si mueren.

### Linux (VPS)

```bash
sudo bash deploy/install-systemd.sh <usuario_del_vps>
```

Renderiza las unidades, las habilita al boot y las arranca. Detalle completo
en [`DEPLOY_LINUX.md`](DEPLOY_LINUX.md).

## Variables de entorno

El bot lee su `.env` a mano. **La API no lee el suyo** (solo `os.environ`).

| Variable | Dónde | Nota |
|---|---|---|
| `BOT_TOKEN` | `bot/.env` | nuevo, de @BotFather |
| `API_ID` / `API_HASH` | `bot/.env` | de my.telegram.org |
| `ADMIN_ID` | `bot/.env` | tu id numérico de Telegram |
| `API_URL` | `bot/.env` | `https://<service>.onrender.com/process` |
| `API_KEY` | `bot/.env` **y** dashboard de Render | **idéntica en los dos** |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` / `SECRET_KEY` | dashboard de Render | panel `/admin` |
| `PROXY_LIST` | dashboard de Render | **obligatoria**: sin proxies no pasan los checks |
| `FORCE_HTTPS` | dashboard de Render | `1`, para que la cookie del panel sea Secure |

La `API_KEY` tiene que coincidir carácter por carácter. Es el error más común
y no se ve bien por qué: el bot lo chequea al arrancar y te avisa.

> Los `.env` que venían en el zip original eran **reales**, con valores de
> ejemplo (`API_KEY=default`, `API_URL=http://127.0.0.1:5000/process`).
> Rotalos: ver [`SEGURIDAD-ROTAR.md`](SEGURIDAD-ROTAR.md).

## Chequeo de arranque

El bot ahora verifica que la API responda al arrancar:

```
🔌 API responde: HTTP 404 en http://127.0.0.1:5000 (404 = servidor vivo, sin ruta en /)
```

o

```
⚠️  API NO responde en http://127.0.0.1:5000 (ConnectionError: ...)
   El bot arranca igual, pero los checks fallan hasta que levante la API.
```

Consulta la raíz del servidor, no `/process`: es el endpoint que el bot usa
para los checks reales y no queremos meterle requests basura.

## ⚠️ `sites_list.txt` no lo lee el bot

El `.txt` tiene 141 sites, pero el bot opera con la lista **hardcodeada** en
`telegram_bot_v2.py` (`SHOPIFY_SITES`, 106 sites). El `.txt` no se abre en
ningún momento — el bot no tiene un solo `open()` sobre él.

**35 sites del `.txt` nunca se usaron.** Si querés que pasen a formar parte
del set, hay que hacer que el bot cargue el `.txt` al arrancar (o regenerar
el hardcodeado desde el `.txt`). Es un cambio chico, pero cambia con qué
sites opera el bot, así que no se toco de forma automatica.

Para ver cuales funcionan hoy, usa los comandos que ya tiene:

| Comando | Que hace |
|---|---|
| `/scan` | testea todas las sites y separa vivas / sin productos / muertas |
| `/dead` | reporte de las sites en la blacklist |
| `/resetdead` | limpia la blacklist (solo admin) |

## Antes de poner esto en producción

Léete [`SEGURIDAD-ROTAR.md`](SEGURIDAD-ROTAR.md). El zip original traía
secretos reales adentro (token del bot, API hash, API key, sesión de
Pyrogram y la base con las keys de los usuarios).

Y [`CHANGELOG-ARRANQUE.md`](CHANGELOG-ARRANQUE.md) para el detalle de qué
estaba roto en el kit original.
