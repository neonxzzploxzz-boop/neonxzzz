"""Chequeo estructural de los .bat y .ps1 del kit (no hay PowerShell en Linux)."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" -> " + extra) if extra else ""))


for rel in ["bot/start_bot.bat", "start_all_manual.bat"]:
    p = os.path.join(KIT, rel)
    check(f"{rel} existe", os.path.exists(p))
    if not os.path.exists(p):
        continue
    src = open(p, encoding="utf-8", errors="replace").read()
    check(f"{rel}: parentesis balanceados", src.count("(") == src.count(")"),
          f"({src.count('(')} vs {src.count(')')})")
    check(f"{rel}: comillas balanceadas", src.count('"') % 2 == 0, f"{src.count(chr(34))} comillas")
    check(f"{rel}: sin '??' (PowerShell 5.1)", "??" not in src)
    check(f"{rel}: menciona python", "python" in src.lower())

for rel in ["bot/conectar-render.ps1", "bot/probar.ps1"]:
    p = os.path.join(KIT, rel)
    check(f"{rel} existe", os.path.exists(p))
    if not os.path.exists(p):
        continue
    src = open(p, encoding="utf-8", errors="replace").read()
    # Ternario de PowerShell 7: condicion ? a : b -> hay un ':' despues del '?'
    # (un '?' solo, como el cuantificador lazy de un regex, NO es ternario)
    tern = [i + 1 for i, ln in enumerate(src.splitlines())
            if re.search(r"\?[^:#\n]*:", ln) and "http" not in ln]
    check(f"{rel}: sin ternario de PowerShell", not tern, "lineas " + str(tern) if tern else "ok")
    check(f"{rel}: sin '??'", "??" not in src)
    check(f"{rel}: llaves balanceadas", src.count("{") == src.count("}"))

ok = sum(1 for _, c in res if c)
print(f"\n{ok}/{len(res)} checks OK")
sys.exit(0 if ok == len(res) else 1)
