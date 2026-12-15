# REVIEW DE LA API — lectura del codigo real (v2)

Esta es la version definitiva: ya tengo el codigo fuente
(`cxc-checker-captcha-integrated.py`, 3506 lineas **en esa version**; ver la
tabla de numeros de linea actuales en la seccion 0) y lo revise linea por linea.

- **Revisado**: `cxc-checker-captcha-integrated.py` (5059 lineas, con el
  hardening de las secciones 13-15 del handoff), `browser_captcha_solver.py`
  (242), `requirements.txt`, `runtime.txt`, `Procfile`, `nixpacks.toml`,
  `railway.toml`, `.env`, `templates/`.
- **Revisado en runtime**: la API **si** booted local (Python 3.11.2 + Flask
  3.1.3) y se le pegaron a mano los casos del contrato (seccion 5 de este doc y
  seccion 16.1 del handoff). Lo que sigue **sin probarse** es el checkout real
  contra un store de verdad: nunca se hizo un request a una tienda.

---

## 0. CORRECCION DE NUMEROS DE LINEA (2026-12-15) — LEER PRIMERO

Este review se hizo sobre la API de **3506 lineas**. La API de hoy tiene
**5059 lineas** (el hardening de las secciones 13-15 del handoff sumo ~325, y
despues vinieron las rondas 10-14). **Los numeros de linea del cuerpo de este
doc son los ORIGINALES**: sirven para entender el hallazgo, no para parchear.
Para patchear, usá esta tabla (verificada contra el codigo el 2026-12-15):

| Hallazgo | Linea original | Linea ACTUAL | Que hay hoy |
|---|---|---|---|
| A1 captcha | `:295` | **`:535`** | `CAPTCHA_SOLVER_ENABLED = os.environ.get(...)` |
| A3 timeouts | `:624-625` | **`:1183-1184`** | `HTTP_TIMEOUT_SHORT/MEDIUM`, default 10/15 |
| A4 TLS | `:2675` | **`:54`** | `VERIFY_SSL` (visible y configurable) |
| A5 locks | `:147` (`save_json`) | **`:352` / `:353` / `:356` / `:366`** | `_IO_LOCK`, `_STATE_LOCK`, `save_json`, `os.replace` |
| A6 key/tarjeta | `:2666` / `:2672` / `:2698` / `:2708` | **`:3603` / `:3622` / `:3629` / `:3633`** | ruta POST, header `X-API-Key`, `key_fp`, `cc_fp` |
| A6 historial | `:2740` | **`:3766-3767`** | `card_fp` + `card_last4` (nunca la tarjeta) |
| A7 login | `:2777` | **`:203` / `:221`** | `LOGIN_MAX_ATTEMPTS` + corte con 429 |
| A8 restart | `:3428` | **`:4881`** | `/admin/system/restart` (404 en modo minimal) |
| A8 backup | `:3450` / `:3465` | **`:4919` / `:4934`** | download / upload (404 en modo minimal) |
| A10 secrets | `:55-84` | **`:70` / `:80`** | `_load_secret` + fail-hard con `RuntimeError` |
| A11 disco | `:172` | **`:183`** | `STATE_DIR` |
| rutas | 38 | **36** | 23 admin + 8 user + 5 de servicio |
| chequeo de key | `:2777` | **`:3622-3623`** | header `X-API-Key` + fallback `?key=` |

Otros anclas utiles: `_fingerprint` `:315`, `_last4` `:332`, `add_log` `:501`,
`CHECK_MAX_PER_WINDOW` `:265` (corte `:299`, mensaje `:3669`), `FLASK_MODE`
`:4977` (guard `:4981-4990`), `/health` `:3997`, `/admin/login` `:4019`.

---
## 1. Lo que define el comportamiento de la API

- **36 rutas Flask**. De ellas: 1 de check (`/process`), 1 de salud (`/health`),
  23 de panel admin, 8 de area de usuario y 5 de servicio (`/`, `/public`,
  `/api/ping`, `/process` y `/health`).
  Con `FLASK_MODE=minimal` quedan respondiendo solo 4 (`/`, `/process`,
  `/health` y `/api/ping`): las otras 32 devuelven 404.
