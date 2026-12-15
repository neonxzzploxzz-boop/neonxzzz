#!/usr/bin/env python3
"""fixtool.py -- parches que se pueden VERIFICAR (nunca "aplicado pero ausente").

Que arregla de las trampas de la ronda 7:

* Trampa 3 (CRLF vs LF): el bot venia en CRLF y la API en LF, asi que un
  parche con saltos de linea planos no matcheaba contra el bot. fixtool
  matchea el texto sin importar el estilo de salto de linea ni los espacios
  finales, y al escribir respeta el salto de linea de cada linea reemplazada
  (no convierte el archivo entero).

* Trampa 4 (parche que no matchea): el script de parcheo anterior escribia
  "todo o nada" y logueaba "aplicado" igual, asi que el fix aparecia en el
  log pero no estaba en el codigo. fixtool escribe atomico, VERIFICA el
  archivo DESPUES de escribir (el texto nuevo tiene que estar ahi, y los
  marcadores tambien) y REVIERTE el cambio si la verificacion falla.
  Ademas reporta hunk por hunk: cual matcheo, cual no y por que.

Uso:
    python3 tools/fixtool.py check   parche.json     # dry-run: que matchea y que no
    python3 tools/fixtool.py apply   parche.json     # aplica + verifica (revierte si falla)
    python3 tools/fixtool.py verify  marcadores.json # solo verifica marcadores
    python3 tools/fixtool.py --self-test              # prueba CRLF + LF en un temporal

Formato del parche (JSON):
    {
      "files": [
        {"path": "bot/telegram_bot_v2.py",
         "hunks": [
           {"old": "texto viejo",
            "new": "texto nuevo",
            "marker": "cadena que debe quedar despues",
            "replace_all": false}
         ]}
      ]
    }

Formato de los marcadores (JSON):
    {"bot/telegram_bot_v2.py": ["def refund_daily", "SCAN_VERIFY_SSL"]}
"""

import argparse
import json
import os
import sys
import tempfile


# ----------------------------------------------------------------- utilidades

def die(msg, code=1):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(code)


def split_lines(text):
    """Parte el texto en [contenido, fin_de_linea] preservando los finales."""
    out = []
    for line in text.splitlines(keepends=True):
        i = len(line)
        while i > 0 and line[i - 1] in "\r\n":
            i -= 1
        out.append([line[:i], line[i:]])
    return out or [["" , ""]]


def join_lines(lines):
    return "".join(c + e for c, e in lines)


def loose(seq):
    return [s.rstrip() for s in seq]


def contains_sequence(contents, seq, tolerant=True):
    n = len(seq)
    if n == 0 or len(contents) < n:
        return False
    for i in range(len(contents) - n + 1):
        window = contents[i:i + n]
        if window == seq:
            return True
        if tolerant and loose(window) == loose(seq):
            return True
    return False


def find_sequence(contents, seq, blocked):
    """Devuelve (indice, error). 'blocked' son rangos ya aplicados."""
    n = len(seq)
    if n == 0:
        return None, "el hunk esta vacio"
    if len(contents) < n:
        return None, "el archivo tiene menos lineas que el hunk"
    exact, tolerant = [], []
    for i in range(len(contents) - n + 1):
        if any(b0 <= i < b1 for b0, b1 in blocked):
            continue
        window = contents[i:i + n]
        if window == seq:
            exact.append(i)
        elif loose(window) == loose(seq):
            tolerant.append(i)
    cands = exact if exact else tolerant
    if not cands:
        return None, "no matchea"
    if len(cands) > 1:
        return None, ("ambiguo: %d coincidencias (lineas %s)"
                      % (len(cands), ", ".join(str(c + 1) for c in cands[:5])))
    return cands[0], None


class SourceFile(object):
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as fh:
            self.original = fh.read()
        self.lines = split_lines(self.original.decode("utf-8"))
        crlf = sum(1 for _, e in self.lines if e == "\r\n")
        lf = sum(1 for _, e in self.lines if e == "\n")
        self.dominant = "\r\n" if crlf > lf else "\n"

    def contents(self):
        return [c for c, _ in self.lines]

    def text(self):
        return join_lines(self.lines)

    def apply(self, start, old_lines, new_lines):
        n_old = len(old_lines)
        style = self.lines[start][1] or self.dominant
        no_eol_at_eof = self.lines[start + n_old - 1][1] == ""
        block = []
        for k, nl in enumerate(new_lines):
            end = "" if (k == len(new_lines) - 1 and no_eol_at_eof) else style
            block.append([nl, end])
        self.lines[start:start + n_old] = block

    def write_atomic(self):
        data = join_lines(self.lines).encode("utf-8")
        folder = os.path.dirname(os.path.abspath(self.path)) or "."
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".fixtool-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def restore(self):
        with open(self.path, "wb") as fh:
            fh.write(self.original)


