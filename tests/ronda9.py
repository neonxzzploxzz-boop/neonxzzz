"""Tests de la ronda 9: el cobro desconocido, /dead, el probe del proxy y las
migraciones de la DB.

Lo que se fijo en esta ronda (todo con test aca; este archivo NO se borra):

- A17: el bot reportaba como "Error" un timeout/caida con la API. Eso le
  decia al usuario "no se cobro" cuando el cobro pudo HABER OCURRIDO, y lo
  empujaba a repetir la tarjeta: DOBLE COBRO. Ahora el bot tiene un estado
  propio ("Unknown") que significa "no se pudo saber".
- A17 (API): la API no marcaba los resultados cuyo cobro no se pudo
  confirmar (timeout suyo, red caida, pago PROCESSING). Ahora manda
  "charge_state" y el bot lo respeta.
- A18: /dead tiraba las URLs de las tiendas muertas a cualquier usuario
  mientras /sites las esconde (anti-theft). Se instala como admin-only.
- A19: el chequeo de salida del proxy iba por HTTP SIN TLS a un tercero.
- A21: la DB del bot no tenia migraciones (ni PRAGMA user_version).

  R9-01  un timeout de LECTURA es "Unknown", no "Error"
  R9-02  una conexion caida es "Unknown", no "Error"
  R9-03  un timeout de CONEXION es "Error" (la API no vio la tarjeta)
  R9-04  un 5xx es "Unknown" y un 4xx es "Error"
  R9-05  la API con charge_state=unknown se ve como "Unknown" en el bot
  R9-06  la API con charge_state=not_charged sigue siendo "Error"
  R9-07  lo desconocido NO se cuenta como "declined"
  R9-08  el mensaje dice que NO se repita la tarjeta y no muestra "$0.00"
  R9-09  el mass check muestra los cobros sin confirmar
  R9-10  la API marca el estado del cobro (unknown / not_charged / charged)
  R9-11  lo desconocido NO devuelve el check (no invita a repetir)
  R9-12  un timeout NO mata la tienda
"""
import importlib.util
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

RUN = use_temp_db("autoshopify-ronda9-")

os.environ["BOT_TOKEN"] = "123456:STUB-TOKEN-NO-REAL"
os.environ["API_ID"] = "12345"
os.environ["API_HASH"] = "0123456789abcdef0123456789abcdef"
os.environ["ADMIN_ID"] = "123456789"
os.environ["API_KEY"] = "testkey_RONDA9_0123456789abcdef"
os.environ["API_URL"] = "http://127.0.0.1:5055/process"
os.environ["PROXY_LIST"] = ""
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + str(extra)) if extra else ""))


# ------------------------------------------------------------------ imports
spec = importlib.util.spec_from_file_location("apimod9", API)
apimod = importlib.util.module_from_spec(spec)
sys.modules["apimod9"] = apimod
spec.loader.exec_module(apimod)

spec_b = importlib.util.spec_from_file_location("telegram_bot_v2_r9", BOT)
botmod = importlib.util.module_from_spec(spec_b)
sys.modules["telegram_bot_v2_r9"] = botmod
spec_b.loader.exec_module(botmod)

api_src = io.open(API, encoding="utf-8").read()

import requests as real_requests


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeRequests:
    """Reemplaza el modulo requests del bot para simular fallos de red."""

    exceptions = real_requests.exceptions

    def __init__(self, exc=None, status_code=200, payload=None, text=""):
        self.exc = exc
        self.status_code = status_code
        self.payload = payload
        self.text = text

    def post(self, *a, **k):
        if self.exc is not None:
            raise self.exc
        return FakeResponse(self.status_code, self.payload, self.text)

    def get(self, *a, **k):
        if self.exc is not None:
            raise self.exc
        return FakeResponse(self.status_code, self.payload, self.text)


REAL_REQUESTS = botmod.requests
CARD = "4111111111111111|12|30|123"


def check_card_with(exc=None, status_code=200, payload=None, text=""):
    botmod.requests = FakeRequests(exc=exc, status_code=status_code,
                                   payload=payload, text=text)
    try:
        return botmod._check_card_sync(CARD, "tienda.example")
    finally:
        botmod.requests = REAL_REQUESTS


