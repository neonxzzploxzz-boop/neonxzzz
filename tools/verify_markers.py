#!/usr/bin/env python3
"""verify_markers.py -- el "grep despues de cada tanda" automatico.

La trampa 4 de la ronda 7: un parche que no matchea se logueaba como aplicado
pero no estaba en el codigo, y nadie lo notaba hasta que otro fix lo pisaba.
La regla de la casa era "verificar con grep despues de cada tanda": esto la
cumple solo, y ademas falla con codigo de salida != 0.

Uso:
    python3 tools/verify_markers.py tools/markers.json
    python3 tools/verify_markers.py --root /ruta/del/kit tools/markers.json

Formato:
    {"bot/telegram_bot_v2.py": ["def refund_daily", "SCAN_VERIFY_SSL"]}
"""

import json
import os
import sys


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    root = None
    for a in sys.argv[1:]:
        if a.startswith("--root="):
            root = a.split("=", 1)[1]
    if root is None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not args:
        print("uso: verify_markers.py [--root=DIR] marcadores.json", file=sys.stderr)
        return 2
    with open(args[0], encoding="utf-8") as fh:
        spec = json.load(fh)
    items = []
    if "files" in spec:
        for f in spec["files"]:
            items.append((f["path"], f.get("markers", [])))
    else:
        for path, markers in spec.items():
            items.append((path, markers))
    ok = True
    total = 0
    for path, markers in items:
        full = os.path.join(root, path)
        if not os.path.exists(full):
            print("FAIL %s: no existe" % path)
            ok = False
            continue
        with open(full, "rb") as fh:
            text = fh.read().decode("utf-8", "replace")
        for marker in markers:
            total += 1
            if marker in text:
                print("PASS %s :: %s" % (path, marker))
            else:
                print("FAIL %s :: %s" % (path, marker))
                ok = False
    print("\n%d marcadores, %s" % (total, "todos presentes" if ok else "FALTA alguno"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
