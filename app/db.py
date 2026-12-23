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
    sex           TEXT,                     -- m | w (für den Grundumsatz)
    birth_year    INTEGER,
    height_cm     INTEGER,
    health_token_hash TEXT,                 -- Schlüssel für den Health-Kurzbefehl (nur als Hash)
    protein_goal_g INTEGER,                 -- Eiweißziel pro Tag (optional)
    target_weight_kg REAL,                  -- Zielgewicht (optional)
    target_start_kg  REAL,                  -- Gewicht, als das Ziel gesetzt wurde (für den Fortschritt)
    target_set_on    TEXT,
    target_milestones TEXT,                 -- schon gemeldete Meilensteine zum Zielgewicht (JSON-Liste)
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
    fiber_g     REAL,                       -- Ballaststoffe
    sugar_g     REAL,                       -- Zucker („davon Zucker“, Teil der Kohlenhydrate)
    confidence  TEXT,
    items_json  TEXT,
    ai_notes    TEXT,
    ai_model    TEXT,
    ai_cost_usd REAL,                       -- ungefähre KI-Kosten dieser Mahlzeit (alle Schätzungen)
    recipe_id   INTEGER REFERENCES recipes(id) ON DELETE SET NULL,  -- aus „Meine Gerichte“ eingetragen
    shared_from INTEGER,                    -- „Gemeinsam gegessen“: id der Mahlzeit, von der das hier eine Kopie ist
    share_factor REAL,                      -- … und die Portion im Vergleich dazu (0,5 = halb so viel)
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT
);

CREATE INDEX IF NOT EXISTS meals_user_time ON meals(user_id, eaten_at);

-- Einstellungen für alle Benutzer (z. B. KI-Modell); fehlt ein Wert, gilt die .env
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Aktivität und Gewicht pro Tag (aus Apple Health per Kurzbefehl oder von Hand eingetragen)
CREATE TABLE IF NOT EXISTS health_days (
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day          TEXT NOT NULL,             -- 'YYYY-MM-DD'
    active_kcal  INTEGER,                   -- Aktive Energie (Bewegung, Sport)
    resting_kcal INTEGER,                   -- Ruheenergie laut Health (nur genutzt, wenn Körperdaten fehlen)
    steps        INTEGER,
    weight_kg    REAL,
    body_fat_pct REAL,                      -- Körperfett in % (Waage, Bioimpedanz – ungenau)
    lean_mass_kg REAL,                      -- Magermasse (fettfreie Masse) in kg
    source       TEXT,                      -- app | kurzbefehl
    updated_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, day)
);

-- Wochenberichte der KI (eine Zeile pro Benutzer und Woche)
CREATE TABLE IF NOT EXISTS reports (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    week_start  TEXT NOT NULL,              -- Montag 'YYYY-MM-DD'
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | error
    error       TEXT,
    stats_json  TEXT,                       -- Wochenzahlen zum Zeitpunkt des Berichts
    report_json TEXT,                       -- Antwort der KI
    ai_model    TEXT,
    seen_at     TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, week_start)
);

-- Jede KI-Anfrage mit Tokens und ungefähren Kosten (Listenpreis) – für die Kostenübersicht
-- Monatsberichte: Vergleich mit den Vormonaten und Auswirkungen auf die Gesundheit
CREATE TABLE IF NOT EXISTS month_reports (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    month       TEXT NOT NULL,              -- 'YYYY-MM'
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | error
    error       TEXT,
    stats_json  TEXT,                       -- Monatszahlen zum Zeitpunkt des Berichts
    report_json TEXT,                       -- Antwort der KI
    ai_model    TEXT,
    seen_at     TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, month)
);

CREATE TABLE IF NOT EXISTS ai_usage (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    kind          TEXT NOT NULL,            -- meal | report
    ref_id        INTEGER,                  -- Mahlzeit bzw. Bericht
    model         TEXT,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd      REAL NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL             -- Ortszeit 'YYYY-MM-DDTHH:MM:SS'
);

