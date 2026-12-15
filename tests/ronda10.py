"""Tests de la ronda 10: los bugs que quedaban despues de la ronda 9.

Que se fijo en esta ronda (todo con test aca; este archivo NO se borra):

- BUG-1 (ALTO): tras un resultado "Approved" (la tarjeta YA se cobro), si el
  monto caia fuera del rango pedido, el bot hacia "continue" y VOLVIA A
  PROBAR LA MISMA TARJETA en otra tienda: hasta 5 cobros de la misma tarjeta
  en un solo comando. El rango se aplica DESPUES del cobro, no antes.
- BUG-2 (MEDIO): el callback de progreso del escaneo de sites es "async def" y
  se llamaba sin await: la coroutine nunca se ejecutaba (el mensaje se
  quedaba en "Escaneando sites..." para siempre).
- BUG-3 (MEDIO): si el build del bucket se cancelaba, el flag "building"
  quedaba en True para siempre: cada llamada siguiente esperaba 2 minutos y
  devolvia [] (el rango dejaba de filtrar).
- BUG-4 (MEDIO): la misma tarjeta dos veces en un lote se probaba dos veces
  (dos cobros). Ahora se prueba una sola vez.
- BUG-5 (MEDIO): el historial de usuarios de la API no tenia tope: crecia
  para siempre y en Render (512 MB) el container terminaba en OOM.

  R10-01 tras un cobro confirmado NO se vuelve a probar la tarjeta (.sh)
  R10-02 el retry por site MUERTA sigue existiendo (no se rompio)
  R10-03 el mass check tampoco reproba tras un cobro confirmado
  R10-04 las tarjetas repetidas de un lote se prueban una sola vez
  R10-05 el callback async del escaneo se ejecuta
  R10-06 el flag "building" no queda pegado si se cancela el build
  R10-07 el historial de la API tiene tope
"""
import asyncio
import importlib.util
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

RUN = use_temp_db("autoshopify-ronda10-")

os.environ["BOT_TOKEN"] = "123456:STUB-TOKEN-NO-REAL"
os.environ["API_ID"] = "12345"
os.environ["API_HASH"] = "0123456789abcdef0123456789abcdef"
os.environ["ADMIN_ID"] = "123456789"
os.environ["API_KEY"] = "testkey_RONDA10_0123456789abcdef"
os.environ["API_URL"] = "http://127.0.0.1:5055/process"
os.environ["PROXY_LIST"] = ""
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + str(extra)) if extra else ""))


spec = importlib.util.spec_from_file_location("apimod10", API)
apimod = importlib.util.module_from_spec(spec)
sys.modules["apimod10"] = apimod
spec.loader.exec_module(apimod)

spec_b = importlib.util.spec_from_file_location("telegram_bot_v2_r10", BOT)
botmod = importlib.util.module_from_spec(spec_b)
sys.modules["telegram_bot_v2_r10"] = botmod
spec_b.loader.exec_module(botmod)

CARD = "4111111111111111|12|30|123"
CHAT = 424242


class FakeMsg:
    """Mensaje de Telegram falso: alcanza para los handlers del bot."""

    def __init__(self, text, chat_id=CHAT, user_id=CHAT):
        self.text = text
        self.chat = type("C", (), {"id": chat_id})()
        self.from_user = type("U", (), {"id": user_id})()
        self.replies = []
        self.edits = []

    async def reply(self, text, **kw):
        self.replies.append(text)
        return self

    async def edit(self, text, **kw):
        self.edits.append(text)
        return self

    async def delete(self):
        return True


def _stub_check_card(result):
    """Reemplaza check_card y cuenta las llamadas."""
    calls = []

    async def fake_check_card(cc, site, min_price=None, max_price=None, user_id=None):
        calls.append({"cc": cc, "site": site, "min": min_price, "max": max_price})
        return dict(result)

    return fake_check_card, calls


