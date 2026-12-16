"""Energiebilanz: Kalorienverbrauch schätzen und daraus die Gewichtsveränderung ableiten.

Verbrauch pro Tag = Grundumsatz + Aktivität + Verdauung
- Grundumsatz: nach Mifflin-St Jeor aus den Körperdaten (sonst „Ruheenergie“ aus Health)
- Aktivität:   „Aktive Energie“ aus Health; fehlt sie, wird ein leicht aktiver Tag angenommen
- Verdauung:   etwa 10 % der gegessenen Kalorien

Für den laufenden Tag zählt der Grundumsatz nur bis zur aktuellen Uhrzeit, damit die Bilanz
„bisher“ zu dem passt, was bis jetzt gegessen wurde.
"""

import sqlite3
from datetime import date, datetime, time, timedelta

KCAL_PER_KG = 7700  # Faustregel: 1 kg Körpergewicht ≈ 7.700 kcal
DIGESTION_SHARE = 0.10
DEFAULT_ACTIVE_SHARE = 0.3  # ohne Aktivitätsdaten: Grundumsatz × 1,3 (leicht aktiv)
INCOMPLETE_SHARE = 0.4  # weniger als 40 % des Verbrauchs gegessen -> vermutlich nicht alles eingetragen
INCOMPLETE_KCAL = 600  # dasselbe, wenn der Verbrauch unbekannt ist


def bmr(sex: str | None, age: int | None, height_cm: float | None, weight_kg: float | None) -> float | None:
    """Grundumsatz nach Mifflin-St Jeor (kcal pro Tag)."""
    if not (age and height_cm and weight_kg):
        return None
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + {"m": 5, "w": -161}.get(sex or "", -78)


