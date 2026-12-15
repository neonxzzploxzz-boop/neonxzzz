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

"""_check_api_key contra la API REAL local + mocks de status edge.

El caso clave: la API responde HTTP 200 con body 'Invalid Key' (no 401).
Si el chequeo mirara solo el status, no detectaria la key mala -> todos los
checks salen 'Decline' sin explicar nada. Eso es el bug R1.
"""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

# La DB del bot va a un temporal (nunca al lado del script) y el kit tiene
# que quedar limpio despues de importar el bot.
use_temp_db("autoshopify-keytest-")

mod = load_bot()
assert_kit_clean()


def serve(status, body):
    class H(BaseHTTPRequestHandler):
        def _reply(self):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def do_GET(self):
            self._reply()

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            self._reply()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/process"


res = []


def check(name, cond):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


if api_is_up():
    mod.API_URL = os.environ["API_URL"]
    mod.API_KEY = os.environ["API_KEY"]
    check("API real + key correcta -> VALIDA", mod._check_api_key() is True)

    mod.API_KEY = "clave_incorrecta_totalmente_xyz"
    check("API real + key incorrecta -> detectada (200 + body 'Invalid Key')", mod._check_api_key() is False)
else:
    print("AVISO: la API local no esta levantada -> se saltean los 2 casos contra la API real")

srv, url = serve(404, '{"error":"not found"}')
mod.API_URL = url
check("mock 404 -> no confirmable (False)", mod._check_api_key() is False)
srv.shutdown()

srv, url = serve(401, '{"error":"unauthorized"}')
mod.API_URL = url
check("mock 401 -> invalida (False)", mod._check_api_key() is False)
srv.shutdown()

srv, url = serve(400, '{"response":"Missing CC or Site"}')
mod.API_URL = url
check("mock 400 (pide cc) -> key VALIDA (True)", mod._check_api_key() is True)
srv.shutdown()

mod.API_URL = "http://127.0.0.1:9/process"
check("API caida -> False sin crashear", mod._check_api_key() is False)

ok = sum(1 for _, c in res if c)
print(f"\n{ok}/{len(res)} tests OK")
sys.exit(0 if ok == len(res) else 1)
