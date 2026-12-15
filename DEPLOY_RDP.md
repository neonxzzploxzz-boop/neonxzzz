# Deploy en RDP (Windows) — bot de Telegram + API checker

Guía paso a paso para correr el bot (`autoshopify_bot_v4_check`) y la API
checker (`shopify-checker-main (3)`) juntos en un servidor Windows remoto
(RDP), igual que los tenemos corriendo en local ahora mismo.

No se usa Docker ni Railway acá — son dos procesos Python corriendo directo
en Windows, mantenidos vivos con el Programador de Tareas de Windows (Task
Scheduler).

---

## 0. Layout de carpetas recomendado en la RDP

Para que los scripts `.bat` de este kit funcionen sin editar rutas, copiá
todo con esta estructura dentro de la RDP:

```
C:\AutoShopify\
├── bot\
│   ├── telegram_bot_v2.py
│   ├── sites_list.txt
│   ├── requirements.txt
│   ├── .env                  <- lo creás vos en la RDP, no se copia
│   ├── .env.example
│   ├── .gitignore
│   └── start_bot.bat
├── api\
│   ├── cxc-checker-captcha-integrated.py
│   ├── browser_captcha_solver.py
│   ├── templates\
│   ├── sites_list.txt
│   ├── requirements.txt
│   ├── requirements-windows.txt
│   ├── .env                  <- lo creás vos en la RDP, no se copia
│   ├── .env.example
│   ├── .gitignore
│   └── start_api.bat
└── start_all_manual.bat      <- solo para pruebas manuales, no para producción
```

### ⚠️ Qué copiar exactamente

Este kit ya viene **plano**: el bot está en `bot\` y los scripts de arranque
en la carpeta que les corresponde. No hay copias duplicadas entre qué elegir.

Copiá la carpeta `bot\` completa a `C:\AutoShopify\bot\`:
- `telegram_bot_v2.py`
- `sites_list.txt`
- `requirements.txt`
- `.env.example` (de referencia — el `.env` real se escribe a mano en la RDP, ver sección 2)
- `.gitignore`
- `start_bot.bat`
- `logs\` (la crea el script, puede ir vacía)

**La API SÍ viene en este kit**: el código está en `api\`
(`cxc-checker-captcha-integrated.py`, `browser_captcha_solver.py`, `templates\`).
Copiá el kit entero a `C:\AutoShopify\` — ver `api\README.md` para cómo
preparar el venv. Sin el `.py` de la API, `start_api.bat` no arranca y los
checks fallan.

**NO copiar** (son estado local, se regeneran solos o no sirven en la RDP):
`__pycache__\`, `*.session`, `*.session-journal`, `bot_data.db` (a menos que
quieras migrar los usuarios/keys ya existentes — ver nota al final),
`products_cache.json`, `*.log`, `.env` real.

> La versión vieja del bot (la que estaba un nivel más arriba en el zip
> original, sin los fixes de seguridad, race conditions ni concurrencia) **no
> viene en este kit**. Si la tenés guardada en otro lado, borrala — no la uses.
## 1. Instalar Python y dependencias

1. Instalá **Python 3.12** (o 3.11+) de [python.org](https://www.python.org/downloads/windows/) en la RDP — marcá "Add python.exe to PATH" en el instalador.
2. Verificá en una consola (cmd o PowerShell):
   ```
   python --version
   pip --version
   ```
3. Instalá las dependencias del bot:
   ```
   cd C:\AutoShopify\bot
   pip install -r requirements.txt
   ```
4. Instalá las dependencias de la API — **con el archivo `requirements-windows.txt`, no el `requirements.txt` original**:
   ```
   cd C:\AutoShopify\api
   pip install -r requirements-windows.txt
   ```
   El `requirements.txt` original incluye `gunicorn`, que **no soporta
   Windows** (depende de `fcntl`, que es de Unix) — `pip install` con ese
   archivo va a fallar justo en esa línea. En Windows no hace falta gunicorn
   de todas formas (ver sección 4, Procfile).

---

## 2. Variables de entorno (`.env` de cada proyecto)

Ninguno de los dos `.env` se copia desde tu máquina — se escriben a mano en
la RDP, para no mover secretos de un lado a otro sin necesidad.

### 2.1. `.env` del bot (`C:\AutoShopify\bot\.env`)

```env
BOT_TOKEN=<TOKEN_NUEVO_de_BotFather>
API_ID=<tu_api_id>
API_HASH=<tu_api_hash>
ADMIN_ID=<tu_id_de_telegram>

