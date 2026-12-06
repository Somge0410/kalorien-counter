"""SQLite-Datenbank: eine Datei unter data/kalorien.db."""

import sqlite3
from collections.abc import Iterator

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name  TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    daily_goal    INTEGER NOT NULL DEFAULT 2000,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS meals (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    eaten_at    TEXT NOT NULL,              -- Ortszeit 'YYYY-MM-DDTHH:MM'
    meal_type   TEXT NOT NULL,              -- fruehstueck | mittag | abend | snack
    description TEXT,                       -- Beschreibung vom Nutzer
    image_file  TEXT,                       -- Dateiname in data/images
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | error
    error       TEXT,
    is_food     INTEGER,
    dish_name   TEXT,
    kcal        INTEGER,                    -- gültiger Wert (ggf. manuell korrigiert)
    kcal_ai     INTEGER,                    -- Schätzung der KI
    kcal_min    INTEGER,
    kcal_max    INTEGER,
    protein_g   REAL,
    carbs_g     REAL,
    fat_g       REAL,
    confidence  TEXT,
    items_json  TEXT,
    ai_notes    TEXT,
    ai_model    TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT
);

CREATE INDEX IF NOT EXISTS meals_user_time ON meals(user_id, eaten_at);

-- Einstellungen für alle Benutzer (z. B. KI-Modell); fehlt ein Wert, gilt die .env
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def get_db() -> Iterator[sqlite3.Connection]:
    """FastAPI-Abhängigkeit: eine Verbindung pro Anfrage."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
