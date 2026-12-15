"""Tests de la ronda 11: lo que quedo pendiente en la ronda 10.

Que se fijo en esta ronda (todo con test aca; este archivo NO se borra):

- A24: el bot mostraba el PRECIO DEL PRODUCTO (product_price, sin envio)
  en vez del TOTAL COBRADO (amount, con envio e impuestos). El user
  veia "$9.90" cuando el cargo real era $19.90. Ahora se muestra el total
  cobrado y, si el precio del producto difiere, los dos etiquetados.
  Ojo con el matiz: el amount de la API es el TOTAL DEL PEDIDO, y solo
  es dinero movido cuando el veredicto es "Approved" (un Decline es un
  FailedReceipt: no se cobro nada).

- A8: curl_cffi con impersonate="chrome" en la API (el fix de ~10x del
  bloqueo de Shopify). La dependencia es OPCIONAL: la suite del kit NO
  instala nada y tiene que correr igual sin curl_cffi.

  R11-01 el .sh muestra el TOTAL COBRADO (no el precio del producto)
  R11-02 si el precio del producto ES el total, no se muestra dos veces
  R11-03 un Decline NO muestra el total del pedido como si se hubiera cobrado
  R11-04 un cobro sin confirmar sigue mostrando "?" (no $0.00, no el total)
  R11-05 el formato del mass (.msh) muestra el total cobrado tambien
  R11-06 el resumen en vivo del mass muestra el ultimo total COBRADO
  R11-07 la API importa y corre SIN curl_cffi instalado
  R11-08 sin curl_cffi create_session devuelve una session de requests
  R11-09 con curl_cffi la session se crea con impersonate="chrome"
  R11-10 los headers de la tienda y el proxy llegan al pedido
  R11-11 una excepcion de proxy se traduce a requests.ProxyError
  R11-12 los timeouts se traducen a requests.Timeout/ConnectTimeout

- A22: el FloodWait de Telegram no se manejaba en ningun lado (0 menciones
  en el bot) y cada error caia en un "except Exception: pass": el progreso
  en vivo se congelaba en silencio. Ahora se duerme lo que pide Telegram y
  se reintenta (con tope: no se congela el bot entero).

  R11-13 un FloodWait se reintenta (dormir lo que pide Telegram)
  R11-14 un FloodWait gigante NO se espera (se corta y sube)
  R11-15 MessageNotModified no es un error (no rompe el progreso)
  R11-16 el progreso en vivo del mass sobrevive un FloodWait

- A28: active_mass_checks se borra al final del handler: si una excepcion
  pasaba antes, la entrada quedaba viva (memoria + boton STOP colgado).
  Ahora se borra en un finally.

- A27: 5 helpers que nadie usaba (y uno que contradecía su propio
  docstring) se borran: codigo muerto que se desactualiza solo.

  R11-17 si el mass check explota, la entrada del task se borra igual
  R11-18 en el camino normal la entrada tampoco queda viva
  R11-19 los 5 helpers sin usar ya no estan en el bot
  R11-20 la cuota diaria sigue consumiendo bien
"""
import asyncio
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

RUN = use_temp_db("autoshopify-ronda11-")

os.environ["BOT_TOKEN"] = "123456:STUB-TOKEN-NO-REAL"
os.environ["API_ID"] = "12345"
os.environ["API_HASH"] = "0123456789abcdef0123456789abcdef"
os.environ["ADMIN_ID"] = "123456789"
os.environ["API_KEY"] = "testkey_RONDA11_0123456789abcdef"
os.environ["API_URL"] = "http://127.0.0.1:5055/process"
os.environ["PROXY_LIST"] = ""
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + str(extra)) if extra else ""))


spec = importlib.util.spec_from_file_location("apimod11", API)
apimod = importlib.util.module_from_spec(spec)
sys.modules["apimod11"] = apimod
spec.loader.exec_module(apimod)

spec_b = importlib.util.spec_from_file_location("telegram_bot_v2_r11", BOT)
botmod = importlib.util.module_from_spec(spec_b)
sys.modules["telegram_bot_v2_r11"] = botmod
spec_b.loader.exec_module(botmod)

# El lookup de BIN es una llamada de red: se apaga para los tests.
botmod.lookup_bin = lambda bin6: None