API_URL=http://127.0.0.1:5000/process
API_KEY=<MISMA_KEY_que_el_.env_de_la_API>
```

**`BOT_TOKEN` debe ser NUEVO, no el que venías usando.** El token real
estuvo hardcodeado en el código fuente en algún momento de este proyecto
(antes de los parches de seguridad) — si ese código circuló o se subió a
algún repo, hay que asumir que el token viejo está comprometido. Generá uno
nuevo con `@BotFather` → `/revoke` sobre el bot existente (o `/newbot` si
preferís arrancar de cero) antes de poner esto en producción.

`API_ID`/`API_HASH` salen de <https://my.telegram.org> (si también estaban
hardcodeados antes, lo prudente es regenerarlos ahí mismo). `ADMIN_ID` es tu
ID numérico de Telegram (te lo da `@userinfobot`).

### 2.2. `.env` de la API (`C:\AutoShopify\api\.env`)

```env
API_KEY=<MISMA_KEY_que_el_.env_del_bot>
ADMIN_USERNAME=<elegí_un_usuario>
ADMIN_PASSWORD=<elegí_una_password_fuerte>
SECRET_KEY=<generar_con_el_comando_de_abajo>
```

Generar un `SECRET_KEY` fuerte:
```
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

- **`API_KEY` tiene que ser IDÉNTICA** en los dos `.env` (bot y API) —
  carácter por carácter. Si no coincide, la API va a rechazar cada
  request del bot con `"Invalid Key"` y nada va a funcionar, sin que sea
  obvio por qué. La API además **ya falla al arrancar** si `API_KEY` falta
  (fail-fast agregado en un parche anterior) — pero no detecta si la
  pusiste pero no coincide con la del bot, así que revisalo a mano.
- `ADMIN_USERNAME`/`ADMIN_PASSWORD`/`SECRET_KEY` son para el panel
  `/admin` de la API. Si no los seteás, la API arranca igual pero
  autogenera una password random en cada reinicio y la imprime en el log
  — no sirve para producción, fijalos.
- Opcional pero recomendado: `PROXY_LIST=ip1:puerto:user:pass,ip2:puerto:user:pass`
  (separados por coma, salto de línea o espacio) — sin esto el pool de
  proxies queda vacío y todo el tráfico sale con la IP de la RDP (ver el
  análisis de velocidad: es el techo real de rendimiento actual).

---

## 3. Scripts de arranque (`.bat`)

Este kit incluye:

- **`bot\start_bot.bat`** — arranca el bot.
- **`api\start_api.bat`** — arranca la API checker.
- **`start_all_manual.bat`** (en la raíz) — abre los dos en ventanas
  minimizadas, **solo para probar a mano**. No lo uses para producción:
  si cerrás sesión de la RDP sin dejarlo corriendo "as a service" vía Task
  Scheduler, el proceso puede morir con la sesión.

Los dos `.bat` de producción (`start_bot.bat`, `start_api.bat`):
- Setean `PYTHONIOENCODING=utf-8` y `PYTHONUTF8=1` (ya no son estrictamente
  necesarios — el crash de encoding de Windows se arregló en el código con
  `sys.stdout.reconfigure()` — pero no está de más tenerlos como respaldo).
- Corren python **en primer plano** (sin `start`), a propósito: así, si el
  proceso muere, la tarea de Task Scheduler que lo lanzó "falla" al mismo
  tiempo, y ahí es donde entra el auto-reinicio (sección 4).
