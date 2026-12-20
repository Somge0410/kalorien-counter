"""Energiebilanz: Kalorienverbrauch schätzen und daraus die Gewichtsveränderung ableiten.

Verbrauch pro Tag = Grundumsatz + Aktivität + Verdauung
- Grundumsatz: nach Mifflin-St Jeor aus den Körperdaten (sonst „Ruheenergie“ aus Health)
- Aktivität:   „Aktive Energie“ aus Health; fehlt sie, wird ein leicht aktiver Tag angenommen
- Verdauung:   etwa 10 % der gegessenen Kalorien

Für den laufenden Tag zählt der Grundumsatz nur bis zur aktuellen Uhrzeit, damit die Bilanz
„bisher“ zu dem passt, was bis jetzt gegessen wurde.
"""

import math
import sqlite3
from datetime import date, datetime, time, timedelta

from . import health

KCAL_PER_KG = 7700  # Faustregel: 1 kg Körpergewicht ≈ 7.700 kcal
DIGESTION_SHARE = 0.10
DEFAULT_ACTIVE_SHARE = 0.3  # ohne Aktivitätsdaten: Grundumsatz × 1,3 (leicht aktiv)
INCOMPLETE_SHARE = 0.4  # weniger als 40 % des Verbrauchs gegessen -> vermutlich nicht alles eingetragen
INCOMPLETE_KCAL = 600  # dasselbe, wenn der Verbrauch unbekannt ist

GOAL_DAYS = 14  # Ziel-Vorschlag aus dem Verbrauch der letzten zwei Wochen
GOAL_PACES = (0.25, 0.0, -0.25, -0.5, -0.75)  # kg pro Woche
GOAL_FLOOR = {"m": 1500, "w": 1200}  # ohne ärztliche Begleitung nicht weniger essen
PROTEIN_PER_KG = (1.2, 1.6)  # g Eiweiß pro kg Körpergewicht (DGE-Minimum: 0,8)


def bmr(sex: str | None, age: int | None, height_cm: float | None, weight_kg: float | None) -> float | None:
    """Grundumsatz nach Mifflin-St Jeor (kcal pro Tag)."""
    if not (age and height_cm and weight_kg):
        return None
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + {"m": 5, "w": -161}.get(sex or "", -78)


def suggest_goals(conn: sqlite3.Connection, user: sqlite3.Row, today: date | None = None) -> dict:
    """Kalorien- und Eiweißziel-Vorschläge aus Körperdaten und der Aktivität der letzten zwei Wochen.

    Wer G kcal isst, verbraucht Grundumsatz + Aktivität + 10 % von G. Für eine Bilanz von
    d kcal am Tag gilt also: 0,9 · G − (Grundumsatz + Aktivität) = d.
    """
    today = today or date.today()
    weight = health.latest_weight(conn, user["id"])
    age = today.year - user["birth_year"] if user["birth_year"] else None
    base_bmr = bmr(user["sex"], age, user["height_cm"], weight)
    result = {
        "profile_missing": base_bmr is None,
        "days": GOAL_DAYS,
        "current_goal": user["daily_goal"],
        "protein_goal": user["protein_goal_g"],
        "weight_kg": weight,
    }
    if base_bmr is None:
        return result

    summary = summarize(conn, user, today - timedelta(days=GOAL_DAYS), GOAL_DAYS, today=today)
    measured = [d["active_kcal"] for d in summary["days"] if d["active_measured"]]
    if len(measured) >= 3:
        active, source = round(sum(measured) / len(measured)), "health"
    else:
        active, source = round(base_bmr * DEFAULT_ACTIVE_SHARE), "geschätzt"
    resting = round(base_bmr)
    base = resting + active
    keep = 1 - DIGESTION_SHARE
    floor = GOAL_FLOOR.get(user["sex"] or "", 1350)

    options = []
    for pace in GOAL_PACES:
        kcal = round((base + pace * KCAL_PER_KG / 7) / keep / 50) * 50
        options.append({"pace": pace, "kcal": max(kcal, floor), "limited": kcal < floor})

    result.update(
        resting_kcal=resting,
        active_kcal=active,
        active_source=source,
        active_days=len(measured),
        maintenance_kcal=round(base / keep),
        floor_kcal=floor,
        options=options,
        # Was das jetzige Ziel bedeutet: kg pro Woche, wenn man es genau einhält
        current_pace=round((user["daily_goal"] * keep - base) * 7 / KCAL_PER_KG, 2),
        protein=[{"per_kg": f, "g": int(math.floor(weight * f / 5 + 0.5) * 5)} for f in PROTEIN_PER_KG],
    )
    return result


