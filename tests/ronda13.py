"""Tests de la ronda 13.

  A20: el limite, el plan, el proxy y el rango son POR PERSONA (user_id),
  no por chat. En un grupo cada persona tiene su propia cuota, su propio
  plan y su propio proxy; y el STOP de un miembro no corta el mass check
  de otro.

  R13-01 el esquema de la DB es v2 y las tablas usan user_id
  R13-02 una DB vieja (chat_id) migra a user_id conservando las filas privadas
  R13-03 dos personas del mismo grupo tienen cuotas separadas
  R13-04 el plan es por persona
  R13-05 el proxy propio es por persona
  R13-06 el rango activo es por persona
  R13-07 el admin es ilimitado por su id de persona
  R13-08 la key se canjea a la persona
  R13-09 el check consume la cuota de la persona, no la del grupo
  R13-10 el STOP de un miembro no corta el mass check de otro
  R13-11 el check usa el proxy propio de esa persona
  R13-12 /me muestra el ID de la persona y el del chat
  R13-13 no queda SQL por chat_id en el bot
  R13-14 el proxy propio NO hace ilimitados a los demas del grupo
"""
import asyncio
import importlib.util
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
BOT = os.path.join(KIT, "bot", "telegram_bot_v2.py")
sys.path.insert(0, HERE)
from _bootstrap import use_temp_db, assert_kit_clean

RUN = use_temp_db("autoshopify-ronda13-")
os.environ["BOT_TOKEN"] = "123456:STUB-TOKEN-NO-REAL"
os.environ["API_ID"] = "12345"
os.environ["API_HASH"] = "0123456789abcdef0123456789abcdef"
os.environ["ADMIN_ID"] = "123456789"
os.environ["API_KEY"] = "testkey_RONDA13_0123456789abcdef"
os.environ["API_URL"] = "http://127.0.0.1:5055/process"
os.environ["PROXY_LIST"] = ""
for _k in ("RENDER", "PRODUCTION", "RAILWAY_ENVIRONMENT", "VERIFY_SSL"):
    os.environ.pop(_k, None)

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + str(extra)) if extra else ""))


spec = importlib.util.spec_from_file_location("telegram_bot_v2_r13", BOT)
botmod = importlib.util.module_from_spec(spec)
sys.modules["telegram_bot_v2_r13"] = botmod
spec.loader.exec_module(botmod)

CARD = "4111111111111111|12|30|123"
GROUP = -1001234567890      # id de chat de grupo (negativo, como en Telegram)
ALICE = 111111111           # persona A (con proxy propio y plan pro)
BOB = 222222222             # persona B (canjea una key)
CAROL = 333333333           # persona C (free, sin proxy)
ADMIN = int(os.environ["ADMIN_ID"])
_REAL_CHECK_CARD = botmod.check_card   # el de verdad (R13-09 lo reemplaza)


# ------------------------------------------------------------------- R13-01
_cols_u = [r[1] for r in botmod._db.execute("PRAGMA table_info(users)").fetchall()]
_cols_g = [r[1] for r in botmod._db.execute("PRAGMA table_info(usage)").fetchall()]
_ver = botmod._db.execute("PRAGMA user_version").fetchone()[0]
check("R13-01 (A20) el esquema de la DB es v2 y las tablas usan user_id",
      "user_id" in _cols_u and "user_id" in _cols_g
      and "chat_id" not in _cols_u and "chat_id" not in _cols_g
      and int(_ver) >= 2,
      f"users={_cols_u} usage={_cols_g} user_version={_ver}")

# ------------------------------------------------------------------- R13-02
_legacy = os.path.join(tempfile.mkdtemp(prefix="autoshopify-r13-legacy-"),
                        "bot_data.db")
_c = sqlite3.connect(_legacy)
_c.execute("CREATE TABLE users (chat_id INTEGER PRIMARY KEY, plan TEXT, "
           "proxy TEXT, expires_at TEXT, created_at TEXT)")
_c.execute("INSERT INTO users (chat_id, plan, proxy, expires_at, created_at) "
           "VALUES (555, 'plus', '1.2.3.4:8080:u:p', NULL, '2026-01-01')")
_c.execute("INSERT INTO users (chat_id, plan) VALUES (-100777, 'pro')")
_c.execute("CREATE TABLE usage (chat_id INTEGER NOT NULL, date TEXT NOT NULL, "
           "count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (chat_id, date))")