- Escriben el log a `logs\bot.log` / `logs\api.log` (se crea la carpeta
  `logs\` sola) y rotan ese log solos cuando pasa ~20 MB (se archiva como
  `.old.log`, se pisa el anterior — no crece infinito).
- Siempre terminan con código de error (`exit /b 1`), pase lo que pase
  — justamente para que Task Scheduler siempre lo trate como "falló" y
  aplique la regla de reinicio, en vez de a veces decidir que "terminó
  bien" y quedarse sin reiniciar.

---

## 4. Task Scheduler: arranque automático + reinicio si se cae

Repetí estos pasos **dos veces** — una para `start_bot.bat`, otra para
`start_api.bat`. Son dos tareas independientes a propósito: así, si uno de
los dos procesos se cae, Task Scheduler reinicia solo ese, sin tocar el
otro.

1. Abrí **Programador de tareas** (`taskschd.msc`).
2. **Crear tarea** (no "Tarea básica" — con esa no se puede configurar todo lo de abajo).
3. **Pestaña General**:
   - Nombre: `AutoShopify API` (o `AutoShopify Bot` en la otra tarea).
   - "Ejecutar tanto si el usuario inició sesión como si no" (`Run whether user is logged on or not`).
   - "Ejecutar con los privilegios más altos" si da problemas de permisos.
4. **Pestaña Desencadenadores (Triggers)** → Nuevo:
   - "Al iniciar el equipo" (`At startup`).
   - (Opcional) agregá otro: "Al iniciar sesión" si la RDP no reinicia sola seguido.
5. **Pestaña Acciones (Actions)** → Nueva:
   - Acción: "Iniciar un programa".
   - Programa/script: `C:\AutoShopify\api\start_api.bat` (o `...\bot\start_bot.bat`).
   - "Iniciar en" (directorio de trabajo): `C:\AutoShopify\api` (o `...\bot`) — aunque el `.bat` ya hace `cd /d "%~dp0"` solo, poné el directorio igual por las dudas.
6. **Pestaña Configuración (Settings)** — la parte que hace el auto-reinicio:
   - ✅ "Si la tarea produce un error, reiniciar cada: **1 minuto**".
   - "Intentar reiniciar hasta: **999 veces**" (o el máximo que permita; si solo deja un número bajo, poné el que haya — igual se puede volver a disparar manualmente).
   - ✅ "Si la tarea ya se está ejecutando, aplicar la siguiente regla: **No iniciar una nueva instancia**" (evita que se dupliquen bot/API si justo coincide un reinicio con que ya estaba corriendo).
   - Desmarcá cualquier "Detener la tarea si se ejecuta durante más de: X" — el bot y la API deben correr indefinidamente, no tienen que cortarse solos.
7. Guardá la tarea. Te va a pedir confirmar usuario/contraseña de Windows (necesario para "ejecutar aunque no haya sesión iniciada").
8. Para probarla sin reiniciar la RDP entera: click derecho sobre la tarea → **Ejecutar**. Confirmá en `logs\api.log` / `logs\bot.log` que arrancó.

### Para forzar un "crash" y ver que se reinicia solo
Con la tarea corriendo, abrí el Administrador de tareas de Windows, buscá el
proceso `python.exe` correspondiente y matalo (`Finalizar tarea`). A los
pocos segundos (según el intervalo que pusiste) debería aparecer un
`python.exe` nuevo — confirmalo viendo que el log sigue creciendo.

---

## 5. Nota sobre `Procfile`/gunicorn — por qué NO aplica en esta RDP

El `Procfile` de la API (`web: gunicorn ... --workers 1 ...`) es para
Railway, **no se usa acá**. En la RDP la API corre directo con
`python cxc-checker-captcha-integrated.py`, que levanta el dev server de
Flask con `threaded=True` — ya lo medimos en la sesión anterior: aguanta
varias requests simultáneas sin encolarlas (probamos 3 y 6 en paralelo,
todas resueltas al mismo tiempo, no en fila).

**¿Cuándo SÍ importaría esto?** Si en algún momento:
- Se despliega la API en Railway/Render/cualquier plataforma que use ese
  `Procfile` tal cual — ahí sí, `--workers 1` sin `--threads` serializa
  todo, aunque el bot mande requests en paralelo (`MASS_CHECK_CONCURRENCY`
  del bot quedaría sin efecto).
- Se agregan MUCHOS más usuarios concurrentes de los que el dev server de
  Flask puede sostener con threads (no es un límite exacto conocido, pero
  en algún punto conviene pasar a un servidor WSGI real). En Windows, la
  alternativa a gunicorn (que no corre ahí) sería `waitress`
  (`pip install waitress`, soporta Windows nativamente).

Mientras todo viva en esta RDP con el volumen actual, no hay que tocar nada
de esto.

---

## 6. Checklist de verificación post-deploy

Con las dos tareas de Task Scheduler corriendo, confirmá en este orden:

1. **Health check de la API**:
   ```
   curl http://127.0.0.1:5000/health
   ```
   Esperado: `{"status":"healthy", ...}` con código `200`.

2. **Logs limpios, sin traceback**:
   ```
   type C:\AutoShopify\api\logs\api.log
   type C:\AutoShopify\bot\logs\bot.log
   ```
   Buscá que no haya `Traceback` ni `Error` nuevos después del arranque.

3. **Login del bot a Telegram**: desde el bot en Telegram, mandale `/start`
   al bot y confirmá que responde. Si no responde en 10-15s, revisá
   `bot.log` — si ves reintentos de conexión repetidos (`Unable to connect
   due to network issues`), puede ser que la RDP tenga el firewall
   bloqueando salida HTTPS, o un problema de red transitorio (pyrogram
   reintenta solo).

4. **Prueba de canje** (si tenés keys generadas): mandale `/redeem TU-KEY`
   al bot y confirmá que responde `OK` con el plan asignado.

5. **`.msh` chico de punta a punta**: mandale al bot algo como
   ```
   .msh 4111111111111111|12|2027|123
   ```
   (una tarjeta de prueba, no tiene que ser real) y confirmá que:
   - Aparece el mensaje con el template boxed y se actualiza en vivo.
   - Al terminar, muestra un veredicto (Approved/Declined/etc.), no se
     queda colgado.
   - El botón 🛑 STOP del mensaje cancela el check si lo apretás a mitad
     de un lote más grande.

Si los 5 puntos pasan, el deploy está funcionando igual que en la sesión
local que ya validamos.

---

## Lo que NO puede hacer este kit por vos

- **Copiar los archivos a la RDP** — este kit vive en tu máquina local; la
  transferencia (RDP clipboard, carpeta compartida, zip + subida, lo que
  uses) la tenés que hacer vos.
- **Las credenciales reales**: `BOT_TOKEN`/`API_ID`/`API_HASH` nuevos de
  Telegram, el `API_KEY` compartido que vos elijas, y
  `ADMIN_USERNAME`/`ADMIN_PASSWORD` del panel — son tuyos, nadie los puede
  generar por vos (más allá del `SECRET_KEY`, que sí se genera con el
  comando de la sección 2.2).
- **Decidir si migrás `bot_data.db`** (usuarios, keys, contadores de uso)
  desde tu entorno local a la RDP, o si arrancás con una base limpia en la
  RDP. Si migrás ese archivo, copialo junto con el resto de la carpeta
  `bot\` (es el único "NO copiar" de la sección 0 que podría ser "sí
  copiar" según lo que decidas).
- **Configurar el firewall de Windows / reglas de red de la RDP** si el
  proveedor de la RDP bloquea salida a Telegram (`149.154.0.0/16` aprox.) o
  a los sitios Shopify — eso depende del proveedor y hay que revisarlo del
  lado de la RDP, no es algo que un script pueda arreglar.
- **Cargar proxies reales en `PROXY_LIST`** si querés más velocidad — es
  una decisión de negocio (conseguir/pagar el pool), no algo que se
  resuelva con código.