# ------------------------------------------------------------------- parcheo

def patch_one(root, entry, apply_it, verbose=True):
    """Aplica los hunks de un archivo. Devuelve (ok, mensajes)."""
    path = os.path.join(root, entry["path"])
    if not os.path.exists(path):
        return False, ["%s: no existe" % entry["path"]]
    src = SourceFile(path)
    hunks = entry.get("hunks", [])
    msgs = []
    blocked = []
    applied = 0
    for idx, hunk in enumerate(hunks, 1):
        old = hunk.get("old", "")
        new = hunk.get("new", "")
        old_lines = old.replace("\r\n", "\n").split("\n")
        new_lines = new.replace("\r\n", "\n").split("\n")
        contents = src.contents()
        if hunk.get("replace_all"):
            hits = []
            pos = 0
            while True:
                i, err = find_sequence(contents[pos:], old_lines, [])
                if i is None:
                    break
                hits.append(pos + i)
                pos = pos + i + len(old_lines)
            if not hits:
                msgs.append("hunk %d: no matchea" % idx)
                continue
            for i in reversed(hits):
                src.apply(i, old_lines, new_lines)
                blocked.append((i, i + len(old_lines)))
            applied += len(hits)
            msgs.append("hunk %d: %d reemplazos (linea %d)" % (idx, len(hits), hits[0] + 1))
            continue
        i, err = find_sequence(contents, old_lines, blocked)
        if i is None:
            msgs.append("hunk %d: %s" % (idx, err))
            continue
        src.apply(i, old_lines, new_lines)
        blocked.append((i, i + len(old_lines)))
        applied += 1
        msgs.append("hunk %d: ok (linea %d)" % (idx, i + 1))
    if applied == 0:
        return False, msgs
    if not apply_it:
        msgs.insert(0, "%s: dry-run, no se escribe" % entry["path"])
        return True, msgs
    src.write_atomic()
    problems = verify_hunks(path, hunks)
    if problems:
        src.restore()
        msgs.append("%s: VERIFICACION FALLIDA, se revirtio" % entry["path"])
        for p in problems:
            msgs.append("  " + p)
        return False, msgs
    msgs.insert(0, "%s: escrito y verificado" % entry["path"])
    return True, msgs


def verify_hunks(path, hunks):
    """Post-escritura: el texto nuevo tiene que estar en el archivo."""
    with open(path, "rb") as fh:
        text = fh.read().decode("utf-8")
    contents = [l.rstrip("\r\n") for l in text.splitlines(keepends=True)]
    problems = []
    for idx, hunk in enumerate(hunks, 1):
        new_lines = hunk.get("new", "").replace("\r\n", "\n").split("\n")
        if not contains_sequence(contents, new_lines):
            problems.append("hunk %d: el texto nuevo NO quedo en el archivo" % idx)
        marker = hunk.get("marker")
        if marker and marker not in text:
            problems.append("hunk %d: falta el marcador %r" % (idx, marker))
    return problems


def cmd_apply(root, patch, apply_it=True):
    files = patch.get("files", [])
    if not files:
        die("el parche no tiene archivos")
    all_ok = True
    for entry in files:
        ok, msgs = patch_one(root, entry, apply_it)
        all_ok = all_ok and ok
        for m in msgs:
            print(("  OK  " if ok else "  --  ") + m)
    if not all_ok:
        print("\nABORTADO: al menos un archivo quedo sin tocar (todo o nada por archivo).",
              file=sys.stderr)
        return 1
    print("\nLISTO: %d archivo(s) aplicados y verificados." % len(files))
    return 0