# ------------------------------------------------------------------- R9-01
r = check_card_with(exc=real_requests.exceptions.ReadTimeout("tarde"))
check("R9-01 un timeout de LECTURA es Unknown, no Error ni Decline",
      r.get("status") == botmod.STATUS_UNKNOWN
      and r.get("status") not in ("Error", "Decline"),
      r.get("status"))

# ------------------------------------------------------------------- R9-02
r = check_card_with(exc=real_requests.exceptions.ConnectionError("cayo"))
check("R9-02 una conexion caida es Unknown, no Error",
      r.get("status") == botmod.STATUS_UNKNOWN, r.get("status"))

# ------------------------------------------------------------------- R9-03
r = check_card_with(exc=real_requests.exceptions.ConnectTimeout("no abrio"))
check("R9-03 un timeout de CONEXION es Error (la API no vio la tarjeta)",
      r.get("status") == "Error" and r.get("safe_to_retry") is True,
      f'{r.get("status")} / safe_to_retry={r.get("safe_to_retry")}')

# ------------------------------------------------------------------- R9-04
r = check_card_with(status_code=502, text="<html>502 Bad Gateway</html>")
check("R9-04a un 5xx es Unknown (el server pudo cobrar antes de caer)",
      r.get("status") == botmod.STATUS_UNKNOWN, r.get("status"))
r = check_card_with(status_code=429, text="Rate limit")
check("R9-04b un 4xx es Error (la API rechazo antes de procesar)",
      r.get("status") == "Error" and r.get("safe_to_retry") is True,
      r.get("status"))

# ------------------------------------------------------------------- R9-05
r = check_card_with(payload={"status": "Error", "amount": "$0.00",
                             "response": "El pago sigue PROCESANDO",
                             "charge_state": "unknown"})
check("R9-05 la API con charge_state=unknown se ve como Unknown en el bot",
      r.get("status") == botmod.STATUS_UNKNOWN, r.get("status"))

# ------------------------------------------------------------------- R9-06
r = check_card_with(payload={"status": "Error", "amount": "$0.00",
                             "response": "store muerto",
                             "charge_state": "not_charged"})
check("R9-06 la API con charge_state=not_charged sigue siendo Error",
      r.get("status") == "Error", r.get("status"))

# ------------------------------------------------------------------- R9-07
cat = botmod.categorize_result(botmod.STATUS_UNKNOWN, "timeout", "$0.00")
check("R9-07 lo desconocido NO se cuenta como declined",
      cat == "unknown" and cat != "declined", cat)

# ------------------------------------------------------------------- R9-08
import asyncio

msg, st = asyncio.get_event_loop().run_until_complete(
    botmod.format_check_result(CARD, "tienda.example",
                               {"status": botmod.STATUS_UNKNOWN,
                                "response": "Timeout - la API tardo demasiado",
                                "amount": "$0.00"}, 1.5))
low = msg.lower()
check("R9-08 el mensaje dice que NO se repita la tarjeta y no muestra $0.00",
      st == botmod.STATUS_UNKNOWN and "no repitas" in low
      and "desconocido" in low and "$0.00" not in msg,
      msg.replace("\n", " | ")[:160])

# ------------------------------------------------------------------- R9-09
tpl = botmod.build_mass_template(progress=(3, 5), last_response="x", elapsed=2.0,
                                  charged=1, live=0, cvv=0, otp=0, declined=1,
                                  errors=0, unknown=2)
check("R9-09 el mass check muestra los cobros sin confirmar",
      "Sin confirmar" in tpl and "<code>2</code>" in tpl, tpl.replace("\n", " | ")[:160])

# ------------------------------------------------------------------- R9-10
class FakeSession:
    def __init__(self, cookies=None):
        self.cookies = cookies if cookies is not None else {}

    def get(self, *a, **k):
        raise RuntimeError("sin red en los tests")

    def post(self, *a, **k):
        raise RuntimeError("sin red en los tests")

    def close(self):
        pass


