"""Tests del veredicto: la API NO puede reportar "Decline" por un fallo tecnico.

Este es el bug mas caro del producto: el status por defecto era "Decline" y
nadie lo cambiaba, asi que TODO fallo tecnico (store muerto, red caida,
captcha, timeout, tokenizacion, receipt que quedo procesando) se reportaba
como "tu tarjeta fue rechazada".

  VT1  fallo tecnico en step1 -> status "Error"
  VT2  store sin productos -> status "Error"
  VT3  FailedReceipt -> status "Decline" (el UNICO caso legitimo)
  VT4  receipt que quedo PROCESSING -> "Error" + aviso anti doble cobro
  VT5  ProcessedReceipt -> "Approved"
  VT6  "Invalid CC Format" -> "Error" (es input, no rechazo)
  VT7  el bot NO categoriza un Error como "declined"
  VT8  los polls tienen margen real (no 3 intentos de 1 s)
  VT9  el mensaje de PROCESSING dice que no repitas el check
  VT10 el reporte del mass muestra los errores aparte
"""
import importlib.util
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

# La DB del bot va a un temporal: nunca al lado del script.
RUN = use_temp_db("autoshopify-verdict-")

os.environ["API_KEY"] = "testkey_VERDICT_0123456789abcdef"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "adminpass_verdict_test"
os.environ["SECRET_KEY"] = "secret_verdict_test_0123456789"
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

CARD = "4111111111111111|12|30|123"


class FakeSession:
    def __init__(self):
        self.cookies = {}

    def get(self, *a, **k):
        raise RuntimeError("sin red en los tests")

    def post(self, *a, **k):
        raise RuntimeError("sin red en los tests")

    def close(self):
        pass


def stub_steps(receipt_response=None, success=False, receipt_id="gid://shopify/receipt/1"):
    """Deja el check listo para llegar al veredicto sin tocar la red."""
    mod.create_session = lambda *a, **k: FakeSession()
    mod.auto_detect_cheapest_product = lambda session, shop_url, min_price=None, max_price=None: (
        "pid", "vid", "10.00", "Producto")
    mod.step1_add_to_cart = lambda *a, **k: ("tok", "sess", None, "stable", "pmid")
    mod.step2_tokenize_card = lambda *a, **k: "card_session_id"
    mod.step3_proposal = lambda *a, **k: ("queue", "handle", "merch", "25.00", [],
                                             False, "USD", None)
    mod.step4_submit_completion = lambda *a, **k: (receipt_id, "SUBMIT_SUCCESS", None, {})
    mod.step5_poll_receipt = lambda *a, **k: (success, receipt_response, None)


RECEIPT_FAILED = {"data": {"receipt": {"__typename": "FailedReceipt",
                                   "processingError": {"code": "DECLINED"}}}}
RECEIPT_PROCESSING = {"data": {"receipt": {"__typename": "ProcessingReceipt"}}}
RECEIPT_OK = {"data": {"receipt": {"__typename": "ProcessedReceipt"}}}

# ------------------------------------------------------------------- VT1
stub_steps()
mod.step1_add_to_cart = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("store caido"))
r1 = mod.process_checkout(CARD, "tienda.example", None)
check("VT1 un fallo tecnico NO se reporta como Decline",
      r1.get("status") == "Error" and r1.get("status") != "Decline",
      r1.get("status"))

# ------------------------------------------------------------------- VT2
stub_steps()
mod.auto_detect_cheapest_product = lambda *a, **k: (None, None, None, None)
r2 = mod.process_checkout(CARD, "tienda.example", None)
check("VT2 un store sin productos NO se reporta como Decline",
      r2.get("status") == "Error" and r2.get("status") != "Decline",
      r2.get("status"))

# ------------------------------------------------------------------- VT3
stub_steps(RECEIPT_FAILED, success=False)
r3 = mod.process_checkout(CARD, "tienda.example", None)
check("VT3 un FailedReceipt SI se reporta como Decline",
      r3.get("status") == "Decline",
      r3.get("status"))

