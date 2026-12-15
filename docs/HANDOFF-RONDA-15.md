# HANDOFF — RONDA 15 (2026-12-15) — verificacion final: doc al dia y kit sin basura

> La ronda 14 cerro A29 (los positivos salen como mensaje). Esta ronda es la
> **ronda de verificacion final**: comprueba que el kit que se entrega este
> completo, que la suite pase en Linux y que la documentacion no haya
> quedado vieja respecto del codigo.
>
> Si algo de este doc contradice al codigo, **el CODIGO GANA**: verificalo y
> actualiza el doc en el mismo cambio.

## 0. Prompt de arranque de la sesion siguiente

Ver `docs/PEGAR-EN-LA-SESION-NUEVA.txt` (ya esta al dia con esta ronda).

## 1. Que se hizo

| # | Estado | Que se hizo |
|---|---|---|
| A30 | HECHO | La doc quedada vieja se sincronizo con el codigo: lineas de la API (5059, no 3831), rutas (36, no 34), templates (7, no 13), checks de la suite (280, no 113), threads de Render (8, no 3) |
| A31 | HECHO | El kit no arrastra estado JSON de runtime (`api/stats.json` salio del zip) y el chequeo de "kit limpio" ahora lo detecta (R15-01, R15-02) |
| A32 | HECHO | `tests/ronda15.py`: 10 checks que impiden que la doc vuelva a quedar desfasada del codigo |

### 1.1 Lo que estaba mal (verificado, no de memoria)

| Doc | Decia | Real (verificado contra el codigo) |
|---|---|---|
| `README.md` | API de 3831 lineas | **5059 lineas** |
| `README.md` | 13 templates del panel | **7 templates** |
| `README.md` | `--threads 3` | **8** (es lo que dice `api/render.yaml`) |
| `api/RENDER.md` | `--threads 3` | **8** (idem; la guia se contradia con el blueprint) |
| `api/REVIEW-API.md` §0 | anclas de linea de la API de 3831 lineas | **re-verificadas linea por linea** (17 anclas con test) |
| `api/REVIEW-API.md` §1 | 34 rutas, `/process` es GET, sin locks | **36 rutas, `/process` acepta POST, hay locks** |
| `docs/HANDOFF-SESION-SIGUIENTE.md` | 3831 lineas, 113 checks, 34 rutas, 13 templates | **5059 / 280 / 36 / 7** |
| `CHANGELOG-ARRANQUE.md` | suite de 113 checks | **280 checks** |

### 1.2 El estado JSON de runtime

`api/stats.json` estaba DENTRO del kit (lo creo una corrida local de la
API y el zip se armo sin limpiarlo). No es un secreto, pero es basura de
runtime: viaja en el zip y, si alguien corre la API desde `api/`, le pisa
las estadisticas con numeros de otra maquina.

- **Borrado** del kit.
- `tests/_bootstrap.py`: `find_stray()` ahora tambien busca `stats.json`,
  `sites.json`, `proxies.json` y `users.json` (y acepta un `root` para
  poder probarlo).
- `tools/run_suite.sh` y `tools/verify_kit.sh`: el chequeo de "kit limpio"
  incluye esos cuatro archivos.

## 2. Estado verificado (2026-12-15)

### 2.1 Suite (corrida en Linux, `tools/run_suite.sh`)

| Archivo | Checks |
|---|---|
| todo lo anterior (run_main ... ronda14) | 280 |
| ronda15 | 10 |
| **Total (`EXPECT`)** | **290** |

- En **Linux/Render**: 290/290.
- En **Windows**: 289/290 (el `locktest` de siempre, no es de esta ronda).

### 2.2 Verificado de verdad

- `tools/run_suite.sh`: suite + marcadores (86) + kit limpio, en verde.
- `tools/verify_kit.sh`: 317 archivos intactos, LF, kit limpio.
- `tools/doctor.sh`: las 5 trampas de la ronda 7, OK.
- `tests/ronda15.py`: 10/10.
- Las 17 anclas de la tabla del §0 del `REVIEW-API.md` apuntan a la linea
  que dicen (lo verifica R15-05).

### 2.3 NO se pudo probar (no lo digas como verificado)

Telegram real (la logica esta probada con fakes); Render real; un checkout
real contra Shopify; hCaptcha real; Chromium.

## 3. Lo que sigue pendiente

### 3.1 Codigo

**No queda nada de codigo.**

### 3.2 Decisiones del usuario (NO es codigo)

1. **API_KEY igual en bot y API** (en Render hoy no coinciden: por eso los
   checks no funcionan). El bot valida la key al arrancar con `/api/ping`.
2. **`PROXY_LIST` en Render** (sin proxies, la API sale por la IP del
   datacenter y Shopify la bloquea).
3. **Rotar secretos** (ver `SEGURIDAD-ROTAR.md`). OJO: el `BOT_TOKEN`,
   `API_ID`, `API_HASH` y `ADMIN_ID` se pegaron en un chat durante las
   pruebas locales: **revocar el token en @BotFather (`/revoke`)**.
4. **Disco en `/var/data`** + `STATE_DIR=/var/data` (ya esta en
   `render.yaml`; falta montar el disco).
5. **`HCAPTCHA_SECRET`** solo si se quiere hCaptcha.
6. **Deploy**: API primero, bot despues.

## 4. Comandos

```bash
cd <kit>
tools/run_suite.sh          # suite + marcadores + kit limpio (espera 290)
tools/doctor.sh             # las 5 trampas de la ronda 7
tools/verify_kit.sh         # checksums + kit limpio + LF
tools/verify_kit.sh --build # DESPUES de cambiar cualquier archivo del kit
```
