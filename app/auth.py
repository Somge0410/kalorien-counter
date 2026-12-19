"""Passwort-Hashing (scrypt) und Schutz gegen Passwort-Raten."""

import base64
import hashlib
import hmac
import secrets
import threading
import time

_N, _R, _P = 2**14, 8, 1


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt_b64),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# Wird geprüft, wenn es den Benutzer nicht gibt – damit dauert ein Fehlversuch immer gleich lang.
DUMMY_HASH = hash_password(secrets.token_hex(16))


def session_marker(password_hash: str) -> str:
    """Kurzer Fingerabdruck des Passwort-Hashes. Ändert sich das Passwort, werden alte Logins ungültig."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def new_token() -> str:
    """Zufälliger Schlüssel für den Health-Kurzbefehl."""
    return "kal_" + secrets.token_urlsafe(24)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


class LoginLimiter:
    """Sperrt eine IP nach zu vielen Fehlversuchen für eine Weile."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 15 * 60):
        self.max_failures = max_failures
        self.window = window_seconds
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        recent = [t for t in self._failures.get(key, []) if now - t < self.window]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def blocked_for(self, key: str) -> int:
        """Sekunden, die die IP noch gesperrt ist (0 = nicht gesperrt)."""
        now = time.monotonic()
        with self._lock:
            recent = self._recent(key, now)
            if len(recent) < self.max_failures:
                return 0
            return int(self.window - (now - recent[-self.max_failures])) + 1

    def failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._recent(key, now)
            self._failures.setdefault(key, []).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        """Hebt alle Sperren auf (z. B. nachdem ein Passwort neu gesetzt wurde)."""
        with self._lock:
            self._failures.clear()
