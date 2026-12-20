"""Was die KI über diesen Haushalt wissen sollte: Korrekturen an Zutaten und die Größe des Geschirrs.

Korrigiert jemand dieselbe Zutat mehrmals (z. B. Haferflocken immer von 50 auf 70 g), bekommt die KI das bei
künftigen Schätzungen als Hinweis mit. Ebenso, was oft gestrichen oder nachträglich ergänzt wird.
"""

import sqlite3
import statistics
from datetime import date, timedelta

from . import items as meal_items

MIN_TIMES = 2  # erst ab der zweiten gleichen Korrektur
DAYS = 180  # nur Korrekturen aus dem letzten halben Jahr
MAX_HINTS = 12
MIN_CHANGE = 0.1  # kleinere Abweichungen (unter 10 %) sind kein Muster

DISHES = (  # (Schlüssel, Bezeichnung, Einheit, kleinster, größter Wert)
    ("dish_plate_cm", "Teller", "cm Durchmesser", 10, 40),
    ("dish_bowl_ml", "Schüssel/Schale", "ml", 100, 2000),
    ("dish_glass_ml", "Glas/Tasse", "ml", 50, 1000),
)


def _num(value: float) -> str:
    return f"{round(value, 1):g}".replace(".", ",")


def sync(conn: sqlite3.Connection, user_id: int, meal_id: int, items: list[dict]) -> None:
    """Korrekturen einer Mahlzeit neu festhalten (ohne commit) – nach jeder Änderung an ihren Zutaten."""
    conn.execute("DELETE FROM item_corrections WHERE meal_id = ?", (meal_id,))
    for c in meal_items.corrections(items):
        key = meal_items.name_key(c["name"])
        if not key:
            continue
        conn.execute(
            """INSERT INTO item_corrections (user_id, meal_id, name, name_key, unit, base_amount, amount)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, meal_id, c["name"][:80], key, c["unit"], c["base_amount"], c["amount"]),
        )


def learned(conn: sqlite3.Connection, user_id: int, today: date | None = None) -> list[dict]:
    """Muster in den Korrekturen: je Zutat, was meistens geändert wurde (mindestens zweimal)."""
    today = today or date.today()
    rows = conn.execute(
        """SELECT * FROM item_corrections WHERE user_id = ? AND updated_at >= ? ORDER BY updated_at DESC""",
        (user_id, (today - timedelta(days=DAYS)).isoformat()),
    ).fetchall()
    groups: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        groups.setdefault(row["name_key"], []).append(row)

    found = []
    for rows in groups.values():
        name = rows[0]["name"]  # die neueste Schreibweise
        added = [r for r in rows if r["base_amount"] == 0]
        removed = [r for r in rows if r["base_amount"] > 0 and r["amount"] == 0]
        changed = [r for r in rows if r["base_amount"] > 0 and r["amount"] > 0]
        if len(added) >= MIN_TIMES and len(added) >= len(rows) / 2:
            unit = added[0]["unit"]
            amount = statistics.median(r["amount"] for r in added if r["unit"] == unit)
            found.append({"name": name, "kind": "added", "times": len(added), "amount": amount, "unit": unit})
        elif len(removed) >= MIN_TIMES and len(removed) >= len(rows) / 2:
            found.append({"name": name, "kind": "removed", "times": len(removed)})
        elif len(changed) >= MIN_TIMES:
            unit = changed[0]["unit"]
            same_unit = [r for r in changed if r["unit"] == unit]
            ratio = statistics.median(r["amount"] / r["base_amount"] for r in same_unit)
            if abs(ratio - 1) < MIN_CHANGE:
                continue
            found.append(
                {
                    "name": name,
                    "kind": "amount",
                    "times": len(same_unit),
                    "unit": unit,
                    "ratio": round(ratio, 2),
                    "base": statistics.median(r["base_amount"] for r in same_unit),
                    "amount": statistics.median(r["amount"] for r in same_unit),
                }
            )
    found.sort(key=lambda f: -f["times"])
    return found[:MAX_HINTS]


def describe(entry: dict) -> str:
    """Kurz für die Anzeige in den Einstellungen."""
    name, times = entry["name"], entry["times"]
    if entry["kind"] == "added":
        return f"{name}: {times}× ergänzt, meist {_num(entry['amount'])} {entry['unit']}"
    if entry["kind"] == "removed":
        return f"{name}: {times}× weggelassen"
    if entry["unit"] == "x":
        return f"{name}: meist das {_num(entry['ratio'])}-Fache der geschätzten Portion ({times}×)"
    return f"{name}: meist {_num(entry['amount'])} {entry['unit']} statt {_num(entry['base'])} {entry['unit']} ({times}×)"


def hints(conn: sqlite3.Connection, user_id: int) -> list[str]:
    """Hinweise für die KI-Schätzung."""
    out = []
    for entry in learned(conn, user_id):
        name, times = entry["name"], entry["times"]
        if entry["kind"] == "added":
            out.append(
                f"„{name}“ hat der Nutzer {times}× nachträglich ergänzt (meist {_num(entry['amount'])} "
                f"{entry['unit']}) – mitrechnen, wenn es wahrscheinlich dabei ist."
            )
        elif entry["kind"] == "removed":
            out.append(f"„{name}“ hat der Nutzer {times}× gestrichen – nur aufführen, wenn es klar erkennbar ist.")
        elif entry["unit"] == "x":
            out.append(f"„{name}“: tatsächlich meist das {_num(entry['ratio'])}-Fache deiner Schätzung ({times}× korrigiert).")
        else:
            out.append(
                f"„{name}“: tatsächlich meist {_num(entry['amount'])} {entry['unit']}, du hattest "
                f"{_num(entry['base'])} {entry['unit']} geschätzt ({times}× korrigiert)."
            )
    return out


def forget(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("DELETE FROM item_corrections WHERE user_id = ?", (user_id,))


# ---------------------------------------------------------------- Geschirr


def dishes(conn: sqlite3.Connection) -> dict:
    stored = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings WHERE key LIKE 'dish_%'")}
    out = {}
    for key, _label, _unit, low, high in DISHES:
        try:
            value = int(stored.get(key) or 0)
        except ValueError:
            value = 0
        out[key] = value if low <= value <= high else None
    return out


def save_dishes(conn: sqlite3.Connection, values: dict) -> None:
    """Werte außerhalb des sinnvollen Bereichs (oder leer) löschen den Eintrag (ohne commit)."""
    for key, _label, _unit, low, high in DISHES:
        if key not in values:
            continue
        value = values[key]
        if value is None or not low <= value <= high:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(int(value))),
            )


def dishes_text(conn: sqlite3.Connection) -> str | None:
    values = dishes(conn)
    parts = [f"{label} {values[key]} {unit}" for key, label, unit, _low, _high in DISHES if values[key]]
    return "; ".join(parts) or None
