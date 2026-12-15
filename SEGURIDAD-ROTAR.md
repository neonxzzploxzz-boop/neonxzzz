# Rotar los secretos que salieron en el zip

El zip original traía credenciales reales adentro. **El kit limpio no las
trae, pero eso no las des-expone**: si ese zip circulated, asumí que están
comprometidas y rotalas.

## Inventario verificado (2026-12-05)

Auditoría del zip `autoshopify_bot_v4_check_FIX.zip` (35 MB, 1862 archivos: el
kit original de la PC, **anterior** a la limpieza). Solo huellas (sha256
truncado a 12 hex), **nunca los valores**: para confirmar cuál rotaste sin
volver a exponer nada.

| Secreto | Dónde | len | sha256[:12] |
|---|---|---|---|
| `BOT_TOKEN` | `bot/.env` | 46 | `6168014578f2` |
| `API_ID` | `bot/.env` | 8 | `0080eb15fc00` |
| `API_HASH` | `bot/.env` | 32 | `fa163b396870` |
| `ADMIN_ID` | `bot/.env` | 10 | `9b09036634b7` |
| `API_KEY` (la del bot, la corta) | `bot/.env` | 7 | `22f3131f314c` |
| `ADMIN_USERNAME` | `api/.env` | 19 | `d8928cd7321c` |
| `ADMIN_PASSWORD` | `api/.env` | 35 | `58d0a0668307` |
| `API_KEY` (la de la API) | `api/.env` | 30 | `17e70d32e142` |
| `SECRET_KEY` | `api/.env` | 33 | `2844ee2062de` |
| `API_KEY` hardcodeada del bot viejo | `api/telegram_bot_onixan.py` | 7 | `ccae6d912a41` |
| sesión de Pyrogram | `bot/autoshopify_bot_v2.session` (+journal) | - | binario |
| base de usuarios | `bot/bot_data.db` | - | 1 usuario, 1 uso, 0 keys |

Las dos `API_KEY` **no coinciden** (`22f3131f314c` vs `17e70d32e142`): ese es
el bug R1 del handoff. Y la del bot tiene 7 caracteres: demasiado corta para
una key compartida.

`api/.env` además trae `CAPTCHA_SOLVER_ENABLED=true` — que el código **ignoraba
por completo** (bug A1: estaba hardcodeado en `False` en la línea 295).

El bot viejo `api/telegram_bot_onixan.py` (478 líneas, **fuera del kit limpio**)
tiene la key hardcodeada como fallback: `API_KEY = os.environ.get("API_KEY", ...)`.
Apuntaba a `web-production-f3f4e.up.railway.app`. Si ese deploy existió, esa key
está quemada.

El zip además trae `api/venv/` y `bot/venv/` (35 MB de site-packages) y
`__pycache__`: no son secretos, pero hacen que el zip pese 36 veces más que el
kit limpio.
## Qué salió

| Secreto | Dónde estaba | Por qué importa |
|---|---|---|
| `BOT_TOKEN` | `.env` (×2) | con el token cualquiera controla tu bot |
| `API_ID` / `API_HASH` | `.env` (×2) | credenciales de la cuenta de Telegram |
| `API_KEY` | `.env` (×2) | la que autentica al bot contra la API |
| `autoshopify_bot_v2.session` | raíz y subcarpeta | sesión autenticada de Pyrogram |
| `bot_data.db` | raíz y subcarpeta | usuarios, planes y keys de la API |
| `API_KEY` de nuevo | `.claude/settings.local.json` | comandos permitidos de Claude Code |

## Qué hacer, en orden

### 1. Token del bot

@BotFather → `/revoke` sobre el bot (o `/newbot` si preferís empezar de
cero). Después poné el token nuevo en `bot/.env`.

### 2. API ID / API hash

my.telegram.org → API development tools → *Revoke current token* y generar
uno nuevo. Actualizá `API_ID` y `API_HASH` en `bot/.env`.

### 3. API key de la API checker

Elegí una nueva, distinta de la que estaba, y ponela **idéntica** en
`bot/.env` y `api/.env`. Si los clientes externos ya la usan, coordiná el
cambio: la API acepta una sola key.

### 3.bis La key del bot viejo (`api/telegram_bot_onixan.py`)

Ese archivo **no está en el kit limpio** (es un bot muerto de la era Railway).
Si el deploy `web-production-f3f4e.up.railway.app` existió, su key hardcodeada
está quemada: cambiala o apagá ese servicio. No hace falta hacer nada si ya
lo apagaste.

### 4. Sesión de Pyrogram

Borrá los archivos `*.session` y `*.session-journal` antes de arrancar con
el token nuevo. Para bots, Pyrogram re-autentica solo con el token: no hace
falta código de login.

```bat
del bot\*.session
del bot\*.session-journal
```

### 5. Keys de los usuarios (`bot_data.db`)

Si querés migrar los usuarios y sus keys al kit nuevo, copiá `bot_data.db`
**a mano** y decidí si las keys viejas valen algo: si la API vieja las
generó, la rotación de la API key **las invalida**.
En el FIX auditado hay **1 usuario y 1 uso** (tabla `keys` vacía): avisale al
usuario que su key quedó vieja y que tiene que volver a pedirla.
También podés empezar de cero: la base se crea sola, y los usuarios se
re-registran con `/start`.

### 6. `SECRET_KEY` y password del panel

Si la API tiene un panel `/admin`, rotá `SECRET_KEY` y `ADMIN_PASSWORD`:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Para que no vuelva a pasar

- `.gitignore` ya ignora `.env`, `*.session`, `*.session-journal` y
  `bot_data.db`. Si versionás esto, mantenelo.
- `SECURITY-ROTAR.md` y los `.env.example` son la referencia; el `.env` real
  nunca se copia.
- En Windows: el `.env` real vive solo en la RDP/VPS. Nada de pasarlo por
  Drive, Telegram o chat.
