"""Tests de causa raiz (2026-12-05).

Cada check de este archivo existe porque hubo un bug REAL en
api/cxc-checker-captcha-integrated.py. No se borran ni se relajan: si uno
falla, el bug volvio. La regla de la casa es no soportar un bug, siempre
atacar la raiz.

  RC1  process_checkout reventaba con UnboundLocalError (session sin asignar)
  RC2  requests HTTP sin timeout (uno colgado tumba un thread del worker)
  RC3  VERIFY_SSL se ignoraba en los requests que no lo pasaban explicito
  RC4  el session HTTP nunca se cerraba (fuga de sockets y file descriptors)
  RC5  /process consumia el pool de proxies ANTES de validar la key
  RC6  /process con tipos invalidos reventaba con un "System Error" opaco
  RC7  la key se comparaba con == (fuga por timing) y no con compare_digest
  RC8  /user/dashboard no exigia sesion
  RC9  el login del portal de usuario no tenia rate limit (DoS de CPU)
  RC10 /admin/system/cache/clear decia "limpio" sin limpiar el cache
  RC11 load_json se tragaba los errores y perdia el dato en silencio
  RC12 los contadores de rate limit crecian sin purgar (fuga de memoria)
"""
import importlib.util
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
sys.path.insert(0, HERE)
import _bootstrap  # noqa: F401  -- deps hermeticas (vendor del kit) + stub de selenium
RUN = tempfile.mkdtemp(prefix="autoshopify-rootcause-")
os.chdir(RUN)

KEY = "testkey_ROOTCAUSE_0123456789abcdef"
ADMIN_PASS = "adminpass_rootcause_test"

os.environ["API_KEY"] = KEY
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = ADMIN_PASS
os.environ["SECRET_KEY"] = "secret_rootcause_test_0123456789"
os.environ["PROXY_LIST"] = ""
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + str(extra)) if extra else ""))


spec = importlib.util.spec_from_file_location("apimod", API)
mod = importlib.util.module_from_spec(spec)
sys.modules["apimod"] = mod
spec.loader.exec_module(mod)
SRC = open(API, encoding="utf-8").read()


def run_api(env_extra, snippet):
    env = dict(os.environ)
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


# ------------------------------------------------------------------- RC1
# Antes: site no-string -> AttributeError -> el except armaba "System Error"
# y despues la lectura de cookies reventaba con UnboundLocalError, tapando
# el error real. Ahora: devuelve un dict limpio, nunca una excepcion.
try:
    r1 = mod.process_checkout("4111111111111111|12|30|123", 12345, None)
    ok1 = isinstance(r1, dict) and "response" in r1
    extra1 = r1.get("response") if isinstance(r1, dict) else repr(r1)
except Exception as e:
    ok1 = False
    extra1 = f"{type(e).__name__}: {e}"
check("RC1 process_checkout sin session asignado no revienta", ok1, extra1)

# ------------------------------------------------------------------- RC2
CALL_RE = re.compile(r"\b(?:session|requests)\.(?:get|post|put|delete)\s*\(")


def calls_without_timeout(src):
    bad = []
    lines = src.splitlines()
    for m in CALL_RE.finditer(src):
        line_no = src.count("\n", 0, m.start()) + 1
        if lines[line_no - 1].strip().startswith("#"):
            continue
        i = m.end() - 1
        depth = 0
        end = i
        while i < len(src):
            if src[i] == "(":
                depth += 1
            elif src[i] == ")":
                depth -= 1
                if depth == 0:
                    end = i
                    break
            i += 1
        chunk = src[m.start():end + 1]
        # Flask: session.get('is_admin') no es un request HTTP
        if re.match(r"^session\.get\(\s*['\"]", chunk):
            continue
        if "timeout=" not in chunk:
            bad.append(line_no)
    return bad


bad2 = calls_without_timeout(SRC)
check("RC2 ningun request HTTP sin timeout", not bad2, bad2)

# ------------------------------------------------------------------- RC3
p3 = run_api({"VERIFY_SSL": "1"},
             "print('V:' + str(m.create_session('https://x.example').verify))\n")
check("RC3 create_session respeta VERIFY_SSL=1",
      "V:True" in p3.stdout, (p3.stdout.strip()[-40:] + " " + p3.stderr.strip()[-80:]))

