"""Mitteilungen aufs Handy (Web Push), z. B. wenn montags der Wochenbericht fertig ist.

So läuft es: Das Handy meldet sich einmal an (Adresse beim Mitteilungsdienst von Apple, Google
oder Mozilla plus zwei Schlüssel). Zum Senden verschlüsselt der Pi die Nachricht für genau dieses
Gerät (aes128gcm, RFC 8291), unterschreibt die Anfrage mit seinem eigenen Schlüssel (VAPID,
RFC 8292) und schickt sie an den Mitteilungsdienst. Der kann den Inhalt nicht lesen.
"""

import base64
import json
import logging
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config

try:  # optional: ohne die Pakete gibt es eben keine Mitteilungen
    import http_ece
    import py_vapid
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
except ImportError:  # pragma: no cover
    http_ece = py_vapid = None

log = logging.getLogger("kalorien.push")

KEY_FILE = config.DATA_DIR / "vapid_private.pem"
# Nur an echte Mitteilungsdienste senden (der Pi schickt sonst nirgendwohin)
ALLOWED_HOSTS = ("push.apple.com", "googleapis.com", "push.services.mozilla.com", "notify.windows.com")
FALLBACK_SUBJECT = "mailto:kalorien@example.com"

_vapid = None


class PushError(Exception):
    pass


def available() -> bool:
    return http_ece is not None


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    text = text.strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _keys():
    """Schlüsselpaar des Pi, wird beim ersten Mal erzeugt und in data/ gespeichert."""
    global _vapid
    if _vapid is None:
        if not available():
            raise PushError("Auf dem Pi fehlen die Pakete für Mitteilungen – bitte das Update einspielen.")
        if KEY_FILE.is_file():
            _vapid = py_vapid.Vapid02.from_file(str(KEY_FILE))
        else:
            vapid = py_vapid.Vapid02()
            vapid.generate_keys()
            KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
            vapid.save_key(str(KEY_FILE))
            try:
                os.chmod(KEY_FILE, 0o600)
            except OSError:
                pass
            _vapid = vapid
    return _vapid


def public_key() -> str:
    """Öffentlicher Schlüssel für pushManager.subscribe (applicationServerKey)."""
    raw = _keys().public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return _b64url(raw)


def check_endpoint(endpoint: str) -> bool:
    parts = urllib.parse.urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def check_keys(p256dh: str, auth: str) -> bool:
    try:
        return len(_b64url_decode(p256dh)) == 65 and len(_b64url_decode(auth)) == 16
    except (ValueError, TypeError):
        return False


def device_label(user_agent: str) -> str:
    ua = user_agent or ""
    for pattern, label in (
        (r"iPhone", "iPhone"),
        (r"iPad", "iPad"),
        (r"Android", "Android"),
        (r"Macintosh", "Mac"),
        (r"Windows", "Windows-PC"),
        (r"Linux", "Linux"),
    ):
        if re.search(pattern, ua):
            return label
    return "Gerät"


def remember_origin(conn: sqlite3.Connection, origin: str | None) -> None:
    """Die https-Adresse der App dient als Absender-Angabe (sub) in der Unterschrift."""
    if not origin:
        return
    parts = urllib.parse.urlsplit(origin)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost"):
        return
    conn.execute(
        "INSERT INTO settings (key, value) VALUES ('push_origin', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (f"https://{parts.netloc}",),
    )


def subject(conn: sqlite3.Connection) -> str:
    if config.PUSH_CONTACT:
        return config.PUSH_CONTACT
    row = conn.execute("SELECT value FROM settings WHERE key = 'push_origin'").fetchone()
    return row["value"] if row else FALLBACK_SUBJECT


def encrypt(payload: bytes, p256dh: str, auth: str) -> bytes:
    """Verschlüsselt die Nachricht für ein Gerät (Content-Encoding: aes128gcm)."""
    return http_ece.encrypt(
        payload,
        salt=os.urandom(16),
        private_key=ec.generate_private_key(ec.SECP256R1()),
        dh=_b64url_decode(p256dh),
        auth_secret=_b64url_decode(auth),
        version="aes128gcm",
    )


def _post(endpoint: str, body: bytes, headers: dict) -> tuple[int, str]:
    request = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, ""
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(300).decode("utf-8", "replace")


def send_one(conn: sqlite3.Connection, sub: sqlite3.Row, message: dict, ttl: int = 2 * 86400) -> str:
    """Schickt eine Mitteilung an ein Gerät. Ergebnis: 'ok', 'removed' (abgemeldet) oder 'error'."""
    if not check_endpoint(sub["endpoint"]):
        conn.execute("DELETE FROM push_subscriptions WHERE id = ?", (sub["id"],))
        return "removed"
    parts = urllib.parse.urlsplit(sub["endpoint"])
    headers = _keys().sign(
        {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": subject(conn)}
    )
    headers.update(
        {
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(ttl),
            "Urgency": "normal",
        }
    )
    body = encrypt(json.dumps(message, ensure_ascii=False).encode("utf-8"), sub["p256dh"], sub["auth"])
    try:
        status, detail = _post(sub["endpoint"], body, headers)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        status, detail = 0, f"Keine Verbindung zum Mitteilungsdienst ({exc})"
    if 200 <= status < 300:
        conn.execute(
            "UPDATE push_subscriptions SET last_ok_at = datetime('now', 'localtime'), last_error = NULL WHERE id = ?",
            (sub["id"],),
        )
        return "ok"
    if status in (404, 410):  # Gerät hat sich abgemeldet oder die App wurde vom Home-Bildschirm gelöscht
        conn.execute("DELETE FROM push_subscriptions WHERE id = ?", (sub["id"],))
        log.info("Mitteilungs-Anmeldung %s entfernt (%s)", sub["id"], status)
        return "removed"
    error = f"Fehler {status}: {detail.strip()[:200]}" if status else detail
    conn.execute("UPDATE push_subscriptions SET last_error = ? WHERE id = ?", (error, sub["id"]))
    log.warning("Mitteilung an Anmeldung %s fehlgeschlagen: %s", sub["id"], error)
    return "error"


def send_to_user(conn: sqlite3.Connection, user_id: int, title: str, body: str, url: str = "/", tag: str = "") -> dict:
    """Schickt eine Mitteilung an alle Geräte eines Benutzers."""
    result = {"sent": 0, "removed": 0, "failed": 0, "errors": []}
    if not available():
        return result
    message = {"title": title, "body": body, "url": url, "tag": tag}
    subs = conn.execute("SELECT * FROM push_subscriptions WHERE user_id = ?", (user_id,)).fetchall()
    for sub in subs:
        try:
            outcome = send_one(conn, sub, message)
        except Exception as exc:  # eine kaputte Anmeldung soll die anderen nicht aufhalten
            log.exception("Mitteilung an Anmeldung %s fehlgeschlagen", sub["id"])
            conn.execute("UPDATE push_subscriptions SET last_error = ? WHERE id = ?", (str(exc)[:200], sub["id"]))
            outcome = "error"
        if outcome == "ok":
            result["sent"] += 1
        elif outcome == "removed":
            result["removed"] += 1
        else:
            result["failed"] += 1
            row = conn.execute("SELECT last_error FROM push_subscriptions WHERE id = ?", (sub["id"],)).fetchone()
            if row and row["last_error"]:
                result["errors"].append(row["last_error"])
    conn.commit()
    return result