# Prognose zum Zielgewicht
FORECAST_DAYS = 28  # Essen und Verbrauch der letzten 4 Wochen
FORECAST_MIN_DAYS = 7  # so viele vollständig erfasste Tage braucht die Prognose „so wie du isst“
FORECAST_MAX_DAYS = 3 * 365
RESTING_PER_KG = 10  # Grundumsatz ändert sich um etwa 10 kcal pro kg Körpergewicht (Mifflin-St Jeor)


def current_weight(conn: sqlite3.Connection, user_id: int, today: date) -> float | None:
    """Gewicht jetzt: Ø der Messungen der letzten 7 Tage (glättet Wasserschwankungen), sonst die letzte."""
    rows = conn.execute(
        "SELECT weight_kg FROM health_days WHERE user_id = ? AND weight_kg IS NOT NULL AND day > ? AND day <= ?",
        (user_id, (today - timedelta(days=7)).isoformat(), today.isoformat()),
    ).fetchall()
    if rows:
        return round(sum(r["weight_kg"] for r in rows) / len(rows), 1)
    return health.latest_weight(conn, user_id)


def _scenario(intake: float, base: float, per_kg: float, current: float, target: float, today: date) -> dict:
    """Wohin das Gewicht geht, wenn man jeden Tag `intake` kcal isst.

    Mit dem Gewicht sinkt (oder steigt) auch der Verbrauch – um `per_kg` kcal pro kg. Das Gewicht nähert sich
    deshalb einem Gleichgewicht, bei dem Essen und Verbrauch gleich sind:
        w(t) = w_gl + (w_jetzt − w_gl) · e^(−t/τ)   mit τ = 7.700 / per_kg Tagen.
    """
    surplus = intake * (1 - DIGESTION_SHARE) - base  # kcal pro Tag beim jetzigen Gewicht
    pace = surplus * 7 / KCAL_PER_KG
    equilibrium = current + surplus / per_kg
    out = {
        "intake": round(intake),
        "pace_kg_week": round(pace, 2),
        "equilibrium_kg": round(equilibrium, 1),
        "reach_on": None,
    }
    toward = (target - current) * pace > 0
    ratio = (target - equilibrium) / (current - equilibrium) if abs(current - equilibrium) > 1e-9 else 0
    if toward and 0 < ratio < 1:
        days = -KCAL_PER_KG / per_kg * math.log(ratio)
        if days <= FORECAST_MAX_DAYS:
            out["kind"] = "reach"
            out["reach_on"] = (today + timedelta(days=max(1, round(days)))).isoformat()
        else:
            out["kind"] = "far"
    elif toward:
        out["kind"] = "plateau"  # geht in die richtige Richtung, pendelt sich aber vor dem Ziel ein
    elif abs(pace) < 0.05:
        out["kind"] = "flat"
    else:
        out["kind"] = "away"
    return out