CARD = "4111111111111111|12|30|123"
CHAT = 424242


async def _sh(result):
    msg, st = await botmod.format_check_result(CARD, "tienda.example", result, 1.2)
    return msg, st


# ------------------------------------------------------------------- R11-01
# Approved: el cargo real fue $19.90 (producto $9.90 + envio). El bot
# tiene que mostrar $19.90 como lo cobrado, NO $9.90.
msg, st = asyncio.run(_sh({"status": "Approved", "response": "Charged Successfully",
                           "amount": "$19.90 USD", "product_price": "9.90"}))
check("R11-01 el .sh muestra el TOTAL COBRADO, no el precio del producto",
      "💰 Charged » <code>$19.90 USD</code>" in msg
      and "💰 Charged » <code>$9.90 USD</code>" not in msg,
      msg.replace("\n", " | "))

# ------------------------------------------------------------------- R11-02
msg, st = asyncio.run(_sh({"status": "Approved", "response": "Charged Successfully",
                           "amount": "$25.00 USD", "product_price": "25.00"}))
check("R11-02 si el precio del producto ES el total no se muestra dos veces",
      "💰 Charged » <code>$25.00 USD</code>" in msg and "🏷️ Product" not in msg,
      msg.replace("\n", " | "))

# ------------------------------------------------------------------- R11-03
# Decline = FailedReceipt: NO se cobro nada. El amount de la API ($25.00)
# es el total del pedido, no un cobro: mostrarlo seria mentir.
msg, st = asyncio.run(_sh({"status": "Decline", "response": "Your card was declined",
                           "amount": "$25.00 USD", "product_price": "25.00"}))
check("R11-03 un Decline NO muestra el total del pedido como si se hubiera cobrado",
      "💰 Charged » <code>$0.00 USD</code>" in msg
      and "💰 Charged » <code>$25.00 USD</code>" not in msg,
      msg.replace("\n", " | "))

# ------------------------------------------------------------------- R11-04
msg, st = asyncio.run(_sh({"status": botmod.STATUS_UNKNOWN,
                           "response": "Timeout - la API tardo demasiado",
                           "amount": "$0.00"}))
check("R11-04 un cobro sin confirmar muestra '?' (ni $0.00 ni el total)",
      "💰 Charged » <code>?</code>" in msg and "$0.00" not in msg
      and "$" not in msg.split("💰 Charged")[1].split("💸")[0],
      msg.replace("\n", " | "))

# ------------------------------------------------------------------- R11-05
msg, st = botmod.format_mass_card_result(
    CARD, "tienda.example",
    {"status": "Approved", "response": "Charged Successfully",
     "amount": "$19.90 USD", "product_price": "9.90"}, 1.0)
check("R11-05 el formato del mass (.msh) muestra el total cobrado tambien",
      "💰 Charged » <code>$19.90 USD</code>" in msg
      and "💰 Charged » <code>$9.90 USD</code>" not in msg,
      msg.replace("\n", " | "))

# ------------------------------------------------------------------- R11-06
async def _mass():
    calls = []

    async def fake_check_card(cc, site, min_price=None, max_price=None, user_id=None):
        calls.append({"cc": cc, "site": site})
        return {"status": "Approved", "response": "Charged Successfully",
                "amount": "$19.90 USD", "product_price": "9.90"}

    botmod.check_card = fake_check_card
    task_key = f"{CHAT}:1"
    botmod.active_mass_checks[task_key] = {"cancel": False, "last_price": "$0.00"}
    status_msg = type("M", (), {"id": 1, "chat": type("C", (), {"id": CHAT})(),
                                "reply": None, "edit": None})()
    c = await botmod._run_mass_check(
        [CARD], CHAT, 1, 10,
        (lambda: "https://tienda.example"),
        task_key, status_msg, 1, time.time(), 1)
    botmod.active_mass_checks.pop(task_key, None)
    return calls, c


calls, c = asyncio.run(_mass())
check("R11-06 el resumen en vivo del mass muestra el ultimo total COBRADO",
      c["last_price"] == "$19.90" and c["charged"] == 1 and len(calls) == 1,
      f"last_price={c['last_price']} charged={c['charged']} calls={len(calls)}")


# =========================================================== A8: curl_cffi