_c.execute("INSERT INTO usage (chat_id, date, count) VALUES (555, '2026-01-01', 7)")
_c.execute("INSERT INTO usage (chat_id, date, count) VALUES (-100777, '2026-01-01', 9)")
_c.commit()
_c.close()
_lazy = botmod._LazyDB(_legacy)
_filas = [tuple(r) for r in _lazy.execute("SELECT user_id, plan, proxy FROM users")]
_uso = [tuple(r) for r in _lazy.execute("SELECT user_id, date, count FROM usage")]
_lazy.close()
check("R13-02 (A20) una DB vieja (chat_id) migra a user_id y conserva las filas privadas",
      len(_filas) == 1 and _filas[0][0] == 555 and _filas[0][1] == "plus"
      and _filas[0][2] == "1.2.3.4:8080:u:p"
      and len(_uso) == 1 and _uso[0][0] == 555 and _uso[0][2] == 7,
      f"users={_filas} usage={_uso}")

# ------------------------------------------------------------------- R13-03
_ok_a, _us_a, _lim_a = botmod.try_consume_daily(ALICE, 1)
_ok_b, _us_b, _lim_b = botmod.try_consume_daily(BOB, 1)
check("R13-03 (A20) dos personas del mismo grupo tienen cuotas separadas",
      _ok_a and _ok_b
      and botmod.get_daily_used(ALICE) == 1 and botmod.get_daily_used(BOB) == 1
      and botmod.get_daily_used(GROUP) == 0,
      f"alice={botmod.get_daily_used(ALICE)} bob={botmod.get_daily_used(BOB)} "
      f"grupo={botmod.get_daily_used(GROUP)}")

# ------------------------------------------------------------------- R13-04
botmod.set_user_plan(ALICE, "pro", 30)
check("R13-04 (A20) el plan es por persona",
      botmod.get_user_plan(ALICE)[0] == "pro"
      and botmod.get_user_plan(BOB)[0] == "free"
      and botmod.get_plan_limit(ALICE) == 1000
      and botmod.get_plan_limit(BOB) == botmod.DAILY_CHECK_LIMIT,
      f"alice={botmod.get_user_plan(ALICE)} bob={botmod.get_user_plan(BOB)}")

# ------------------------------------------------------------------- R13-05
botmod.set_user_proxy(ALICE, "9.9.9.9:1234:u:p")
check("R13-05 (A20) el proxy propio es por persona",
      botmod.get_user_proxy(ALICE) == "9.9.9.9:1234:u:p"
      and botmod.get_user_proxy(BOB) is None
      and botmod.get_user_proxy(CAROL) is None,
      f"alice={botmod.get_user_proxy(ALICE)} bob={botmod.get_user_proxy(BOB)}")

# ------------------------------------------------------------------- R13-06
botmod.set_user_range(ALICE, 1, 10)
botmod.set_user_range(BOB, 20, 40)
check("R13-06 (A20) el rango activo es por persona",
      botmod.get_user_range(ALICE) == (1, 10)
      and botmod.get_user_range(BOB) == (20, 40)
      and botmod.get_user_range(GROUP) is None,
      f"alice={botmod.get_user_range(ALICE)} bob={botmod.get_user_range(BOB)}")

# ------------------------------------------------------------------- R13-07
check("R13-07 (A20) el admin es ilimitado por su id de persona",
      botmod.has_unlimited(ADMIN) is True and botmod.has_unlimited(CAROL) is False,
      f"admin={botmod.has_unlimited(ADMIN)} carol={botmod.has_unlimited(CAROL)}")

# ------------------------------------------------------------------- R13-08
_key = botmod.generate_key("plus", 7, 1)[0]
_ok, _msg, _plan, _days = botmod.redeem_key(BOB, _key)
_fila = botmod._db.execute("SELECT used_by FROM keys WHERE key=?", (_key,)).fetchone()
check("R13-08 (A20) la key se canjea a la persona (no al chat/grupo)",
      _ok and _plan == "plus" and _fila["used_by"] == BOB
      and botmod.get_user_plan(BOB)[0] == "plus"
      and botmod.get_user_plan(ALICE)[0] != "plus",
      f"used_by={_fila['used_by']} bob={botmod.get_user_plan(BOB)}")


# ================================================================= handlers
class FakeMsg:
    """Mensaje de Telegram en un grupo: chat != from_user."""

    def __init__(self, text, chat_id=GROUP, user_id=CAROL):
        self.text = text
        self.chat = type("C", (), {"id": chat_id})()
        self.from_user = type("U", (), {"id": user_id})()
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


class FakeCb:
    """Callback de Telegram (boton STOP)."""

    def __init__(self, data, chat_id=GROUP, user_id=CAROL):
        self.data = data
        self.message = type("M", (), {"chat": type("C", (), {"id": chat_id})()})()
        self.from_user = type("U", (), {"id": user_id})()
        self.answers = []

    async def answer(self, text, **kw):
        self.answers.append(text)