def target_forecast(conn: sqlite3.Connection, user: sqlite3.Row, today: date | None = None) -> dict | None:
    """Zielgewicht: Fortschritt und wann es erreicht wäre – so wie zuletzt gegessen und mit dem Kalorienziel."""
    target = user["target_weight_kg"]
    if target is None:
        return None
    today = today or date.today()
    latest = health.latest_weight(conn, user["id"])  # angezeigt wird das letzte Wiegen (wie in der Kachel daneben)
    current = current_weight(conn, user["id"], today)  # gerechnet wird mit dem Ø der letzten Woche
    result = {
        "target_kg": target,
        "start_kg": user["target_start_kg"],
        "set_on": user["target_set_on"],
        "latest_kg": latest,
        "current_kg": current,
        "scenarios": {},
    }
    if latest is None or current is None:
        result["missing"] = "weight"
        return result
    start = user["target_start_kg"] if user["target_start_kg"] is not None else latest
    losing = target < start if abs(target - start) > 1e-9 else target < latest
    result["remaining_kg"] = round(abs(target - latest), 1)
    result["losing"] = losing
    result["reached"] = latest <= target if losing else latest >= target
    if abs(start - target) > 0.05:
        result["progress"] = max(0.0, min(1.0, (start - latest) / (start - target)))
    if result["reached"]:
        return result

    summary = summarize(conn, user, today - timedelta(days=FORECAST_DAYS), FORECAST_DAYS, today=today)
    past = [d for d in summary["days"] if d["expenditure"] is not None]
    if summary["profile_missing"] or not past:
        result["missing"] = "profile"
        return result
    base = sum(d["resting_kcal"] + d["active_kcal"] for d in past) / len(past)
    # Ist die Aktivität geschätzt (Anteil vom Grundumsatz), ändert sie sich mit dem Gewicht mit
    estimated = sum(1 for d in past if not d["active_measured"]) > len(past) / 2
    per_kg = RESTING_PER_KG * (1 + DEFAULT_ACTIVE_SHARE) if estimated else RESTING_PER_KG
    complete = [d for d in past if d["status"] == "ok"]
    result["complete_days"] = len(complete)
    if len(complete) >= FORECAST_MIN_DAYS:
        intake = sum(d["intake"] for d in complete) / len(complete)
        result["scenarios"]["eating"] = _scenario(intake, base, per_kg, current, target, today)
    result["scenarios"]["goal"] = _scenario(user["daily_goal"], base, per_kg, current, target, today)
    return result


MILESTONE_STEP_KG = 2  # alle 2 kg eine Mitteilung
MILESTONE_HALF_MIN_KG = 3  # „Halbzeit“ erst bei Zielen ab 3 kg Abstand


def _kg(value: float) -> str:
    return f"{round(value, 1):g}".replace(".", ",")


def milestone_due(start: float | None, target: float, current: float | None, notified: list[str]) -> tuple[list[str], dict | None]:
    """Welche Etappen zum Zielgewicht erreicht sind (gerechnet mit dem Ø der letzten Woche, damit ein einzelnes
    Wiegen nichts auslöst). Gibt alle erreichten Schlüssel zurück und die Etappe, die gemeldet werden soll – die
    höchste noch nicht gemeldete; mehrere neue auf einmal werden zu einer Mitteilung."""
    if start is None or current is None or abs(start - target) < 0.5:
        return [], None
    total = abs(start - target)
    losing = target < start
    done = (start - current) if losing else (current - start)  # Fortschritt in kg, negativ = andere Richtung
    reached: list[tuple[str, float, dict]] = []  # (Schlüssel, Rang, Meldung)
    step = MILESTONE_STEP_KG
    while step < total - 0.5 and step <= done:
        reached.append((f"kg{step}", step, {"kind": "kg", "kg": step}))
        step += MILESTONE_STEP_KG
    if total >= MILESTONE_HALF_MIN_KG and done >= total / 2:
        reached.append(("half", total / 2, {"kind": "half"}))
    if done >= total:
        reached.append(("goal", total + 1, {"kind": "goal"}))
    keys = [key for key, _rank, _info in reached]
    new = [(rank, info) for key, rank, info in reached if key not in notified]
    if not new:
        return keys, None
    info = dict(max(new, key=lambda n: n[0])[1])
    info.update({"losing": losing, "done_kg": round(done, 1), "left_kg": round(max(0.0, total - done), 1),
                 "target_kg": target})
    return keys, info


def milestone_text(info: dict) -> tuple[str, str]:
    """Überschrift und Text der Mitteilung."""
    verb = "abgenommen" if info["losing"] else "zugenommen"
    left = f"Noch {_kg(info['left_kg'])} kg bis {_kg(info['target_kg'])} kg."
    if info["kind"] == "goal":
        return "🎉 Zielgewicht erreicht!", f"Im Schnitt der letzten Woche bist du bei {_kg(info['target_kg'])} kg angekommen."
    if info["kind"] == "half":
        return "💪 Halbzeit beim Zielgewicht", f"Schon {_kg(info['done_kg'])} kg {verb} – die Hälfte ist geschafft. {left}"
    return f"👏 {_kg(info['kg'])} kg geschafft", f"Seit du dein Ziel gesetzt hast, hast du {_kg(info['done_kg'])} kg {verb}. {left}"