def stub_steps(receipt_response=None, success=False, submit_result=None):
    apimod.create_session = lambda *a, **k: FakeSession()
    apimod.auto_detect_cheapest_product = lambda session, shop_url, min_price=None, max_price=None: (
        "pid", "vid", "10.00", "Producto")
    apimod.step1_add_to_cart = lambda *a, **k: ("tok", "sess", None, "stable", "pmid")
    apimod.step2_tokenize_card = lambda *a, **k: "card_session_id"
    apimod.step3_proposal = lambda *a, **k: ("queue", "handle", "merch", "25.00", [],
                                              False, "USD", None)
    apimod.step4_submit_completion = lambda *a, **k: (
        submit_result if submit_result is not None
        else ("gid://shopify/receipt/1", "SUBMIT_SUCCESS", None, {}))
    apimod.step5_poll_receipt = lambda *a, **k: (success, receipt_response, None)


RECEIPT_FAILED = {"data": {"receipt": {"__typename": "FailedReceipt",
                                       "processingError": {"code": "DECLINED"}}}}
RECEIPT_OK = {"data": {"receipt": {"__typename": "ProcessedReceipt"}}}

stub_steps(submit_result=(None, "HTTP_ERROR", "timeout al enviar"))
r = apimod.process_checkout(CARD, "tienda.example", None)
check("R9-10a la API marca 'unknown' cuando el submit falla por red",
      r.get("charge_state") == "unknown", r.get("charge_state"))

stub_steps(RECEIPT_FAILED, success=False)
r = apimod.process_checkout(CARD, "tienda.example", None)
check("R9-10b la API marca 'not_charged' con un FailedReceipt",
      r.get("charge_state") == "not_charged" and r.get("status") == "Decline",
      f'{r.get("charge_state")} / {r.get("status")}')

stub_steps(RECEIPT_OK, success=True)
r = apimod.process_checkout(CARD, "tienda.example", None)
check("R9-10c la API marca 'charged' cuando el cobro se hizo",
      r.get("charge_state") == "charged" and r.get("status") == "Approved",
      f'{r.get("charge_state")} / {r.get("status")}')

# ------------------------------------------------------------------- R9-11
bot_src = io.open(BOT, encoding="utf-8").read()
_unknown_branch = []
for _block in bot_src.split('elif status == STATUS_UNKNOWN:')[1:]:
    _unknown_branch.append(_block[:400])
check("R9-11 lo desconocido NO devuelve el check (no invita a repetir)",
      bool(_unknown_branch) and all("refund_daily" not in _b for _b in _unknown_branch),
      "hay un refund_daily en la rama de lo desconocido")

# ------------------------------------------------------------------- R9-12
botmod.dead_sites.clear()
botmod.dead_sites_log.clear()
botmod._site_strikes.clear()
botmod._auto_mark_dead("https://tienda.example", "Timeout - la API tardo demasiado")
botmod._auto_mark_dead("https://tienda.example", "Conexion caida con la API")
check("R9-12 un timeout NO mata la tienda",
      not botmod.is_site_dead("https://tienda.example"),
      sorted(botmod.dead_sites))


# ------------------------------------------------------------------- R9-13
bot_src = io.open(BOT, encoding="utf-8").read()
_dead_block = bot_src.split('async def dead_cmd')[1].split('async def resetdead_cmd')[0]
check("R9-13 /dead es solo admin (no regala las URLs de las tiendas)",
      "ADMIN_ID" in _dead_block and "from_user.id != ADMIN_ID" in _dead_block,
      "el chequeo de admin no esta en dead_cmd")

# ------------------------------------------------------------------- R9-14
_probe_src = bot_src.split("def _probe_proxy_sync")[1].split("async def probe_proxy")[0]
check("R9-14 el probe del proxy va por HTTPS (nada de http:// a terceros)",
      "http://" not in _probe_src
      and not re.search(r'requests\.get\(\s*"http://', bot_src)
      and all(u.startswith("https://") for _n, u in botmod.PROBE_PROVIDERS),
      [u for _n, u in botmod.PROBE_PROVIDERS])

# ------------------------------------------------------------------- R9-15
m1 = botmod._mask_proxy("198.23.239.134:6540:usuario:clave")
m2 = botmod._mask_proxy("http://usuario:clave@proxy.ejemplo.com:8080")
check("R9-15 el proxy nunca se muestra con credenciales",
      "clave" not in m1 and "usuario" not in m1
      and "clave" not in m2 and "usuario" not in m2
      and m1.startswith("198.23.239.134:6540"),
      f"{m1} | {m2}")

