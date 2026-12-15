"""Tests de la ronda 15.

  Esta ronda NO arregla un bug del producto: cierra la RONDA DE VERIFICACION
  final del kit (lo que faltaba de las rondas 12-14 era chequear que la
  documentacion no quedara vieja respecto del codigo).

  R15-01 el kit no arrastra estado JSON de runtime de la API
  R15-02 el chequeo de "kit limpio" DETECTA el estado JSON de runtime
  R15-03 el README dice la cantidad real de lineas de la API
  R15-04 el README dice la cantidad real de templates del panel
  R15-05 las anclas del REVIEW-API.md apuntan al codigo real
  R15-06 el REVIEW-API.md dice la cantidad real de rutas
  R15-07 el doc de memoria dice la cantidad real de lineas de la API
  R15-08 render.yaml y la guia de deploy coinciden en workers/threads
  R15-09 la API tiene los locks que el REVIEW-API.md dice que tiene
  R15-10 /process acepta POST (no solo GET)
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
sys.path.insert(0, HERE)
import _bootstrap  # noqa: F401
from _bootstrap import find_stray

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " + name if cond else "FAIL " + name)
          + ((" -> " + str(extra)) if extra else ""))


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


api_src = read(API)
api_lines = api_src.splitlines()
real_api_lines = len(api_lines)
readme = read(os.path.join(KIT, "README.md"))
review = read(os.path.join(KIT, "api", "REVIEW-API.md"))
mem = read(os.path.join(KIT, "docs", "HANDOFF-SESION-SIGUIENTE.md"))
render_yaml = read(os.path.join(KIT, "api", "render.yaml"))
render_md = read(os.path.join(KIT, "api", "RENDER.md"))
templates = sorted(os.listdir(os.path.join(KIT, "api", "templates")))
real_templates = len(templates)

# ---------------------------------------------------------------- R15-01
stray = find_stray()
check("R15-01 el kit no arrastra estado JSON de runtime de la API",
      not stray, ", ".join(stray) or "0 archivos")

# ---------------------------------------------------------------- R15-02
# El detector tiene que ENCONTRAR esos archivos cuando aparecen (si no
# encuentra, el chequeo de arriba es vacio y no protege nada).
_tmp = os.path.join(KIT, "tests", "_r15_tmp_dir")
os.makedirs(_tmp, exist_ok=True)
for _f in ("stats.json", "sites.json", "proxies.json", "users.json"):
    with open(os.path.join(_tmp, _f), "w", encoding="utf-8") as fh:
        fh.write("{}")
_found = find_stray()
for _f in ("stats.json", "sites.json", "proxies.json", "users.json"):
    os.remove(os.path.join(_tmp, _f))
os.rmdir(_tmp)
check("R15-02 el chequeo de kit limpio DETECTA el estado JSON de runtime",
      len(_found) >= 4 and all(any(f in x for x in _found)
                               for f in ("stats.json", "sites.json",
                                         "proxies.json", "users.json")),
      str(_found))

# ---------------------------------------------------------------- R15-03
_m = re.search(r"LA API \((\d+) l[ií]neas", readme)
check("R15-03 el README dice la cantidad real de lineas de la API",
      bool(_m) and int(_m.group(1)) == real_api_lines,
      "README dice " + (_m.group(1) if _m else "?")
      + ", el codigo tiene %d" % real_api_lines)

# ---------------------------------------------------------------- R15-04
_m = re.search(r"templates/\s*<- (\d+) templates", readme)
check("R15-04 el README dice la cantidad real de templates del panel",
      bool(_m) and int(_m.group(1)) == real_templates,
      "README dice " + (_m.group(1) if _m else "?")
      + ", hay %d" % real_templates)

# ---------------------------------------------------------------- R15-05
# Cada ancla de la tabla del §0 del REVIEW tiene que seguir apuntando a la
# linea que dice: se verifica buscando el simbolo en esa linea exacta.
ANCHORS = [
    ("CAPTCHA_SOLVER_ENABLED = os.environ.get", 535),
    ("HTTP_TIMEOUT_SHORT = int(os.environ.get", 1183),
    ("VERIFY_SSL = os.environ.get", 54),
    ("_IO_LOCK = threading.Lock", 352),
    ("_STATE_LOCK = threading.RLock", 353),
    ("def save_json", 356),
    ("os.replace(tmp, filename)", 366),
    ("@app.route('/process'", 3603),
    ("key_header = request.headers.get('X-API-Key')", 3622),
    ("_LOGIN_MAX_ATTEMPTS = int(os.environ.get", 203),
    ("@app.route('/admin/system/restart'", 4881),
    ("@app.route('/admin/backup/download'", 4919),
    ("@app.route('/admin/backup/upload'", 4934),
    ("def _load_secret", 70),
    ("STATE_DIR = os.environ.get", 183),
    ("@app.route('/health'", 3997),
    ("@app.route('/admin/login'", 4019),
]
_bad = []
for _sym, _ln in ANCHORS:
    if not (1 <= _ln <= real_api_lines) or _sym not in api_lines[_ln - 1]:
        _bad.append("%s@%d" % (_sym, _ln))
check("R15-05 las anclas del REVIEW-API.md apuntan al codigo real",
      not _bad, ", ".join(_bad) or "%d anclas ok" % len(ANCHORS))

# ---------------------------------------------------------------- R15-06
real_routes = len(re.findall(r"@app\.route\(", api_src))
_m = re.search(r"\*\*(\d+) rutas Flask\*\*", review)
check("R15-06 el REVIEW-API.md dice la cantidad real de rutas",
      bool(_m) and int(_m.group(1)) == real_routes,
      "REVIEW dice " + (_m.group(1) if _m else "?")
      + ", el codigo tiene %d" % real_routes)

# ---------------------------------------------------------------- R15-07
_m = re.search(r"el codigo tiene (\d+) lineas", mem)
check("R15-07 el doc de memoria dice la cantidad real de lineas de la API",
      bool(_m) and int(_m.group(1)) == real_api_lines,
      "mem dice " + (_m.group(1) if _m else "?")
      + ", el codigo tiene %d" % real_api_lines)

# ---------------------------------------------------------------- R15-08
_ty = re.search(r"--workers (\d+) --threads (\d+)", render_yaml)
_md = re.search(r"--workers (\d+) --threads (\d+)", render_md)
check("R15-08 render.yaml y la guia de deploy coinciden en workers/threads",
      bool(_ty) and bool(_md) and _ty.groups() == _md.groups(),
      "yaml=" + str(_ty.groups() if _ty else None)
      + " md=" + str(_md.groups() if _md else None))

# ---------------------------------------------------------------- R15-09
check("R15-09 la API tiene los locks que el REVIEW-API.md dice que tiene",
      "_IO_LOCK = threading.Lock()" in api_src
      and "_STATE_LOCK = threading.RLock()" in api_src
      and "**Con locks**" in review)

# ---------------------------------------------------------------- R15-10
_m = re.search(r"@app\.route\('/process', methods=\[([^\]]*)\]", api_src)
check("R15-10 /process acepta POST (no solo GET)",
      bool(_m) and "POST" in _m.group(1), _m.group(1) if _m else "no encontrado")

ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
