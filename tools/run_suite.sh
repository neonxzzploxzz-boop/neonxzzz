#!/usr/bin/env bash
# Corre la suite completa del kit. NO instala nada: las deps van dentro
# (tests/vendor) y selenium va con stub (tests/stubs).
#
#   tools/run_suite.sh            # suite + marcadores + kit limpio
#   tools/run_suite.sh --quick    # solo la suite
#
# Sale con codigo != 0 si: un test falla, el total no es el esperado, el kit
# quedo ensuciado, o falta un fix en el codigo (los marcadores).
set -u
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$KIT" || exit 1
PY="${PYTHON:-python3}"
EXPECT="${EXPECT_CHECKS:-290}"
TESTS="run_main keytest functest audit2 batcheck2 hardening locktest config extra rootcause captcha verdict ronda7 ronda9 ronda10 ronda11 ronda12 ronda13 ronda14 ronda15"
QUICK=0
[ "${1:-}" = "--quick" ] && QUICK=1

RUN="$(mktemp -d)"
export BOT_DB="$RUN/bot_data.db"
export PYTHONDONTWRITEBYTECODE=1

TOTAL=0
BAD=0
for t in $TESTS; do
  OUT="$("$PY" "tests/$t.py" 2>&1)"
  RC=$?
  N="$(printf '%s\n' "$OUT" | grep -cE '^PASS')"
  F="$(printf '%s\n' "$OUT" | grep -cE '^FAIL')"
  TOTAL=$((TOTAL+N))
  if [ "$RC" -ne 0 ] || [ "$F" -ne 0 ]; then
    BAD=$((BAD+1))
    printf '%-12s %s PASS  %s FAIL  rc=%s\n' "$t" "$N" "$F" "$RC"
    printf '%s\n' "$OUT" | grep -E '^FAIL' | sed 's/^/    /'
  else
    printf '%-12s %s\n' "$t" "$N"
  fi
done

echo "-------------------------------"
echo "TOTAL=$TOTAL (esperado $EXPECT)"
RC=0
if [ "$TOTAL" -ne "$EXPECT" ]; then
  echo "FALLO: el total de checks no es el esperado"
  RC=1
fi
if [ "$BAD" -ne 0 ]; then
  echo "FALLO: $BAD archivo(s) de tests con checks en rojo"
  RC=1
fi

if [ "$QUICK" -eq 0 ]; then
  echo "-- marcadores (los fixes tienen que estar en el codigo) --"
  if ! "$PY" tools/verify_markers.py tools/markers.json; then
    echo "FALLO: falta algun fix en el codigo"
    RC=1
  fi
  echo "-- kit limpio --"
  STRAY="$(find . \( -name 'bot_data.db' -o -name '.env' -o -name '*.session' \
    -o -name 'stats.json' -o -name 'sites.json' -o -name 'proxies.json' \
    -o -name 'users.json' \) -not -path './tests/vendor/*' -not -path './tools/markers.json' -print)"
  if [ -n "$STRAY" ]; then
    echo "FALLO: el kit quedo sucio:"
    echo "$STRAY" | sed 's/^/    /'
    RC=1
  else
    echo "OK: sin DB, .env, .session ni estado JSON de runtime"
  fi
fi

exit $RC
