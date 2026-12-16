"""Einstellungen – kommen aus Umgebungsvariablen bzw. der Datei .env im Projektordner."""

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


def _load_dotenv(path: Path) -> None:
    """Minimaler .env-Leser (KEY=VALUE pro Zeile). Echte Umgebungsvariablen haben Vorrang."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


_load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.environ.get("KALORIEN_DATA_DIR") or BASE_DIR / "data").resolve()
IMAGE_DIR = DATA_DIR / "images"
DB_PATH = DATA_DIR / "kalorien.db"

# KI-Modell und Denktiefe (low | medium | high). Leer lassen = Standard des Modells.
MODEL = os.environ.get("KALORIEN_MODEL", "claude-opus-5-5").strip()
EFFORT = os.environ.get("KALORIEN_EFFORT", "medium").strip()

# Nur für Tests: liefert feste Fantasiewerte statt die KI zu fragen (kostet nichts).
FAKE_AI = os.environ.get("KALORIEN_FAKE_AI") == "1"

# Wochenberichte montags automatisch erstellen (0 = nur auf Knopfdruck in der App)
AUTO_REPORTS = os.environ.get("KALORIEN_AUTO_REPORTS", "1") != "0"

# Datensicherung: jede Nacht Datenbank + Fotos kopieren (0 = aus). Ordner leer = data/backups
AUTO_BACKUP = os.environ.get("KALORIEN_AUTO_BACKUP", "1") != "0"
_backup_dir = os.environ.get("KALORIEN_BACKUP_DIR", "").strip()
BACKUP_DIR = Path(_backup_dir).expanduser().resolve() if _backup_dir else DATA_DIR / "backups"
BACKUP_DIR_CUSTOM = bool(_backup_dir)
BACKUP_KEEP = max(1, int(os.environ.get("KALORIEN_BACKUP_KEEP", "").strip() or 14))

# Mitteilungen (Web Push): Absender-Angabe in der Unterschrift, mailto:… oder https://…
# Leer = die https-Adresse, über die die App geöffnet wird (z. B. die Tailscale-Adresse)
PUSH_CONTACT = os.environ.get("KALORIEN_PUSH_CONTACT", "").strip()

# Auf 1 setzen, wenn die Seite ausschließlich über HTTPS erreichbar ist (z. B. via Tailscale).
HTTPS_ONLY = os.environ.get("KALORIEN_HTTPS_ONLY") == "1"

SESSION_DAYS = int(os.environ.get("KALORIEN_SESSION_DAYS", "90"))
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def secret_key() -> str:
    """Schlüssel zum Signieren der Login-Cookies. Wird beim ersten Start erzeugt und gespeichert."""
    key = os.environ.get("KALORIEN_SECRET_KEY")
    if key:
        return key
    path = DATA_DIR / "secret_key"
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(48)
    path.write_text(key, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key
