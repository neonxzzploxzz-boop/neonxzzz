"""Ayuda comun de los tests: imports limpios y deps hermeticas.

QUE RESUELVE (trampa 5 de la ronda 7, atacada de raiz):

  La DB del bot se ancla al script (fix B6). Correcto en produccion, pero en
  los tests importarlo CREABA bot/bot_data.db DENTRO del kit y despues
  tests/audit2.py fallaba con "no hay .env / .session / bot_data.db reales en
  el kit". Esa trampa costo tiempo DOS veces.

  La raiz ya esta arreglada en el bot: la conexion SQLite es perezosa, asi
  que IMPORTAR el bot no toca el disco. Este modulo es la red de seguridad:
  DB y CWD van a un temporal, y hay un chequeo que falla si el kit quedo
  sucio.

QUE RESUELVE (trampa 1 de la ronda 7, atacada de raiz):

  El sandbox borra /usr y se lleva flask, pyjwt, selenium y webdriver-manager:
  habia que reinstalarlos en cada sesion, y sin selenium la suite daba 11/13.
  Ahora las deps de la suite van DENTRO del kit (tests/vendor) y selenium va
  con un stub (tests/stubs): la suite corre en un sandbox recien salido, sin
  instalar NADA y sin que el resultado dependa de lo que haya instalado.

Uso en los tests:
    sys.path.insert(0, HERE)
    import _bootstrap
    from _bootstrap import use_temp_db, assert_kit_clean

    use_temp_db("autoshopify-test-")
    ... import del bot ...
    assert_kit_clean()
"""

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
VENDOR = os.path.join(HERE, "vendor")
STUBS = os.path.join(HERE, "stubs")


def ensure_vendor():
    """ mete tests/vendor en sys.path SOLO si al sistema le faltan las deps.

    Va AL FINAL del path a proposito: si el sistema ya tiene flask, gana el
    del sistema (el que se probo en produccion). Si no esta, el del kit
    evita el "pip install" de cada sesion.
    """
    if VENDOR not in sys.path:
        sys.path.append(VENDOR)
    return VENDOR


def ensure_stubs():
    """El stub de selenium va PRIMERO: el suite no puede depender de si el
    sistema tiene selenium (mismo resultado en cualquier sandbox)."""
    if STUBS not in sys.path:
        sys.path.insert(0, STUBS)
    return STUBS


def export_pythonpath():
    """Los tests que lanzan SUBPROCESOS (config, extra, hardening, rootcause)
    heredan el entorno, no el sys.path: sin esto el subproceso no encuentra
    las deps del kit y los checks fallan en silencio (config daba 4/22).

    Por eso el vendor y los stubs van tambien en PYTHONPATH.
    """
    actual = os.environ.get("PYTHONPATH", "")
    parts = [p for p in actual.split(os.pathsep) if p]
    for folder in (VENDOR, STUBS):
        if folder not in parts:
            parts.append(folder)
    os.environ["PYTHONPATH"] = os.pathsep.join(parts)
    return os.environ["PYTHONPATH"]


ensure_vendor()
ensure_stubs()
export_pythonpath()


def use_temp_db(prefix="autoshopify-test-"):
    """Manda el CWD y la DB del bot a un temporal. Devuelve la ruta."""
    run = tempfile.mkdtemp(prefix=prefix)
    os.chdir(run)
    os.environ["BOT_DB"] = os.path.join(run, "bot_data.db")
    return run


# Estado de runtime de la API: lo escribe en el CWD (o en STATE_DIR).
# Se genera al ARRANCAR la API, asi que si aparece dentro del kit es
# basura de una corrida local: no va en el zip.
RUNTIME_STATE_FILES = ("stats.json", "sites.json", "proxies.json", "users.json")


def find_stray(root=None):
    """Archivos que ensucian el kit: DB del bot, .env, .session y el
    estado JSON de runtime de la API.

    root=None usa el kit; se puede pasar otro arbol para probarlo.
    """
    base = root or KIT
    out = []
    for d, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git", "vendor")]
        for f in files:
            if (f == "bot_data.db" or f == ".env" or f.endswith(".session")
                    or f in RUNTIME_STATE_FILES):
                out.append(os.path.join(d, f).replace(base, "<kit>"))
    return out


def assert_kit_clean():
    """Falla fuerte si el kit quedo con archivos que no deberian estar."""
    stray = find_stray()
    if stray:
        raise AssertionError("el kit quedo ensuciado: " + ", ".join(stray))
    return True
