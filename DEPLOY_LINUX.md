# Deploy en VPS Linux (Ubuntu) — bot de Telegram + API checker

> **Nota (diciembre 2026):** la API ya no se despliega en un VPS — ahora va a
> **Render** (plan free) con keepalive externo. Empezá por
> [`api/RENDER.md`](api/RENDER.md). Esta guía queda igual como referencia por
> si algún día preferís un VPS.

Guía paso a paso para correr el bot (`autoshopify_bot_v4_check`) y la API
checker (`shopify-checker-main (3)`) juntos en un VPS Ubuntu barato (1-2 GB
RAM, 1 vCPU típico). Equivalente a `DEPLOY_RDP.md` pero para Linux —
systemd en vez de Task Scheduler, `journald` en vez de rotación manual de
logs, y gunicorn de verdad (acá sí funciona).

Asumido: Ubuntu 22.04/24.04 LTS, acceso por SSH con un usuario con `sudo`.

---

## 0. Qué copiar

Este kit ya viene **plano**: el bot está en `bot/` y la API en `api/`.
No hay copias duplicadas entre qué elegir.

**La API SÍ viene en este kit**: el código está en `api/`
(`cxc-checker-captcha-integrated.py`, `browser_captcha_solver.py`, `templates/`).
Copiá el kit entero a `/opt/autoshopify/` — no hay que buscar el repo
`shopify-checker-main` en otro lado.

La versión vieja del bot (la que estaba un nivel más arriba en el zip original,
sin los fixes de seguridad, race conditions ni concurrencia) **no viene en este
kit**. Si la tenés guardada en otro lado, borrala — no la uses.

### Layout recomendado en el VPS

```
/opt/autoshopify/
├── bot/
│   ├── telegram_bot_v2.py
│   ├── sites_list.txt
│   ├── requirements.txt
│   ├── .env                  <- se escribe a mano en el VPS
│   └── venv/                 <- se crea en el VPS, no se copia
└── api/
    ├── cxc-checker-captcha-integrated.py
    ├── browser_captcha_solver.py
    ├── templates/
    ├── sites_list.txt
    ├── requirements.txt
    ├── .env                  <- se escribe a mano en el VPS
    └── venv/                 <- se crea en el VPS, no se copia
```

**No copiar**: `__pycache__/`, `*.session*`, `bot_data.db` (salvo que
quieras migrar usuarios/keys existentes), `products_cache.json`, `*.log`,
`.env` real, `Procfile`/`railway.toml`/`nixpacks.toml`/`runtime.txt` (son
de Railway, acá no hacen nada).

### Copiar los archivos (desde tu máquina, con `rsync` o `scp`)

Con `rsync` (recomendado, permite repetir sin duplicar si editás algo después):

```bash
rsync -avz --exclude='__pycache__' --exclude='*.session*' \
  --exclude='bot_data.db' --exclude='.env' \
  "autoshopify_bot_v4_check/bot/" \
  usuario@TU_VPS_IP:/opt/autoshopify/bot/

rsync -avz --exclude='__pycache__' --exclude='products_cache.json' \
  --exclude='.env' --exclude='Procfile' --exclude='railway.toml' \
  --exclude='nixpacks.toml' --exclude='runtime.txt' \
  "shopify-checker-main (3)/shopify-checker-main/" \
  usuario@TU_VPS_IP:/opt/autoshopify/api/
```

Si no tenés `rsync` a mano, `scp -r` funciona igual, solo que copia también
lo que querrías excluir (borralo después a mano en el VPS).

---
## 1. Instalar Python y dependencias en el VPS

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip build-essential python3-dev

python3 --version   # Ubuntu 22.04 trae 3.10, 24.04 trae 3.12 — cualquiera de los dos sirve (3.10+)
```

`build-essential` + `python3-dev` son por las dudas: la mayoría de las
dependencias (`tgcrypto`, `lxml`) traen wheels precompilados para Linux
x86_64, pero si el VPS usa una arquitectura menos común (ARM barato, por
ejemplo) puede que `pip` tenga que compilar algo desde fuente, y sin estos
paquetes falla.

### Entorno virtual + dependencias del bot

```bash
cd /opt/autoshopify/bot
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt
```

### Entorno virtual + dependencias de la API

```bash
cd /opt/autoshopify/api
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt
```

A diferencia de Windows, **acá `requirements.txt` original andá tal cual**
— trae `gunicorn==21.2.0`, que en Linux instala y funciona sin problema (no
hace falta el `requirements-windows.txt` que usamos para la RDP).

---

## 2. Variables de entorno (`.env` de cada proyecto)

Mismas variables que en la guía de RDP, mismo cuidado con las credenciales.
Se escriben a mano en el VPS (`nano /opt/autoshopify/bot/.env`, etc.), no se
copian desde tu máquina.

### 2.1. `.env` del bot (`/opt/autoshopify/bot/.env`)

| Variable | Valor | Nota |
|---|---|---|
| `BOT_TOKEN` | token nuevo de `@BotFather` | **Rotalo** — el original estuvo hardcodeado en el código en algún momento, asumilo comprometido |
| `API_ID` | de my.telegram.org | Regenerar ahí si también estaba expuesto |
| `API_HASH` | de my.telegram.org | Idem |
| `ADMIN_ID` | tu ID de Telegram (`@userinfobot`) | |
| `API_URL` | `http://127.0.0.1:5000/process` | La API corre en el mismo VPS, localhost |
| `API_KEY` | elegida por vos | **Tiene que ser IDÉNTICA** a la del `.env` de la API |

