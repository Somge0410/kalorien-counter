"""Aktivitäts- und Gewichtsdaten: speichern und Daten aus dem Apple-Health-Kurzbefehl einlesen."""

import math
import re
import sqlite3
import statistics
from datetime import date, timedelta

# Feld -> (erlaubter Bereich, ganze Zahl?)
FIELDS = {
    "active_kcal": ((1, 10000), True),
    "resting_kcal": ((300, 6000), True),
    "steps": ((1, 200000), True),
    "weight_kg": ((20, 400), False),
    "body_fat_pct": ((3, 70), False),
    "lean_mass_kg": ((10, 200), False),
}

# Andere Schreibweisen, die der Kurzbefehl schicken darf
ALIASES = {
    "active_kcal": ("active_kcal", "active", "aktiv", "aktive_energie", "activeenergy"),
    "resting_kcal": ("resting_kcal", "resting", "ruheenergie", "restingenergy"),
    "steps": ("steps", "schritte"),
    "weight_kg": ("weight_kg", "weight", "gewicht"),
    "body_fat_pct": (
        "body_fat_pct", "body_fat", "bodyfat", "body_fat_percentage", "fat_pct", "koerperfett", "körperfett",
        "körperfettanteil", "koerperfettanteil",
    ),
    "lean_mass_kg": (
        "lean_mass_kg", "lean_mass", "lean_body_mass", "leanbodymass", "magermasse", "fettfreie_masse",
        "fettfreie_körpermasse",
    ),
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
           AND resting_kcal IS NULL AND steps IS NULL AND weight_kg IS NULL
           AND body_fat_pct IS NULL AND lean_mass_kg IS NULL""",
        (user_id, day.isoformat()),
    )
    conn.commit()


# Ungewöhnlich hoch: mindestens so viel mal der übliche Wert (Median der letzten 4 Wochen) und über dem Minimum.
# Typischer Grund: Der Kurzbefehl zählt iPhone und Apple Watch zusammen – dann ist es etwa doppelt so viel.
UNUSUAL = {"steps": (1.8, 15000), "active_kcal": (1.8, 800)}
UNUSUAL_HISTORY_DAYS = 28
UNUSUAL_MIN_DAYS = 5


def unusual(conn: sqlite3.Connection, user_id: int, day: date) -> list[dict]:
    """Werte vom Kurzbefehl, die weit über dem Üblichen liegen. Von Hand eingetragene Werte zählen als gewollt."""
    row = conn.execute("SELECT * FROM health_days WHERE user_id = ? AND day = ?", (user_id, day.isoformat())).fetchone()
    if row is None or row["source"] != "kurzbefehl":
        return []
    past = conn.execute(
        "SELECT * FROM health_days WHERE user_id = ? AND day >= ? AND day < ?",
        (user_id, (day - timedelta(days=UNUSUAL_HISTORY_DAYS)).isoformat(), day.isoformat()),
    ).fetchall()
    found = []
    for key, (factor, minimum) in UNUSUAL.items():
        value = row[key]
        history = [r[key] for r in past if r[key]]
        if not value or len(history) < UNUSUAL_MIN_DAYS:
            continue
        typical = statistics.median(history)
        if value >= minimum and value >= factor * typical:
            found.append({"field": key, "value": value, "typical": round(typical)})
    return found


def unusual_text(found: list[dict]) -> str:
    """Kurzer Hinweis für die Antwort an den Kurzbefehl."""
    names = {"steps": "Schritte", "active_kcal": "kcal aktive Energie"}
    parts = [
        f"{item['value']:,} {names[item['field']]} (sonst etwa {item['typical']:,})".replace(",", ".") for item in found
    ]
    return (
        "⚠️ Ungewöhnlich hoch: " + ", ".join(parts) + ". Zählt der Kurzbefehl iPhone und Apple Watch doppelt? "
        "Dann in „Health-Beispiele suchen“ nach Quelle filtern (siehe Anleitung)."
    )


def latest_weight(conn: sqlite3.Connection, user_id: int) -> float | None:
    row = conn.execute(
        """SELECT weight_kg FROM health_days WHERE user_id = ? AND weight_kg IS NOT NULL
           AND day <= ? ORDER BY day DESC LIMIT 1""",
        (user_id, date.today().isoformat()),
    ).fetchone()
    return row["weight_kg"] if row else None


# ---------------------------------------------------------------- Körperfett und Magermasse

AVG_DAYS = 7  # gleitender Durchschnitt über die Messungen der letzten 7 Tage


def lean_mass(row) -> tuple[float | None, bool]:
    """Magermasse eines Tages und ob sie aus Gewicht und Körperfett errechnet wurde."""
    if row["lean_mass_kg"]:
        return row["lean_mass_kg"], False
    if row["body_fat_pct"] and row["weight_kg"]:
        return round(row["weight_kg"] * (1 - row["body_fat_pct"] / 100), 1), True
    return None, False


def body_trend(conn: sqlite3.Connection, user_id: int, days: int = 90, today: date | None = None) -> dict:
    """Körperfett (%) und Magermasse (kg) mit gleitendem 7-Tage-Durchschnitt.

    Waagen messen das per Bioimpedanz – einzelne Werte schwanken stark, der Durchschnitt
    über mehrere Messungen zeigt eher den Trend. Fehlt die Magermasse, wird sie aus Gewicht
    und Körperfett errechnet (Gewicht minus Fettmasse).
    """
    today = today or date.today()
    start = today - timedelta(days=days - 1)
    first = start - timedelta(days=AVG_DAYS - 1)  # damit auch der erste Tag einen vollen Durchschnitt hat
    rows = conn.execute(
        """SELECT day, weight_kg, body_fat_pct, lean_mass_kg FROM health_days
           WHERE user_id = ? AND day >= ? AND day <= ? AND (body_fat_pct IS NOT NULL OR lean_mass_kg IS NOT NULL)
           ORDER BY day""",
        (user_id, first.isoformat(), today.isoformat()),
    ).fetchall()
    measured: dict[str, dict] = {}
    derived = False
    for row in rows:
        lean, is_derived = lean_mass(row)
        derived = derived or is_derived
        measured[row["day"]] = {"body_fat": row["body_fat_pct"], "lean": lean}

    def window_avg(d: date, key: str) -> float | None:
        values = [
            measured[k][key]
            for k in ((d - timedelta(days=i)).isoformat() for i in range(AVG_DAYS))
            if k in measured and measured[k][key] is not None
        ]
        return round(sum(values) / len(values), 2) if values else None

    points = []
    for i in range(days):
        d = start + timedelta(days=i)
        m = measured.get(d.isoformat(), {})
        point = {"date": d.isoformat(), "body_fat": m.get("body_fat"), "lean": m.get("lean"),
                 "body_fat_avg": None, "lean_avg": None}
        # Durchschnitt nur an Tagen mit Messung – sonst liefe die Linie nach der letzten Messung weiter
        if point["body_fat"] is not None:
            point["body_fat_avg"] = window_avg(d, "body_fat")
        if point["lean"] is not None:
            point["lean_avg"] = window_avg(d, "lean")
        points.append(point)

    def change(key: str) -> dict | None:
        with_avg = [p for p in points if p[f"{key}_avg"] is not None]
        if len(with_avg) < 2:
            return None
        a, b = with_avg[0], with_avg[-1]
        if (date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days < AVG_DAYS:
            return None  # zu kurz, um etwas zu sagen
        # Auf eine Stelle gerundet, damit „23,9 → 22,2“ und die Differenz zusammenpassen
        before, after = round(a[f"{key}_avg"], 1), round(b[f"{key}_avg"], 1)
        return {"since": a["date"], "from": before, "to": after, "change": round(after - before, 1)}

    return {
        "days": days,
        "avg_days": AVG_DAYS,
        "points": points,
        "body_fat_count": sum(1 for p in points if p["body_fat"] is not None),
        "lean_count": sum(1 for p in points if p["lean"] is not None),
        "lean_derived": derived,
        "body_fat_change": change("body_fat"),
        "lean_change": change("lean"),
    }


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
        if field == "body_fat_pct" and 0 < number < 1:
            number *= 100  # Health speichert den Anteil (0,224); als Prozent gemeint sind 22,4 %
        if not low <= number <= high:
            notes.append(f"{key} = {number:g} liegt außerhalb von {low}–{high} und wurde ignoriert.")
            continue
        values[field] = round(number) if integer else round(number, 1)
    return day, values, notes
