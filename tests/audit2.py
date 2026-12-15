"""Auditoria de secretos del kit. NO imprime valores: solo nombres y presencia.

Regla de la casa: nunca imprimas valores de secretos.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + extra) if extra else ""))


envs = []
for root, dirs, files in os.walk(KIT):
    for f in files:
        if f == ".env" or f.endswith(".session") or f == "bot_data.db":
            envs.append(os.path.join(root, f).replace(KIT, "<kit>"))
check("no hay .env / .session / bot_data.db reales en el kit", not envs, ", ".join(envs) or "0 archivos")

gi_path = os.path.join(KIT, ".gitignore")
gi = open(gi_path, encoding="utf-8").read() if os.path.exists(gi_path) else ""
need = [".env", "venv", "__pycache__", ".session", "bot_data.db", "*.pyc"]
missing = [n for n in need if n not in gi]
check(".gitignore cubre archivos sensibles", not missing, "faltan: " + ", ".join(missing) if missing else "todo ok")

bot_src = open(os.path.join(KIT, "bot", "telegram_bot_v2.py"), encoding="utf-8").read()
api_src = open(os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py"), encoding="utf-8").read()

tg_token = re.findall(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b", bot_src)
check("bot: sin BOT_TOKEN hardcodeado", not tg_token, f"{len(tg_token)} encontrados")

api_hash = re.findall(r"API_HASH\s*=\s*[\"'][0-9a-f]{32}[\"']", bot_src)
check("bot: sin API_HASH hardcodeado", not api_hash, f"{len(api_hash)} encontrados")

apikey_hard = re.findall(r"API_KEY\s*=\s*[\"'][A-Za-z0-9_-]{16,}[\"']", api_src)
check("api: sin API_KEY hardcodeada", not apikey_hard, f"{len(apikey_hard)} encontrados")

print("\n-- notas (no secretos) --")
print("api: CAPTCHA_SOLVER_ENABLED hardcodeado en False:", "CAPTCHA_SOLVER_ENABLED = False" in api_src)
print("api: verify=False:", api_src.count("verify=False"), "veces")
print("bot: API_URL default apunta a 127.0.0.1:",
      'API_URL = os.environ.get("API_URL", "http://127.0.0.1:5000/process")' in bot_src)


def presence(path, names):
    txt = open(path, encoding="utf-8").read()
    out = []
    for n in names:
        m = re.search(rf"^{re.escape(n)}\s*=\s*(.*)$", txt, re.M)
        if not m:
            out.append(f"{n}=AUSENTE_EN_EJEMPLO")
            continue
        v = m.group(1).strip()
        out.append(f"{n}={'SET' if v and not v.startswith(('TU_', 'COLECA', 'TU ', '<', '_')) else 'PLACEHOLDER'}")
    return out


print("\n-- bot/.env.example --")
for line in presence(os.path.join(KIT, "bot", ".env.example"),
                     ["BOT_TOKEN", "API_ID", "API_HASH", "ADMIN_ID", "API_URL", "API_KEY"]):
    print("  " + line)
print("-- api/.env.example --")
for line in presence(os.path.join(KIT, "api", ".env.example"),
                     ["API_KEY", "ADMIN_USERNAME", "ADMIN_PASSWORD", "SECRET_KEY", "PROXY_LIST", "FORCE_HTTPS"]):
    print("  " + line)

ok = sum(1 for _, c in res if c)
print(f"\n{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
