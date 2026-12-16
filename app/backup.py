"""Datensicherung: jede Nacht eine Kopie der Datenbank und der Fotos in einen Sicherungsordner.

- Datenbank: eine Datei pro Tag (kalorien-JJJJ-MM-TT.db), die neuesten BACKUP_KEEP bleiben
- Fotos: werden einmal in den Ordner images/ kopiert und dort nie gelöscht
- Zusätzlich gibt es die ganze Sicherung als ZIP-Datei zum Herunterladen (Einstellungen)
"""

import logging
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

from . import config, db, push

log = logging.getLogger("kalorien")

PREFIX = "kalorien-"
BACKUP_HOUR = 3  # ab 3 Uhr nachts
TMP_DIR = config.DATA_DIR / "tmp"

RESTORE_TEXT = """Sicherung des Kalorien-Tagebuchs
================================

kalorien.db   alle Benutzer, Mahlzeiten, Aktivität und Wochenberichte
images/       alle Fotos

Wiederherstellen auf dem Raspberry Pi:

  sudo systemctl stop kalorien
  cp kalorien.db ~/kalorien/data/kalorien.db
  rm -f ~/kalorien/data/kalorien.db-wal ~/kalorien/data/kalorien.db-shm
  cp -n images/* ~/kalorien/data/images/
  sudo systemctl start kalorien
"""

_last_error: str | None = None


class BackupError(Exception):
    pass


def snapshot(target: Path) -> None:
    """Konsistente Kopie der Datenbank – auch während die App gerade schreibt."""
    source = sqlite3.connect(config.DB_PATH, timeout=30)
    copy = sqlite3.connect(target)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()


def _folder() -> Path:
    folder = config.BACKUP_DIR
    if config.BACKUP_DIR_CUSTOM and not folder.is_dir():
        # Nicht selbst anlegen: sonst landet die Sicherung unbemerkt auf der SD-Karte statt auf dem Stick
        raise BackupError(f"Der Sicherungsordner {folder} fehlt – ist der USB-Stick eingesteckt?")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _copy_images(target: Path) -> int:
    target.mkdir(exist_ok=True)
    copied = 0
    if not config.IMAGE_DIR.is_dir():
        return 0
    for source in config.IMAGE_DIR.iterdir():
        if not source.is_file():
            continue
        dest = target / source.name
        if dest.is_file() and dest.stat().st_size == source.stat().st_size:
            continue  # Fotos ändern sich nie – schon gesichert
        shutil.copy2(source, dest)
        copied += 1
    return copied


def _prune(folder: Path) -> None:
    snapshots = sorted(folder.glob(f"{PREFIX}*.db"))
    for old in snapshots[: max(0, len(snapshots) - config.BACKUP_KEEP)]:
        old.unlink(missing_ok=True)
    for leftover in folder.glob(f"{PREFIX}*.tmp"):
        leftover.unlink(missing_ok=True)


def create(now: datetime | None = None) -> Path:
    """Sichert jetzt. Eine Sicherung vom selben Tag wird ersetzt."""
    global _last_error
    now = now or datetime.now()
    try:
        folder = _folder()
        target = folder / f"{PREFIX}{now:%Y-%m-%d}.db"
        partial = target.with_suffix(".tmp")
        snapshot(partial)
        partial.replace(target)
        copied = _copy_images(folder / "images")
        _prune(folder)
    except BackupError as exc:
        _last_error = str(exc)
        raise
    except (OSError, sqlite3.Error) as exc:
        _last_error = f"Sicherung fehlgeschlagen: {exc}"
        raise BackupError(_last_error) from exc
    _last_error = None
    log.info("Datensicherung erstellt: %s (%d neue Fotos)", target, copied)
    return target


def run_due(now: datetime | None = None) -> Path | None:
    """Einmal pro Nacht sichern (ab 3 Uhr, oder beim nächsten Start, falls der Pi aus war)."""
    now = now or datetime.now()
    _clean_tmp()
    if not config.AUTO_BACKUP or now.hour < BACKUP_HOUR:
        return None
    if (config.BACKUP_DIR / f"{PREFIX}{now:%Y-%m-%d}.db").is_file():
        return None
    try:
        return create(now)
    except BackupError as exc:
        log.warning("%s", exc)
        warn(str(exc), now)
        return None


def warn(message: str, now: datetime) -> dict | None:
    """Mitteilung aufs Handy an den, der die Sicherung verwaltet (zuerst angelegter Benutzer).

    Höchstens einmal pro Tag – die Sicherung wird bei einem Fehler stündlich neu versucht.
    """
    today = now.date().isoformat()
    try:
        conn = db.connect()
    except sqlite3.Error:
        log.exception("Warnung zur Datensicherung nicht möglich")
        return None
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = 'backup_warned_on'").fetchone()
        if row is not None and row["value"] == today:
            return None
        owner = conn.execute("SELECT MIN(id) FROM users").fetchone()[0]
        if owner is None:
            return None
        conn.execute(
            """INSERT INTO settings (key, value) VALUES ('backup_warned_on', ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
            (today,),
        )
        conn.commit()
        return push.send_to_user(
            conn,
            owner,
            "⚠️ Datensicherung fehlgeschlagen",
            f"{message[:150]} – sie wird stündlich neu versucht.",
            url="/?sicherung=1",
            tag="sicherung",
        )
    except Exception:  # eine Warnung darf nie selbst einen Fehler auslösen
        log.exception("Warnung zur Datensicherung fehlgeschlagen")
        return None
    finally:
        conn.close()


def status() -> dict:
    folder = config.BACKUP_DIR
    snapshots = sorted(folder.glob(f"{PREFIX}*.db")) if folder.is_dir() else []
    last = snapshots[-1] if snapshots else None
    return {
        "enabled": config.AUTO_BACKUP,
        "folder": str(folder),
        "custom_folder": config.BACKUP_DIR_CUSTOM,
        "count": len(snapshots),
        "keep": config.BACKUP_KEEP,
        "last_at": datetime.fromtimestamp(last.stat().st_mtime).isoformat(timespec="minutes") if last else None,
        "error": _last_error,
    }


def build_zip() -> Path:
    """Die ganze Sicherung als ZIP-Datei (Datenbank + Fotos) zum Herunterladen."""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix="sicherung-", suffix=".zip", dir=TMP_DIR)
    os.close(handle)
    archive = Path(name)
    database = archive.with_suffix(".db")
    try:
        snapshot(database)
        with zipfile.ZipFile(archive, "w") as z:
            z.write(database, "kalorien.db", compress_type=zipfile.ZIP_DEFLATED)
            if config.IMAGE_DIR.is_dir():
                for photo in sorted(config.IMAGE_DIR.glob("*.jpg")):
                    z.write(photo, f"images/{photo.name}", compress_type=zipfile.ZIP_STORED)  # JPEG ist schon komprimiert
            z.writestr("LIESMICH.txt", RESTORE_TEXT)
    except BaseException:
        archive.unlink(missing_ok=True)
        raise
    finally:
        database.unlink(missing_ok=True)
    return archive


def _clean_tmp() -> None:
    """Reste abgebrochener Downloads aufräumen."""
    if not TMP_DIR.is_dir():
        return
    cutoff = time.time() - 3600
    for leftover in TMP_DIR.iterdir():
        if leftover.is_file() and leftover.stat().st_mtime < cutoff:
            leftover.unlink(missing_ok=True)