# ------------------------------------------------------------------- RC4
class FakeSession:
    def __init__(self):
        self.closed = False
        self.cookies = {}
        self.headers = {}

    def get(self, *a, **k):
        raise RuntimeError("sin red en los tests")

    def post(self, *a, **k):
        raise RuntimeError("sin red en los tests")

    def close(self):
        self.closed = True


fake = FakeSession()
orig_create = mod.create_session
mod.create_session = lambda *a, **k: fake
try:
    r4 = mod.process_checkout("4111111111111111|12|30|123", "tienda.example", None)
except Exception as e:
    r4 = {"response": f"{type(e).__name__}: {e}"}
finally:
    mod.create_session = orig_create
check("RC4 el session HTTP se cierra siempre", fake.closed, r4.get("response"))

# ------------------------------------------------------------------- RC5
pool_calls = []
orig_pool = mod.get_fallback_proxy
mod.get_fallback_proxy = lambda: (pool_calls.append(1), "1.2.3.4:8080:user:pass")[1]
client = mod.app.test_client()
r5 = client.post("/process",
                 json={"cc": "4111111111111111|12|30|123", "site": "tienda.example"},
                 headers={"X-API-Key": "clave_incorrecta_xyz"})
mod.get_fallback_proxy = orig_pool
check("RC5 un request sin key no toca el pool de proxies",
      not pool_calls and b"Invalid Key" in r5.data,
      f"pool_tocado={len(pool_calls)} body={r5.data[:60]}")

# ------------------------------------------------------------------- RC6
r6 = client.post("/process",
                 json={"cc": "4111111111111111|12|30|123", "site": 12345},
                 headers={"X-API-Key": KEY})
check("RC6 tipos invalidos devuelven 400 claro",
      r6.status_code == 400 and b"Invalid parameters" in r6.data,
      f"{r6.status_code} {r6.data[:70]}")

# ------------------------------------------------------------------- RC7
check("RC7 la key se compara con compare_digest",
      "hmac.compare_digest" in SRC and "key != API_KEY" not in SRC)

# ------------------------------------------------------------------- RC8
fresh = mod.app.test_client()
r8 = fresh.get("/user/dashboard")
check("RC8 /user/dashboard exige sesion",
      r8.status_code in (302, 401), r8.status_code)

# ------------------------------------------------------------------- RC9
c9 = mod.app.test_client()
codes = []
for _ in range(7):
    rr = c9.post("/api/user/login", json={"username": "nadie", "password": "x"})
    codes.append(rr.status_code)
check("RC9 el login de usuario tiene rate limit", 429 in codes, codes)

c9b = mod.app.test_client()
rr = c9b.post("/admin/login", json={"username": "admin", "password": ADMIN_PASS})
check("RC9b el rate limit de usuario no bloquea el login de admin",
      rr.status_code == 200 and b"success" in rr.data, rr.status_code)

# ------------------------------------------------------------------- RC10
mod._product_cache["tienda.example"] = {"pid": "1", "vid": "2",
                                        "price_str": "10", "title": "t", "ts": 0}
c10 = mod.app.test_client()
c10.post("/admin/login", json={"username": "admin", "password": ADMIN_PASS})
r10 = c10.post("/admin/system/cache/clear")
check("RC10 /admin/system/cache/clear limpia de verdad",
      r10.status_code == 200 and not mod._product_cache,
      f"{r10.status_code} restantes={len(mod._product_cache)}")

# ------------------------------------------------------------------- RC11
bad_path = os.path.join(RUN, "corrupto.json")
with open(bad_path, "w") as f:
    f.write('{"sites": [')
records = []


class _H(logging.Handler):
    def emit(self, rec):
        records.append(rec.getMessage())


h = _H()
mod.logger.addHandler(h)
mod.load_json(bad_path, {"sites": []})
mod.logger.removeHandler(h)
check("RC11 load_json avisa cuando el JSON esta corrupto",
      any("No se pudo leer" in m for m in records), records[:1])

# ------------------------------------------------------------------- RC12
mod._login_attempts[("viejo", "10.0.0.9")] = [time.time() - 99999]
mod._login_rate_limited("otra.ip", scope="admin")
check("RC12 los contadores vencidos se purgan",
      ("viejo", "10.0.0.9") not in mod._login_attempts,
      list(mod._login_attempts.keys())[:4])

ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