def weight_trend(conn: sqlite3.Connection, user: sqlite3.Row, days: int = 90, today: date | None = None) -> dict:
    """Gewogenes Gewicht neben dem Gewicht, das sich aus der Kalorienbilanz ergäbe.

    Die Schätzung startet beim letzten Wiegen vor dem Zeitraum (sonst beim ersten darin) und
    addiert jeden Tag die Bilanz / 7.700. Tage ohne vollständige Einträge zählen mit der
    durchschnittlichen Bilanz – wie bei der Wochenschätzung.
    """
    today = today or date.today()
    start = today - timedelta(days=days - 1)
    summary = summarize(conn, user, start, days, today=today)
    rows = summary["days"]
    before = conn.execute(
        """SELECT weight_kg FROM health_days WHERE user_id = ? AND day < ? AND weight_kg IS NOT NULL
           ORDER BY day DESC LIMIT 1""",
        (user["id"], start.isoformat()),
    ).fetchone()
    measured = [(d["date"], d["weight_kg"]) for d in rows if d["weight_kg"]]
    if before:
        anchor_date, anchor_weight = start.isoformat(), before["weight_kg"]
    elif measured:
        anchor_date, anchor_weight = measured[0]
    else:
        anchor_date = anchor_weight = None

    avg_balance = summary["avg_balance"]
    can_estimate = anchor_weight is not None and not summary["profile_missing"] and avg_balance is not None
    estimate = anchor_weight
    points = []
    for d in rows:
        if d["status"] == "zukunft":
            break
        point = {"date": d["date"], "weight": d["weight_kg"], "estimate": None}
        if can_estimate and d["date"] >= anchor_date:
            point["estimate"] = round(estimate, 2)  # Stand zu Beginn des Tages (wie beim morgendlichen Wiegen)
            if d["status"] == "ok":
                estimate += d["balance"] / KCAL_PER_KG
            elif d["status"] in ("fehlt", "unvollstaendig"):
                estimate += avg_balance / KCAL_PER_KG
        points.append(point)

    last = measured[-1] if measured else None
    compare = None
    if last and anchor_weight is not None and last[0] > anchor_date:
        at_last = next((p["estimate"] for p in points if p["date"] == last[0]), None)
        compare = {
            "since": anchor_date,
            "measured_kg": round(last[1] - anchor_weight, 1),
            "estimated_kg": round(at_last - anchor_weight, 1) if at_last is not None else None,
        }
    return {
        "days": days,
        "points": points,
        "measured_count": len(measured),
        "start_weight": anchor_weight,
        "latest_weight": last[1] if last else None,
        "compare": compare,
        "profile_missing": summary["profile_missing"],
    }


def _avg(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def week_budget(days: list[dict], goal: int) -> dict:
    """Wochenbudget: Tagesziel × 7. Tage ohne oder mit offensichtlich unvollständigen Einträgen zählen mit dem
    Tagesziel – sonst würde Vergessenes das Budget für den Rest der Woche aufblähen."""
    used = today_intake = days_left = assumed = 0
    for d in days:
        if d["status"] == "zukunft":
            days_left += 1
        elif d["status"] == "heute":
            days_left += 1
            today_intake = d["intake"]
        elif d["status"] in ("fehlt", "unvollstaendig"):
            used += goal
            assumed += 1
        else:
            used += d["intake"]
    budget = goal * len(days)
    remaining = budget - used  # für heute und die restlichen Tage
    per_day = round(remaining / days_left) if days_left else None
    return {
        "budget": budget,
        "used": used + today_intake,
        "remaining": remaining - today_intake,
        "days_left": days_left,
        "per_day": per_day,
        "today_left": per_day - today_intake if per_day is not None else None,
        "assumed_days": assumed,
    }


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
                      SUM(protein_g) AS protein, SUM(carbs_g) AS carbs, SUM(fat_g) AS fat,
                      SUM(fiber_g) AS fiber, SUM(sugar_g) AS sugar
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
                # None: an dem Tag hat keine Mahlzeit einen Wert (vor der Ballaststoff-/Zucker-Schätzung)
                "fiber_g": round(m["fiber"]) if m and m["fiber"] is not None else None,
                "sugar_g": round(m["sugar"]) if m and m["sugar"] is not None else None,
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
                "body_fat_pct": h["body_fat_pct"] if h else None,
                "lean_mass_kg": h["lean_mass_kg"] if h else None,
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
        "avg_fiber_g": avg_of("fiber_g", counted),
        "avg_sugar_g": avg_of("sugar_g", counted),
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