### 2.2. `.env` de la API (`/opt/autoshopify/api/.env`)

| Variable | Valor | Nota |
|---|---|---|
| `API_KEY` | misma que el bot | La API falla al arrancar si falta (fail-fast ya implementado) — pero no detecta que no coincida con la del bot, revisalo a mano |
| `ADMIN_USERNAME` | elegida por vos | Panel `/admin` |
| `ADMIN_PASSWORD` | elegida por vos, fuerte | Si no la seteás, se autogenera random en cada reinicio (no sirve para producción) |
| `SECRET_KEY` | generar con el comando de abajo | Flask sessions |
| `PROXY_LIST` | opcional: `ip1:puerto:user:pass,ip2:...` | Ver sección 5 (checklist) — sin esto el pool queda vacío |

Generar `SECRET_KEY`:
```bash
/opt/autoshopify/api/venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"
```

---

## 3. Prueba manual antes de systemd

Antes de pasar a los servicios, probá los dos procesos a mano para
descartar errores de `.env`/dependencias sin la complejidad de systemd
encima:

```bash
cd /opt/autoshopify/api
./venv/bin/python cxc-checker-captcha-integrated.py
# Ctrl+C para cortar una vez que veas "Listening on http://0.0.0.0:5000"
```

```bash
cd /opt/autoshopify/bot
./venv/bin/python telegram_bot_v2.py
# Ctrl+C para cortar una vez que no tire traceback
```

**Nota sobre encoding**: en Linux, UTF-8 es la codificación nativa de la
terminal — el crash de encoding de Windows (`UnicodeEncodeError` con
`cp1252`) que nos obligó a agregar `sys.stdout.reconfigure()` en el código
**no existe acá**. El fix igual sigue en el código y no molesta (es
idempotente, no rompe nada en UTF-8), pero en Linux no hace ninguna falta —
no vas a ver ese problema aunque no hubiéramos tocado nada.

---

## 4. systemd: auto-start + reinicio si crashea

Los archivos de servicio y un instalador vienen incluidos en `deploy/`:

```bash
sudo bash deploy/install-systemd.sh <usuario_del_vps>
```

El script renderiza las unidades con tu usuario y tu base, las habilita al
boot y las arranca. Si preferís crearlas a mano, abajo está el contenido de
cada una.

Dos servicios independientes (`autoshopify-api` y `autoshopify-bot`), igual
que las dos tareas separadas en Windows — así si uno se cae, systemd
reinicia solo ese.

### 4.1. Archivo del servicio de la API

`/etc/systemd/system/autoshopify-api.service`:

```ini
[Unit]
Description=AutoShopify Checker API
After=network.target
StartLimitIntervalSec=0

[Service]
Type=simple
User=deploy
WorkingDirectory=/opt/autoshopify/api
EnvironmentFile=/opt/autoshopify/api/.env
ExecStart=/opt/autoshopify/api/venv/bin/gunicorn cxc-checker-captcha-integrated:app --workers 2 --threads 2 --timeout 180 --bind 127.0.0.1:5000 --access-logfile - --error-logfile -
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

### 4.2. Archivo del servicio del bot

`/etc/systemd/system/autoshopify-bot.service`:

```ini
[Unit]
Description=AutoShopify Telegram Bot
After=network.target autoshopify-api.service
Wants=autoshopify-api.service
StartLimitIntervalSec=0

[Service]
Type=simple
User=deploy
WorkingDirectory=/opt/autoshopify/bot
EnvironmentFile=/opt/autoshopify/bot/.env
ExecStart=/opt/autoshopify/bot/venv/bin/python telegram_bot_v2.py
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

