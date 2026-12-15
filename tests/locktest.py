"""Stress de concurrencia: N threads escribiendo el mismo JSON a la vez.

Con la version vieja (open('w') sin lock) esto producia JSON truncado:
el lector veia archivos a medias y load_json devolvia {} -> se perdian
sites, proxies y stats. Medido: 15 corrupciones con 12 threads x 40 rondas.
"""
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
sys.path.insert(0, HERE)
import _bootstrap  # noqa: F401  -- deps hermeticas (vendor del kit) + stub de selenium
RUN = tempfile.mkdtemp(prefix="autoshopify-locktest-")
os.chdir(RUN)

os.environ.setdefault("API_KEY", "testkey_LOCKTEST_0123456789abcdef")
os.environ.setdefault("ADMIN_PASSWORD", "adminpass_locktest")
os.environ.setdefault("SECRET_KEY", "secret_locktest_0123456789")
for k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT"):
    os.environ.pop(k, None)

spec = importlib.util.spec_from_file_location("apimod", API)
mod = importlib.util.module_from_spec(spec)
sys.modules["apimod"] = mod
spec.loader.exec_module(mod)

TARGET = os.path.join(RUN, "stress.json")
THREADS = 12
ROUNDS = 40
errors = []
writes = [0]
stop = threading.Event()


def writer(n):
    for i in range(ROUNDS):
        payload = {"thread": n, "round": i, "data": ["x" * 500 for _ in range(20)]}
        try:
            mod.save_json(TARGET, payload)
            writes[0] += 1
        except Exception as e:
            errors.append(f"writer {n}: {e}")


def reader():
    """Lector concurrente: nunca debe ver un JSON invalido ni truncado."""
    while not stop.is_set():
        try:
            with open(TARGET, "r") as f:
                raw = f.read()
            if raw:
                json.loads(raw)
        except FileNotFoundError:
            pass
        except Exception as e:
            errors.append(f"reader: {type(e).__name__}: {e}")
        time.sleep(0.001)


mod.save_json(TARGET, {"init": True})
rt = threading.Thread(target=reader, daemon=True)
rt.start()
ts = [threading.Thread(target=writer, args=(n,)) for n in range(THREADS)]
for t in ts:
    t.start()
for t in ts:
    t.join()
stop.set()
rt.join(timeout=2)

with open(TARGET) as f:
    final = json.load(f)

leftover = [f for f in os.listdir(RUN) if f.endswith(".tmp")]
print(f"escrituras: {writes[0]} | threads: {THREADS} | rondas: {ROUNDS}")
print(f"errores de corrupcion: {len(errors)}")
for e in errors[:5]:
    print("  " + e)
print(f"archivos .tmp sin limpiar: {len(leftover)}")
ok = not errors and not leftover and final.get("thread") is not None
print("PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
