"""Aktivitäts- und Gewichtsdaten: speichern und Daten aus dem Apple-Health-Kurzbefehl einlesen."""

import math
import re
import sqlite3
from datetime import date, timedelta

# Feld -> (erlaubter Bereich, ganze Zahl?)
FIELDS = {
    "active_kcal": ((1, 10000), True),
    "resting_kcal": ((300, 6000), True),
    "steps": ((1, 200000), True),
    "weight_kg": ((20, 400), False),
}

# Andere Schreibweisen, die der Kurzbefehl schicken darf
ALIASES = {
    "active_kcal": ("active_kcal", "active", "aktiv", "aktive_energie", "activeenergy"),
    "resting_kcal": ("resting_kcal", "resting", "ruheenergie", "restingenergy"),
    "steps": ("steps", "schritte"),
    "weight_kg": ("weight_kg", "weight", "gewicht"),
}
DATE_KEYS = ("date", "datum", "tag", "day")

# Nur Schritte sind in Health ganze Zahlen: Bei ihnen ist "8.432" oder "8,432" ein Tausendertrenner.
# Energie hat in Health immer Nachkommastellen – ein deutsches iPhone schickt 2,884 kcal als "2,884".
THOUSANDS_FIELDS = {"steps"}


def save(conn: sqlite3.Connection, user_id: int, day: date, values: dict, source: str) -> None:
    """Speichert die angegebenen Felder (None löscht ein Feld). Andere Felder des Tages bleiben."""
    values = {k: v for k, v in values.items() if k in FIELDS}
    if not values:
        return
    columns = list(values)
    conn.execute(
        f"""INSERT INTO health_days (user_id, day, {", ".join(columns)}, source, updated_at)
            VALUES (?, ?, {", ".join("?" for _ in columns)}, ?, datetime('now'))
            ON CONFLICT(user_id, day) DO UPDATE SET
              {", ".join(f"{c} = excluded.{c}" for c in columns)},
              source = excluded.source, updated_at = excluded.updated_at""",
        (user_id, day.isoformat(), *values.values(), source),
    )
    conn.execute(
        """DELETE FROM health_days WHERE user_id = ? AND day = ? AND active_kcal IS NULL
           AND resting_kcal IS NULL AND steps IS NULL AND weight_kg IS NULL""",
        (user_id, day.isoformat()),
    )
    conn.commit()


def latest_weight(conn: sqlite3.Connection, user_id: int) -> float | None:
    row = conn.execute(
        """SELECT weight_kg FROM health_days WHERE user_id = ? AND weight_kg IS NOT NULL
           AND day <= ? ORDER BY day DESC LIMIT 1""",
        (user_id, date.today().isoformat()),
    ).fetchone()
    return row["weight_kg"] if row else None


# ---------------------------------------------------------------- Kurzbefehl


def parse_number(value, thousands: bool, combine: str = "sum") -> float | None:
    """Liest Zahlen so, wie Kurzbefehle sie schicken: 523.4, "523,4", "8.432", "72,5 kg", Listen …"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, list):
        numbers = [n for n in (parse_number(v, thousands, combine) for v in value) if n is not None]
    else:
        numbers = []
        for part in re.split(r"[\n;]+", str(value)):
            match = re.search(r"\d[\d.,'\s  ]*", part)
            if match:
                number = _to_float(match.group(0), thousands)
                if number is not None:
                    numbers.append(number)
    if not numbers:
        return None
    return sum(numbers) if combine == "sum" else numbers[0]


def _to_float(text: str, thousands: bool) -> float | None:
    text = re.sub(r"[\s'  ]", "", text).rstrip(".,")
    if "," in text and "." in text:
        decimal = "," if text.rfind(",") > text.rfind(".") else "."
        text = text.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    elif re.fullmatch(r"\d{1,3}([.,]\d{3})+", text) and thousands:
        text = text.replace(".", "").replace(",", "")  # Tausenderpunkte: 8.432 Schritte
    else:
        text = text.replace(",", ".")
        if text.count(".") > 1:
            return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_date(value, today: date) -> date | None:
    if value is None or str(value).strip() == "":
        return today
    text = str(value).strip().lower()
    if text in ("heute", "today"):
        return today
    if text in ("gestern", "yesterday"):
        return today - timedelta(days=1)
    match = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if match:
        y, m, d = map(int, match.groups())
    else:
        match = re.match(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{2,4})", text)
        if not match:
            return None
        d, m, y = map(int, match.groups())
        y = y + 2000 if y < 100 else y
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_import(data: dict, today: date) -> tuple[date, dict, list[str]]:
    """Wandelt die Daten des Kurzbefehls in (Tag, Werte, Hinweise) um."""
    lowered = {str(k).strip().lower().replace(" ", "_"): v for k, v in data.items()}

    raw_date = next((lowered[k] for k in DATE_KEYS if k in lowered), None)
    day = parse_date(raw_date, today)
    if day is None:
        raise ValueError(f"Datum „{raw_date}“ nicht erkannt. Bitte im Format JJJJ-MM-TT schicken.")
    if abs((day - today).days) > 400:
        raise ValueError("Das Datum liegt zu weit in der Vergangenheit oder Zukunft.")

    values: dict = {}
    notes: list[str] = []
    for field, ((low, high), integer) in FIELDS.items():
        key = next((k for k in ALIASES[field] if k in lowered), None)
        if key is None:
            continue
        thousands = field in THOUSANDS_FIELDS
        number = parse_number(lowered[key], thousands, combine="sum" if integer else "first")
        if thousands and number is not None and not low <= number <= high:
            # Passt die Lesart mit Tausendertrenner nicht, die mit Dezimalkomma versuchen
            decimal = parse_number(lowered[key], False, combine="sum")
            if decimal is not None and low <= decimal <= high:
                number = decimal
        if number is None or number == 0:
            continue  # leer oder 0 heißt meist: keine Daten (z. B. iPhone gesperrt) – nichts überschreiben
        if not low <= number <= high:
            notes.append(f"{key} = {number:g} liegt außerhalb von {low}–{high} und wurde ignoriert.")
            continue
        values[field] = round(number) if integer else round(number, 1)
    return day, values, notes