# ------------------------------------------------------------------- R13-09
async def _sh_en_grupo():
    _llamadas = []

    async def _fake(cc, site, min_price=None, max_price=None, user_id=None):
        _llamadas.append((cc, user_id))
        return {"status": "Decline", "amount": "$0.00", "response": "Declined"}

    botmod.check_card = _fake
    botmod.lookup_bin = lambda b: None
    _antes = botmod.get_daily_used(CAROL)
    await botmod.sh_single(None, FakeMsg(".sh " + CARD))
    botmod.check_card = _REAL_CHECK_CARD
    return _llamadas, _antes


_llamadas, _antes = asyncio.run(_sh_en_grupo())
check("R13-09 (A20) el check consume la cuota de la persona, no la del grupo",
      botmod.get_daily_used(CAROL) == _antes + 1
      and botmod.get_daily_used(GROUP) == 0
      and _llamadas and _llamadas[0][1] == CAROL,
      f"llamadas={_llamadas} carol={botmod.get_daily_used(CAROL)} "
      f"grupo={botmod.get_daily_used(GROUP)}")

# ------------------------------------------------------------------- R13-10
async def _stops():
    _key = botmod._task_key(GROUP, ALICE, 7)
    botmod.active_mass_checks[_key] = {"cancel": False, "last_price": "$0.00"}
    await botmod.cb_mass_stop(None, FakeCb("ms:7", GROUP, BOB))    # otro miembro
    _otro = botmod.active_mass_checks[_key]["cancel"]
    await botmod.cb_mass_stop(None, FakeCb("ms:7", GROUP, ALICE))  # el dueno
    _dueno = botmod.active_mass_checks[_key]["cancel"]
    botmod.active_mass_checks.pop(_key, None)
    return _otro, _dueno


_otro, _dueno = asyncio.run(_stops())
check("R13-10 (A20) el STOP de un miembro del grupo no corta el mass check de otro",
      _otro is False and _dueno is True,
      f"otro={_otro} dueno={_dueno}")

# ------------------------------------------------------------------- R13-11
async def _proxies():
    _vistos = []

    def _fake_sync(cc, site, min_price=None, max_price=None, proxy=None):
        _vistos.append(proxy)
        return {"status": "Decline", "amount": "$0.00", "response": "Declined"}

    botmod._check_card_sync = _fake_sync
    botmod.check_card = _REAL_CHECK_CARD
    await botmod.check_card(CARD, "https://tienda.example", user_id=ALICE)
    await botmod.check_card(CARD, "https://tienda.example", user_id=BOB)
    return _vistos


_vistos = asyncio.run(_proxies())
check("R13-11 (A20) el check usa el proxy propio de ESA persona",
      len(_vistos) == 2 and _vistos[0] == "9.9.9.9:1234:u:p" and _vistos[1] is None,
      f"proxies={_vistos}")

# ------------------------------------------------------------------- R13-12
async def _me():
    _msg = FakeMsg("/me", GROUP, CAROL)
    await botmod.me_cmd(None, _msg)
    return " ".join(_msg.replies)


_texto_me = asyncio.run(_me())
check("R13-12 (A20) /me muestra el ID de la persona y el del chat del grupo",
      str(CAROL) in _texto_me and str(GROUP) in _texto_me and "Tu ID" in _texto_me,
      _texto_me.replace("\n", " ")[:140])

# ------------------------------------------------------------------- R13-13
_src = open(BOT, encoding="utf-8").read()
_malos = [p for p in ("WHERE chat_id=?", "INSERT INTO users (chat_id",
                      "INSERT INTO usage (chat_id", "ON CONFLICT(chat_id",
                      "SET proxy=? WHERE chat_id=?",
                      "SET plan=?, expires_at=? WHERE chat_id=?")
         if p in _src]
check("R13-13 (A20) no queda SQL por chat_id en el bot", not _malos, _malos)

# ------------------------------------------------------------------- R13-14
check("R13-14 (A20) el proxy propio NO hace ilimitados a los demas del grupo",
      botmod.has_unlimited(ALICE) is True
      and botmod.has_unlimited(BOB) is False
      and botmod.has_unlimited(CAROL) is False,
      f"alice={botmod.has_unlimited(ALICE)} bob={botmod.has_unlimited(BOB)} "
      f"carol={botmod.has_unlimited(CAROL)}")

assert_kit_clean()

print("")
print(f"ronda13: {sum(1 for _, ok in res if ok)}/{len(res)} checks")
sys.exit(0 if all(ok for _, ok in res) else 1)