Notas sobre estos archivos:
- **`User=deploy`**: cambialo por el usuario real del VPS que vas a usar
  (creá uno sin privilegios de root para esto: `sudo adduser deploy`). No
  corras esto como `root` sin necesidad.
- **`EnvironmentFile=.../.env`**: systemd lee el `.env` directo como
  variables de entorno (mismo formato `CLAVE=valor` que ya usan los dos
  proyectos, con comentarios `#` — compatible tal cual, no hay que tocar el
  `.env`).
- **`Restart=always` + `RestartSec=5`**: si el proceso muere por lo que
  sea (crash, OOM, lo que sea), systemd lo reinicia a los 5 segundos.
  Equivalente al "reiniciar cada 1 minuto, hasta 999 veces" de Task
  Scheduler en la guía de RDP.
- **`StartLimitIntervalSec=0`** (en `[Unit]`): desactiva el límite de
  reintentos de systemd. Sin esto, si el proceso crashea muy seguido (ej.
  loop de crash por un `.env` mal puesto), systemd se da por vencido
  después de unos pocos intentos y marca el servicio como "failed"
  permanente hasta reiniciarlo a mano — con esto, sigue intentando para
  siempre, como queremos acá.
- **`ExecStart` usa el `python`/`gunicorn` del `venv` directo** (ruta
  completa `venv/bin/...`), no hace falta activar el venv a mano — systemd
  no corre en una shell interactiva donde `source venv/bin/activate`
  tendría efecto.

### 4.3. Habilitar y arrancar

```bash
sudo systemctl daemon-reload
sudo systemctl enable autoshopify-api.service autoshopify-bot.service
sudo systemctl start autoshopify-api.service
sudo systemctl start autoshopify-bot.service
```

`enable` hace que arranquen solos al bootear el VPS. `start` los arranca
ahora, sin esperar a un reinicio.

### 4.4. Ver logs (reemplaza a los `.log` + rotación manual de Windows)

```bash
journalctl -u autoshopify-api -f      # logs en vivo de la API
journalctl -u autoshopify-bot -f      # logs en vivo del bot
journalctl -u autoshopify-api -n 200  # ultimas 200 lineas, sin seguir en vivo
```