CREATE INDEX IF NOT EXISTS ai_usage_time ON ai_usage(created_at);

-- Geräte, die Mitteilungen bekommen (Web Push)
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    endpoint   TEXT NOT NULL UNIQUE,            -- Adresse beim Mitteilungsdienst (Apple, Google, Mozilla)
    p256dh     TEXT NOT NULL,                   -- Schlüssel des Geräts
    auth       TEXT NOT NULL,
    device     TEXT,                            -- z. B. „iPhone“
    created_at TEXT NOT NULL,                   -- Ortszeit
    last_ok_at TEXT,
    last_error TEXT
);

-- „Meine Gerichte“: eigene Gerichte aus Zutaten mit Standardmengen und Nährwerten pro 100 g/ml
CREATE TABLE IF NOT EXISTS recipes (
    id               INTEGER PRIMARY KEY,
    user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name             TEXT NOT NULL,
    ingredients_json TEXT NOT NULL,         -- [{name, amount, unit, kcal_100, protein_100, carbs_100, fat_100, source, code, note}]
    times_used       INTEGER NOT NULL DEFAULT 0,
    last_used_at     TEXT,                  -- Ortszeit
    created_at       TEXT NOT NULL,         -- Ortszeit
    updated_at       TEXT
);

-- Zwischenspeicher für Open Food Facts (data_json NULL = Barcode unbekannt)
CREATE TABLE IF NOT EXISTS products (
    code       TEXT PRIMARY KEY,
    data_json  TEXT,
    fetched_at TEXT NOT NULL
);

-- Eigene Produkte: Nährwerttabelle abfotografiert, weil Open Food Facts den Barcode nicht kennt
CREATE TABLE IF NOT EXISTS own_products (
    code       TEXT PRIMARY KEY,
    data_json  TEXT NOT NULL,
    user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Korrekturen an Zutaten der KI-Schätzung – fließen als Hinweise in künftige Schätzungen ein
CREATE TABLE IF NOT EXISTS item_corrections (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    meal_id     INTEGER NOT NULL REFERENCES meals(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    name_key    TEXT NOT NULL,          -- vereinheitlicht: „Kichererbsen, gekocht“ → „kichererbsen“
    unit        TEXT NOT NULL,          -- g | ml | x (Vielfaches der Portion)
    base_amount REAL NOT NULL,          -- 0 = nachträglich ergänzt
    amount      REAL NOT NULL,          -- 0 = weggelassen
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS item_corrections_user ON item_corrections(user_id, name_key);
"""

# Spalten, die nach der ersten Version dazugekommen sind – werden in bestehende Datenbanken eingefügt.
ADDED_USER_COLUMNS = {
    "push_details": "INTEGER NOT NULL DEFAULT 1",
    "protein_goal_g": "INTEGER",
    "sex": "TEXT",
    "birth_year": "INTEGER",
    "height_cm": "INTEGER",
    "health_token_hash": "TEXT",
    "target_weight_kg": "REAL",
    "target_start_kg": "REAL",
    "target_set_on": "TEXT",
    "target_milestones": "TEXT",
}


ADDED_MEAL_COLUMNS = {
    "fiber_g": "REAL",
    "sugar_g": "REAL",
    "ai_cost_usd": "REAL",
    "recipe_id": "INTEGER REFERENCES recipes(id) ON DELETE SET NULL",
    "shared_from": "INTEGER",
    "share_factor": "REAL",
}


ADDED_HEALTH_COLUMNS = {
    "body_fat_pct": "REAL",
    "lean_mass_kg": "REAL",
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, columns in (
        ("users", ADDED_USER_COLUMNS),
        ("meals", ADDED_MEAL_COLUMNS),
        ("health_days", ADDED_HEALTH_COLUMNS),
    ):
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if not existing:
            continue  # Tabelle gibt es noch nicht – legt das Schema gleich vollständig an
        for name, declaration in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")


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
        # Alte Datenbanken zuerst ergänzen: das Schema unten legt nur fehlende Tabellen an.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone():
            _migrate(conn)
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
