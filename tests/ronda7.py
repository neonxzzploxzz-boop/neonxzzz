"""Tests de la ronda 7: el veredicto no miente en ninguna capa.

Lo que se fijo en esta ronda (todo con test aca; este archivo NO se borra):

- La API devolvia "Decline" cuando el submit fallaba (red, Shopify, captcha):
  un fallo TECNICO se reportaba como "tu tarjeta fue rechazada". Era el
  hueco que la ronda 6 no habia cerrado (la ronda 6 arreglo el default,
  pero esta rama igual seteaba "Decline").
- El bot contaba como "Declined" las tarjetas que nunca se probaron y el
  reporte final del mass check tiraba el contador de errores.
- /scan mataba las tiendas por un timeout o un 429 (fallo tecnico).
- La API key estaba hardcodeada en los templates del panel: credencial
  publica (el portal de usuario la servia a cualquiera que se registrara).
- El panel del admin metia en innerHTML los datos sin escapar: XSS
  almacenado que se ejecutaba solo (refresco automatico cada 3 s).

  R7-1  un submit sin receipt_id NO es "Decline"
  R7-2  el error de red al cobrar avisa que no repitas el check
  R7-3  un FailedReceipt SI sigue siendo "Decline"
  R7-4  step3 no revienta con UnboundLocalError en la rama de captcha
  R7-5  el poll de delivery reintenta ante un error de red
  R7-6  las delivery_expectations no se duplican entre intentos
  R7-7  el poll parcial (sin queueToken) conserva handle y total
  R7-8  sin session token el checkout falla con un mensaje claro
  R7-9  /admin/stats devuelve el tercer estado (errors)
  R7-10 las credenciales del proxy no van a los logs
  R7-11 el verificador de sitios rechaza las IPs internas (anti-SSRF)
  R7-12 existe el endpoint del portal y no expone la key
  R7-13 lo no probado cuenta como error, no como declined
  R7-14 el reporte final del mass muestra los errores
  R7-15 una tarjeta vencida NO es una tarjeta viva
  R7-16 la categoria OTP vuelve a ser alcanzable
  R7-17 /scan no mata tiendas por un fallo tecnico
  R7-18 solo se mata una tienda cuando la respuesta lo dice
  R7-19 el cupo se devuelve cuando el check no se pudo hacer
  R7-20 la DB del bot se ancla al script (no al CWD)
  R7-21 no se cae a una tienda ya muerta
  R7-22 no queda ninguna API key en los templates
  R7-23 el panel escapa lo que mete en innerHTML
  R7-24 el mass check del panel es serial
"""
import importlib.util
import io
import json
import logging
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")
TPL = os.path.join(KIT, "api", "templates")
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

RUN = use_temp_db("autoshopify-ronda7-")

os.environ["API_KEY"] = "testkey_RONDA7_0123456789abcdef"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "adminpass_ronda7_test"
os.environ["SECRET_KEY"] = "secret_ronda7_test_0123456789"
os.environ["PROXY_LIST"] = ""
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + str(extra)) if extra else ""))


spec = importlib.util.spec_from_file_location("apimod7", API)
mod = importlib.util.module_from_spec(spec)
sys.modules["apimod7"] = mod
spec.loader.exec_module(mod)

# Las funciones reales, ANTES de que los tests las stubbeen: para probar los
# pasos sueltos (step1, step3) hay que llamar a las de verdad.
REAL_STEP1 = mod.step1_add_to_cart
REAL_STEP3 = mod.step3_proposal

CARD = "4111111111111111|12|30|123"


class FakeSession:
    def __init__(self, cookies=None):
        self.cookies = cookies if cookies is not None else {}

    def get(self, *a, **k):
        raise RuntimeError("sin red en los tests")

    def post(self, *a, **k):
        raise RuntimeError("sin red en los tests")

    def close(self):
        pass