class FakeCurlCookies:
    """Doble de las cookies de curl_cffi."""

    def __init__(self):
        self._d = {}

    def set(self, name, value, **kw):
        self._d[name] = value

    def get(self, name, default=None, **kw):
        return self._d.get(name, default)


class FakeCurlSession:
    """Doble de curl_cffi.requests.Session."""

    last = None

    def __init__(self, **kwargs):
        self.init_kwargs = kwargs
        self.calls = []
        self.cookies = FakeCurlCookies()
        self.closed = False
        self.raise_on_request = None
        FakeCurlSession.last = self

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.raise_on_request is not None:
            raise self.raise_on_request
        return type("R", (), {"status_code": 200, "text": "{}", "headers": {}})()

    def close(self):
        self.closed = True


class FakeCurlRequests:
    """Doble del modulo curl_cffi.requests."""

    Session = FakeCurlSession


# ------------------------------------------------------------------- R11-07
# La API tiene que importar y arrancar CON O SIN curl_cffi instalado: la
# dependencia es opcional. Este check no puede depender de que la lib este
# o no en el sandbox (si no, la suite daria distinto numero de checks).
check("R11-07 la API importa y arranca con o sin curl_cffi (la dep es opcional)",
      hasattr(apimod, "CURL_CFFI_AVAILABLE")
      and isinstance(apimod.CURL_CFFI_AVAILABLE, bool)
      and hasattr(apimod, "_translate_curl_exception"),
      f"CURL_CFFI_AVAILABLE={apimod.CURL_CFFI_AVAILABLE}")

# ------------------------------------------------------------------- R11-08
import requests as _rq
_avail_real = apimod.CURL_CFFI_AVAILABLE
apimod.CURL_CFFI_AVAILABLE = False   # se fuerza el camino SIN la dep
s = apimod.create_session("https://tienda.example")
apimod.CURL_CFFI_AVAILABLE = _avail_real
check("R11-08 sin curl_cffi create_session devuelve una session de requests",
      isinstance(s, _rq.Session) and s.headers.get("Origin") == "https://tienda.example",
      type(s).__name__)

# ------------------------------------------------------------------- R11-09
_orig_curl, _orig_avail = apimod._curl_requests, apimod.CURL_CFFI_AVAILABLE
apimod._curl_requests = FakeCurlRequests
apimod.CURL_CFFI_AVAILABLE = True
s = apimod.create_session("https://tienda.example")
check("R11-09 con curl_cffi la session se crea con impersonate=chrome",
      isinstance(s, apimod._CurlSession)
      and FakeCurlSession.last.init_kwargs.get("impersonate") == "chrome",
      FakeCurlSession.last.init_kwargs)

# ------------------------------------------------------------------- R11-10
PROXY = {"http": "http://user:pass@proxy.example:8080",
         "https": "http://user:pass@proxy.example:8080"}
s2 = apimod.create_session("https://tienda.example", proxies=PROXY)
s2.get("https://tienda.example/products.json", timeout=5)
_m, _u, kwargs = FakeCurlSession.last.calls[-1]
_hdrs = kwargs.get("headers") or {}
check("R11-10 los headers de la tienda y el proxy llegan al pedido",
      _hdrs.get("Origin") == "https://tienda.example"
      and "User-Agent" in _hdrs
      and kwargs.get("proxies") == PROXY
      and kwargs.get("timeout") == 5,
      f"headers={sorted(_hdrs)} proxies={kwargs.get('proxies')}")

# ------------------------------------------------------------------- R11-11
# Sin traduccion, un proxy caido caeria en el except Exception generico y
# NUNCA se quemaria (el proxy roto se volveria a usar en cada check).
s3 = apimod.create_session("https://tienda.example")
FakeCurlSession.last.raise_on_request = RuntimeError("Could not connect to proxy")
try:
    s3.get("https://tienda.example/products.json", timeout=5)
    _exc = None
except Exception as e:
    _exc = e
check("R11-11 una excepcion de proxy se traduce a requests.ProxyError",
      isinstance(_exc, _rq.exceptions.ProxyError),
      type(_exc).__name__ if _exc else "sin excepcion")

# ------------------------------------------------------------------- R11-12
FakeCurlSession.last.raise_on_request = RuntimeError("Operation timed out after 10001 ms")
try:
    s3.get("https://tienda.example/products.json", timeout=5)
    _exc2 = None