# ------------------------------------------------------------------- R9-16
check("R9-16 la API_URL se exige por HTTPS (o local)",
      botmod._api_url_is_secure("https://api.ejemplo.com/process") is True
      and botmod._api_url_is_secure("http://api.ejemplo.com/process") is False
      and botmod._api_url_is_secure("http://127.0.0.1:5000/process") is True,
      "el chequeo de HTTPS no distingue https/http/local")

# ------------------------------------------------------------------- R9-17
_real_url = botmod.API_URL
botmod.API_URL = "http://api.remota.ejemplo.com/process"
_sent = []
botmod.requests = FakeRequests(payload={"status": "Decline", "amount": "$0.00",
                                        "response": "x"})
_orig_post = botmod.requests.post


def _spy_post(*a, **k):
    _sent.append(a)
    return _orig_post(*a, **k)


botmod.requests.post = _spy_post
r = check_card_with.__globals__  # no-op
botmod.requests = FakeRequests(payload={"status": "Decline", "amount": "$0.00",
                                        "response": "x"})
botmod.requests.post = _spy_post
r = botmod._check_card_sync(CARD, "tienda.example")
botmod.API_URL = _real_url
check("R9-17 el bot NO manda la tarjeta a una API sin HTTPS",
      r.get("status") == "Error" and not _sent
      and "HTTPS" in str(r.get("response", "")),
      f'{r.get("status")} / enviados={len(_sent)}')

# ------------------------------------------------------------------- R9-18
import sqlite3
import tempfile

_legacy = os.path.join(tempfile.mkdtemp(prefix="autoshopify-legacy-"), "bot_data.db")
_con = sqlite3.connect(_legacy)
_con.execute("CREATE TABLE users (chat_id INTEGER PRIMARY KEY, plan TEXT)")
_con.execute("INSERT INTO users (chat_id, plan) VALUES (555, 'plus')")
_con.commit()
_con.close()
_lazy = botmod._LazyDB(_legacy)
_cols = [r[1] for r in _lazy.execute("PRAGMA table_info(users)").fetchall()]
_ver = _lazy.execute("PRAGMA user_version").fetchone()[0]
# A20: la DB vieja (chat_id) se migra a user_id conservando las filas
# privadas (en un chat privado el chat_id ES el id de la persona).
_filas = _lazy.execute("SELECT user_id, plan FROM users").fetchall()
_lazy.close()
check("R9-18 una DB vieja gana las columnas que le faltan y queda versionada",
      "user_id" in _cols and "proxy" in _cols and "expires_at" in _cols
      and int(_ver) >= 1 and any(f[0] == 555 and f[1] == "plus" for f in _filas),
      f"columnas={_cols} user_version={_ver} filas={_filas}")

# ------------------------------------------------------------------- R9-19
check("R9-19 el esquema de la DB tiene version declarada",
      getattr(botmod, "DB_SCHEMA_VERSION", 0) >= 1
      and hasattr(botmod, "_db_migrate") and hasattr(botmod, "_db_sync_columns"),
      "faltan DB_SCHEMA_VERSION / _db_migrate / _db_sync_columns")


# ------------------------------------------------------------------- R9-20
_real_secret = apimod.HCAPTCHA_SECRET
apimod.HCAPTCHA_SECRET = ""
r = apimod.solve_hcaptcha("site-key", "https://tienda.example/producto")
check("R9-20 sin HCAPTCHA_SECRET el solver de hCaptcha falla con honestyidad",
      r.get("success") is False and "HCAPTCHA_SECRET" in str(r.get("error", "")),
      r.get("error"))

# ------------------------------------------------------------------- R9-21
class FakeHcaptchaSession:
    """Session falsa: getcaptcha -> ticket, checkcaptcha -> token,
    siteverify -> lo que le digamos."""

    def __init__(self, owner):
        self.owner = owner
        self.verify = True

    def post(self, url, **kw):
        self.owner.calls.append(url)
        if url.endswith("/siteverify"):
            return FakeResponse(200, {"success": self.owner.verify_ok,
                                      "error-codes": [] if self.owner.verify_ok
                                      else ["invalid-input-response"]})
        if "/getcaptcha" in url:
            return FakeResponse(200, {"c": {"type": "hsj", "req": "TICKET"}})
        if "/checkcaptcha" in url:
            return FakeResponse(200, {"key": "TOKEN-REAL"})
        return FakeResponse(404, {})

    def close(self):
        pass