def _avg(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def day_fraction(today: date, now: datetime) -> float:
    """Wie viel vom Tag schon vorbei ist (0 bis 1)."""
    seconds = (now - datetime.combine(today, time())).total_seconds()
    return min(max(seconds / 86400, 0.0), 1.0)


def summarize(
    conn: sqlite3.Connection,
    user: sqlite3.Row,
    start: date,
    days: int,
    today: date | None = None,
    now: datetime | None = None,
) -> dict:
    """Tageswerte und Summen für einen Zeitraum. Zukünftige Tage und der laufende Tag zählen nicht mit."""
    now = now or datetime.now()
    today = today or now.date()
    end = start + timedelta(days=days)

    meals = {
        r["day"]: r
        for r in conn.execute(
            """SELECT substr(eaten_at, 1, 10) AS day, COUNT(*) AS meals, SUM(kcal) AS kcal,
                      SUM(protein_g) AS protein, SUM(carbs_g) AS carbs, SUM(fat_g) AS fat
               FROM meals
               WHERE user_id = ? AND eaten_at >= ? AND eaten_at < ? AND kcal IS NOT NULL
               GROUP BY day""",
            (user["id"], start.isoformat(), end.isoformat()),
        )
    }
    health = {
        r["day"]: r
        for r in conn.execute(
            "SELECT * FROM health_days WHERE user_id = ? AND day >= ? AND day < ?",
            (user["id"], start.isoformat(), end.isoformat()),
        )
    }
    before = conn.execute(
        """SELECT weight_kg FROM health_days
           WHERE user_id = ? AND day < ? AND weight_kg IS NOT NULL ORDER BY day DESC LIMIT 1""",
        (user["id"], start.isoformat()),
    ).fetchone()
    baseline_weight = before["weight_kg"] if before else None
    weight = baseline_weight
    if weight is None:
        # Noch nie vorher gewogen: für den Grundumsatz die erste spätere Messung verwenden
        after = conn.execute(
            """SELECT weight_kg FROM health_days
               WHERE user_id = ? AND day >= ? AND weight_kg IS NOT NULL ORDER BY day LIMIT 1""",
            (user["id"], start.isoformat()),
        ).fetchone()
        weight = after["weight_kg"] if after else None

    day_list = []
    for i in range(days):
        d = start + timedelta(days=i)
        key = d.isoformat()
        h = health.get(key)
        m = meals.get(key)
        if h and h["weight_kg"]:
            weight = h["weight_kg"]

        intake = int(m["kcal"]) if m else 0
        age = d.year - user["birth_year"] if user["birth_year"] else None
        base = bmr(user["sex"], age, user["height_cm"], weight)
        if base:
            resting, resting_source = round(base), "profil"
        elif h and h["resting_kcal"]:
            resting, resting_source = h["resting_kcal"], "health"
        else:
            resting, resting_source = None, None
        resting_day = resting
        if d == today and resting_source == "profil":
            # Heute erst der Grundumsatz bis jetzt (die Ruheenergie aus Health ist schon ein „bis jetzt“-Wert)
            resting = round(resting * day_fraction(today, now))

        active_measured = h["active_kcal"] if h and h["active_kcal"] is not None else None
        expenditure = active = None
        if resting is not None:
            active = active_measured if active_measured is not None else round(resting * DEFAULT_ACTIVE_SHARE)
            expenditure = resting + active + round(intake * DIGESTION_SHARE)

        if d > today:
            status = "zukunft"
        elif d == today:
            status = "heute"
        elif not m:
            status = "fehlt"
        elif intake < (INCOMPLETE_SHARE * expenditure if expenditure else INCOMPLETE_KCAL):
            status = "unvollstaendig"
        else:
            status = "ok"

        day_list.append(
            {
                "date": key,
                "status": status,
                "meals": m["meals"] if m else 0,
                "intake": intake,
                "protein_g": round(m["protein"] or 0) if m else 0,
                "carbs_g": round(m["carbs"] or 0) if m else 0,
                "fat_g": round(m["fat"] or 0) if m else 0,
                "resting_kcal": resting,
                "resting_day_kcal": resting_day,
                "resting_source": resting_source,
                "active_kcal": active,
                "active_measured": active_measured is not None,
                "digestion_kcal": round(intake * DIGESTION_SHARE),
                "expenditure": expenditure,
                "balance": intake - expenditure if (m and expenditure is not None) else None,
                "steps": h["steps"] if h else None,
                "weight_kg": h["weight_kg"] if h else None,
                "health_source": h["source"] if h else None,
            }
        )

    counted = [d for d in day_list if d["status"] == "ok"]
    with_balance = [d for d in counted if d["balance"] is not None]
    elapsed = sum(1 for d in day_list if d["status"] not in ("zukunft", "heute"))
    avg_balance = _avg([d["balance"] for d in with_balance])

    weights = [(d["date"], d["weight_kg"]) for d in day_list if d["weight_kg"]]
    weight_from = baseline_weight if baseline_weight else (weights[0][1] if weights else None)
    weight_to = weights[-1][1] if weights else None
    measured_change = None
    if weight_from is not None and weight_to is not None and (baseline_weight or len(weights) > 1):
        measured_change = round(weight_to - weight_from, 1)

    def avg_of(field: str, rows: list[dict]) -> float | None:
        value = _avg([d[field] for d in rows if d[field] is not None])
        return round(value) if value is not None else None

    past = [d for d in day_list if d["status"] not in ("zukunft", "heute")]
    measured_active = [d for d in past if d["active_measured"]]
    return {
        "start": start.isoformat(),
        "end": (end - timedelta(days=1)).isoformat(),
        "days": day_list,
        "days_elapsed": elapsed,
        "days_logged": sum(1 for d in day_list if d["meals"] and d["status"] != "zukunft"),
        "days_counted": len(counted),
        "days_incomplete": sum(1 for d in day_list if d["status"] == "unvollstaendig"),
        "avg_intake": avg_of("intake", counted),
        "avg_protein_g": avg_of("protein_g", counted),
        "avg_carbs_g": avg_of("carbs_g", counted),
        "avg_fat_g": avg_of("fat_g", counted),
        "avg_expenditure": avg_of("expenditure", counted),
        "avg_active_kcal": avg_of("active_kcal", measured_active),
        "avg_steps": avg_of("steps", [d for d in past if d["steps"]]),
        "active_days_measured": len(measured_active),
        "avg_balance": round(avg_balance) if avg_balance is not None else None,
        # Hochgerechnet auf alle vergangenen Tage des Zeitraums, als ob die fehlenden ähnlich verliefen
        "est_change_kg": round(avg_balance * elapsed / KCAL_PER_KG, 2) if avg_balance is not None and elapsed else None,
        "balance_days": len(with_balance),
        "weight_from": weight_from,
        "weight_to": weight_to,
        "measured_change_kg": measured_change,
        "profile_missing": not (user["birth_year"] and user["height_cm"] and weight),
    }
