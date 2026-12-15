"""Tests de la ronda 14.

  A29: los resultados positivos (charged / live / otp / cvv) del MASS check
  salen ADEMAS como mensaje nuevo (como el .sh), para que el user vea QUE
  tarjeta fue la que salio (en la caja del mass solo se ve la ultima).
  Y al ADMIN le llega una copia de TODOS los resultados positivos de todos
  los users (canal global). Los declined se quedan como estaban.

  R14-01 una tarjeta CHARGED del mass sale como mensaje nuevo
  R14-02 una tarjeta LIVE del mass sale como mensaje nuevo
  R14-03 una tarjeta OTP del mass sale como mensaje nuevo
  R14-04 una tarjeta CVV del mass sale como mensaje nuevo
  R14-05 una tarjeta DECLINED del mass NO sale como mensaje nuevo
  R14-06 el declined sigue estando en la caja del mass
  R14-07 al admin le llega una copia de cada positivo, con el id del user
  R14-08 al admin NO le llega copia de los declined
  R14-09 si el que checkea es el admin, no se le copia (no se duplica)
  R14-10 en el single check (.sh) al admin le llega la copia de un positivo
  R14-11 en el single check un declined NO genera copia al admin
  R14-12 el mensaje individual lleva el CC de la tarjeta
  R14-13 las categorias notificadas son charged/live/otp/cvv
  R14-14 un fallo al mandar el mensaje NO rompe el mass
"""
import asyncio
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

RUN = use_temp_db("autoshopify-ronda14-")
os.environ["BOT_TOKEN"] = "123456:STUB-TOKEN-NO-REAL"
os.environ["API_ID"] = "12345"
os.environ["API_HASH"] = "0123456789abcdef0123456789abcdef"
os.environ["ADMIN_ID"] = "123456789"
os.environ["API_KEY"] = "testkey_RONDA14_0123456789abcdef"
os.environ["API_URL"] = "http://127.0.0.1:5055/process"
os.environ["PROXY_LIST"] = ""
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + str(extra)) if extra else ""))


spec = importlib.util.spec_from_file_location("telegram_bot_v2_r14", BOT)
botmod = importlib.util.module_from_spec(spec)
sys.modules["telegram_bot_v2_r14"] = botmod
spec.loader.exec_module(botmod)

CARD_CHARGED = "4111111111111111|12|30|123"
CARD_LIVE = "4222222222222222|12|30|123"
CARD_OTP = "4333333333333333|12|30|123"
CARD_CVV = "4444444444444444|12|30|123"
CARD_DECLINED = "4555555555555555|12|30|123"

GROUP = -1001234567890
ALICE = 111111111
ADMIN = int(os.environ["ADMIN_ID"])

R_CHARGED = {"status": "Approved", "amount": "$19.90 USD",
             "product_price": "9.90", "response": "Charged Successfully"}
R_LIVE = {"status": "Approved", "amount": "$0.00", "response": "Card live"}
R_OTP = {"status": "Error", "amount": "$0.00",
         "response": "3DS authentication required"}
R_CVV = {"status": "Error", "amount": "$0.00", "response": "incorrect_cvv"}
R_DECLINED = {"status": "Decline", "amount": "$0.00",
              "response": "Your card was declined"}


class FakeClient:
    """Cliente de Telegram: guarda los send_message."""

    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))
        return self


class StatusMsg:
    """El mensaje de la caja del mass (status_msg)."""

    def __init__(self, chat_id=GROUP):
        self.id = 1
        self.chat = type("C", (), {"id": chat_id})()
        self.replies = []
        self.edits = []

    async def reply(self, text, **kw):
        self.replies.append(text)
        return self

    async def edit(self, text, **kw):
        self.edits.append(text)
        return self


class Msg:
    """Mensaje normal (para el single check)."""

    def __init__(self, text="", chat_id=GROUP, user_id=ALICE):
        self.text = text
        self.chat = type("C", (), {"id": chat_id})()
        self.from_user = type("U", (), {"id": user_id})()
        self.replies = []
        self.edits = []
        self.id = 99

    async def reply(self, text, **kw):
        self.replies.append(text)
        return self

    async def edit(self, text, **kw):
        self.edits.append(text)
        return self

    async def delete(self):
        return True


async def _mass(resultados, user_id=ALICE, client=None):
    """Corre el mass check con un resultado por tarjeta."""
    async def fake_check_card(cc, site, min_price=None, max_price=None, user_id=None):
        return dict(resultados[cc])

    botmod.check_card = fake_check_card
    botmod.lookup_bin = lambda b: None
    status_msg = StatusMsg(GROUP)
    task_key = botmod._task_key(GROUP, user_id, 1)
    botmod.active_mass_checks[task_key] = {"cancel": False, "last_price": "$0.00"}
    c = await botmod._run_mass_check(
        list(resultados.keys()), user_id, None, None,
        (lambda: "https://tienda.example"), task_key,
        status_msg, 1, time.time(), len(resultados),
        client=client)
    botmod.active_mass_checks.pop(task_key, None)
    return c, status_msg


async def _single(resultado, user_id=ALICE, client=None, cc=CARD_CHARGED):
    async def fake_check_card(c_, site, min_price=None, max_price=None, user_id=None):
        return dict(resultado)

    botmod.check_card = fake_check_card
    botmod.lookup_bin = lambda b: None
    msg = Msg(".sh", GROUP, user_id)
    await botmod._run_single_check(
        msg, cc, user_id, None, None, (lambda: "https://tienda.example"),
        client=client)
    return msg