def stub_steps(receipt_response=None, success=False, receipt_id="gid://shopify/receipt/1",
               submit_result=None):
    """Deja el check listo para llegar al veredicto sin tocar la red."""
    mod.create_session = lambda *a, **k: FakeSession()
    mod.auto_detect_cheapest_product = lambda session, shop_url, min_price=None, max_price=None: (
        "pid", "vid", "10.00", "Producto")
    mod.step1_add_to_cart = lambda *a, **k: ("tok", "sess", None, "stable", "pmid")
    mod.step2_tokenize_card = lambda *a, **k: "card_session_id"
    mod.step3_proposal = lambda *a, **k: ("queue", "handle", "merch", "25.00", [],
                                          False, "USD", None)
    mod.step4_submit_completion = lambda *a, **k: (
        submit_result if submit_result is not None
        else (receipt_id, "SUBMIT_SUCCESS", None, {}))
    mod.step5_poll_receipt = lambda *a, **k: (success, receipt_response, None)


RECEIPT_FAILED = {"data": {"receipt": {"__typename": "FailedReceipt",
                                       "processingError": {"code": "DECLINED"}}}}
RECEIPT_PROCESSING = {"data": {"receipt": {"__typename": "ProcessingReceipt"}}}
RECEIPT_OK = {"data": {"receipt": {"__typename": "ProcessedReceipt"}}}

# ------------------------------------------------------------------- R7-1
stub_steps(submit_result=(None, "HTTP_ERROR", "timeout al enviar"))
r1 = mod.process_checkout(CARD, "tienda.example", None)
check("R7-1 un submit sin receipt_id NO se reporta como Decline",
      r1.get("status") == "Error" and r1.get("status") != "Decline",
      f'{r1.get("status")} / {r1.get("response")}')

# ------------------------------------------------------------------- R7-2
msg = mod._verdict_error_message("HTTP_ERROR", "timeout al enviar")
check("R7-2 el fallo de red al cobrar avisa que no repitas el check",
      "no repitas" in msg.lower() and "no es un rechazo" in msg.lower(), msg)

# ------------------------------------------------------------------- R7-3
stub_steps(RECEIPT_FAILED, success=False)
r3 = mod.process_checkout(CARD, "tienda.example", None)
check("R7-3 un FailedReceipt SI se reporta como Decline",
      r3.get("status") == "Decline", r3.get("status"))

# ------------------------------------------------------------------- R7-4
class _CapSession:
    def __init__(self):
        self.cookies = {}

    def post(self, url, **kwargs):
        class R:
            status_code = 200
            text = ""

            def json(self):
                return {"data": {"session": {"negotiate": {"result": {
                    "__typename": "NegotiationResultAvailable",
                    "queueToken": "q",
                    "sellerProposal": {
                        "delivery": {"__typename": "FilledDeliveryTerms",
                                     "deliveryLines": [{"availableDeliveryStrategies": [
                                         {"handle": "h", "amount": {"__typename": "MoneyValueConstraint",
                                                                   "value": {"amount": "9.99"}}}]}]},
                        "deliveryExpectations": {"__typename": "FilledDeliveryExpectationTerms",
                                                 "deliveryExpectations": [{"signedHandle": "sh"}]},
                        "checkoutTotal": {"__typename": "MoneyValueConstraint",
                                          "value": {"amount": "9.99", "currencyCode": "USD"}}}}}}},
                    "errors": ["recaptcha error"]}
        return R()


class _CapCookies(dict):
    def set(self, k, v):
        self[k] = v


_logged = []


class _Handler(logging.Handler):
    def emit(self, record):
        _logged.append(record.getMessage())


mod.CAPTCHA_SOLVER_ENABLED = True
mod.solve_captcha_auto = lambda *a, **k: "TOKEN_FAKE_0123456789ABCDEF"
mod.logger.addHandler(_Handler())
mod.logger.setLevel(logging.DEBUG)
_cap_sess = _CapSession()
_cap_sess.cookies = _CapCookies()
try:
    _out = mod.step3_proposal(_cap_sess, "tok", "sess", "cardsess",
                              "https://tienda.example", "vid",
                              merchandise_stable_id="stable")
    _r4_exc = None
