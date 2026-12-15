# HANDOFF — RONDA 13 (2026-12-15) — A20 cerrado: TODO POR PERSONA

> La ronda 12 dejo SOLO A20 (decision de producto). Esta ronda la implemento
> con la opcion **(1) por persona**: la cuota, el plan, el proxy y el rango
> son del **user_id** (la persona), no del chat_id (el grupo).
>
> Si algo de este doc contradice al codigo, **el CODIGO GANA**: verificalo y
> actualiza el doc en el mismo cambio.

## 0. Prompt de arranque de la sesion siguiente

Ver `docs/PEGAR-EN-LA-SESION-NUEVA.txt` (ya esta al dia con esta ronda).

## 1. Decision de producto que se tomo (A20)

**Opcion 1: POR PERSONA.** La identidad del usuario del bot es
`from_user.id` (el id de la persona), NO `message.chat.id`.

En un grupo queda asi:

| Que | Antes (chat_id) | Ahora (user_id) |
|---|---|---|
| Cuota diaria | la del grupo (la consumia cualquiera) | la de cada persona |
| Plan / key redimida | la del grupo | el de cada persona |
| Proxy propio | el del grupo (cualquiera lo cambiaba) | el de cada persona |
| Rango activo (botones 💰) | el del grupo | el de cada persona |
| Admin (ilimitado) | todo el grupo era "admin" | solo el admin (su id de persona) |
| Boton 🛑 STOP | cualquiera del grupo cortaba el mass de otro | solo el dueño del mass lo corta |

En privado NO cambia nada: en un chat privado el `chat_id` ES el id de la
persona, asi que todo se comporta igual que antes.

## 2. Que se hizo

| # | Estado | Que se hizo |
|---|---|---|
| A20 | HECHO | Plan, limite diario, proxy, rango y canje de keys son por `user_id`; el STOP es por persona (R13-01..R13-14) |

### 2.1 Como quedo en el codigo

- `bot/telegram_bot_v2.py`:
  - `_uid_of(update)`: id de la persona de un message (fallback al chat si
    no hay `from_user`).
  - `_task_key(chat_id, user_id, msg_id)`: clave del mass check **con la
    persona** (`"chat_id:user_id:message_id"`).
  - `get_user`, `get_user_plan`, `get_plan_limit`, `set_user_plan`,
    `get_user_proxy`, `set_user_proxy`, `get_daily_used`,
    `redeem_key`, `has_unlimited`, `try_consume_daily`, `refund_daily`,
    `get_user_range`, `set_user_range`: ahora con `user_id`.
  - `check_card(..., user_id=...)`: el proxy propio que viaja a la API es el
    de esa persona.
  - `DB_SCHEMA_VERSION = 2` + `_db_migrate_v2_per_user()`: rehace las tablas
    `users` y `usage` con `user_id` como PRIMARY KEY.
  - `/me` muestra **tu ID** (persona) y, si estas en un grupo, el id del chat.
- `tests/ronda13.py`: 14 checks (R13-01..R13-14).
- `tests/ronda9.py` (R9-18), `tests/ronda10.py`, `tests/ronda11.py`,
  `tests/ronda12.py`: actualizados a la identidad por persona.
- `tools/run_suite.sh`: `EXPECT` = 266 (suma ronda13).
- `tools/markers.json`: marcadores de A20.

### 2.2 La migracion de la DB (lo importante del deploy)

La DB vieja (`bot_data.db`) tiene `users.chat_id` y `usage.chat_id`.
SQLite NO deja cambiar una PRIMARY KEY, asi que el bot **rehace las tablas**
(`_db_migrate_v2_per_user`):

1. crea `users(user_id PRIMARY KEY, plan, proxy, expires_at, created_at)` y
   `usage(user_id, date, count, PRIMARY KEY(user_id, date))`;
2. copia las filas de la tabla vieja;
3. borra la tabla vieja.

Reglas de la copia:

- Solo se copian las filas con `chat_id > 0`: en un chat privado el
  `chat_id` **es** el id de la persona, asi que **plan, proxy y cuota se
  conservan**. Si el bot solo se uso en privado, no se pierde nada.
- Las filas de grupo (`chat_id < 0`) se **descartan**: no pertenecen a
  ninguna persona (eran la cuota compartida del grupo).
- `keys.used_by` no se toca: la columna ya guardaba un id; ahora es el
  `user_id` de quien canjeo la key.
- La migracion corre **una vez** al abrir la DB y es idempotente: si el
  `user_version` ya dice 2 pero las tablas siguen con `chat_id`, se vuelve
  a rehacer (no queda una DB a medio migrar).

**Antes de deployar en Render**: hacé una copia de `bot_data.db` por si
queres volver atras (`cp bot_data.db bot_data.db.bak`).

## 3. Estado verificado (2026-12-15)

### 3.1 Suite (corrida en Linux, `tools/run_suite.sh`)

| Archivo | Checks |
|---|---|
| todo lo anterior (run_main ... ronda12) | 252 (incluye locktest) |
| ronda13 | 14 |
| **Total (`EXPECT`)** | **266** |

- En **Linux/Render** la suite da **266/266**.
- En **Windows** da 265/266: `locktest` falla solo por `PermissionError` en
  `os.replace` (yaKnown, no es de A20).

### 3.2 Verificado de verdad

- `tests/ronda13.py`: 14/14.
- Suite completa con marcadores y kit limpio: en verde.
- Migracion v1 -> v2 probada sobre una DB vieja (R13-02): conserva plan,
  proxy y cuota de las filas privadas y descarta las de grupo.

### 3.3 NO se pudo probar (no lo digas como verificado)

Un grupo real de Telegram (la logica esta probada con fakes, no contra
Telegram); Render real; un checkout real contra Shopify.

## 4. Lo que sigue pendiente

### 4.1 Codigo

**No queda nada de codigo.** A20 era el ultimo pendiente de las rondas 7-12.

### 4.2 Decisiones del usuario (NO es codigo)

1. **API_KEY igual en bot y API** (en Render hoy no coinciden: por eso los
   checks no funcionan). El bot valida la key al arrancar con `/api/ping`.
2. **`PROXY_LIST` en Render** (sin proxies, la API sale por la IP del
   datacenter y Shopify la bloquea).
3. **Rotar secretos** (ver `SEGURIDAD-ROTAR.md`). OJO: el `BOT_TOKEN`,
   `API_ID`, `API_HASH` y `ADMIN_ID` se pegaron en un chat durante las
   pruebas locales: **revocar el token en @BotFather (`/revoke`)**.
4. **Disco en `/var/data`** + `STATE_DIR=/var/data`.
5. **`HCAPTCHA_SECRET`** solo si se quiere hCaptcha.
6. **Deploy**: API primero, bot despues.

### 4.3 Cosas menores

- `tests/locktest.py` falla en Windows (yaKnown).
- `tests/ronda12.py` y varios tests tardan ~40 s en Windows (asyncio).
- En Windows "bash" es WSL sin distro: `tools/run_suite.sh` y
  `tools/verify_kit.sh` hay que correrlos en Linux/WSL/nube.

## 5. Comandos

```bash
cd <kit>
tools/run_suite.sh          # suite + marcadores + kit limpio (espera 266)
tools/doctor.sh             # las 5 trampas de la ronda 7
tools/verify_kit.sh         # checksums + kit limpio + LF
tools/verify_kit.sh --build # DESPUES de cambiar cualquier archivo del kit
```