except Exception as e:
    _exc2 = e
FakeCurlSession.last.raise_on_request = RuntimeError("connect timeout reached")
try:
    s3.get("https://tienda.example/products.json", timeout=5)
    _exc3 = None
except Exception as e:
    _exc3 = e
check("R11-12 los timeouts se traducen a requests.Timeout/ConnectTimeout",
      isinstance(_exc2, _rq.exceptions.Timeout)
      and isinstance(_exc3, _rq.exceptions.ConnectTimeout),
      f"{type(_exc2).__name__} / {type(_exc3).__name__}")

apimod._curl_requests, apimod.CURL_CFFI_AVAILABLE = _orig_curl, _orig_avail

# =========================================================== A22: FloodWait


# ------------------------------------------------------------------- R11-13
_attempts = []


async def _flaky():
    async def _boom():
        _attempts.append(1)
        if len(_attempts) == 1:
            raise botmod.FloodWait(0)
        return "ok"

    return await botmod.tg_call(_boom)


_r = asyncio.run(_flaky())
check("R11-13 un FloodWait se reintenta (dormir lo que pide Telegram)",
      _r == "ok" and len(_attempts) == 2,
      f"resultado={_r} intentos={len(_attempts)}")

# ------------------------------------------------------------------- R11-14
async def _huge():
    async def _boom():
        raise botmod.FloodWait(9999)

    await botmod.tg_call(_boom)


try:
    asyncio.run(_huge())
    _raised = False
except botmod.FloodWait:
    _raised = True
except Exception:
    _raised = False
check("R11-14 un FloodWait gigante NO se espera (se corta y sube)",
      _raised, f"FloodWait propagado={_raised}")

# ------------------------------------------------------------------- R11-15
async def _same():
    async def _boom():
        raise botmod.MessageNotModified()

    return await botmod.tg_call(_boom)


try:
    _same_r = asyncio.run(_same())
    _same_ok = True
except Exception:
    _same_r = "exploto"
    _same_ok = False
check("R11-15 MessageNotModified no es un error (no rompe el progreso)",
      _same_ok and _same_r is None, f"resultado={_same_r}")

# ------------------------------------------------------------------- R11-16
class FloodMsg:
    """status_msg que levanta FloodWait la primera vez (A22)."""

    def __init__(self, chat_id=CHAT):
        self.id = 1
        self.chat = type("C", (), {"id": chat_id})()
        self.attempts = 0
        self.ok = 0

    async def edit(self, text, **kw):
        self.attempts += 1
        if self.attempts == 1:
            raise botmod.FloodWait(0)
        self.ok += 1
        return self


async def _mass_flood():
    async def fake_check_card(cc, site, min_price=None, max_price=None, user_id=None):
        return {"status": "Approved", "response": "Charged Successfully",
                "amount": "$19.90 USD", "product_price": "9.90"}

    botmod.check_card = fake_check_card
    task_key = f"{CHAT}:7"
    botmod.active_mass_checks[task_key] = {"cancel": False, "last_price": "$0.00"}
    status_msg = FloodMsg(chat_id=CHAT)
    c = await botmod._run_mass_check(
        [CARD], CHAT, 1, 10,
        (lambda: "https://tienda.example"),
        task_key, status_msg, 1, time.time(), 1)
    botmod.active_mass_checks.pop(task_key, None)
    return status_msg, c


status_msg, c = asyncio.run(_mass_flood())
check("R11-16 el progreso en vivo del mass sobrevive un FloodWait",
      status_msg.attempts == 2 and status_msg.ok == 1 and c["charged"] == 1,
      f"intentos={status_msg.attempts} ok={status_msg.ok} charged={c['charged']}")

# =========================================================== A28: try/finally


class MsgA28:
    """message del handler: su reply devuelve un status_msg con id."""

    def __init__(self, text, chat_id=CHAT):
        self.text = text
        self.chat = type("C", (), {"id": chat_id})()
        self.from_user = type("U", (), {"id": chat_id})()
        self.replies = []
        self.edits = []
        self.id = 99

    async def reply(self, text, **kw):
        self.replies.append(text)
        return self

    async def edit(self, text, **kw):
        self.edits.append(text)
        return self

    async def delete(self):
        return True


# ------------------------------------------------------------------- R11-17
_orig_run_mass = botmod._run_mass_check