# ------------------------------------------------------------------- VT4
stub_steps(RECEIPT_PROCESSING, success=False)
r4 = mod.process_checkout(CARD, "tienda.example", None)
check("VT4 un receipt que quedo procesando NO es Decline (anti doble cobro)",
      r4.get("status") == "Error" and "PROCESANDO" in str(r4.get("response", "")).upper()
      and "no repitas" in str(r4.get("response", "")).lower(),
      f'{r4.get("status")} / {r4.get("response")}')

# ------------------------------------------------------------------- VT5
stub_steps(RECEIPT_OK, success=True)
r5 = mod.process_checkout(CARD, "tienda.example", None)
check("VT5 un ProcessedReceipt se reporta como Approved",
      r5.get("status") == "Approved", r5.get("status"))

# ------------------------------------------------------------------- VT6
stub_steps()
r6 = mod.process_checkout("4111111111111111", "tienda.example", None)
check("VT6 un formato de tarjeta invalido NO es Decline",
      r6.get("status") == "Error" and r6.get("status") != "Decline",
      f'{r6.get("status")} / {r6.get("response")}')

# ------------------------------------------------------------------- VT7
sys.path.insert(0, os.path.join(HERE, "stubs"))
os.environ.setdefault("BOT_TOKEN", "123456:STUB-TOKEN-NO-REAL")
os.environ.setdefault("API_ID", "12345")
os.environ.setdefault("API_HASH", "0123456789abcdef0123456789abcdef")
os.environ.setdefault("ADMIN_ID", "123456789")
spec_b = importlib.util.spec_from_file_location("telegram_bot_v2", BOT)
botmod = importlib.util.module_from_spec(spec_b)
sys.modules["telegram_bot_v2"] = botmod
spec_b.loader.exec_module(botmod)
assert_kit_clean()
cat = botmod.categorize_result("Error", "No se pudo determinar el resultado", "$0.00")
cat_ok = botmod.categorize_result("Approved", "Charged Successfully", "$25.00")
cat_dec = botmod.categorize_result("Decline", "DECLINED", "$0.00")
check("VT7 el bot NO categoriza un Error como declined",
      cat == "error" and cat_ok == "charged" and cat_dec == "declined",
      f'error={cat} charged={cat_ok} declined={cat_dec}')

# ------------------------------------------------------------------- VT8
check("VT8 los polls tienen margen real",
      mod.POLL_RECEIPT_MAX_ATTEMPTS >= 5 and mod.MAX_WAIT_SECONDS >= 1.5
      and mod.POLL_PROPOSAL_MAX_ATTEMPTS >= 3,
      str(mod.POLL_RECEIPT_MAX_ATTEMPTS) + " / " + str(mod.MAX_WAIT_SECONDS) + "s / " + str(mod.POLL_PROPOSAL_MAX_ATTEMPTS))

# ------------------------------------------------------------------- VT9
msg = mod._verdict_error_message("PROCESSING_TIMEOUT")
check("VT9 el mensaje de PROCESSING avisa que no repitas el check",
      "no repitas" in msg.lower() and "procesando" in msg.lower(), msg)

# ------------------------------------------------------------------- VT10
bot_src = open(BOT, encoding="utf-8").read()
check("VT10 el reporte del mass muestra los errores aparte",
      "no se pudo probar" in bot_src and '"errors": 0' in bot_src
      and 'c["errors"] += 1' in bot_src,
      "falta el contador de errores")

# ------------------------------------------------------------------- VT11
client = mod.app.test_client()
k_inv = client.post("/process", json={"cc": CARD, "site": "tienda.example"},
                     headers={"X-API-Key": "clave_mala"})
k_miss = client.post("/process", json={"site": "tienda.example"},
                      headers={"X-API-Key": os.environ["API_KEY"]})
check("VT11 un error de cliente NO se reporta como Decline",
      k_inv.get_json().get("status") == "Error"
      and k_miss.get_json().get("status") == "Error",
      f'{k_inv.get_json().get("status")} / {k_miss.get_json().get("status")}')

# ------------------------------------------------------------------- VT12
# El cuerpo NO cambia (el bot detecta "Invalid Key" por el body), solo el
# status: la regresion de A6/A9 (key por header) sigue valiendo.
check("VT12 el body de Invalid Key no cambio (el bot lo detecta por ahi)",
      b"Invalid Key" in k_inv.data, k_inv.data[:60])

ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)