"""Tests del solver de captcha (2026-12-06).

El solver era el punto mas roto del producto: "demora mucho" y nunca
resolvia. Estos checks fijan las causas de raiz:

  CA1  hay un presupuesto de tiempo por check (nadie puede colgarse)
  CA2  con el presupuesto agotado el solver NO hace ni un request
  CA3  el token resuelto se cachea: no se vuelve a resolver en el mismo check
  CA4  MAX_CAPTCHA_RETRIES se propaga al solver interno (antes no acotaba)
  CA5  la site key se cachea por tienda (la deteccion no se repite)
  CA6  sin solver de navegador NO hay fallback a la key generica de Shopify
  CA7  /health dice la verdad sobre si el captcha se puede resolver
  CA8  cada check arranca con presupuesto nuevo
  CA9  el solver de navegador extrae el token de donde REALMENTE esta
  CA10 el solver de navegador aplica el timeout (antes no lo usaba)
  CA11 el solver de navegador se cierra siempre (finally)
"""
import importlib.util
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
BS = os.path.join(KIT, "api", "browser_captcha_solver.py")
sys.path.insert(0, HERE)
import _bootstrap  # noqa: F401  -- deps hermeticas (vendor del kit) + stub de selenium
RUN = tempfile.mkdtemp(prefix="autoshopify-captcha-")
os.chdir(RUN)

# La API tiene que ver el solver de navegador como NO disponible, se instale
# o no selenium en la maquina: asi los checks no dependen del entorno.
# None en sys.modules hace que 'from browser_captcha_solver import ...' falle
# de verdad (ImportError), que es lo que el API maneja. Con un modulo stub
# que solo revienta al LLAMAR, el import "funcionaba" y la API creia que
# tenia solver de navegador disponible.
sys.modules["browser_captcha_solver"] = None

os.environ["API_KEY"] = "testkey_CAPTCHA_0123456789abcdef"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "adminpass_captcha_test"
os.environ["SECRET_KEY"] = "secret_captcha_test_0123456789"
os.environ["PROXY_LIST"] = ""
os.environ["CAPTCHA_SOLVER_ENABLED"] = "1"
os.environ["CAPTCHA_BUILTIN_SOLVER"] = "1"
# Presupuesto chico para que el test sea rapido: el mecanismo es el mismo.
os.environ["CAPTCHA_BUDGET_SECONDS"] = "5"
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

SITE_KEY = "6LfLB8oZAAAAACdFNV7uq5znzqoNt2-VYujiN15d"


class FakeResponse:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code


class FakeSession:
    def __init__(self, text, counter):
        self.text = text
        self.counter = counter
        self.closed = False

    def get(self, url, **kw):
        self.counter.append(url)
        return FakeResponse(self.text)

    def close(self):
        self.closed = True


# ------------------------------------------------------------------- CA1
check("CA1 el presupuesto de captcha existe y es configurable",
      mod.CAPTCHA_BUDGET_SECONDS > 0 and "CAPTCHA_BUDGET_SECONDS" in SRC,
      mod.CAPTCHA_BUDGET_SECONDS)

# ------------------------------------------------------------------- CA2
mod._captcha_site_keys.clear()
mod.reset_captcha_state()
calls = []
mod.requests.Session = lambda: FakeSession(f'<html data-sitekey="{SITE_KEY}"></html>', calls)
mod._captcha_state()["deadline"] = 0  # presupuesto agotado
tok = mod.solve_captcha_auto("https://tienda-caducado.example", max_retries=3)
check("CA2 con el presupuesto agotado no se hace ni un request",
      tok is None and not calls, f"token={tok} requests={len(calls)}")