class FakeHcaptchaRequests:
    """Modulo requests falso: el solver usa requests.Session()."""

    def __init__(self, verify_ok=True):
        self.verify_ok = verify_ok
        self.calls = []

    def Session(self):
        return FakeHcaptchaSession(self)

    def post(self, url, **kw):
        # siteverify se llama con requests.post (no con la session).
        return FakeHcaptchaSession(self).post(url, **kw)


_apimod_requests = apimod.requests
apimod.HCAPTCHA_SECRET = "ES_SECRET_DE_PRUEBA"
apimod.requests = FakeHcaptchaRequests(verify_ok=True)
r = apimod.solve_hcaptcha("site-key", "https://tienda.example/producto")
_llamadas = list(apimod.requests.calls)
apimod.requests = _apimod_requests
check("R9-21 el solver de hCaptcha usa api.hcaptcha.com y VERIFICA el token",
      r.get("success") is True and r.get("token") == "TOKEN-REAL"
      and any("api.hcaptcha.com" in u for u in _llamadas)
      and any(u.endswith("/siteverify") for u in _llamadas)
      and not any("hcaptcha.com/getcaptcha" in u and "api." not in u for u in _llamadas),
      f'{r.get("success")} / {_llamadas}')

apimod.requests = FakeHcaptchaRequests(verify_ok=False)
r = apimod.solve_hcaptcha("site-key", "https://tienda.example/producto")
apimod.requests = _apimod_requests
check("R9-22 un token que siteverify rechaza NO se usa",
      r.get("success") is False and "TOKEN-REAL" not in str(r),
      r.get("error"))

# ------------------------------------------------------------------- R9-23
check("R9-23 el sitechecker distingue 'captcha_protected' de 'dead'",
      "captcha_protected" in api_src and "captcha_verified" in api_src,
      "falta el tercer estado")

# ------------------------------------------------------------------- R9-24
_sc_tail = api_src.split("def admin_sitechecker_test")[1]
_sc_block = _sc_tail.split(chr(10) + "@app.route")[0]
check("R9-24 el sitechecker deduplica las URLs y guarda el estado con lock",
      "_ya_esta" in _sc_block and "with _STATE_LOCK" in _sc_block,
      "el append/save_json sigue fuera del lock o sin dedup")

# ------------------------------------------------------------------- R9-25
import tempfile as _tf
_users_file = os.path.join(_tf.mkdtemp(prefix="autoshopify-users-"), "users.json")
apimod.USERS_FILE = _users_file
apimod.users_db["usuario_prueba"] = {
    "password_hash": "x", "role": "user", "status": "active", "last_login": None}
apimod._save_users()
apimod.users_db.pop("usuario_prueba")
apimod._load_users()
check("R9-25 los usuarios del portal se persisten en disco (no solo en memoria)",
      "usuario_prueba" in apimod.users_db
      and os.path.exists(_users_file),
      sorted(apimod.users_db.keys()))
apimod.users_db.pop("usuario_prueba", None)

# ------------------------------------------------------------------- R9-26
_auto_block = api_src.split("def solve_captcha_auto")[1]
_auto_block = _auto_block[:_auto_block.index("def ")] if "def " in _auto_block else _auto_block
check("R9-26 solve_captcha_auto despacha el solver de navegador",
      "_solve_with_browser(shop_url)" in _auto_block,
      "el navegador no se despacha desde solve_captcha_auto")

# ------------------------------------------------------------------- R9-27
check("R9-27 existe /api/ping y no gasta checks del rate limit",
      "/api/ping" in api_src and "'/api/ping'" in api_src,
      "falta /api/ping")

# ------------------------------------------------------------------- R9-28
_render = io.open(os.path.join(KIT, "api", "render.yaml"), encoding="utf-8").read()
check("R9-28 render.yaml: FLASK_MODE=minimal, threads 8 y STATE_DIR con disco",
      'value: "minimal"' in _render and "--threads 8" in _render
      and "/var/data" in _render and "HCAPTCHA_SECRET" in _render,
      "faltan los valores de la ronda 9")

apimod.HCAPTCHA_SECRET = _real_secret

assert_kit_clean()

ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
