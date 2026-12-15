"""Tests del hardening (A5/A6/A7/A10) de la API.

Usa el test client de Flask con process_checkout monkeypatcheado: no hace
ningun request a la red ni a ninguna tienda.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
sys.path.insert(0, HERE)
import _bootstrap  # noqa: F401  -- deps hermeticas (vendor del kit) + stub de selenium
# La API escribe sites.json/proxies.json/stats.json en el CWD: que caigan
# en un temporal, no en el kit.
RUN = tempfile.mkdtemp(prefix="autoshopify-hardening-")
os.chdir(RUN)

KEY = "testkey_HARDENING_0123456789abcdef"
ADMIN_PASS = "adminpass_hardening_test"
CARD = "4111111111111111|12|30|123"

os.environ["API_KEY"] = KEY
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = ADMIN_PASS
os.environ["SECRET_KEY"] = "secret_hardening_test_0123456789"
os.environ.pop("RENDER", None)
os.environ.pop("PRODUCTION", None)
os.environ.pop("RAILWAY_ENVIRONMENT", None)

spec = importlib.util.spec_from_file_location("apimod", API)
mod = importlib.util.module_from_spec(spec)
sys.modules["apimod"] = mod
spec.loader.exec_module(mod)

# process_checkout stubbeado DESDE EL INICIO: ningun test toca la red.
mod.process_checkout = lambda cc, site, proxy, min_price=None, max_price=None: {
    "status": "Approved", "response": "ok", "amount": "$25.00", "site": site}

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + extra) if extra else ""))


# ---------------------------------------------------------------- A6: key
client = mod.app.test_client()

r = client.get("/process", headers={"X-API-Key": KEY}, query_string={"cc": CARD})
check("key por header X-API-Key -> aceptada", b"Missing CC or Site" in r.data)

r = client.get("/process", query_string={"key": KEY, "cc": CARD})
check("key por query string (legacy) -> aceptada", b"Missing CC or Site" in r.data)

r = client.get("/process", headers={"X-API-Key": "CLAVE_MALA_123"}, query_string={"cc": CARD})
check("key invalida -> Invalid Key", b"Invalid Key" in r.data)

r = client.get("/process", headers={"X-API-Key": "CLAVE_MALA_123"},
               query_string={"key": KEY, "cc": CARD})
check("el header tiene prioridad sobre la query", b"Invalid Key" in r.data)

r = client.get("/process", query_string={"cc": CARD})
check("sin key -> Invalid Key", b"Invalid Key" in r.data)

# ------------------------------------------- A6/A9: POST con body JSON
r = client.post("/process", headers={"X-API-Key": KEY}, json={"cc": CARD})
check("POST /process con body JSON + header -> key aceptada", b"Missing CC or Site" in r.data)

r = client.post("/process", json={"key": KEY, "cc": CARD})
check("POST /process con la key en el body -> aceptada", b"Missing CC or Site" in r.data)

r = client.post("/process", headers={"X-API-Key": "CLAVE_MALA_123"}, json={"cc": CARD})
check("POST con key invalida -> Invalid Key", b"Invalid Key" in r.data)

r = client.post("/process", headers={"X-API-Key": KEY},
                json={"cc": CARD, "site": "example.myshopify.com", "min_price": "10", "max_price": "50"})
check("POST acepta min_price/max_price", b"Invalid Key" not in r.data)

# el GET legacy sigue andando (deprecated, pero no se rompe a nadie)
r = client.get("/process", headers={"X-API-Key": KEY}, query_string={"cc": CARD})
check("GET legacy sigue funcionando", b"Missing CC or Site" in r.data)

# los logs no pueden contener la key ni la tarjeta
logs = "\n".join(str(e) for e in mod.system_logs)
check("la key NO aparece en los logs", KEY not in logs)
check("la key incorrecta NO aparece en los logs", "CLAVE_MALA_123" not in logs)
check("la tarjeta NO aparece en los logs", "4111111111111111" not in logs)
check("los logs guardan fingerprint de la key", "key_fp" in logs)
check("los logs guardan fingerprint de la tarjeta", "cc_fp" in logs)

# ------------------------------------------------- A6: historial sin tarjetas
client2 = mod.app.test_client()
lr = client2.post("/admin/login", json={"username": "admin", "password": ADMIN_PASS})
check("login admin OK", lr.status_code == 200 and lr.get_json().get("success") is True)

client2.get("/process", headers={"X-API-Key": KEY},
             query_string={"cc": CARD, "site": "example.myshopify.com"})

hist = mod.user_history.get("admin", [])
check("el historial guardo el check", len(hist) == 1)
if hist:
    entry = hist[0]
    check("el historial NO guarda la tarjeta completa", "card" not in entry)
    check("el historial guarda card_fp", "card_fp" in entry)
    check("el historial guarda solo los ultimos 4 de la tarjeta", entry.get("card_last4") == "1111")
    check("el historial NO contiene el numero completo", "4111111111111111" not in str(entry))

# ------------------------------------------------------- A7: rate limit login
mod._LOGIN_MAX_ATTEMPTS = 3
mod._LOGIN_WINDOW_SECONDS = 60
client3 = mod.app.test_client()
codes = [client3.post("/admin/login", json={"username": "admin", "password": "wrong"}).status_code
         for _ in range(3)]
check("3 intentos fallidos -> 401 (no 429 todavia)", codes == [401, 401, 401], str(codes))
r = client3.post("/admin/login", json={"username": "admin", "password": "wrong"})
check("4to intento -> 429 (rate limit)", r.status_code == 429, f"status={r.status_code}")
check("la respuesta 429 trae Retry-After", "Retry-After" in r.headers)

# una IP distinta no esta limitada
client4 = mod.app.test_client()
r = client4.post("/admin/login", json={"username": "admin", "password": "wrong"},
                  environ_base={"REMOTE_ADDR": "203.0.113.9"})
check("otra IP no esta limitada", r.status_code == 401, f"status={r.status_code}")

# ------------------------------------------------------------ A10: fail-hard
env = dict(os.environ)
env["RENDER"] = "true"
env.pop("API_KEY", None)
# Solo el vendor del kit: sin el PYTHONPATH heredado (el check quiere aislar
# la API_KEY) pero con las deps del kit, que en un sandbox limpio no estan
# instaladas.
env["PYTHONPATH"] = _bootstrap.VENDOR
probe = ("import importlib.util,sys\n"
         "spec=importlib.util.spec_from_file_location('m', %r)\n"
         "m=importlib.util.module_from_spec(spec)\n"
         "spec.loader.exec_module(m)\n" % API)
p = subprocess.run([sys.executable, "-c", probe], env=env, capture_output=True, text=True,
                   cwd=RUN, timeout=60)
out = (p.stderr or "") + (p.stdout or "")
check("en produccion sin API_KEY la API NO arranca (fail-hard)",
      p.returncode != 0 and "no esta seteada" in out,
      f"rc={p.returncode}")

ok = sum(1 for _, c in res if c)
print(f"\n{ok}/{len(res)} tests OK")
sys.exit(0 if ok == len(res) else 1)
