#!/usr/bin/env bash
# Que NADIE vuelva a meter CRLF en el codigo del kit.
#
# Trampa 3 de la ronda 7: el bot venia en CRLF y la API en LF, asi que un
# parche con saltos de linea planos no matcheaba contra el bot y la ronda
# perdia tiempo. La raiz: el kit se entrego con finales de linea mezclados.
# Ahora todo el codigo es LF y este script avisa si alguien vuelve a meter CRLF.
#
# Los .bat y .ps1 quedan con CRLF a proposito: son de Windows.
#
#   tools/check_newlines.sh          # solo informa
#   tools/check_newlines.sh --fix    # normaliza a LF
set -u
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$KIT" || exit 1
MODE="${1:-check}"

# Extensiones de codigo: estas SI tienen que ser LF.
CODE_EXT="py|md|js|html|json|yaml|yml|txt|sh|css"
BAT_FILES="$(find . -type f \( -name '*.bat' -o -name '*.ps1' \) -not -path './tests/vendor/*')"

bad=""
for f in $(find . -type f \( -name '*.py' -o -name '*.md' -o -name '*.js' -o -name '*.html' -o -name '*.json' -o -name '*.yaml' -o -name '*.yml' -o -name '*.txt' -o -name '*.sh' -o -name '*.css' \) -not -path './tests/vendor/*' -not -path './.git/*'); do
  if grep -qU $'\r' "$f" 2>/dev/null; then
    bad="$bad $f"
  fi
done

if [ -z "$bad" ]; then
  echo "LF: todo el codigo del kit usa LF"
  exit 0
fi

echo "CRLF encontrado en:$bad"
if [ "$MODE" = "--fix" ]; then
  for f in $bad; do
    python3 - "$f" <<'PYEOF'
import sys
p = sys.argv[1]
d = open(p, 'rb').read()
open(p, 'wb').write(d.replace(b'\r\n', b'\n'))
print('normalizado a LF:', p)
PYEOF
  done
  exit 0
fi
echo "corre con --fix para normalizar"
exit 1