except Exception as e:  # pragma: no cover
    _r4_exc = e
check("R7-4 step3 no se come un UnboundLocalError en la rama de captcha",
      _r4_exc is None
      and not any("Solver de captcha fallo" in m for m in _logged),
      (_r4_exc, [m for m in _logged if "fallo" in m][:2]))

# ------------------------------------------------------------------- R7-5
class _NetFailSession:
    def __init__(self):
        self.cookies = {}

    def post(self, *a, **k):
        raise RuntimeError("red caida")

    def get(self, *a, **k):
        raise RuntimeError("red caida")


_r5_exc = None
try:
    _r5 = mod.poll_for_delivery_and_expectations(
        _NetFailSession(), "tok", "sess", "stable", "https://tienda.example", "vid",
        max_attempts=2)
except Exception as e:
    _r5_exc = e
    _r5 = None
check("R7-5 el poll de delivery reintenta ante un error de red",
      _r5_exc is None and isinstance(_r5, tuple), _r5_exc)

# ------------------------------------------------------------------- R7-6
def _proposal_response(with_delivery):
    delivery = {"__typename": "FilledDeliveryTerms" if with_delivery else "PendingTerms",
                "deliveryLines": [{"availableDeliveryStrategies": [
                    {"handle": "std", "amount": {"__typename": "MoneyValueConstraint",
                                                 "value": {"amount": "5.00"}}}]}]}
    return {"data": {"session": {"negotiate": {"result": {
        "__typename": "NegotiationResultAvailable",
        "queueToken": "q",
        "sellerProposal": {
            "delivery": delivery,
            "deliveryExpectations": {"__typename": "FilledDeliveryExpectationTerms",
                                     "deliveryExpectations": [{"signedHandle": "sh1"}]},
            "checkoutTotal": {"__typename": "MoneyValueConstraint",
                              "value": {"amount": "5.00", "currencyCode": "USD"}}}}}}}}


class _TwoAttemptSession:
    """Primer intento sin delivery (no completa), segundo con todo."""

    def __init__(self):
        self.cookies = {}
        self.n = 0

    def post(self, *a, **k):
        self.n += 1
        payload = _proposal_response(with_delivery=(self.n > 1))

        class R:
            status_code = 200
            text = ""

            def json(self):
                return payload
        return R()


_r6 = mod.poll_for_delivery_and_expectations(
    _TwoAttemptSession(), "tok", "sess", "stable", "https://tienda.example", "vid",
    max_attempts=3)
_exps = _r6[4] if _r6 else None
check("R7-6 las delivery_expectations no se duplican entre intentos",
      isinstance(_exps, list) and len(_exps) == 1, _exps)

# ------------------------------------------------------------------- R7-7
def _fake_step3(session, checkout_token, session_token, card_session_id, shop_url,
                variant_id, merchandise_stable_id=None):
    """Reproduce el camino del poll comprensivo con un resultado PARCIAL."""
    original = mod.poll_for_delivery_and_expectations
    real_step3 = REAL_STEP3
    mod.poll_for_delivery_and_expectations = lambda *a, **k: (
        None, "handle-total", None, "12.34", [{"signedHandle": "sh"}])
    try:
        class R:
            status_code = 200
            text = ""

            def json(self):
                return {"data": {"session": {"negotiate": {"result": {
                    "__typename": "NegotiationResultAvailable",
                    "queueToken": "q",
                    "sellerProposal": {
                        "delivery": {"__typename": "PendingTerms", "pollDelay": 1},
                        "deliveryExpectations": {"__typename": "PendingTerms", "pollDelay": 1},
                        "checkoutTotal": {"__typename": "MoneyValueConstraint",
                                          "value": {"amount": "1.00"}}}}}}}}
        session.post = lambda *a, **k: R()
        mod.step3_proposal = real_step3
        out = mod.step3_proposal(session, "tok", "sess", "cardsess",
                                 "https://tienda.example", "vid",
                                 merchandise_stable_id="stable")
    finally:
        mod.poll_for_delivery_and_expectations = original
    return out


