#!/usr/bin/env bash
# Comprueba que las 5 trampas de la ronda 7 esten DE VERDAD neutralizadas.
# Cada trampa tiene su chequeo: si alguno falla, la trampa volvio.
#
#   tools/doctor.sh
set -u
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$KIT" || exit 1
PY="${PYTHON:-python3}"
RC=0

chk() {
  # chk <nombre> <comando...>
  local name="$1"; shift
  if "$@" > /tmp/doctor.log 2>&1; then
    printf 'OK   %s\n' "$name"
  else
    printf 'FALLO %s\n' "$name"
    sed 's/^/       /' /tmp/doctor.log
    RC=1
  fi
}

echo "== trampa 1: las deps no se borran con /usr =="
chk "las deps de la suite van dentro del kit (tests/vendor)" \
  "$PY" -c "import sys; sys.path.insert(0,'tests/vendor'); import flask, jwt"
chk "selenium va con stub (tests/stubs)" \
  "$PY" -c "import sys; sys.path.insert(0,'tests/stubs'); import selenium, webdriver_manager"
chk "la suite corre sin instalar nada (captcha usa vendor + stub)" \
  bash -c "'$PY' tests/captcha.py | grep -c '^PASS' | grep -qx 13"

echo "== trampa 2: el extract se cortaba por SIGPIPE =="
chk "el extractor verifica el extract completo" tools/extract_kit.sh --self-test
chk "el kit trae manifiesto de checksums" test -f tools/MANIFEST.sha256

echo "== trampa 3: CRLF vs LF =="
chk "todo el codigo del kit usa LF" tools/check_newlines.sh

echo "== trampa 4: parches que no matcheaban =="
chk "el parcheador verifica y revierte" "$PY" tools/fixtool.py --self-test
chk "los fixes estan en el codigo (marcadores)" "$PY" tools/verify_markers.py tools/markers.json

echo "== trampa 5: la DB del bot ensuciaba el kit =="
chk "importar el bot NO crea la DB" "$PY" -c "
import importlib.util, os, sys
os.environ.update({'BOT_TOKEN':'123456:STUB-TOKEN-NO-REAL','API_ID':'12345',
 'API_HASH':'0123456789abcdef0123456789abcdef','ADMIN_ID':'123456789',
 'API_KEY':'testkey_LOCAL_0123456789abcdef'})
sys.path.insert(0,'tests/stubs')
spec=importlib.util.spec_from_file_location('b','bot/telegram_bot_v2.py')
m=importlib.util.module_from_spec(spec); sys.modules['b']=m; spec.loader.exec_module(m)
sys.exit(0 if not os.path.exists(m.DB_PATH) else 1)
"
chk "el kit no tiene bot_data.db ni .env ni .session" bash -c \
  'test -z "$(find . \( -name bot_data.db -o -name .env -o -name "*.session" \) -not -path "./tests/vendor/*" -print)"'

chk "el kit no tiene estado JSON de runtime de la API" bash -c \
  'test -z "$(find . \( -name stats.json -o -name sites.json -o -name proxies.json -o -name users.json \) -not -path "./tests/vendor/*" -not -path "./tools/markers.json" -print)"'

echo "-------------------------------"
if [ "$RC" -eq 0 ]; then
  echo "DOCTOR OK: las 5 trampas estan neutralizadas"
else
  echo "DOCTOR FALLO: alguna trampa volvio"
fi
exit $RC