# ------------------------------------------------------------------- CA3
# orig_detect se captura ANTES de monkeypatchear: si se captura despues,
# "restaurar" es un no-op y CA5/CA6 miden el stub en vez del codigo real.
orig_detect = mod.detect_site_key_from_page
orig_solve = mod.solve_recaptcha_v2
mod.reset_captcha_state()
mod._captcha_site_keys.clear()
solve_calls = []
mod.detect_site_key_from_page = lambda url, timeout=10: {
    "success": True, "site_key": SITE_KEY, "captcha_type": "recaptcha"}


def fake_solve(site_key, page_url="", invisible=True, max_retries=5):
    solve_calls.append(max_retries)
    return {"success": True, "token": "TOKEN_FAKE_1234567890", "time_taken": 0.1}


mod.solve_recaptcha_v2 = fake_solve
t1 = mod.solve_captcha_auto("https://tienda.example", max_retries=2)
t2 = mod.solve_captcha_auto("https://tienda.example", max_retries=2)
check("CA3 el token se cachea: no se resuelve dos veces en el mismo check",
      t1 == "TOKEN_FAKE_1234567890" and t2 == t1 and len(solve_calls) == 1,
      f"t1={t1} t2={t2} solves={len(solve_calls)}")

# ------------------------------------------------------------------- CA4
check("CA4 MAX_CAPTCHA_RETRIES se propaga al solver interno",
      solve_calls and solve_calls[0] == 2, solve_calls)

# ------------------------------------------------------------------- CA5
# Se restauran los monkeypatches de CA3/CA4: si no, CA5 y CA6 estarian
# midiendo el stub y no el codigo real.
mod.detect_site_key_from_page = orig_detect
mod.solve_recaptcha_v2 = orig_solve
mod._captcha_site_keys.clear()
mod.reset_captcha_state()
detect_calls = []
mod.requests.Session = lambda: FakeSession(
    f'<html><body><div data-sitekey="{SITE_KEY}"></div></body></html>', detect_calls)
r1 = mod.detect_site_key_from_page("https://tienda-cache.example")
r2 = mod.detect_site_key_from_page("https://tienda-cache.example")
check("CA5 la site key se cachea por tienda",
      bool(r1.get("success")) and r1.get("site_key") == SITE_KEY
      and len(detect_calls) == 1,
      f"requests={len(detect_calls)} key={r1.get('site_key')}")

# ------------------------------------------------------------------- CA6
mod._captcha_site_keys.clear()
mod.requests.Session = lambda: FakeSession("<html><body>hola</body></html>", [])
r6 = mod.detect_site_key_from_page("https://tienda-sin-captcha.example")
check("CA6 sin solver de navegador no hay fallback a la key generica",
      r6.get("success") is False and "site_key" not in r6,
      r6)

# ------------------------------------------------------------------- CA12
# Con la red LENTA, el solver tiene que cortarse en el presupuesto y no
# hacer 3 rondas de deteccion (que es lo que hacia antes: 3 intentos x 3
# paths x timeout = ~90s por invocacion, x3 invocaciones por check).
import time as _time

mod._captcha_site_keys.clear()
mod.reset_captcha_state()
slow_calls = []


class SlowSession(FakeSession):
    def get(self, url, **kw):
        slow_calls.append(url)
        _time.sleep(2)
        return FakeResponse("<html><body>captcha</body></html>")


mod.requests.Session = lambda: SlowSession("<html/>", slow_calls)
t0 = _time.time()
tok12 = mod.solve_captcha_auto("https://tienda-lenta.example", max_retries=3)
elapsed12 = _time.time() - t0
check("CA12 con red lenta el solver se corta en el presupuesto",
      tok12 is None and elapsed12 < 12 and len(slow_calls) <= 4,
      f"token={tok12} t={elapsed12:.1f}s requests={len(slow_calls)}")
mod.requests.Session = lambda: FakeSession("<html/>", [])

# ------------------------------------------------------------------- CA7
client = mod.app.test_client()
h = client.get("/health").get_json()
check("CA7 /health reporta si el captcha es usable de verdad",
      "captcha_usable" in h and h["captcha_usable"] is True
      and h.get("captcha_budget_seconds", 0) > 0,
      h)