class _Step3Session:
    def __init__(self):
        self.cookies = {}


_r7 = _fake_step3(_Step3Session(), None, None, None, None, None)
check("R7-7 el poll parcial conserva el shipping handle y el total",
      bool(_r7) and _r7[1] == "handle-total" and _r7[3] == "12.34",
      _r7[:4] if _r7 else None)

# ------------------------------------------------------------------- R7-8
class _MetaSession:
    """HTML de checkout SIN session token."""

    class _Resp:
        status_code = 200
        url = "https://tienda.example/checkouts/cn/abc123"
        text = "<html><body>sin session token</body></html>"
        cookies = {}

    def __init__(self):
        self.cookies = {}

    def post(self, *a, **k):
        return self._Resp()

    def get(self, *a, **k):
        return self._Resp()


_real_step1 = REAL_STEP1
_r8_exc = None
try:
    _real_step1(_MetaSession(), "https://tienda.example", "vid")
except Exception as e:
    _r8_exc = e
check("R7-8 sin session token el checkout falla con un mensaje claro",
      _r8_exc is not None and "session token" in str(_r8_exc).lower(), _r8_exc)

# ------------------------------------------------------------------- R7-9
with mod.app.test_request_context("/admin/stats"):
    mod.session["is_admin"] = True
    _stats = mod.get_stats().get_json()
check("R7-9 /admin/stats devuelve el tercer estado (errors)",
      "errors" in _stats, sorted(_stats.keys()))

# ------------------------------------------------------------------- R7-10
_masked = mod._mask_proxy("user:secreto123@1.2.3.4:8080")
check("R7-10 las credenciales del proxy no van a los logs",
      "secreto123" not in _masked and "1.2.3.4" in _masked, _masked)

# ------------------------------------------------------------------- R7-11
_ok_meta, _why_meta = mod._validate_public_url("http://169.254.169.254/latest/meta-data/")
_ok_local, _why_local = mod._validate_public_url("http://127.0.0.1:5000/x")
_ok_pub, _why_pub = mod._validate_public_url("http://93.184.216.34/x")
check("R7-11 el verificador de sitios rechaza las IPs internas",
      not _ok_meta and not _ok_local and _ok_pub,
      f'meta={_why_meta} / local={_why_local} / publica={_why_pub}')

# ------------------------------------------------------------------- R7-12
_rules = {r.rule for r in mod.app.url_map.iter_rules()}
check("R7-12 existe el endpoint del portal de usuario",
      "/api/user/check" in _rules, sorted(x for x in _rules if "user" in x))

# ------------------------------------------------- el bot
sys.path.insert(0, os.path.join(HERE, "stubs"))
os.environ.setdefault("BOT_TOKEN", "123456:STUB-TOKEN-NO-REAL")
os.environ.setdefault("API_ID", "12345")
os.environ.setdefault("API_HASH", "0123456789abcdef0123456789abcdef")
os.environ.setdefault("ADMIN_ID", "123456789")
spec_b = importlib.util.spec_from_file_location("telegram_bot_v2_r7", BOT)
botmod = importlib.util.module_from_spec(spec_b)
sys.modules["telegram_bot_v2_r7"] = botmod
spec_b.loader.exec_module(botmod)
assert_kit_clean()

bot_src = io.open(BOT, encoding="utf-8", newline="").read()

# ------------------------------------------------------------------- R7-13
_blocks = []
_idx = 0
while True:
    _i = bot_src.find("if final_result is None:", _idx)
    if _i < 0:
        break
    _blocks.append(bot_src[_i:_i + 900])
    _idx = _i + 1
check("R7-13 lo no probado cuenta como error y NO como declined",
      len(_blocks) >= 2
      and not any('c["declined"] += 1' in b for b in _blocks),
      len(_blocks))

# ------------------------------------------------------------------- R7-14
check("R7-14 el reporte final del mass check muestra los errores",
      bot_src.count("errors=errors_count") >= 2, bot_src.count("errors=errors_count"))