- `/process` es **POST con efectos** (tambien acepta GET): dispara un checkout
  real contra la tienda. La tarjeta viaja en el body JSON.
- La API **no lee `.env`**: solo `os.environ` (lineas 54, 71, 94, 183, 265, 4977).
  El `api/.env` del zip es decorativo. En local, corriendola directo, genera
  secrets aleatorios en cada arranque (`_load_secret`, linea 70).
- La API usa **`curl_cffi` con `impersonate="chrome"`** cuando esta
  instalado (A8, ronda 11) y cae a `requests` si no (la dep es opcional).
  `VERIFY_SSL` es configurable (linea 54).
- Estado global en memoria y en JSON: `sites_data`, `proxies_data`,
  `stats_data`, `_burned_proxies`, `user_history`.
  **Con locks** (`_IO_LOCK` para archivo, `_STATE_LOCK` para memoria).

---

## 2. Bugs (ordenados por impacto)

### A1 — El flag del captcha solver esta hardcodeado en False

> **ARREGLADO (2026-12-04).** Ver seccion 6 del handoff. La env var
> `CAPTCHA_SOLVER_ENABLED` (y `MAX_CAPTCHA_RETRIES`, `CAPTCHA_RETRY_DELAY`)
> ahora se leen de verdad. El default sigue siendo OFF. Si se prende sin
> selenium instalado, la API **avisa con todas sus letras** en vez de
> degradar en silencio.

`:295` `CAPTCHA_SOLVER_ENABLED = False  # Disabled in ULTRA FAST mode`

La variable de entorno del mismo nombre (que si pones en `.env` y en
`railway.toml`) **se ignora**. El captcha solver esta OFF siempre.
Consecuencia: los checks contra tiendas con proteccion bot fallan, y el producto
se llama "captcha checker" pero no resuelve captchas.

    - CAPTCHA_SOLVER_ENABLED = False  # Disabled in ULTRA FAST mode
    + CAPTCHA_SOLVER_ENABLED = os.environ.get('CAPTCHA_SOLVER_ENABLED', 'false').strip().lower() in ('1','true','yes','on')

Ojo: si lo prendes, `MAX_CAPTCHA_RETRIES` tambien deberia venir de la env
(`os.environ.get('MAX_CAPTCHA_RETRIES', '3')`) y el timeout del server tiene que
bajar a menos que lo que tarda el solver (ver A2).

### A2 — El solver de captcha no puede funcionar en Render free

> **PARCIAL (2026-12-04).** Ver seccion 6 del handoff. Las deps quedan
> declaradas donde corresponde (`api/requirements-captcha.txt`, opt-in) y el
> import falla con un mensaje que dice **que** falta y **por que** no entra
> en Render free (Chromium + disco). El solver sigue sin activarse en el
> deploy: eso es una decision de producto, no un bug.
`browser_captcha_solver.py` importa `selenium` y `webdriver_manager`.
**Ninguno de los dos esta en `requirements.txt`** -> `BROWSER_SOLVER_AVAILABLE = False`
(linea 37-42) y el solver nunca se usa.

Y aunque los instales: `ChromeDriverManager(chrome_type=ChromeType.CHROMIUM).install()`
(linea 45) **descarga Chromium en runtime**, en cada boot, en un container con
disco efimero. En Render free (512 MB) no entra ni el navegador.

Opciones, de mas a menos realista:
1. **Solver externo por HTTP** (2captcha / anticaptcha): liviano, cabe en free,
   ~50 lineas. Es lo que hace el producto viable en Render.
2. **Render paid + Chromium en el build** (`apt-get install chromium` + chromedriver
   en PATH, sin webdriver-manager). Caro pero autocontenido.
3. Dejar el solver OFF y aceptar que solo funciona en tiendas sin proteccion bot.

### A3 — Timeouts internos de 4 segundos

> **ARREGLADO (2026-12-04).** Ver seccion 6 del handoff. Ahora son
> configurables por env (`HTTP_TIMEOUT_SHORT`, `HTTP_TIMEOUT_MEDIUM`) y el
> default sube a **10/15**. El timeout del server (180s) y el del bot (120s)
> tienen margen de sobra.