# ------------------------------------------------------------------- CA8
mod.reset_captcha_state()
mod._captcha_state()["deadline"] = 0
mod.reset_captcha_state()
check("CA8 cada check arranca con presupuesto nuevo",
      mod.captcha_budget_left() > 0, mod.captcha_budget_left())

# ------------------------------------------------------- CA9 / CA10 / CA11
# Se importa el solver de navegador de verdad (selenium esta en el
# requirements-captcha.txt); el driver es un fake, no se abre ningun Chrome.
try:
    spec_bs = importlib.util.spec_from_file_location("bsmod", BS)
    bs = importlib.util.module_from_spec(spec_bs)
    sys.modules["bsmod"] = bs
    spec_bs.loader.exec_module(bs)
    HAVE_BS = True
except Exception as e:
    HAVE_BS = False
    bs = None
    print(f"(selenium no disponible: {type(e).__name__})")


class FakeEl:
    def __init__(self, value=None):
        self._value = value

    def get_attribute(self, name):
        return self._value


class FakeDriver:
    def __init__(self, token=None):
        self.token = token
        self.page_source = "<html></html>"
        self.timeouts = []
        self.get_calls = []
        self.scripts = []

    def find_element(self, by, selector):
        if self.token and "g-recaptcha-response" in selector:
            return FakeEl(self.token)
        raise Exception("no encontrado")

    def execute_script(self, script, *a):
        self.scripts.append(script)
        if "grecaptcha.getResponse" in script:
            return self.token
        return None

    def set_page_load_timeout(self, t):
        self.timeouts.append(("page", t))

    def set_script_timeout(self, t):
        self.timeouts.append(("script", t))

    def get(self, url, timeout=None):
        self.get_calls.append((url, timeout))

    def get_cookies(self):
        return []


if HAVE_BS:
    solver = bs.BrowserCaptchaSolver(headless=True)
    solver.driver = FakeDriver(token="TOKEN_DEL_TEXTAREA_123456")
    tok9 = solver.get_captcha_token()
    check("CA9 el token se extrae del #g-recaptcha-response",
          tok9 == "TOKEN_DEL_TEXTAREA_123456", tok9)

    solver2 = bs.BrowserCaptchaSolver(headless=True)
    solver2.driver = FakeDriver(token=None)
    result10 = solver2.solve_with_browser("https://tienda.example", timeout=25)
    page_to = [t for k, t in solver2.driver.timeouts if k == "page"]
    check("CA10 el solver aplica el page load timeout y lo pasa al get",
          page_to == [25] and solver2.driver.get_calls
          and solver2.driver.get_calls[0][1] == 25,
          f"timeouts={solver2.driver.timeouts} get={solver2.driver.get_calls}")
else:
    check("CA9 el token se extrae del #g-recaptcha-response", False, "selenium ausente")
    check("CA10 el solver aplica el page load timeout y lo pasa al get", False, "selenium ausente")

import re as _re

bs_src = open(BS, encoding="utf-8").read()
# La descarga de Chromium solo puede aparecer DENTRO de la rama opt-in de
# CAPTCHA_AUTO_DRIVER (despues de ese if), nunca en el camino normal.
_auto_idx = bs_src.find('CAPTCHA_AUTO_DRIVER')
_cm_idx = bs_src.find("ChromeDriverManager(chrome_type")
check("CA13 el driver no se descarga en runtime salvo que se pida",
      "CHROMEDRIVER_PATH" in bs_src and _auto_idx != -1 and _cm_idx != -1
      and _auto_idx < _cm_idx,
      f"auto_idx={_auto_idx} cm_idx={_cm_idx}")

check("CA11 el solver de navegador se cierra en finally",
      bool(_re.search(r"finally:[\s\S]{0,600}browser_solver\.close\(\)", SRC)),
      "no hay close() dentro de un finally")

ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