# ------------------------------------------------------------------- R10-01
async def _sh(result, chat_id=CHAT):
    fake, calls = _stub_check_card(result)
    botmod.check_card = fake
    botmod.lookup_bin = lambda bin6: None
    botmod.user_ranges[chat_id] = (1, 10)
    msg = FakeMsg(".sh " + CARD, chat_id=chat_id)
    await botmod.sh_single(None, msg)
    return calls, msg


calls, msg = asyncio.run(_sh({"status": "Approved", "amount": "$25.00",
                               "product_price": "25.00",
                               "response": "Charged Successfully"}))
check("R10-01 tras un cobro confirmado NO se vuelve a probar la tarjeta (.sh)",
      len(calls) == 1,
      f"{len(calls)} check(s) para la misma tarjeta")

# ------------------------------------------------------------------- R10-02
calls, msg = asyncio.run(_sh({"status": "Error", "amount": "$0.00",
                               "response": "No products found"}))
check("R10-02 el retry por site MUERTA sigue existiendo (no se rompio)",
      len(calls) >= 2, f"{len(calls)} check(s)")

# ------------------------------------------------------------------- R10-03
async def _mass():
    fake, calls = _stub_check_card({"status": "Approved", "amount": "$25.00",
                                    "product_price": "25.00",
                                    "response": "Charged Successfully"})
    botmod.check_card = fake
    botmod.lookup_bin = lambda bin6: None
    status_msg = FakeMsg("m", chat_id=CHAT)
    c = await botmod._run_mass_check(
        [CARD], CHAT, 1, 10,
        (lambda: "https://tienda.example"),
        f"{CHAT}:1", status_msg, 1, time.time(), 1)
    return calls, c


calls, c = asyncio.run(_mass())
check("R10-03 el mass check tampoco reproba tras un cobro confirmado",
      len(calls) == 1 and c["charged"] == 1,
      f"{len(calls)} check(s) / charged={c['charged']}")

# ------------------------------------------------------------------- R10-04
unicas, repetidas = botmod._dedupe_cards([CARD, CARD, "4222222222222222|01|30|123",
                                          CARD])
check("R10-04 las tarjetas repetidas de un lote se prueban una sola vez",
      len(unicas) == 2 and repetidas == 2 and unicas[0] == CARD,
      f"{len(unicas)} unicas / {repetidas} repetidas")

# ------------------------------------------------------------------- R10-05
async def _build():
    botmod._site_buckets.pop("3-7", None)
    botmod._fetch_one_site_prices = lambda site: (site, [5.0])
    visto = []

    async def cb(done, total, found):
        visto.append(done)

    await botmod.build_bucket(3, 7, progress_callback=cb)
    return visto


visto = asyncio.run(_build())
check("R10-05 el callback async del escaneo se ejecuta (A23)",
      len(visto) > 0, f"{len(visto)} llamados al callback")

# ------------------------------------------------------------------- R10-06
async def _cancel():
    botmod._site_buckets.pop("3-8", None)

    def slow(site):
        time.sleep(0.3)
        return (site, [5.0])

    botmod._fetch_one_site_prices = slow
    t = asyncio.create_task(botmod.build_bucket(3, 8))
    await asyncio.sleep(0.05)
    t.cancel()
    try:
        await t
    except asyncio.CancelledError:
        pass
    return botmod._site_buckets.get("3-8")


bucket = asyncio.run(_cancel())
check("R10-06 el flag 'building' no queda pegado si se cancela el build",
      bool(bucket) and not bucket.get("building"), bucket)

# ------------------------------------------------------------------- R10-07
apimod.user_history.clear()
for _i in range(50):
    apimod._record_user_history("user_test", {"i": _i})
_hist = apimod.user_history.get("user_test", [])
check("R10-07 el historial de la API tiene tope (no crece sin limite)",
      len(_hist) <= apimod.USER_HISTORY_MAX and len(_hist) > 0,
      f"{len(_hist)} entradas / tope {apimod.USER_HISTORY_MAX}")

assert_kit_clean()

ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