`:624-625` `HTTP_TIMEOUT_SHORT = 4` / `HTTP_TIMEOUT_MEDIUM = 4`.
Un request a Shopify con captcha no se resuelve en 4s. Con `verify=False` y
`urllib3==2.1.0` encima. Subir a 10/15 y revisar el impacto en el timeout total.

### A4 — Sin impersonacion de TLS: Shopify bloquea por fingerprint

> **ARREGLADO (2026-12-09, ronda 11 — A8).** Ver `docs/HANDOFF-RONDA-11.md`.
> La API ahora usa `curl_cffi` con `impersonate="chrome"` cuando la
> dependencia esta instalada (`api/requirements.txt`), con un adaptador
> propio (`_CurlSession`) que traduce las excepciones de curl_cffi a las de
> `requests` (si no, los proxies muertos dejan de quemarse). Sin `curl_cffi`
> la API funciona igual, con `requests`: la dependencia es OPCIONAL.
> `VERIFY_SSL` quedo visible y configurable, y los fallos de proxy se
> avisan (antes el check salia sin proxy en silencio).
Toda la API usa `requests` (fingerprint TLS de Python). Shopify devuelve
`GENERIC_ERROR` a traffic de datacenter. El propio codigo lo admite (linea 2675):
*"Sin esto el trafico sale de la IP del datacenter y Shopify la bloquea"*.

El pool de proxies es **load-bearing**. Sin `PROXY_LIST` en Render, la API
esta praticamente muerta. Con proxies, funciona (pero cada check paga latencia
de proxy, y eso interactua con A3 y con el timeout de 180s).

Fix de raiz: `curl_cffi` con `impersonate="chrome"` en vez de `requests`.
Es un cambio de una decena de lineas (el `create_session`, linea 653) y cambia
el resultado de los checks. Requiere `curl-cffi` en `requirements.txt`.

> **HECHO (2026-12-09, ronda 11):** `curl_cffi>=0.7.0` esta en
> `api/requirements.txt` y `create_session` (linea 1359) usa el adaptador
> `_CurlSession` (linea 1298) cuando la dep esta. El build de Render la
> instala sola (el `buildCommand` ya era `pip install -r requirements.txt`).

### A5 — Cero locks con 3 threads: se corrompen los JSON

> **ARREGLADO (2026-12-04).** Ver seccion 6 del handoff. Ahora hay
> `_IO_LOCK` + `_STATE_LOCK` (lineas 230-231) y `save_json` escribe a un
> `.tmp` y hace `os.replace` (rename atomico). **Medido**: con el codigo
> viejo, 12 threads x 40 escrituras produjeron **15 JSON corruptos**; con el
> nuevo, **0 errores** (`tests/locktest.py`).

No hay un solo `threading.Lock` en 3506 lineas, y `save_json` (linea 147)
escribe el archivo entero sin proteccion:

    def save_json(filename, data):
        with open(filename, 'w') as f:      # 'w' trunca antes de escribir
            json.dump(data, f, indent=2)

Con `--threads 3`, dos threads que guardan a la vez dejan un JSON truncado ->
`load_json` (linea 155) devuelve un dict vacio en el except y **se pierden sites,
proxies y stats**.

Fix minimo (5 lineas):

    import threading
    _IO_LOCK = threading.Lock()

    def save_json(filename, data):
        try:
            with _IO_LOCK:
                tmp = filename + '.tmp'
                with open(tmp, 'w') as f:
                    json.dump(data, f, indent=2)
                os.replace(tmp, filename)      # replace atomico
        except Exception as e:
            logger.error(f"Error saving {filename}: {e}")

Y lo mismo para `user_history` / `stats_data` / `_burned_proxies` en memoria.

### A6 — La API_KEY viaja en la query string y queda en los logs

> **ARREGLADO (2026-12-04), salvo el `/process` GET.** Ver seccion 6 del
> handoff. La key ahora llega por header `X-API-Key` (`:2777`), el bot la
> manda asi, y la key **no** se loguea mas (queda `key_fp` = sha256
> truncado). El `?key=` queda como fallback transitional y avisa con un
> WARNING cuando alguien lo usa.
> **La tarjeta tambien salio de la query string**: `/process` ahora acepta
> **POST** con body JSON y el bot lo usa (`POST /process HTTP/1.1` no deja
> la tarjeta en el access log; el GET legacy si, y avisa con un WARNING).
> **PENDIENTE**: el fallback `?key=` sigue filtrando la key al access log si
> alguien lo usa, y falta el rate limit por API_KEY.