async def _msh_roto():
    async def boom(*a, **kw):
        raise RuntimeError("se rompio el mass check")

    botmod._run_mass_check = boom
    msg = MsgA28(".msh " + CARD, chat_id=CHAT)
    await botmod.msh_mass(None, msg)
    return msg


msg_a28 = asyncio.run(_msh_roto())
check("R11-17 si el mass check explota, la entrada del task se borra igual",
      f"{CHAT}:{CHAT}:99" not in botmod.active_mass_checks
      and any("se rompio" in r for r in msg_a28.replies),
      f"vivas={list(botmod.active_mass_checks)}")

# ------------------------------------------------------------------- R11-18


async def _msh_ok():
    async def fake_check_card(cc, site, min_price=None, max_price=None, user_id=None):
        return {"status": "Approved", "response": "Charged Successfully",
                "amount": "$19.90 USD", "product_price": "9.90"}

    botmod.check_card = fake_check_card
    botmod._run_mass_check = _orig_run_mass
    msg = MsgA28(".msh " + CARD, chat_id=CHAT)
    await botmod.msh_mass(None, msg)
    return msg


msg_ok = asyncio.run(_msh_ok())
check("R11-18 en el camino normal la entrada tampoco queda viva",
      f"{CHAT}:{CHAT}:99" not in botmod.active_mass_checks and len(msg_ok.edits) >= 1,
      f"vivas={list(botmod.active_mass_checks)} edits={len(msg_ok.edits)}")

# ============================================================== A27: sin uso

_MUERTOS = ("get_random_site_from", "filter_sites_by_price_range",
            "get_sites_for_range", "check_daily_limit",
            "get_random_site_for_user")
_quedan = [n for n in _MUERTOS if hasattr(botmod, n)]
check("R11-19 los 5 helpers sin usar ya no estan en el bot",
      not _quedan, _quedan)

# ------------------------------------------------------------------- R11-20
_chat_cuota = 777
_ok1, _us1, _lim = botmod.try_consume_daily(_chat_cuota, 1)
_ok2, _us2, _lim2 = botmod.try_consume_daily(_chat_cuota, 1)
check("R11-20 la cuota diaria sigue consumiendo bien (A27 no rompio nada)",
      _ok1 and _ok2 and _us2 == _us1 + 1,
      f"usados={_us1}->{_us2} limite={_lim}")

# ------------------------------------------------------------------- R11-21
# Con la libreria REAL de curl_cffi (no el doble): se verifica que el
# adaptador encaja con la API real de la lib. Si no esta instalada, el
# check no aplica, pero el TOTAL de checks es el mismo en cualquier
# sandbox (la suite tiene que dar lo mismo instale o no instale).
if apimod.CURL_CFFI_AVAILABLE:
    _s = apimod.create_session("https://tienda.example")
    _ok = (isinstance(_s, apimod._CurlSession)
           and getattr(_s._session, "impersonate", None) == "chrome")
    try:
        # La API usa session.cookies.set(nombre, valor) y .get(nombre).
        _s.cookies.set("_captcha_token", "abc")
        _ok = _ok and _s.cookies.get("_captcha_token") == "abc"
    except Exception:
        _ok = False
    try:
        from curl_cffi.requests import exceptions as _ce

        _ok = _ok and isinstance(
            apimod._translate_curl_exception(_ce.ProxyError("x")),
            _rq.exceptions.ProxyError)
        _ok = _ok and isinstance(
            apimod._translate_curl_exception(_ce.Timeout("x")),
            _rq.exceptions.ConnectTimeout)
        _ok = _ok and isinstance(
            apimod._translate_curl_exception(_ce.ConnectionError("x")),
            _rq.exceptions.ConnectionError)
    except Exception:
        _ok = False
    try:
        _s.close()
    except Exception:
        pass
    _nombre = ("R11-21 con curl_cffi REAL la session usa impersonate=chrome "
               "y traduce sus excepciones")
else:
    _ok = True
    _nombre = ("R11-21 con curl_cffi REAL la session usa impersonate=chrome "
               "y traduce sus excepciones (sin la dep instalada: no aplica)")
check(_nombre, _ok, f"curl_cffi={apimod.CURL_CFFI_AVAILABLE}")

assert_kit_clean()

ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
