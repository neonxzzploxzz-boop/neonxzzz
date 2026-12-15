#!/usr/bin/env bash
# Extrae el kit SIN el SIGPIPE del "unzip | head", y verifica que salio COMPLETO.
#
# Trampa 2 de la ronda 7: "unzip -q kit.zip -d /tmp/v | head -20" mata el
# unzip por SIGPIPE en cuanto head corta la lectura: el kit queda a medias y
# los tests fallan con "archivo inexistente", sin que se entienda por que.
# Un extract a medias es peor que no extract: parece que trabajo.
#
# Lo que hace este script:
#   1. test de integridad del zip ANTES de extracting (unzip -t)
#   2. extract SIN pipes que corten la lectura
#   3. compara cuantos archivos deberian salir con los que salieron
#   4. si el kit trae manifiesto (tools/MANIFEST.sha256), verifica los checksums
#
#   tools/extract_kit.sh <zip> [destino]
#   tools/extract_kit.sh --self-test
set -u
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SELF_TEST=0
if [ "${1:-}" = "--self-test" ]; then SELF_TEST=1; fi

count_entries() {
  # grep -c LEE TODO el stream: no hay SIGPIPE (a diferencia de head).
  unzip -Z1 "$1" | grep -v '/$' | grep -c .
}

if [ "$SELF_TEST" -eq 1 ]; then
  TMP="$(mktemp -d)"
  SRC="$TMP/src"; DST="$TMP/dst"
  mkdir -p "$SRC"
  i=0
  while [ $i -lt 2500 ]; do
    printf 'contenido %s\n' "$i" > "$SRC/archivo_$i.txt"
    i=$((i+1))
  done
  (cd "$SRC" && zip -q -r "$TMP/kit.zip" .)
  ZIP="$TMP/kit.zip"
  EXPECTED="$(count_entries "$ZIP")"
  OUT="$("$0" "$ZIP" "$DST")"
  RC=$?
  ACTUAL="$(find "$DST" -type f | grep -c .)"
  echo "$OUT"
  if [ "$RC" -ne 0 ]; then
    echo "FALLO: el extract de prueba devolvio rc=$RC"
    exit 1
  fi
  if [ "$EXPECTED" != "$ACTUAL" ]; then
    echo "FALLO: esperaba $EXPECTED archivos y salieron $ACTUAL"
    exit 1
  fi
  echo "SELFTEST OK: extract completo ($ACTUAL archivos) y conteo verificado"
  # y el punto de la trampa: el pipe con head SI trunca
  TRUNC="$(unzip -q "$ZIP" -d "$TMP/trunc" 2>/dev/null | head -1; find "$TMP/trunc" -type f | grep -c .)"
  if [ "$TRUNC" -lt "$EXPECTED" ]; then
    echo "confirmado: 'unzip | head' deja el kit a medias ($TRUNC de $EXPECTED) -- por eso este script existe"
  else
    echo "nota: esta vez el pipe llego a vaciarse solo ($TRUNC de $EXPECTED); con el zip de la ronda 7 SI se truncaba"
  fi
  exit 0
fi

ZIP="${1:-}"
DEST="${2:-.}"
if [ -z "$ZIP" ]; then
  echo "uso: tools/extract_kit.sh <zip> [destino]" >&2
  exit 2
fi
if [ ! -f "$ZIP" ]; then
  echo "no existe el zip: $ZIP" >&2
  exit 2
fi

echo "[1/4] test de integridad del zip"
if ! unzip -t "$ZIP" > /tmp/kit_unzip_test.log 2>&1; then
  echo "el zip esta corrupto:" >&2
  tail -20 /tmp/kit_unzip_test.log >&2
  exit 1
fi

EXPECTED="$(count_entries "$ZIP")"
echo "      $EXPECTED archivos en el zip"

echo "[2/4] extract (sin pipes)"
mkdir -p "$DEST"
unzip -q -o "$ZIP" -d "$DEST"
RC=$?
if [ $RC -ne 0 ]; then
  echo "fallo el extract (rc=$RC)" >&2
  exit 1
fi

echo "[3/4] verificacion del conteo"
ACTUAL="$(find "$DEST" -type f | grep -c .)"
echo "      salieron $ACTUAL archivos"
if [ "$EXPECTED" != "$ACTUAL" ]; then
  echo "EXTRACT INCOMPLETO: faltan $((EXPECTED-ACTUAL)) archivos" >&2
  echo "no sigas: el kit esta a medias" >&2
  exit 1
fi

echo "[4/4] checksums (si el kit trae manifiesto)"
# Con "v*": el kit se renumera con cada ronda (v5, v6, ...) y el script
# tiene que encontrar la carpeta sea cual sea la version.
KITDIR="$(find "$DEST" -maxdepth 2 -type d -name 'autoshopify_bot_v4_check_v*' | grep -c .)"
if [ "$KITDIR" -gt 0 ]; then
  FOUND="$(find "$DEST" -maxdepth 2 -type d -name 'autoshopify_bot_v4_check_v*' | grep .)"
  if [ -f "$FOUND/tools/MANIFEST.sha256" ]; then
    (cd "$FOUND" && tools/verify_kit.sh) || exit 1
  else
    echo "      (sin manifiesto: kit sin verificar)"
  fi
fi

echo "listo: kit completo en $DEST"