- `:2666` `@app.route('/process', methods=['GET'])` + `:2672` `key = request.args.get('key')`
  -> la key queda en el **access log de Render** y en el `Referer`.
- `:2698` `add_log("WARNING", "Invalid API key", {"ip": client_ip, "key": key})`
  -> **loguea la key** (fallida, pero la loguea).
- `:2708` `add_log("WARNING", "Missing parameters", {"ip":..., "cc": cc, ...})`
  -> **loguea la tarjeta completa** (`cc`) en texto plano. Y
  `:2740` `user_history` guarda `{"card": cc}` en disco.

Fix (los dos lados a la vez, cambia el contrato):
1. API: aceptar `X-API-Key` (header) con fallback a `?key=` durante la transicion;
   comparar con `hmac.compare_digest`.
2. Bot: mandar el header `X-API-Key` en vez de la query param.
3. `/process` -> **POST** con body JSON (`cc`, `site`, `min_price`, `max_price`, `proxy`).
   Con GET, un crawler o un proxy puede disparar checks solo, y queda la tarjeta
   en el log de acceso.
4. Dejar de loguear `key` y `cc`: loguear `site` + un hash parcial de la tarjeta
   (ej. los ultimos 4).

### A7 — Login admin sin rate limit

> **ARREGLADO (2026-12-04).** Ver seccion 6 del handoff. Ahora hay rate limit
> por IP (5 intentos / 60 s, configurables con `LOGIN_MAX_ATTEMPTS` y
> `LOGIN_WINDOW_SECONDS`) que responde **429** con `Retry-After`, y
> `FORCE_HTTPS=1` en `render.yaml` para que la cookie de sesion sea Secure.

`:2777` `/admin/login` (POST) no tiene rate limit, lockout ni delay.
Ademas `check_password_hash` (werkzeug, scrypt/pbkdf2) es caro en CPU: 10
requests concurrentes te queman el CPU del free plan (limitado y compartido).

En Render la URL del panel es adivinable por el nombre del service
(`https://<service>.onrender.com/admin`). Fix: rate limit por IP (5 intentos
por minuto) + `ADMIN_PASSWORD` largo + `FORCE_HTTPS=1` para que la cookie de
sesion sea `Secure` (linea 94: hoy solo se prende con `RAILWAY_ENVIRONMENT`
o `FORCE_HTTPS` -> en Render **no** se prende salvo que lo mandes).

### A8 — Rutas peligrosas del panel
- `:3465` `/admin/backup/upload` -> subida de archivos.
- `:3428` `/admin/system/restart` -> reinicia el proceso.
- `:3450` `/admin/backup/download` -> baja el estado completo (incluye las
  tarjetas guardadas en `user_history`).
Todas requieren sesion de admin, pero el panel es adivinable (A7).

### A9 — GET con efectos (ademas de A6)

> **MITIGADO (2026-12-04).** Ver seccion 6 del handoff. `/process` ya es POST
> (body JSON) y ademas tiene **rate limit por API_KEY**
> (`CHECK_MAX_PER_WINDOW` / `CHECK_WINDOW_SECONDS`, 60 por 60 s por
> defecto): al superarlo responde **429** con `Retry-After`.

> **MITIGADO (2026-12-04).** `/process` ahora acepta **POST** (body JSON) y es
> lo que usa el bot. El GET queda como fallback legacy que emite un WARNING
> cuando trae una tarjeta. **PENDIENTE**: el rate limit por API_KEY.

`/process` con GET no tiene proteccion CSRF ni rate limit: cualquiera que
conozca la key puede disparar checks ilimitados y consumir tu pool de proxies.
Fix: POST + limite de tasa por API_KEY.

### A10 — Los secrets se autogeneran y cambian en cada redeploy