# ------------------------------------------------------------------- R7-15
_cat_exp = botmod.categorize_result("Decline", "expired_card", "$0.00")
check("R7-15 una tarjeta vencida NO se reporta como viva",
      _cat_exp != "live", _cat_exp)

# ------------------------------------------------------------------- R7-16
_cat_otp = botmod.categorize_result(
    "Error", "El banco pide una verificacion adicional (ACTION_3DS): no es un rechazo", "$0.00")
check("R7-16 la categoria OTP/3DS vuelve a ser alcanzable",
      _cat_otp == "otp", _cat_otp)

# ------------------------------------------------------------------- R7-17
import requests as _requests


class _FakeRequests:
    class exceptions:
        Timeout = _requests.exceptions.Timeout
        ConnectionError = _requests.exceptions.ConnectionError

    @staticmethod
    def get(*a, **k):
        raise _requests.exceptions.Timeout("timeout")


_bot_requests = botmod.requests
botmod.requests = _FakeRequests
try:
    _v17 = botmod._scan_probe_site("https://tienda.example")
except Exception as e:
    _v17 = ("EXC", str(e), "")
finally:
    botmod.requests = _bot_requests
check("R7-17 /scan no mata una tienda por un fallo tecnico",
      bool(_v17) and _v17[0] == "unknown", _v17)

# ------------------------------------------------------------------- R7-18
check("R7-18 solo se mata una tienda cuando la respuesta lo dice",
      "missing_total" not in botmod.SITE_FATAL_IMMEDIATE
      and "proposal failed" not in botmod.SITE_FATAL_IMMEDIATE
      and "missing_total" in botmod.SITE_FATAL_STRIKES
      and "proposal failed" in botmod.SITE_FATAL_STRIKES,
      f'{botmod.SITE_FATAL_IMMEDIATE} / {botmod.SITE_FATAL_STRIKES}')

# ------------------------------------------------------------------- R7-19
_before = botmod.get_daily_used(999001)
botmod.try_consume_daily(999001, 3)
_mid = botmod.get_daily_used(999001)
_refunded = botmod.refund_daily(999001, 2)
_after = botmod.get_daily_used(999001)
check("R7-19 el cupo se devuelve cuando el check no se pudo hacer",
      _before == 0 and _mid == 3 and _refunded == 2 and _after == 1,
      f'{_before}/{_mid}/{_refunded}/{_after}')

# ------------------------------------------------------------------- R7-20
check("R7-20 la DB del bot se ancla al script (no al CWD)",
      os.path.isabs(botmod.DB_PATH) and os.environ["BOT_DB"] == botmod.DB_PATH,
      botmod.DB_PATH)

# ------------------------------------------------------------------- R7-21
check("R7-21 no se cae a una tienda ya muerta",
      "available = bucket_sites" not in bot_src
      and 'available = cached["sites"]' not in bot_src,
      "fallback a tiendas muertas")

# ------------------------------------------------------------------- R7-22
_hits = []
for _f in sorted(os.listdir(TPL)):
    if _f.endswith((".html", ".js")):
        _txt = io.open(os.path.join(TPL, _f), encoding="utf-8").read()
        if "md-tech" in _txt:
            _hits.append(_f)
check("R7-22 no queda ninguna API key hardcodeada en los templates",
      not _hits, _hits)

# ------------------------------------------------------------------- R7-23
_admin = io.open(os.path.join(TPL, "admin_full.html"), encoding="utf-8").read()
check("R7-23 el panel escapa lo que mete en innerHTML",
      "function esc(" in _admin and "esc(details)" in _admin
      and "esc(log.message)" in _admin and "esc(log.level)" in _admin,
      "falta el escape")

# ------------------------------------------------------------------- R7-24
check("R7-24 el mass check del panel es serial (no paralelo)",
      "cards.forEach(async" not in _admin and "for (let index = 0" in _admin,
      "forEach async")

ok = sum(1 for _n, v in res if v)
print()
print(f"{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
