#!/usr/bin/env bash
# Installiert (oder aktualisiert) das Kalorien-Tagebuch auf einem Raspberry Pi.
# Aufruf im Projektordner:  bash deploy/install.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="$(id -un)"
PORT="${PORT:-8000}"
SERVICE="kalorien"

if [ "$(id -u)" -eq 0 ]; then
  echo "Bitte als normaler Benutzer starten (ohne sudo) – das Skript fragt selbst nach sudo, wo nötig."
  exit 1
fi

cd "$APP_DIR"

echo "==> Systempakete installieren"
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip git

python3 - <<'PYCHECK'
import sys
if sys.version_info < (3, 11):
    sys.exit(f"Python 3.11 oder neuer wird gebraucht (gefunden: {sys.version.split()[0]}). "
             "Bitte Raspberry Pi OS 'Bookworm' oder neuer verwenden.")
PYCHECK

echo "==> Python-Umgebung einrichten (dauert beim ersten Mal ein paar Minuten)"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo "==> Konfiguration"
mkdir -p data
if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  read -r -s -p "Anthropic API-Schlüssel einfügen (beginnt mit sk-ant-, bleibt unsichtbar): " API_KEY
  echo
  if [ -n "$API_KEY" ]; then
    sed -i "s|^ANTHROPIC_API_KEY=.*|ANTHROPIC_API_KEY=${API_KEY}|" .env
  else
    echo "   Kein Schlüssel eingegeben – bitte später in $APP_DIR/.env eintragen."
  fi
else
  echo "   .env existiert schon – bleibt unverändert."
fi

USER_COUNT="$(.venv/bin/python -c 'from app import db; db.init(); c = db.connect(); print(c.execute("SELECT COUNT(*) FROM users").fetchone()[0])')"
if [ "$USER_COUNT" = "0" ]; then
  echo "==> Ersten Benutzer anlegen"
  .venv/bin/python manage.py add-user
  read -r -p "Noch einen Benutzer anlegen (z. B. für deine Frau)? [j/N] " MORE
  if [[ "$MORE" =~ ^[jJyY] ]]; then
    .venv/bin/python manage.py add-user
  fi
fi

echo "==> Systemdienst einrichten (startet automatisch beim Hochfahren)"
sudo tee "/etc/systemd/system/${SERVICE}.service" >/dev/null <<UNIT
[Unit]
Description=Kalorien-Tagebuch
After=network-online.target
Wants=network-online.target

[Service]
User=${APP_USER}
WorkingDirectory=${APP_DIR}
ExecStart=${APP_DIR}/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --no-server-header
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=${APP_DIR}/data

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE}" >/dev/null 2>&1
sudo systemctl restart "${SERVICE}"

sleep 3
if systemctl is-active --quiet "${SERVICE}"; then
  IP="$(hostname -I | awk '{print $1}')"
  echo
  echo "Fertig! Das Kalorien-Tagebuch läuft:"
  echo "   http://$(hostname).local:${PORT}"
  echo "   http://${IP}:${PORT}"
  echo
  echo "Logs ansehen:   journalctl -u ${SERVICE} -f"
else
  echo "Der Dienst ist nicht gestartet. Fehlermeldungen:"
  sudo journalctl -u "${SERVICE}" -n 30 --no-pager
  exit 1
fi