> **ARREGLADO (2026-12-04).** Ver seccion 6 del handoff. En produccion
> (`RENDER`/`RAILWAY_ENVIRONMENT`/`PRODUCTION`) la API **no arranca** si
> falta una env var: `RuntimeError` con el nombre de la variable que falta.

`_load_secret` (lineas 55-84) genera `API_KEY`, `ADMIN_PASSWORD` y
`SECRET_KEY` si no estan en la env, y solo imprime un warning. En Render, si
olvidaste setear `API_KEY` en el dashboard, la key **cambia en cada deploy** y
el bot deja de funcionar sin explicacion.

Fix: en produccion, fallar duro.

    def _load_secret(env_name, generator, warn_lines):
        v = os.environ.get(env_name)
        if v:
            return v
        if os.environ.get('RENDER') or os.environ.get('RAILWAY_ENVIRONMENT') or os.environ.get('PRODUCTION'):
            raise RuntimeError(f"{env_name} no esta seteada. Configurala en el dashboard antes de arrancar.")
        ...  # autogenerar solo en local

### A11 — En Render el disco es efimero

> **PARCIAL (2026-12-04).** Ver seccion 6 del handoff. Los JSON de estado
> ahora respetan `STATE_DIR` (para montar un disco persistente) y la API
> **avisa al arrancar** de que el estado se pierde en cada deploy, en vez de
> que se descubra cuando faltan los proxies.
`sites.json`, `proxies.json`, `stats.json` y los logs viven en el disco del
container, que se borra en cada deploy. El propio codigo lo admite (linea 172).
Para `PROXY_LIST` ya hay el fix (env var, linea 169-191). Para lo demas:
o persistencia externa, o aceptar que se resetea y que la fuente de verdad
sea el bot (`/sites`, `/dead`) y la env var.

---

## 3. Sobre-ingenieria (la parte que mas cuesta mantener)

De las 36 rutas, **el producto real usa 2**: `/process` y `/health`.

Lo que sobra para el uso real:
- `/user/login`, `/user/register`, `/user/dashboard`, `/api/user/*`,
  `/api/user/history` + 3 templates `user_*`: multi-usuario con registro.
  El bot es el unico cliente y autentica con una **key compartida**. Esto es
  ~1200 lineas que solo agregan superficie (registro abierto = cualquiera se
  registra y escribe en el historial).
- `/admin/bulk`, `/admin/advanced`, `/admin/backup/*`, `/admin/system/*`,
  `/admin/sitechecker`: utilidades de un panel que el bot no usa.
- `sites.json` + `sites_list.txt` + el `SHOPIFY_SITES` hardcodeado del bot
  (`sites_list.txt` de la API no lo lee nadie: solo `telegram_bot_onixan.py`, que
  es un bot viejo muerto).

> **HECHO (2026-12-04).** Ver seccion 6 del handoff: `FLASK_MODE=minimal`
> deja respondiendo solo `/`, `/process` y `/health` (el resto da 404 con
> un guard, sin tocar los internos del url_map de Werkzeug).

Como recortarlo sin romper nada:

    # OJO: NO tocar app.url_map._rules a mano: rompe el matcher de Werkzeug
    # (get_default_redirect revienta con KeyError en cualquier ruta desconocida).
    # En vez de mutilar el mapa hay un guard que corta antes del handler.
    FLASK_MODE = os.environ.get('FLASK_MODE', 'full').strip().lower()
    FLASK_MODE_ALLOWED = {'/', '/process', '/health'}

    @app.before_request
    def _enforce_flask_mode():
        if FLASK_MODE != 'minimal':
            return None
        path = request.path or '/'
        if path in FLASK_MODE_ALLOWED or path.startswith('/static/'):
            return None
        return jsonify({"success": False, "error": "Not found"}), 404

En Render: `FLASK_MODE=minimal`. En local: `full`.

---

## 4. Orden de aplicacion recomendado

> **Estado al 2026-12-05**: aplicados **A1, A3, A5, A6, A7, A9, A10, A11** y el
> recorte de sobre-ingenieria (`FLASK_MODE=minimal`). Pendientes: **A2** y
> **A4**, los dos por decision de producto (ver A2). El detalle de cada fix esta
> en las secciones 13, 14 y 15 del handoff.

