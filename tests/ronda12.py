"""Tests de la ronda 12.

  R12-01 (A25) una tarjeta directa REINTENTA por site muerta, igual que .sh
  R12-02 (A25) una tarjeta directa cobrada fuera de rango NO se reproba y avisa
"""
import asyncio
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

RUN = use_temp_db("autoshopify-ronda12-")
os.environ["BOT_TOKEN"] = "123456:STUB-TOKEN-NO-REAL"
os.environ["API_ID"] = "12345"
os.environ["API_HASH"] = "0123456789abcdef0123456789abcdef"
os.environ["ADMIN_ID"] = "123456789"
os.environ["API_KEY"] = "testkey_RONDA12_0123456789abcdef"
os.environ["API_URL"] = "http://127.0.0.1:5055/process"
os.environ["PROXY_LIST"] = ""
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + str(extra)) if extra else ""))


spec = importlib.util.spec_from_file_location("telegram_bot_v2_r12", BOT)
botmod = importlib.util.module_from_spec(spec)
sys.modules["telegram_bot_v2_r12"] = botmod
spec.loader.exec_module(botmod)

CARD = "4111111111111111|12|30|123"
CHAT = 515151


class FakeMsg:
    def __init__(self, text, chat_id=CHAT):
        self.text = text
        self.chat = type("C", (), {"id": chat_id})()
        self.from_user = type("U", (), {"id": chat_id})()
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


async def _directa(result, rango):
    calls = []

    async def fake(cc, site, min_price=None, max_price=None, user_id=None):
        calls.append(site)
        return dict(result)

    botmod.check_card = fake
    botmod.lookup_bin = lambda bin6: None
    botmod.user_ranges.pop(CHAT, None)
    if rango:
        botmod.user_ranges[CHAT] = rango
        key = f"{rango[0]:g}-{rango[1]:g}"
        botmod._site_buckets[key] = {"building": False,
                                     "sites": ["https://a.example", "https://b.example",
                                               "https://c.example", "https://d.example",
                                               "https://e.example", "https://f.example"]}
    msg = FakeMsg(CARD)
    await botmod.handle_direct_cards(None, msg)
    return calls, msg


calls, msg = asyncio.run(_directa({"status": "Error", "amount": "$0.00",
                                   "response": "No products found"}, None))
check("R12-01 (A25) una tarjeta directa reintenta por site muerta, igual que .sh",
      len(calls) >= 2, f"{len(calls)} check(s)")

calls, msg = asyncio.run(_directa({"status": "Approved", "amount": "$25.00",
                                   "product_price": "25.00",
                                   "response": "Charged Successfully"}, (1, 10)))
texto = " ".join(msg.edits + msg.replies)
check("R12-02 (A25) directa cobrada fuera de rango: no se reproba y se avisa",
      len(calls) == 1 and "fuera del rango" in texto,
      f"{len(calls)} check(s)")


# ----------------------------------------------------------- A7 / A9 (panel)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
os.environ["API_KEY"] = "testkey_RONDA12_0123456789abcdef"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "adminpass_ronda12_test"
os.environ["SECRET_KEY"] = "secret_ronda12_test_0123456789"
os.chdir(RUN)
spec_a = importlib.util.spec_from_file_location("apimod12", API)
apimod = importlib.util.module_from_spec(spec_a)
sys.modules["apimod12"] = apimod
spec_a.loader.exec_module(apimod)
cl = apimod.app.test_client()
with cl.session_transaction() as _s:
    _s["is_admin"] = True
    _s["username"] = "admin"


def _post(path, body):
    return cl.post(path, json=body)


r = _post("/admin/proxies", {"proxy": "basura"})
r2 = _post("/admin/proxies", {"proxy": "1.2.3.4:99999"})
r3 = _post("/admin/proxies", {"proxy": 12345})
check("R12-03 (A7) add_proxy rechaza proxies basura",
      r.status_code == 400 and r2.status_code == 400 and r3.status_code == 400,
      f"{r.status_code}/{r2.status_code}/{r3.status_code}")

good = ["1.2.3.4:8080", "proxy.example.com:8000:user:secretpw",
        "http://user:secretpw@5.6.7.8:3128"]
codes = [_post("/admin/proxies", {"proxy": g}).status_code for g in good]
check("R12-04 (A7) add_proxy acepta los formatos validos",
      codes == [200, 200, 200], str(codes))

r = _post("/admin/sites", {"url": "javascript:alert(1)"})
r2 = _post("/admin/sites", {"url": "https://user:pw@tienda.example"})
r3 = _post("/admin/sites", {"url": "https://tienda.example", "price": "abc"})
r4 = _post("/admin/sites", {"url": "no es url"})
check("R12-05 (A7) add_site rechaza URL/price invalidos",
      all(x.status_code == 400 for x in (r, r2, r3, r4)),
      f"{r.status_code}/{r2.status_code}/{r3.status_code}/{r4.status_code}")
r = _post("/admin/sites", {"url": " https://tienda-ok.example ", "price": "5"})
guardado = [x for x in apimod.sites_data["sites"] if x["url"] == "https://tienda-ok.example"]
check("R12-06 (A7) add_site acepta una URL valida y normaliza el precio",
      r.status_code == 200 and guardado and guardado[0]["price"] == "5.00",
      f"{r.status_code}")

