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

"""Arranque del bot con stub de Pyrogram: verifica que importa y registra handlers."""
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

# El bot importa SIN tocar el disco (la DB es perezosa) y, por si acaso,
# la DB va a un temporal: nunca al lado del script.
use_temp_db("autoshopify-test-")
mod = load_bot()
assert_kit_clean()
import pyrogram
print("handlers registrados:", pyrogram.Client.handler_count)
print("SHOPIFY_SITES:", len(mod.SHOPIFY_SITES))
print("API_URL:", mod.API_URL)
print("API_TIMEOUT:", mod.API_TIMEOUT)
print("MASS_CHECK_CONCURRENCY:", mod.MASS_CHECK_CONCURRENCY)
checks = {
    "handlers >= 20": pyrogram.Client.handler_count >= 20,
    "API_TIMEOUT=120 (< server 180)": mod.API_TIMEOUT < 180,
    "tiene _check_api_key": hasattr(mod, "_check_api_key"),
    "tiene _check_api_reachable": hasattr(mod, "_check_api_reachable"),
    "tiene _scan_probe_site": hasattr(mod, "_scan_probe_site"),
    "format_check_result es async": __import__("asyncio").iscoroutinefunction(mod.format_check_result),
    "sites sin duplicados": len(mod.SHOPIFY_SITES) == len(set(mod.SHOPIFY_SITES)),
}
ok = True
for name, cond in checks.items():
    print(("PASS " if cond else "FAIL ") + name)
    ok = ok and bool(cond)
sys.exit(0 if ok else 1)
