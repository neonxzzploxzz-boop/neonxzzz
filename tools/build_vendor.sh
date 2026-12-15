#!/usr/bin/env bash
# Regenera tests/vendor (las deps de la suite, DENTRO del kit).
#
# El sandbox borra /usr y se lleva flask, pyjwt, selenium y webdriver-manager:
# por eso la suite NO depende del sistema (trampa 1 de la ronda 7 atacada
# de raiz). Las deps que hacen falta van vendorizadas en tests/vendor y
# selenium va con un stub (tests/stubs) porque los checks del solver usan un
# driver falso: no necesitan selenium real.
#
#   tools/build_vendor.sh
set -u
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$KIT" || exit 1
PY="${PYTHON:-python3}"
DEST="tests/vendor"

echo "regenerando $DEST"
rm -rf "$DEST"
mkdir -p "$DEST"
# Las MISMAS versiones que api/requirements.txt: los tests tienen que correr
# con lo que corre en produccion, no con otra cosa.
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.org/simple}" \
  "$PY" -m pip install --quiet --target "$DEST" 'Flask==3.0.0' 'PyJWT==2.8.0' || exit 1

# Los .so son de una version de Python concreta: si el kit se usa en otra,
# no cargan. Se borran y markupsafe cae a su version pura (mas portable).
find "$DEST" -name '*.so' -delete
find "$DEST" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null

echo "listo: $(du -sh "$DEST" | cut -f1)"
echo "recorda regenerar el manifiesto: tools/verify_kit.sh --build"
