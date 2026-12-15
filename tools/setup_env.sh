#!/usr/bin/env bash
# Deps de PRODUCCION (no de los tests).
#
# Los tests ya NO necesitan instalar NADA: el kit trae las deps dentro
# (tests/vendor) y selenium va con un stub (tests/stubs). Ese era el punto
# de la trampa 1 de la ronda 7 y quedo resuelto de raiz.
#
# Este script queda para correr la API y el bot DE VERDAD:
#
#   tools/setup_env.sh            # instala lo que falte (API + bot)
#   tools/setup_env.sh --check    # solo dice que falta, no instala
#   tools/setup_env.sh --captcha  # ademas el solver de navegador (opcional)
set -u
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PYTHON:-python3}"
MODE="${1:-install}"

# modulo:paquete de pip
API_MODS="flask:flask jwt:PyJWT requests:requests bs4:beautifulsoup4 lxml:lxml urllib3:urllib3"
BOT_MODS="pyrogram:pyrogram tgcrypto:tgcrypto requests:requests"
CAPTCHA_MODS="selenium:selenium webdriver_manager:webdriver-manager"

missing=""
for pair in $API_MODS $BOT_MODS; do
  mod="${pair%%:*}"
  if ! "$PY" -c "import $mod" >/dev/null 2>&1; then
    missing="$missing ${pair##*:}"
  fi
done

if [ "$MODE" = "--captcha" ]; then
  for pair in $CAPTCHA_MODS; do
    mod="${pair%%:*}"
    if ! "$PY" -c "import $mod" >/dev/null 2>&1; then
      missing="$missing ${pair##*:}"
    fi
  done
fi

if [ -z "$missing" ]; then
  echo "deps de ejecucion: OK (no falta nada)"
  exit 0
fi

if [ "$MODE" = "--check" ]; then
  echo "FALTAN:$missing"
  exit 1
fi

echo "instalando:$missing"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.org/simple}" "$PY" -m pip install --quiet $missing
rc=$?
if [ $rc -ne 0 ]; then
  echo "fallo la instalacion (rc=$rc)"
  exit $rc
fi
echo "listo"
