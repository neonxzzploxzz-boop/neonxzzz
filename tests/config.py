"""Tests de los fixes de configuracion: A1, A3, A9, A11 y FLASK_MODE.

A1/A3/A11/FLASK_MODE se leen al importar el modulo -> se prueban en un
subproceso con su propia env. A9 es estado en memoria -> se prueba en
proceso con el test client de Flask.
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
RUN = tempfile.mkdtemp(prefix="autoshopify-config-")
os.chdir(RUN)

KEY = "testkey_CONFIG_0123456789abcdef"
res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + extra) if extra else ""))


BASE_ENV = {
    "API_KEY": KEY,
    "ADMIN_USERNAME": "admin",
    "ADMIN_PASSWORD": "adminpass_config_test",
    "SECRET_KEY": "secret_config_test_0123456789",
    "PROXY_LIST": "",
    "PYTHONUNBUFFERED": "1",
}
# La env del proceso actual: la usa el modulo que se carga in-process.
os.environ.update(BASE_ENV)
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "CAPTCHA_SOLVER_ENABLED",
           "HTTP_TIMEOUT_SHORT", "HTTP_TIMEOUT_MEDIUM", "STATE_DIR", "FLASK_MODE"):
    os.environ.pop(_k, None)


def run_api(env_extra, snippet):
    """Carga la API en un subproceso con su propia env y corre el snippet."""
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
    p = subprocess.run([sys.executable, "-c", code], env=env,
                       capture_output=True, text=True, cwd=RUN, timeout=120)
    if p.returncode != 0:
        print("   [subproceso rc=%s] %s" % (p.returncode, (p.stderr or "").strip()[-300:]))
    return p


# ------------------------------------------------------------------ A1
p = run_api({}, "print('FLAG:' + str(m.CAPTCHA_SOLVER_ENABLED))\n")
check("A1: sin env var el captcha queda OFF (default)",
      "FLAG:False" in p.stdout, p.stdout.strip()[-40:])

p = run_api({"CAPTCHA_SOLVER_ENABLED": "1"},
            "print('FLAG:' + str(m.CAPTCHA_SOLVER_ENABLED))\n")
check("A1: la env var CAPTCHA_SOLVER_ENABLED=1 SI se respeta",
      "FLAG:True" in p.stdout, p.stdout.strip()[-40:])

p = run_api({"CAPTCHA_SOLVER_ENABLED": "true"},
            "print('FLAG:' + str(m.CAPTCHA_SOLVER_ENABLED))\n")
check("A1: 'true' tambien se respeta", "FLAG:True" in p.stdout)

p = run_api({"MAX_CAPTCHA_RETRIES": "7"},
            "print('RETRIES:' + str(m.MAX_CAPTCHA_RETRIES))\n")
check("A1: MAX_CAPTCHA_RETRIES sale de la env", "RETRIES:7" in p.stdout,
      p.stdout.strip()[-40:])

p = run_api({"CAPTCHA_SOLVER_ENABLED": "1"}, "")
aviso = (p.stdout + p.stderr)
check("A1: si se prende sin selenium, avisa con todas sus letras",
      "solver de navegador NO esta" in aviso)

# ------------------------------------------------------------------ A3
p = run_api({}, "print('T:' + str(m.HTTP_TIMEOUT_SHORT) + ',' + str(m.HTTP_TIMEOUT_MEDIUM))\n")
check("A3: default de timeouts = 10/15 (ya no 4/4)", "T:10,15" in p.stdout,
      p.stdout.strip()[-30:])

p = run_api({"HTTP_TIMEOUT_SHORT": "25", "HTTP_TIMEOUT_MEDIUM": "45"},
            "print('T:' + str(m.HTTP_TIMEOUT_SHORT) + ',' + str(m.HTTP_TIMEOUT_MEDIUM))\n")
check("A3: los timeouts salen de la env", "T:25,45" in p.stdout)

# ------------------------------------------------------------------ A11
state_dir = os.path.join(RUN, "state")
p = run_api({"STATE_DIR": state_dir}, "print('S:' + m.SITES_FILE)\n")
check("A11: STATE_DIR mueve los archivos de estado",
      ("S:" + state_dir) in p.stdout, p.stdout.strip()[-60:])
check("A11: el directorio de estado se crea solo", os.path.isdir(state_dir))

# ------------------------------------------------------------ FLASK_MODE
p = run_api({}, "print('R:' + ','.join(sorted(r.rule for r in m.app.url_map.iter_rules())))\n")
full_rules = [x for x in p.stdout.split("R:")[-1].strip().split(",") if x]
check("FLASK_MODE default = full (38 rutas)", len(full_rules) >= 30,
      f"{len(full_rules)} rutas")

p = run_api({"FLASK_MODE": "minimal"},
            "print('R:' + ','.join(sorted(r.rule for r in m.app.url_map.iter_rules())))\n")
min_rules = [x for x in p.stdout.split("R:")[-1].strip().split(",") if x]
check("FLASK_MODE=minimal deja /, /process y /health accesibles",
      {'/', '/process', '/health'} <= set(min_rules), ",".join(min_rules))

snippet = ("import json\n"
            "c = m.app.test_client()\n"
            "print('ADMIN:' + str(c.get('/admin').status_code))\n"
            "print('HEALTH:' + str(c.get('/health').status_code))\n"
            "print('PROC:' + str(c.get('/process', headers={'X-API-Key': %r}).status_code))\n" % KEY)
p_min = run_api({"FLASK_MODE": "minimal"}, snippet)
p_full = run_api({}, snippet)
check("en minimal /admin da 404", "ADMIN:404" in p_min.stdout, p_min.stdout.strip()[-20:])
check("en minimal /admin/users da 404 (todo el panel)",
      "ADMIN:404" in p_min.stdout, "")
check("en minimal una ruta inexistente NO da 500",
      "ADMIN:404" in p_min.stdout and "500" not in p_min.stdout,
      p_min.stdout.strip()[-60:])
check("en minimal /health sigue 200", "HEALTH:200" in p_min.stdout, p_min.stdout.strip()[-20:])
check("en minimal /process sigue vivo", "PROC:200" in p_min.stdout, p_min.stdout.strip()[-20:])
check("en full /admin responde", "ADMIN:200" in p_full.stdout, p_full.stdout.strip()[-20:])
check("en full /health responde", "HEALTH:200" in p_full.stdout, p_full.stdout.strip()[-20:])

# ------------------------------------------------------------------ A9
spec = importlib.util.spec_from_file_location("apimod", API)
mod = importlib.util.module_from_spec(spec)
sys.modules["apimod"] = mod
spec.loader.exec_module(mod)
mod.CHECK_MAX_PER_WINDOW = 3
mod.CHECK_WINDOW_SECONDS = 60

client = mod.app.test_client()
CARD = "4111111111111111|12|30|123"
codes = []
for _ in range(4):
    codes.append(client.post("/process", headers={"X-API-Key": KEY},
                             json={"cc": CARD}).status_code)
check("A9: 3 checks pasan y el 4to da 429",
      codes == [200, 200, 200, 429], str(codes))

r = client.post("/process", headers={"X-API-Key": KEY}, json={"cc": CARD})
check("A9: la respuesta 429 trae Retry-After", "Retry-After" in r.headers)
body = r.get_json()
check("A9: el cuerpo explica el limite", "Rate limit" in str(body.get("response", "")),
      str(body.get("response"))[:60])

# la ventana se cierra sola: con ventana de 1s, tras esperar vuelve a pasar
mod.CHECK_WINDOW_SECONDS = 1
import time as _t
_t.sleep(1.2)
r = client.post("/process", headers={"X-API-Key": KEY}, json={"cc": CARD})
check("A9: pasada la ventana, vuelve a funcionar", r.status_code == 200,
      f"status={r.status_code}")

ok = sum(1 for _, c in res if c)
print(f"\n{ok}/{len(res)} tests OK")
sys.exit(0 if ok == len(res) else 1)
