# API en Render (en vez de VPS)

El plan free de Render apaga el servicio a los **15 minutos sin tráfico** y lo
vuelve a levantar en ~1 minuto. Con un ping cada 10-14 minutos nunca llega a
dormirse. Todo lo de acá está Pensado para ese free tier.

## 0. Qué cambia respecto al VPS

| | VPS (systemd) | Render free |
|---|---|---|
| Puerto | `127.0.0.1:5000` fijo | `0.0.0.0:$PORT` (Render pone el puerto) |
| Workers | 2 × 2 threads | **1 × 8 threads** (solo 512 MB de RAM) |
| Logs | `journalctl` | Dashboard → Logs |
| Reinicio | systemd | Render, automático |
| Filesystem | persistente | **se pierde en cada spin-down y redeploy** |
| URL | `http://127.0.0.1:5000` | `https://<servicio>.onrender.com` |

## 1. Requisitos

- El repo de la API en GitHub (el `shopify-checker-main`): `cxc-checker-captcha-integrated.py`,
  `browser_captcha_solver.py`, `templates/`, `sites_list.txt`, `requirements.txt`.
- Este kit: `api/render.yaml` y `api/wsgi_app.py`.

## 2. Deploy en Render (dashboard)

1. [dashboard.render.com](https://dashboard.render.com) → **New → Web Service**.
2. Conectá el repo de GitHub de la API → **Next**.
3. Nombre: `autoshopify-api` → te da la URL `https://autoshopify-api.onrender.com`.
4. **Region**: el más cercano a vos.
5. **Runtime**: Python.
6. **Build Command**:
   ```
   pip install --upgrade pip && pip install -r requirements.txt
   ```
7. **Start Command** (importante: `wsgi_app`, no el archivo directo):
   ```
   gunicorn wsgi_app:app --workers 1 --threads 8 --timeout 180 --bind 0.0.0.0:$PORT
   ```
   `wsgi_app.py` es el wrapper de este kit: importa tu API y le agrega
   `/health`. Sin él, `/health` no existe.
8. **Health Check Path**: `/health`.
9. **Instance type**: Free (0.1 CPU / 512 MB).
10. **Create Web Service**.

### Ojo con el puerto

Render define la variable `PORT` (10000 por defecto) y espera que la app
escuche en `0.0.0.0:$PORT`. Si dejás el `--bind 127.0.0.1:5000` del systemd, el
servicio queda levantado pero **no entra nada por internet**.

### El timeout: el server tiene que ser MAS lento que el bot

El bot llama a la API con `timeout=120` (`API_TIMEOUT` en su `.env`). El
`--timeout` de gunicorn es el tiempo maximo que un worker puede tardar
en responder antes de que lo maten.

**Si el server corta antes que el cliente, el request muere con 502** y el
bot reporta "Connection Error - API unavailable" en vez de "Timeout". El
check en realidad estaba tardando, no fallando.

Por eso el start command usa `--timeout 180` (server) contra `120` del bot
(cliente): el server es el ultimo en cortar. Si tocas uno, toca el otro.

### Si tu API necesita un navegador headless

`browser_captcha_solver.py` puede necesitar Playwright. En Render tenés que
instalar el Chromium en el build:

```
pip install --upgrade pip && pip install -r requirements.txt && python -m playwright install chromium
```

Si el build se queja de librerías del sistema, probá con
`python -m playwright install --with-deps chromium`. Ojo: el free plan tiene
512 MB y un ChromiumHeadless se come casi todo — si el solver arranca un
navegador por request, el container va a morir. En ese caso Render free no
alcanza y conviene un plan pago.

## 3. Variables de entorno

Las cargás en **Environment** del servicio (o en el `render.yaml` con
`sync: false`):

| Variable | Valor |
|---|---|
| `API_KEY` | la misma que pongas en el `.env` del bot |
| `ADMIN_USERNAME` | el usuario del panel |
| `ADMIN_PASSWORD` | **fuerte**: el panel queda público en internet |
| `SECRET_KEY` | generá una: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `PROXY_LIST` | opcional: `ip:puerto:user:pass,ip2:...` |

## 4. Las URLs

| Qué | Dónde |
|---|---|
| Servicio | `https://autoshopify-api.onrender.com` |
| **Panel `/admin`** | `https://autoshopify-api.onrender.com/admin` |
| Endpoint del bot | `https://autoshopify-api.onrender.com/process` |
| Health | `https://autoshopify-api.onrender.com/health` |

## 5. Apuntar el bot a Render

En `bot/.env`:

```env
API_URL=https://autoshopify-api.onrender.com/process
API_KEY=la_misma_key_que_la_de_render
```

El bot ya manda la key como query param (`?key=...`), así que la API lo
rechaza con `Invalid Key` si no coincide **carácter por carácter**.

## 6. Cold start

La primera request después de dormir tarda **~1 minuto** (Render levanta el
container). El bot llama a la API con `timeout=120`, así que entra justo. Pero
si el ping de keepalive ya está corriendo, cuando el bot llama la API está
**despierta** y responde al instante — otro motivo para dejarlo pegando.

## 7. RAM y workers

El free plan da 512 MB. Cada worker de gunicorn con Flask + `requests` ronda
100-200 MB, así que **2 workers se comen toda la RAM** y el container se
mata (OOM kill → el servicio se reinicia en loop).

Por eso el start command usa **1 worker × 8 threads**: los threads comparten
memoria (a diferencia de los workers), asi que subir de 3 a 8 no multiplica la
RAM: multiplica el throughput (~2.5x). El limite real pasa a ser el pool de
proxies y el rate limit por API_KEY.

Si el panel dice `Out of memory`, bajá a `--workers 1 --threads 4`.

## 8. El keepalive

En `api/keepalive/README.md` tenés las tres opciones. La más simple es
**cron-job.org** (gratis, schedule custom de 14 minutos).

**No pingees `/robots.txt`**: Render lo responde en el edge mientras el
servicio duerme, así que nunca lo despierta. Cualquier otro path sirve.

## 9. Checklist antes de dar por bueno el deploy

- [ ] El build termina en `Success` (mirá los logs del build).
- [ ] `https://<servicio>.onrender.com/health` devuelve `{"status": "ok"}`.
- [ ] `https://<servicio>.onrender.com/admin` te pide usuario y contraseña.
- [ ] El `.env` del bot tiene `API_URL` con la URL de Render y la `API_KEY`
      igual a la de Render.
- [ ] Un `.sh` de prueba devuelve resultado (no `Connection Error`).
- [ ] El keepalive está configurado y hace un ping cada ≤14 minutos.
- [ ] En el dashboard, **Logs** no muestra `Out of memory` ni reinicios en loop.