# ------------------------------------------------------- R14-01 .. R14-04
_c, _s = asyncio.run(_mass({CARD_CHARGED: R_CHARGED}))
check("R14-01 (A29) en el mass un CHARGED sale como mensaje nuevo",
      len(_s.replies) == 1 and CARD_CHARGED in _s.replies[0]
      and "CHARGED" in _s.replies[0],
      f"mensajes={len(_s.replies)}")

_c, _s = asyncio.run(_mass({CARD_LIVE: R_LIVE}))
check("R14-02 (A29) en el mass un LIVE sale como mensaje nuevo",
      len(_s.replies) == 1 and "LIVE" in _s.replies[0],
      f"mensajes={len(_s.replies)}")

_c, _s = asyncio.run(_mass({CARD_OTP: R_OTP}))
check("R14-03 (A29) en el mass un OTP sale como mensaje nuevo",
      len(_s.replies) == 1 and "OTP" in _s.replies[0],
      f"mensajes={len(_s.replies)}")

_c, _s = asyncio.run(_mass({CARD_CVV: R_CVV}))
check("R14-04 (A29) en el mass un CVV sale como mensaje nuevo",
      len(_s.replies) == 1 and "CVV" in _s.replies[0],
      f"mensajes={len(_s.replies)}")

# ---------------------------------------------------------------- R14-05
_c, _s = asyncio.run(_mass({CARD_DECLINED: R_DECLINED}))
check("R14-05 (A29) en el mass un DECLINED NO sale como mensaje nuevo",
      len(_s.replies) == 0, f"mensajes={len(_s.replies)}")

# ---------------------------------------------------------------- R14-06
_c, _s = asyncio.run(_mass({CARD_DECLINED: R_DECLINED}))
check("R14-06 (A29) el DECLINED sigue estando en la caja del mass",
      _c["declined"] == 1 and CARD_DECLINED in (_c["last_card_output"] or ""),
      f"declined={_c['declined']}")

# ---------------------------------------------------------------- R14-07
_cli = FakeClient()
_c, _s = asyncio.run(_mass({CARD_CHARGED: R_CHARGED}, user_id=ALICE, client=_cli))
check("R14-07 (A29) al admin le llega una copia de cada positivo, con el id del user",
      len(_cli.sent) == 1 and _cli.sent[0][0] == ADMIN
      and str(ALICE) in _cli.sent[0][1] and CARD_CHARGED in _cli.sent[0][1],
      f"enviados={[(c, t[:40]) for c, t in _cli.sent]}")

# ---------------------------------------------------------------- R14-08
_cli = FakeClient()
_c, _s = asyncio.run(_mass({CARD_DECLINED: R_DECLINED}, user_id=ALICE, client=_cli))
check("R14-08 (A29) al admin NO le llega copia de los declined",
      len(_cli.sent) == 0, f"enviados={len(_cli.sent)}")

# ---------------------------------------------------------------- R14-09
_cli = FakeClient()
_c, _s = asyncio.run(_mass({CARD_CHARGED: R_CHARGED}, user_id=ADMIN, client=_cli))
check("R14-09 (A29) si el que checkea es el admin, no se le copia (no se duplica)",
      len(_cli.sent) == 0 and len(_s.replies) == 1,
      f"enviados={len(_cli.sent)} mensajes={len(_s.replies)}")

# ---------------------------------------------------------------- R14-10
_cli = FakeClient()
_msg = asyncio.run(_single(R_CHARGED, user_id=ALICE, client=_cli))
check("R14-10 (A29) en el single check (.sh) al admin le llega la copia",
      len(_cli.sent) == 1 and _cli.sent[0][0] == ADMIN
      and str(ALICE) in _cli.sent[0][1] and CARD_CHARGED in _cli.sent[0][1],
      f"enviados={[(c, t[:40]) for c, t in _cli.sent]}")

# ---------------------------------------------------------------- R14-11
_cli = FakeClient()
_msg = asyncio.run(_single(R_DECLINED, user_id=ALICE, client=_cli))
check("R14-11 (A29) en el single check un declined NO genera copia al admin",
      len(_cli.sent) == 0, f"enviados={len(_cli.sent)}")

# ---------------------------------------------------------------- R14-12
_c, _s = asyncio.run(_mass({CARD_CHARGED: R_CHARGED, CARD_CVV: R_CVV}))
_txt = " ".join(_s.replies)
check("R14-12 (A29) el mensaje individual lleva el CC de la tarjeta",
      CARD_CHARGED in _txt and CARD_CVV in _txt,
      _txt[:120])

# ---------------------------------------------------------------- R14-13
check("R14-13 (A29) las categorias notificadas son charged/live/otp/cvv",
      set(botmod.POSITIVE_CATEGORIES) == {"charged", "live", "otp", "cvv"},
      botmod.POSITIVE_CATEGORIES)

# ---------------------------------------------------------------- R14-14
class RotoClient:
    async def send_message(self, chat_id, text, **kw):
        raise RuntimeError("se rompio el envio")


_c, _s = asyncio.run(_mass({CARD_CHARGED: R_CHARGED}, user_id=ALICE,
                            client=RotoClient()))
check("R14-14 (A29) un fallo al mandar el mensaje NO rompe el mass",
      _c["charged"] == 1 and _c["processed"] == 1,
      f"charged={_c['charged']} processed={_c['processed']}")

assert_kit_clean()

print("")
print(f"ronda14: {sum(1 for _, ok in res if ok)}/{len(res)} checks")
sys.exit(0 if all(ok for _, ok in res) else 1)
