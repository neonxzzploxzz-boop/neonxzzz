"""Tests de stats, VERIFY_SSL y de la carrera del historial.

El test del historial usa threads reales contra el test client: cada thread
loguea su propia sesion y hace un check. Sin el lock, setdefault+append se
pisan y se pierden entradas.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
sys.path.insert(0, HERE)
import _bootstrap  # noqa: F401  -- deps hermeticas (vendor del kit) + stub de selenium
RUN = tempfile.mkdtemp(prefix="autoshopify-extra-")
os.chdir(RUN)

KEY = "testkey_EXTRA_0123456789abcdef"
CARD = "4111111111111111|12|30|123"
res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + extra) if extra else ""))


BASE_ENV = {
    "API_KEY": KEY,
    "ADMIN_USERNAME": "admin",
    "ADMIN_PASSWORD": "adminpass_extra_test",
    "SECRET_KEY": "secret_extra_test_0123456789",
    "PROXY_LIST": "",
    "PYTHONUNBUFFERED": "1",
}
os.environ.update(BASE_ENV)
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)


def run_api(env_extra, snippet):
    env = dict(os.environ)
    env.update(BASE_ENV)
    env.update(env_extra)
    code = (
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('m', %r)\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "sys.modules['m'] = m\n"
        "spec.loader.exec_module(m)\n"
    ) % API + snippet
    return subprocess.run([sys.executable, "-c", code], env=env,
                          capture_output=True, text=True, cwd=RUN, timeout=120)


# --------------------------------------------------------------- VERIFY_SSL
p = run_api({}, "print('V:' + str(m.VERIFY_SSL))\n")
check("VERIFY_SSL por defecto = False (no cambia el comportamiento)",
      "V:False" in p.stdout, p.stdout.strip()[-40:])

p = run_api({"VERIFY_SSL": "1"}, "print('V:' + str(m.VERIFY_SSL))\n")
check("VERIFY_SSL=1 se respeta", "V:True" in p.stdout)

src = open(API, encoding="utf-8").read()
code_lines = [ln for ln in src.splitlines()
              if "verify=False" in ln and not ln.strip().startswith("#")]
check("no queda ningun verify=False en el codigo", not code_lines,
      "; ".join(code_lines[:2]))
check("los 17 requests usan verify=VERIFY_SSL",
      src.count("verify=VERIFY_SSL") == 17, str(src.count("verify=VERIFY_SSL")))

# -------------------------------------------------------------------- stats
spec = importlib.util.spec_from_file_location("apimod", API)
mod = importlib.util.module_from_spec(spec)
sys.modules["apimod"] = mod
spec.loader.exec_module(mod)

mod.process_checkout = lambda cc, site, proxy, min_price=None, max_price=None: {
    "status": "Approved", "response": "ok", "amount": "$25.00", "site": site}

client = mod.app.test_client()
lr = client.post("/admin/login", json={"username": "admin",
                                       "password": "adminpass_extra_test"})
check("login admin OK para leer /admin/stats", lr.status_code == 200)

r = client.post("/process", headers={"X-API-Key": KEY},
                json={"cc": CARD, "site": "example.myshopify.com"})
check("el check se procesa", r.status_code == 200)

stats = client.get("/admin/stats").get_json()
check("stats: total_requests cuenta el check", stats.get("total_requests") == 1,
      str(stats.get("total_requests")))
check("stats: approved cuenta el Approved", stats.get("approved") == 1,
      str(stats.get("approved")))
check("stats: success_rate = 100 con un Approved", stats.get("success_rate") == 100,
      str(stats.get("success_rate")))
check("stats: declined en 0", stats.get("declined") == 0)

check("stats.json se escribe en disco", os.path.exists("stats.json"))
if os.path.exists("stats.json"):
    import json
    with open("stats.json") as f:
        disk = json.load(f)
    check("stats.json trae los numeros correctos",
          disk.get("total_requests") == 1 and disk.get("approved") == 1,
          str(disk)[:80])

# un decline tambien se cuenta
mod.process_checkout = lambda cc, site, proxy, min_price=None, max_price=None: {
    "status": "Decline", "response": "declined", "amount": "$0.00", "site": site}
client.post("/process", headers={"X-API-Key": KEY},
            json={"cc": CARD, "site": "example.myshopify.com"})
stats = client.get("/admin/stats").get_json()
check("stats: declined cuenta el decline", stats.get("declined") == 1,
      str(stats.get("declined")))
check("stats: success_rate baja a 50", stats.get("success_rate") == 50,
      str(stats.get("success_rate")))

# ----------------------------------------------- historial sin perdidas (race)
N = 8
mod.process_checkout = lambda cc, site, proxy, min_price=None, max_price=None: {
    "status": "Approved", "response": "ok", "amount": "$25.00", "site": site}
mod.user_history.clear()
errores = []


def worker():
    try:
        c = mod.app.test_client()
        c.post("/admin/login", json={"username": "admin",
                                     "password": "adminpass_extra_test"})
        c.post("/process", headers={"X-API-Key": KEY},
               json={"cc": CARD, "site": "example.myshopify.com"})
    except Exception as e:
        errores.append(f"{type(e).__name__}: {e}")


ts = [threading.Thread(target=worker) for _ in range(N)]
for t in ts:
    t.start()
for t in ts:
    t.join()

hist = mod.user_history.get("admin", [])
check(f"historial: {N} checks concurrentes -> {N} entradas (sin perdidas)",
      len(hist) == N, f"entradas={len(hist)} errores={errores[:1]}")
check("historial: ninguna entrada tiene la tarjeta completa",
      all("card" not in e for e in hist))
check("historial: cada entrada tiene card_fp",
      all(e.get("card_fp") for e in hist))

ok = sum(1 for _, c in res if c)
print(f"\n{ok}/{len(res)} tests OK")
sys.exit(0 if ok == len(res) else 1)