def cmd_verify_markers(root, spec):
    """spec: {"path": ["marcador", ...]} o {"files": [{"path":..., "markers":[...]}]}"""
    items = []
    if "files" in spec:
        for f in spec["files"]:
            items.append((f["path"], f.get("markers", [])))
    else:
        for path, markers in spec.items():
            items.append((path, markers))
    ok = True
    for path, markers in items:
        full = os.path.join(root, path)
        if not os.path.exists(full):
            print("FAIL %s: el archivo no existe" % path)
            ok = False
            continue
        with open(full, "rb") as fh:
            text = fh.read().decode("utf-8")
        for marker in markers:
            if marker in text:
                print("PASS %s: %s" % (path, marker))
            else:
                print("FAIL %s: %s" % (path, marker))
                ok = False
    return 0 if ok else 1


def cmd_self_test():
    """Prueba el matcheo CRLF/LF y la verificacion, en un temporal."""
    folder = tempfile.mkdtemp(prefix="fixtool-selftest-")
    ok = True
    cases = [
        ("crlf.py", "\r\n"),
        ("lf.py", "\n"),
    ]
    for name, nl in cases:
        body = nl.join(["def viejo():", '    return "antes"', "", "", "def nuevo():", '    return "despues"'])
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(body.encode("utf-8"))
    patch = {
        "files": [{
            "path": "crlf.py",
            "hunks": [{
                "old": "def viejo():\n    return \"antes\"",
                "new": "def viejo():\n    return \"antes\"\n\ndef nuevo():\n    return \"despues\"",
                "marker": "def nuevo()",
            }],
        }, {
            "path": "lf.py",
            "hunks": [{
                "old": "def viejo():\n    return \"antes\"",
                "new": "def viejo():\n    return \"antes\"\n\ndef nuevo():\n    return \"despues\"",
                "marker": "def nuevo()",
            }],
        }],
    }
    pfile = os.path.join(folder, "p.json")
    with open(pfile, "w", encoding="utf-8") as fh:
        json.dump(patch, fh, indent=2)
    rc = cmd_apply(folder, patch, True)
    ok = ok and rc == 0
    with open(os.path.join(folder, "crlf.py"), "rb") as fh:
        data = fh.read()
    crlf_kept = data.count(b"\r\n") > 0 and b"\r\n" in data
    ok = ok and crlf_kept
    print("PASS el archivo CRLF sigue con CRLF" if crlf_kept else "FAIL el archivo CRLF perdio los CRLF")
    with open(os.path.join(folder, "lf.py"), "rb") as fh:
        data = fh.read()
    lf_kept = b"\r\n" not in data
    ok = ok and lf_kept
    print("PASS el archivo LF sigue con LF" if lf_kept else "FAIL el archivo LF se.Convertio a CRLF")
    # parche que NO matchea: el archivo tiene que quedar intacto
    bad = {"files": [{"path": "lf.py", "hunks": [{"old": "texto que no existe\nni esto",
                                                  "new": "nada"}]}]}
    with open(pfile, "w", encoding="utf-8") as fh:
        json.dump(bad, fh, indent=2)
    with open(os.path.join(folder, "lf.py"), "rb") as fh:
        before = fh.read()
    rc = cmd_apply(folder, bad, True)
    with open(os.path.join(folder, "lf.py"), "rb") as fh:
        after = fh.read()
    untouched = (rc != 0) and (before == after)
    ok = ok and untouched
    print("PASS un parche sin match NO escribe nada" if untouched
          else "FAIL un parche sin match toco el archivo")
    print("\n" + ("SELFTEST OK" if ok else "SELFTEST FALLO"))
    return 0 if ok else 1


def main():
    if "--self-test" in sys.argv:
        return cmd_self_test()
    ap = argparse.ArgumentParser(description="parches verificados del kit")
    ap.add_argument("cmd", choices=["apply", "check", "verify"], nargs="?")
    ap.add_argument("archivo", nargs="?")
    ap.add_argument("--root", default=None, help="raiz del kit (default: dos niveles arriba)")
    args = ap.parse_args()
    root = args.root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not args.archivo:
        die("falta el archivo JSON")
    if not os.path.exists(args.archivo):
        die("no existe " + args.archivo)
    with open(args.archivo, encoding="utf-8") as fh:
        spec = json.load(fh)
    if args.cmd == "verify":
        return cmd_verify_markers(root, spec)
    if args.cmd == "check":
        return cmd_apply(root, spec, False)
    return cmd_apply(root, spec, True)


if __name__ == "__main__":
    sys.exit(main())
