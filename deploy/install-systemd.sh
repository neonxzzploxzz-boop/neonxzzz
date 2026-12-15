#!/usr/bin/env bash
# ============================================================
# Instala y habilita los servicios systemd del bot y de la API.
#
#   sudo bash deploy/install-systemd.sh [usuario] [base_dir]
#
# Por defecto: usuario = el que invoca, base = /opt/autoshopify
# ============================================================
set -euo pipefail

BASE="${2:-/opt/autoshopify}"
DEPLOY_USER="${1:-$(id -un)}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die() { echo "[ERROR] $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Correrlo con sudo."

[ -d "$BASE/bot" ] || die "No existe $BASE/bot. Copia el kit ahi primero."
[ -d "$BASE/api" ] || die "No existe $BASE/api. Copia el repo de la API ahi primero."

[ -x "$BASE/bot/venv/bin/python" ] || die "Falta el venv del bot:
  cd $BASE/bot && python3 -m venv venv && ./venv/bin/pip install -r requirements.txt"

[ -x "$BASE/api/venv/bin/python" ] || die "Falta el venv de la API:
  cd $BASE/api && python3 -m venv venv && ./venv/bin/pip install -r requirements.txt"

id -u "$DEPLOY_USER" >/dev/null 2>&1 || die "El usuario $DEPLOY_USER no existe."

[ -f "$BASE/bot/.env" ] || die "Falta $BASE/bot/.env"
[ -f "$BASE/api/.env" ] || die "Falta $BASE/api/.env"

echo "Instalando servicios (usuario=$DEPLOY_USER, base=$BASE)..."
for unit in autoshopify-api autoshopify-bot; do
    sed -e "s|__USER__|$DEPLOY_USER|g" -e "s|__BASE__|$BASE|g" \
        "$SCRIPT_DIR/$unit.service" > "/etc/systemd/system/$unit.service"
    echo "  /etc/systemd/system/$unit.service"
done

systemctl daemon-reload
systemctl enable autoshopify-api.service autoshopify-bot.service
systemctl restart autoshopify-api.service
sleep 3
systemctl restart autoshopify-bot.service

echo
echo "== Estado =="
systemctl --no-pager --lines=0 status autoshopify-api.service autoshopify-bot.service || true
echo
echo "Logs del bot: journalctl -u autoshopify-bot.service -f"
echo "Logs de la API: journalctl -u autoshopify-api.service -f"
