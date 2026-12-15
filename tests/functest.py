"""Tests del kit AutoShopify Bot v4 + API checker.

Rutas relativas al kit: los tests corren desde cualquier lado.
    cd <kit> && python3 tests/run_main.py

La API local (opcional) se espera en http://127.0.0.1:5055/process con
API_KEY=testkey_LOCAL_0123456789abcdef. Los tests que la necesitan lo
detectan y los saltean con un aviso si no esta levantada.
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "stubs"))

os.environ.setdefault("BOT_TOKEN", "123456:STUB-TOKEN-NO-REAL")
os.environ.setdefault("API_ID", "12345")
os.environ.setdefault("API_HASH", "0123456789abcdef0123456789abcdef")
os.environ.setdefault("ADMIN_ID", "123456789")
os.environ.setdefault("API_KEY", "testkey_LOCAL_0123456789abcdef")
os.environ.setdefault("API_URL", "http://127.0.0.1:5055/process")
os.environ.setdefault("API_TIMEOUT", "120")
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")


def load_bot():
    import importlib.util
    spec = importlib.util.spec_from_file_location("telegram_bot_v2", BOT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["telegram_bot_v2"] = mod
    spec.loader.exec_module(mod)
    return mod


def api_is_up():
    import requests
    try:
        requests.get(os.environ["API_URL"], timeout=3)
        return True
    except Exception:
        return False

"""Tests de logica del bot: categorize_result, cache de BIN, format_check_result."""
import asyncio

sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

use_temp_db("autoshopify-test-")
mod = load_bot()
assert_kit_clean()
res = []


def check(name, cond):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


c = mod.categorize_result
check("Approved + $25.00 -> charged", c("Approved", "ok", "$25.00") == "charged")
check("Approved + $0.00 -> live", c("Approved", "ok", "$0.00") == "live")
check("Decline + incorrect_cvv -> cvv", c("Decline", "incorrect_cvv", "$0.00") == "cvv")
check("Decline + 3D Secure -> otp", c("Decline", "3D Secure authentication", "$0.00") == "otp")
check("Decline + insufficient_funds -> live", c("Decline", "insufficient_funds", "$0.00") == "live")
check("Decline + generic -> declined", c("Decline", "GENERIC_ERROR", "$0.00") == "declined")

# cache de BIN: dos llamadas -> una sola peticion de red
calls = []


class FakeResp:
    status_code = 200

    def json(self):
        return {"scheme": "visa", "type": "credit", "brand": "classic",
                "bank": {"name": "TEST BANK"},
                "country": {"alpha2": "US", "name": "United States"}}


def fake_get(url, headers=None, timeout=None):
    calls.append(url)
    return FakeResp()


mod.requests.get = fake_get
mod._bin_cache.clear()
r1 = mod.lookup_bin("411111")
r2 = mod.lookup_bin("411111")
check("lookup_bin devuelve datos", bool(r1 and r1.get("brand") == "VISA"))
check("cache de BIN: 2 llamadas -> 1 request", len(calls) == 1)

# format_check_result devuelve la tupla (mensaje, status)
async def _t():
    return await mod.format_check_result("4111111111111111|12|30|123", "example.myshopify.com",
                                         {"status": "Approved", "response": "ok", "amount": "$25.00"}, 1.2)


msg, st = asyncio.run(_t())
check("format_check_result devuelve (msg, status)", isinstance(msg, str) and len(msg) > 50 and isinstance(st, str))
check("format_check_result muestra el veredicto", st == "Approved" and "✅" in msg)


async def _t2():
    return await mod.format_check_result("4111111111111111|12|30|123", "example.myshopify.com",
                                         {"status": "Error", "response": "HTTP 502", "amount": "Error"}, 1.0)


msg2, st2 = asyncio.run(_t2())
check("status Error -> se muestra Error, no Decline mudo", st2 == "Error" and ("Error" in msg2 or "⚠️" in msg2))

ok = sum(1 for _, c in res if c)
print(f"\n{ok}/{len(res)} tests OK")
sys.exit(0 if ok == len(res) else 1)
