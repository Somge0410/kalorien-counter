#!/usr/bin/env bash
# Holt die neueste Version von GitHub und startet die App neu.
# Aufruf auf dem Pi:  bash ~/kalorien/deploy/update.sh
set -euo pipefail

main() {
  local app_dir
  app_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  cd "$app_dir"

  echo "==> Neueste Version von GitHub holen"
  git pull --ff-only

  echo "==> Python-Pakete aktualisieren"
  .venv/bin/pip install -q -r requirements.txt

  echo "==> App neu starten"
  sudo systemctl restart kalorien
  sleep 3
  if systemctl is-active --quiet kalorien; then
    echo "Fertig – läuft jetzt mit: $(git log -1 --format='%h %s (%cd)' --date=format:'%d.%m.%Y')"
  else
    echo "Die App ist nicht gestartet. Fehlermeldungen:"
    sudo journalctl -u kalorien -n 30 --no-pager
    exit 1
  fi
}

# Alles in main(), damit bash das Skript komplett einliest, bevor git pull es ersetzt.
main "$@"
exit
