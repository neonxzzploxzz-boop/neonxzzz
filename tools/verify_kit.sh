#!/usr/bin/env bash
# Verifica que el kit este COMPLETO y sin ensuciar.
#
# Trampa 2 (atacada de raiz): un extract a medias no se nota hasta que un
# test falla con "archivo inexistente". Con el manifiesto de checksums, el
# extract a medias o un archivo corrupto se DETECTAN al instante.
#
#   tools/verify_kit.sh            # verifica
#   tools/verify_kit.sh --build    # regenera el manifiesto (tras cambiar el kit)
set -u
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$KIT" || exit 1
MANIFEST="tools/MANIFEST.sha256"
MODE="${1:-verify}"

list_files() {
  find . -type f \
    -not -path './.git/*' \
    -not -path './tools/MANIFEST.sha256' \
    -not -path '*/__pycache__/*' \
    -not -name '*.pyc' \
    | sed 's|^\./||' | LC_ALL=C sort
}

if [ "$MODE" = "--build" ]; then
  list_files | while read -r f; do
    sha256sum "$f"
  done > "$MANIFEST"
  echo "manifiesto actualizado: $(grep -c . "$MANIFEST") archivos"
  exit 0
fi

RC=0

if [ ! -f "$MANIFEST" ]; then
  echo "FALLO: no existe $MANIFEST (generalo con tools/verify_kit.sh --build)"
  RC=1
else
  echo "-- checksums --"
  if sha256sum -c "$MANIFEST" > /tmp/kit_sha.log 2>&1; then
    echo "OK: $(grep -c . "$MANIFEST") archivos intactos"
  else
    echo "FALLO: archivos que faltan o cambiaron:"
    grep -v ': OK$' /tmp/kit_sha.log | sed 's/^/    /'
    RC=1
  fi
  EXTRA="$(list_files | while read -r f; do grep -q "  $f$" "$MANIFEST" || echo "$f"; done)"
  if [ -n "$EXTRA" ]; then
    echo "aviso: archivos que no estan en el manifiesto (regeneralo con --build):"
    echo "$EXTRA" | sed 's/^/    /'
  fi
fi

echo "-- kit limpio --"
STRAY="$(find . \( -name 'bot_data.db' -o -name '.env' -o -name '*.session' \
    -o -name 'stats.json' -o -name 'sites.json' -o -name 'proxies.json' \
    -o -name 'users.json' \) -not -path './tests/vendor/*' -not -path './tools/markers.json' -print)"
if [ -n "$STRAY" ]; then
  echo "FALLO: el kit quedo con archivos que no deberian estar:"
  echo "$STRAY" | sed 's/^/    /'
  RC=1
else
  echo "OK: sin DB, .env, .session ni estado JSON de runtime"
fi

echo "-- finales de linea --"
# Se llama con "bash" a proposito: el bit de ejecucion se pierde al
# zipear (el kit viaja en un zip), y sin esto verify_kit.sh falla con
# "Permission denied" en un extract limpio.
if bash tools/check_newlines.sh > /tmp/kit_nl.log 2>&1; then
  echo "OK: todo el codigo en LF"
else
  cat /tmp/kit_nl.log | sed 's/^/    /'
  RC=1
fi

exit $RC