r = _post("/admin/users", {"username": "a b", "password": "password123"})
r2 = _post("/admin/users", {"username": "juan", "password": "corta"})
r3 = _post("/admin/users", {"username": "x" * 40, "password": "password123"})
r4 = _post("/admin/users", {"username": "juan_ok", "password": "password123"})
check("R12-07 (A7) add_user valida username y password",
      (r.status_code, r2.status_code, r3.status_code, r4.status_code) == (400, 400, 400, 200),
      f"{r.status_code}/{r2.status_code}/{r3.status_code}/{r4.status_code}")

lista = cl.get("/admin/proxies").get_json()["proxies"]
texto = " ".join(lista)
check("R12-08 (A9) GET /admin/proxies no devuelve user:pass en claro",
      "secretpw" not in texto and len(lista) == 3, texto)

mask = [p for p in lista if "5.6.7.8" in p][0]
r = cl.delete("/admin/proxies", json={"proxy": mask})
quedan = apimod.proxies_data["proxies"]
check("R12-09 (A9) se puede borrar un proxy con el valor enmascarado",
      r.status_code == 200 and len(quedan) == 2
      and "http://user:secretpw@5.6.7.8:3128" not in quedan, str(len(quedan)))

import re as _re
_dash = open(os.path.join(KIT, "api", "templates", "user_dashboard.html"), encoding="utf-8").read()
check("R12-10 (A15) user_dashboard define escapeHtml y escapa &, <, >, comillas",
      "function escapeHtml(" in _dash
      and all(s in _dash for s in ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;")))
_raw = _re.findall(r"\$\{(?:data|item|site)\.(?:status|response|amount|site|shop|card|time|url|captcha_token)[^}]*\}", _dash)
_raw = [x for x in _raw if "escapeHtml" not in x and "===" not in x]
check("R12-11 (A15) ningun dato de la API/localStorage entra crudo a innerHTML",
      not _raw, _raw)

_adm = open(os.path.join(KIT, "api", "templates", "admin_full.html"), encoding="utf-8").read()
check("R12-12 (A10/A16) admin_enhancements.js ya no existe (era codigo muerto y desactualizado)",
      not os.path.exists(os.path.join(KIT, "api", "templates", "admin_enhancements.js")))
check("R12-13 (A11) loadUsers lee /admin/users y no hay usuarios falsos",
      "fetch('/admin/users')" in _adm and "Mock users" not in _adm
      and '<td class="px-4 py-3">databasemanaging</td>' not in _adm
      and "async function deleteUser(" in _adm)
check("R12-14 (A10) startBulkCheck/stopBulkCheck existen, serial, con header X-API-Key",
      "async function startBulkCheck(" in _adm and "function stopBulkCheck(" in _adm
      and "async function startMassCheck(" in _adm)

# El script inline entero era un SyntaxError (await dentro de un function no
# async): ningun JS del panel corria. Se valida con node si esta disponible.
import shutil as _sh, subprocess as _sp, tempfile as _tf
_node = _sh.which("node")
if _node:
    _js = "\n".join(_re.findall(r"(?s)<script>(.*?)</script>", _adm)).replace("{{ api_key }}", "K")
    with _tf.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as _f:
        _f.write(_js)
    _r = _sp.run([_node, "--check", _f.name], capture_output=True, text=True, timeout=30)
    os.unlink(_f.name)
    check("R12-15 (A10) el JS inline de admin_full.html parsea (node --check)",
          _r.returncode == 0, _r.stderr[-200:])
else:
    check("R12-15 (A10) el JS inline parsea (sin node: se omite, cuenta como OK)", True)

_tpl = os.path.join(KIT, "api", "templates")
check("R12-16 (A12) las plantillas huerfanas ya no existen",
      not any(os.path.exists(os.path.join(_tpl, n)) for n in (
          "admin_full_backup.html", "admin_sites.html", "admin_dashboard.html",
          "admin_bulk_operations.html", "admin_advanced_settings.html")))
_rb = cl.get("/admin/bulk")
_ra = cl.get("/admin/advanced")
check("R12-17 (A13) /admin/bulk y /admin/advanced redirigen a la seccion del panel",
      _rb.status_code == 302 and _rb.headers["Location"].endswith("/admin/dashboard#bulk")
      and _ra.status_code == 302 and _ra.headers["Location"].endswith("/admin/dashboard#advanced"),
      f"{_rb.status_code} {_rb.headers.get('Location')} / {_ra.status_code} {_ra.headers.get('Location')}")

apimod.add_log("INFO", "Checkout completed", {"status": "Approved"})
apimod.add_log("INFO", "Checkout completed", {"status": "Error"})
_st = cl.get("/admin/stats").get_json()
check("R12-18 (A14) /admin/stats devuelve uptime real (no la constante 99.9%)",
      _st["uptime"] != "99.9%" and _st["uptime_seconds"] >= 0 and _st["started_at"].endswith("Z"),
      _st.get("uptime"))
check("R12-19 (A14) /admin/stats trae la serie de 24 horas con los checks reales",
      len(_st["hourly"]) == 24 and len(_st["hourly_labels"]) == 24
      and _st["hourly"][23] >= 2 and _st["errors"] >= 1 and _st["approved"] >= 1,
      _st["hourly"][-3:])
_adm = open(os.path.join(KIT, "api", "templates", "admin_full.html"), encoding="utf-8").read()
check("R12-20 (A14) el panel ya no trae datos demo de Chart.js ni el uptime fijo",
      "[12, 19, 3, 5, 2, 3]" not in _adm and "[30, 50, 20]" not in _adm
      and "[65, 59, 80, 81, 56, 55, 40]" not in _adm and "[300, 50, 100]" not in _adm
      and 'id="uptime">99.9%' not in _adm and "applyStatsToCharts" in _adm)

assert_kit_clean()
ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