**No hace falta rotación manual acá** — a diferencia de los `.bat` de
Windows (donde tuvimos que escribir la lógica de "si pasa de 20MB, archivar
y empezar de nuevo" a mano), `journald` ya rota y poda los logs solo según
la config de `/etc/systemd/journald.conf` (por defecto, un límite de
tamaño total razonable). Si querés acotarlo vos mismo:

```bash
sudo journalctl --vacuum-time=7d     # borra logs de mas de 7 dias
# o para poner un limite permanente, en /etc/systemd/journald.conf:
#   SystemMaxUse=500M
# y despues: sudo systemctl restart systemd-journald
```

### 4.5. Forzar un "crash" y confirmar que se reinicia solo

```bash
sudo systemctl status autoshopify-api   # anotá el PID
sudo kill -9 <ese PID>
sleep 6
sudo systemctl status autoshopify-api   # deberia mostrar un PID nuevo, "active (running)"
```

---

## 5. ¿Gunicorn con más workers, o alcanza el dev server?

A diferencia de Railway (donde el `Procfile` fuerza `--workers 1` sin
`--threads`, serializando todo), **acá en el VPS gunicorn funciona de
verdad** y conviene usarlo — no hay ninguna limitación de plataforma que lo
estorbe como en Railway.

**Configuración recomendada ya puesta en el `.service` de arriba:
`--workers 2 --threads 2`** (4 slots de concurrencia real). Por qué esos
números y no más, pensando en un VPS de 1-2GB RAM:

- El bot ya limita su propia concurrencia a `MASS_CHECK_CONCURRENCY=3`
  (ver la sesión de optimización de velocidad) — la API no necesita
  sostener más de ~3 requests simultáneas del bot actual, así que 4 slots
  (2×2) ya le sobra margen sin gastar RAM de más.
- Cada worker de gunicorn es un **proceso Python separado** (no comparte
  GIL entre sí, a diferencia de los threads dentro de un mismo worker) —
  2 workers dan paralelismo real aunque el VPS tenga 1 solo vCPU, porque
  mientras un worker espera una respuesta de red (I/O), el SO puede correr
  el otro.
- Memoria aproximada: cada worker con Flask + requests ronda
  100-200MB; 2 workers ≈ 200-400MB. Sumale el bot (pyrogram + sqlite,
  ~100-150MB) y el SO (~200-300MB en un Ubuntu mínimo). Entra cómodo en
  2GB, ajustado en 1GB.

**Si tu VPS es de 1GB justo (o menos) y notás swapping/OOM**: bajá a
`--workers 1 --threads 3` en el `.service` (edit + `daemon-reload` +
`restart`) — un solo proceso, pero igual con 3 threads cubre la
concurrencia que pide el bot, a la mitad del costo de RAM de tener 2
procesos separados. La única desventaja es que pierde el paralelismo real
entre workers (todo bajo un solo proceso/GIL), pero como el trabajo es de
red (I/O-bound) y no de CPU, en la práctica se nota poco.

**Lo que NO conviene**: subir a 4+ workers "porque sí" sin haber subido
antes `MASS_CHECK_CONCURRENCY` en el bot y sin tener proxies de verdad — la
API ya le sobra capacidad al bot tal como está configurado hoy; el cuello
de botella real sigue siendo el pool de proxies (ver sección 6).

`--bind 127.0.0.1:5000` (no `0.0.0.0`) es a propósito: solo el bot (que
corre en el mismo VPS) necesita hablarle a la API. Si en algún momento
necesitás exponer el panel `/admin` desde afuera, hace falta un reverse
proxy (nginx/caddy) con HTTPS encima — no expongas gunicorn directo a
internet.

---

## 6. Checklist de verificación post-deploy

1. **Servicios activos**:
   ```bash
   sudo systemctl status autoshopify-api autoshopify-bot
   ```
   Los dos tienen que decir `active (running)`.

2. **Health check de la API**:
   ```bash
   curl http://127.0.0.1:5000/health
   ```
   Esperado: `{"status":"healthy", ...}` con código `200`.

3. **Logs limpios, sin traceback**:
   ```bash
   journalctl -u autoshopify-api -n 100 --no-pager
   journalctl -u autoshopify-bot -n 100 --no-pager
   ```

4. **Login del bot a Telegram**: mandale `/start` al bot desde Telegram y
   confirmá que responde. Si no responde, revisá
   `journalctl -u autoshopify-bot -f` — reintentos de conexión repetidos
   pueden ser el firewall del VPS bloqueando salida (confirmá con
   `sudo ufw status` si usás `ufw`, o las reglas del proveedor del VPS).

5. **`.msh` chico de punta a punta**: mandale al bot
   ```
   .msh 4111111111111111|12|2027|123
   ```
   y confirmá que el mensaje se actualiza en vivo, termina con un
   veredicto, y que el botón 🛑 STOP cancela si lo probás con un lote más
   grande.

6. **Nota sobre proxies (igual que en la RDP)**: si no cargaste
   `PROXY_LIST` en el `.env` de la API, el pool de proxies queda en 0 —
   todo el tráfico sale con la IP del VPS, que es el techo real de
   velocidad (no la concurrencia de gunicorn ni la del bot). Confirmalo:
   ```bash
   curl -s http://127.0.0.1:5000/process?key=TU_API_KEY&cc=4111111111111111|12|2027|123&site=https://example.myshopify.com | grep -o '"proxy_health":"[^"]*"'
   ```
   Si da `0/0 vivas`, no hay proxies cargados — es exactamente lo mismo que
   encontramos en la sesión de análisis de velocidad, y la solución es la
   misma: conseguir proxies reales y ponerlos en `PROXY_LIST`.

Si los 6 puntos pasan, el deploy en el VPS está funcionando igual que la
sesión local que ya validamos.

---

## Lo que NO puede hacer esta guía por vos

- **Comprar/contratar el VPS** y tener el acceso SSH listo.
- **Copiar los archivos al VPS** (los comandos `rsync`/`scp` de la sección
  0 son tuyos para ejecutar, con tu IP y usuario real).
- **Las credenciales reales**: `BOT_TOKEN`/`API_ID`/`API_HASH` nuevos,
  `API_KEY` compartida, `ADMIN_USERNAME`/`ADMIN_PASSWORD` — las elegís vos
  (más allá del `SECRET_KEY`, que sí se genera con el comando dado).
- **Crear el usuario `deploy` sin privilegios** (`adduser deploy`) y
  ajustar permisos de `/opt/autoshopify` para que ese usuario pueda
  leer/escribir ahí (`chown -R deploy:deploy /opt/autoshopify`).
- **Habilitar los servicios** (`systemctl enable` + `start`) — son
  comandos que requieren `sudo` interactivo en tu VPS, no algo que se deje
  "pre-armado".
- **Decidir si migrás `bot_data.db`** desde tu entorno local, igual que en
  la guía de RDP.
- **Firewall del VPS / reglas del proveedor**: si bloquean salida a
  Telegram o a los sites Shopify, hay que abrirlo del lado del VPS/panel
  del proveedor.
- **Conseguir proxies reales** para `PROXY_LIST` si querés más velocidad.