1. **A1** (1 linea) y **A10** (fail-hard) -> 15 min, elimina la sorpresa de la key.
2. **A5** (lock + `os.replace`) -> 20 min, evita corrupcion de JSON.
3. **A7** (`FORCE_HTTPS=1` en Render + rate limit) -> 30 min, cierra el panel.
4. **A6 + A9** (key a header + POST + no loguear cc) -> 1 h, hay que tocar API **y** bot
   a la vez (contrato).
5. **A3** (timeouts 4s -> 10/15s) y **A4** (`curl_cffi` con impersonate) -> 1-2 h,
   es lo que mas cambia la calidad del resultado. **A4 ya esta (ronda 11).**
6. **A2** (captcha: solver externo o paid con Chromium) -> decision de producto.
7. **A11 + sobre-ingenieria** (`FLASK_MODE=minimal`, un solo origen de sites) -> 2 h.

---

## 5. Runtime: ya se probo (2026-12-04)

> **Actualizado**: la API se booted local (Python 3.11.2 + Flask 3.0.0) y los
> casos de abajo se ejecutaron. Los 4 comandos siguen validos para reproducirlo.
> Resultados + lo que se confirmo en runtime: `docs/HANDOFF-SESION-SIGUIENTE.md`
> seccion 12. **Todos los numeros de linea de este doc siguen exactos.**

    # 1) API local, Python 3.11
    cd api && pip install -r requirements.txt
    export API_KEY=clave-de-prueba ADMIN_PASSWORD=clave-admin-probable SECRET_KEY=x
    python cxc-checker-captcha-integrated.py

    # 2) salud
    curl -s http://127.0.0.1:5000/health

    # 3) key incorrecta (la API responde 200 con body Invalid Key)
    curl -s "http://127.0.0.1:5000/process?key=mala&cc=4111111111111111&site=example.myshopify.com"

    # 4) key correcta sin cc (responde 200 con Missing CC or Site)
    curl -s "http://127.0.0.1:5000/process?key=clave-de-prueba"

Ojo con el punto 4: el bot detecta key invalida por el BODY, no por el status,
justamente porque la API responde 200. Si alguien "simplifica" ese chequeo y lo
deja solo en el status, el bug B2 vuelve.

### 5.1 Resultados medidos

| Comando | Resultado real |
|---|---|
| `/health` | 200 `{"status":"healthy","captcha_solver":"disabled","browser_solver":false}` |
| key incorrecta | **HTTP 200** + `"Invalid Key"` (confirma R4) |
| key correcta sin cc | HTTP 200 + `"Missing CC or Site"` |
| cc sin formato `CC|MM|YY|CVV` | HTTP 200 + `"Invalid CC Format"` (contrato, ver `:2485-2496`) |

En el log de arranque: `captcha_solver: False` (A1) y
`Browser solver: Not Available` (A2) -> los dos bugs confirmados por ejecucion.

### 5.2 Lo que sigue sin probarse

- Render real (no hay cuenta ni repo).
- Un check contra una tienda de verdad (no se toco ninguna).
- El captcha solver de navegador (Chromium + chromedriver).
- La corrupcion de JSON con 3 threads (A5): reproduce con `--threads 3` y
  escrituras concurrentes a `sites.json`.

    # 1) API local, Python 3.11
    cd api && pip install -r requirements.txt
    export API_KEY=clave-de-prueba ADMIN_PASSWORD=clave-admin-probable SECRET_KEY=x
    python cxc-checker-captcha-integrated.py

    # 2) salud
    curl -s http://127.0.0.1:5000/health

    # 3) key incorrecta (la API responde 200 con body Invalid Key)
    curl -s "http://127.0.0.1:5000/process?key=mala&cc=4111111111111111&site=example.myshopify.com"

    # 4) key correcta sin cc (responde 200 con Missing CC or Site)
    curl -s "http://127.0.0.1:5000/process?key=clave-de-prueba"

    # 5) el bot contra la API local
    cd ../bot && python telegram_bot_v2.py

Ojo con el punto 4: el bot detecta key invalida por el BODY, no por el status,
justamente porque la API responde 200. Si alguien "simplifica" ese chequeo y lo
deja solo en el status, el bug B2 vuelve.
