"""Monatsberichte: Monatszahlen mit den Vormonaten vergleichen, die KI deuten lassen, speichern."""

import json
import logging
import re
import sqlite3
import threading
from calendar import monthrange
from datetime import date, datetime, timedelta

from . import ai, db, energy, health, push
from .reports import WEEKDAYS, _n, _signed

log = logging.getLogger("kalorien.monthly")

MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember")
AUTO_MIN_DAYS = 7  # automatisch nur, wenn an mindestens 7 Tagen etwas eingetragen wurde
AUTO_AFTER_HOURS = 6  # ... und frühestens am 1. um 6 Uhr für den Vormonat
STEP_GOAL = 8000  # „aktive Tage“: ab hier deutlich geringeres Risiko laut großen Studien (Erwachsene)
LATE_HOUR = 21  # Mahlzeiten ab 21 Uhr gelten als spät

_locks: dict[tuple[int, str], threading.Lock] = {}
_locks_guard = threading.Lock()


class NoData(Exception):
    pass


# ---------------------------------------------------------------- Monate


def parse_month(text: str) -> date:
    """'2026-11' -> 1. November 2026. ValueError bei ungültiger Angabe."""
    match = re.fullmatch(r"(\d{4})-(\d{2})", text or "")
    if not match or not 1 <= int(match.group(2)) <= 12:
        raise ValueError(text)
    return date(int(match.group(1)), int(match.group(2)), 1)


def key(first: date) -> str:
    return f"{first:%Y-%m}"


def label(first: date) -> str:
    return f"{MONTHS[first.month - 1]} {first.year}"


def add_months(first: date, months: int) -> date:
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def length(first: date) -> int:
    return monthrange(first.year, first.month)[1]


def first_of(d: date) -> date:
    return d.replace(day=1)


# ---------------------------------------------------------------- Zahlen


def stats(conn: sqlite3.Connection, user: sqlite3.Row, first: date, today: date | None = None) -> dict:
    """Monatszahlen. Beim laufenden Monat zählt alles bis gestern (heute läuft noch)."""
    today = today or date.today()
    days = length(first)
    summary = energy.summarize(conn, user, first, days, today=today)
    last = first + timedelta(days=days - 1)
    end = min(last, today)
    past = [d for d in summary["days"] if d["status"] not in ("zukunft", "heute")]
    with_steps = [d for d in past if d["steps"]]

    body = None
    if end >= first:
        body = health.body_trend(conn, user["id"], (end - first).days + 1, today=end)

    def last_avg(key_: str) -> float | None:
        if body is None:
            return None
        values = [p[f"{key_}_avg"] for p in body["points"] if p[f"{key_}_avg"] is not None]
        return round(values[-1], 1) if values else None

    late = conn.execute(
        """SELECT COUNT(DISTINCT substr(eaten_at, 1, 10)) FROM meals
           WHERE user_id = ? AND eaten_at >= ? AND eaten_at < ? AND kcal IS NOT NULL
             AND CAST(substr(eaten_at, 12, 2) AS INTEGER) >= ?""",
        (user["id"], first.isoformat(), today.isoformat() if today <= last else (last + timedelta(days=1)).isoformat(),
         LATE_HOUR),
    ).fetchone()[0]
    weight = summary["weight_to"] or summary["weight_from"] or health.latest_weight(conn, user["id"])
    protein = summary["avg_protein_g"]
    return {
        "month": key(first),
        "label": label(first),
        "days": days,
        "days_elapsed": summary["days_elapsed"],
        "days_logged": summary["days_logged"],
        "days_counted": summary["days_counted"],
        "days_incomplete": summary["days_incomplete"],
        "avg_intake": summary["avg_intake"],
        "avg_protein_g": protein,
        "avg_carbs_g": summary["avg_carbs_g"],
        "avg_fat_g": summary["avg_fat_g"],
        "avg_fiber_g": summary["avg_fiber_g"],
        "avg_sugar_g": summary["avg_sugar_g"],
        "protein_per_kg": round(protein / weight, 1) if protein and weight else None,
        "avg_steps": summary["avg_steps"],
        "steps_days": len(with_steps),
        "step_goal": STEP_GOAL,
        "step_goal_days": sum(1 for d in with_steps if d["steps"] >= STEP_GOAL),
        "avg_active_kcal": summary["avg_active_kcal"],
        "active_days_measured": summary["active_days_measured"],
        "avg_balance": summary["avg_balance"],
        "est_change_kg": summary["est_change_kg"],
        "weight_from": summary["weight_from"],
        "weight_to": summary["weight_to"],
        "measured_change_kg": summary["measured_change_kg"],
        "body_fat_end": last_avg("body_fat"),
        "lean_end": last_avg("lean"),
        "body_fat_change": body["body_fat_change"] if body else None,
        "lean_change": body["lean_change"] if body else None,
        "late_days": late,
        "profile_missing": summary["profile_missing"],
    }


# Zeilen der Vergleichstabelle: Schlüssel, Bezeichnung, Einheit, Nachkommastellen, was besser ist, Rauschen
COMPARE_ROWS = (
    ("days_logged", "Tage erfasst", "", 0, None, ("abs", 0)),
    ("avg_intake", "Ø Kalorien", "kcal", 0, None, ("rel", 0.05)),
    ("avg_protein_g", "Ø Eiweiß", "g", 0, "up", ("rel", 0.05)),
    ("avg_fiber_g", "Ø Ballaststoffe", "g", 0, "up", ("rel", 0.05)),
    ("avg_sugar_g", "Ø Zucker", "g", 0, "down", ("rel", 0.05)),
    ("avg_steps", "Ø Schritte", "", 0, "up", ("rel", 0.05)),
    ("avg_active_kcal", "Ø aktive Energie", "kcal", 0, "up", ("rel", 0.05)),
    ("weight_to", "Gewicht", "kg", 1, None, ("abs", 0.3)),
    ("body_fat_end", "Körperfett", "%", 1, "down", ("abs", 0.5)),
    ("lean_end", "Magermasse", "kg", 1, "up", ("abs", 0.3)),
)


def compare(current: dict, previous: dict | None) -> list[dict]:
    """Vergleichstabelle für die App: dieser Monat, Vormonat, Veränderung und ob sie gut ist."""
    rows = []
    for field, title, unit, digits, better, (kind, noise) in COMPARE_ROWS:
        value = current.get(field)
        before = previous.get(field) if previous else None
        if value is None and before is None:
            continue
        row = {"key": field, "label": title, "unit": unit, "digits": digits, "value": value, "previous": before,
               "change": None, "direction": None, "rating": None}
        if value is not None and before is not None:
            change = round(value - before, digits)
            limit = abs(before) * noise if kind == "rel" else noise
            row["change"] = change
            row["direction"] = "same" if abs(change) <= limit else ("up" if change > 0 else "down")
            if better and row["direction"] != "same":
                row["rating"] = "good" if row["direction"] == better else "bad"
        rows.append(row)
    return rows


# ---------------------------------------------------------------- Text für die KI


def _month_line(s: dict) -> str:
    if not s["days_logged"]:
        return f"- {s['label']}: nichts eingetragen."
    parts = [f"- {s['label']}: an {s['days_logged']} von {s['days_elapsed'] or s['days']} Tagen etwas eingetragen, "
             f"{s['days_counted']} davon vollständig."]
    if s["avg_intake"] is not None:
        text = (f"  Essen (Ø an vollständigen Tagen): {_n(s['avg_intake'])} kcal, Eiweiß {_n(s['avg_protein_g'])} g"
                + (f" ({_n(s['protein_per_kg'], 1)} g/kg)" if s["protein_per_kg"] else "")
                + f", Kohlenhydrate {_n(s['avg_carbs_g'])} g, Fett {_n(s['avg_fat_g'])} g")
        if s["avg_fiber_g"] is not None:
            text += f", Ballaststoffe {_n(s['avg_fiber_g'])} g"
        if s["avg_sugar_g"] is not None:
            text += f", Zucker {_n(s['avg_sugar_g'])} g"
        parts.append(text + ".")
    parts.append(f"  Späte Mahlzeiten (ab {LATE_HOUR} Uhr): an {s['late_days']} Tagen.")
    if s["avg_steps"]:
        parts.append(f"  Schritte: Ø {_n(s['avg_steps'])} pro Tag (an {s['steps_days']} Tagen gemessen; "
                     f"{s['step_goal_days']} Tage mit mindestens {_n(s['step_goal'])}).")
    else:
        parts.append("  Schritte: keine Daten.")
    if s["active_days_measured"]:
        parts.append(f"  Aktive Energie: Ø {_n(s['avg_active_kcal'])} kcal an {s['active_days_measured']} Tagen gemessen.")
    if s["avg_balance"] is not None:
        parts.append(f"  Energiebilanz: Ø {_signed(s['avg_balance'])} kcal pro Tag"
                     + (f", hochgerechnet {_signed(s['est_change_kg'], 1)} kg im Monat" if s["est_change_kg"] is not None
                        else "") + " (Faustregel 7.700 kcal ≈ 1 kg).")
    if s["measured_change_kg"] is not None:
        parts.append(f"  Gewogen: {_n(s['weight_from'], 1)} → {_n(s['weight_to'], 1)} kg "
                     f"({_signed(s['measured_change_kg'], 1)} kg).")
    elif s["weight_to"]:
        parts.append(f"  Gewogen: zuletzt {_n(s['weight_to'], 1)} kg.")
    fat, lean = s["body_fat_change"], s["lean_change"]
    if fat:
        parts.append(f"  Körperfett laut Waage (Ø 7 Tage): {_n(fat['from'], 1)} → {_n(fat['to'], 1)} %.")
    elif s["body_fat_end"]:
        parts.append(f"  Körperfett laut Waage (Ø 7 Tage): zuletzt {_n(s['body_fat_end'], 1)} %.")
    if lean:
        parts.append(f"  Magermasse (Ø 7 Tage): {_n(lean['from'], 1)} → {_n(lean['to'], 1)} kg.")
    return "\n".join(parts)


def _top_dishes(conn: sqlite3.Connection, user_id: int, first: date, limit: int = 12) -> str:
    rows = conn.execute(
        """SELECT coalesce(dish_name, description, 'Mahlzeit') AS name, COUNT(*) AS n FROM meals
           WHERE user_id = ? AND eaten_at >= ? AND eaten_at < ? AND kcal IS NOT NULL
           GROUP BY name ORDER BY n DESC, name LIMIT ?""",
        (user_id, first.isoformat(), add_months(first, 1).isoformat(), limit),
    ).fetchall()
    return ", ".join(f"{r['name'][:60]} ({r['n']}×)" for r in rows) or "–"


def _diary(conn: sqlite3.Connection, user_id: int, first: date, now: datetime) -> list[str]:
    meals = conn.execute(
        """SELECT * FROM meals WHERE user_id = ? AND eaten_at >= ? AND eaten_at < ? AND eaten_at <= ?
           ORDER BY eaten_at, id""",
        (user_id, first.isoformat(), add_months(first, 1).isoformat(), now.strftime("%Y-%m-%dT%H:%M")),
    ).fetchall()
    by_day: dict[str, list[str]] = {}
    for meal in meals:
        name = (meal["dish_name"] or meal["description"] or "Mahlzeit")[:60]
        if meal["kcal"] is None:
            text = f"{meal['eaten_at'][11:16]} {name} (nicht geschätzt)"
        else:
            items = json.loads(meal["items_json"]) if meal["items_json"] else []
            parts = ", ".join(i["name"] for i in items[:5] if i.get("name"))
            text = f"{meal['eaten_at'][11:16]} {name} ({_n(meal['kcal'])} kcal" + (f": {parts}" if parts else "") + ")"
        by_day.setdefault(meal["eaten_at"][:10], []).append(text)
    lines = []
    for day, entries in by_day.items():
        d = date.fromisoformat(day)
        lines.append(f"{WEEKDAYS[d.weekday()]} {d:%d.%m.}: " + "; ".join(entries))
    return lines


def month_text(conn: sqlite3.Connection, user: sqlite3.Row, first: date, now: datetime) -> str:
    today = now.date()
    months = [add_months(first, -2), add_months(first, -1), first]
    all_stats = [stats(conn, user, m, today=today) for m in months]
    current = all_stats[-1]

    lines = [f"Monatsbericht für {label(first)} (zum Vergleich: {label(months[0])} und {label(months[1])})."]
    if first_of(today) == first:
        lines.append(f"Der Monat läuft noch (heute ist der {today:%d.%m.}) – es ist ein Zwischenstand.")
    person = []
    if user["sex"] in ("m", "w"):
        person.append("männlich" if user["sex"] == "m" else "weiblich")
    if user["birth_year"]:
        person.append(f"{first.year - user['birth_year']} Jahre")
    if user["height_cm"]:
        person.append(f"{user['height_cm']} cm")
    weight = current["weight_to"] or health.latest_weight(conn, user["id"])
    if weight:
        person.append(f"{_n(weight, 1)} kg")
    lines.append("Person: " + (", ".join(person) if person else "keine Körperdaten angegeben") + ".")
    lines.append(f"Selbst gesetztes Kalorienziel: {_n(user['daily_goal'])} kcal pro Tag.")
    if user["protein_goal_g"]:
        lines.append(f"Selbst gesetztes Eiweißziel: {_n(user['protein_goal_g'])} g pro Tag.")

    lines += ["", "MONATSZAHLEN (vom Programm berechnet, bitte so übernehmen)"]
    lines += [_month_line(s) for s in all_stats]

    lines += ["", "HÄUFIGSTE GERICHTE"]
    for m, s in zip(months, all_stats):
        if s["days_logged"]:
            lines.append(f"- {label(m)}: {_top_dishes(conn, user['id'], m)}")

    weeks = conn.execute(
        """SELECT week_start, report_json FROM reports WHERE user_id = ? AND status = 'ok'
           AND week_start > ? AND week_start < ? ORDER BY week_start""",
        (user["id"], (first - timedelta(days=7)).isoformat(), add_months(first, 1).isoformat()),
    ).fetchall()
    if weeks:
        lines += ["", "WOCHENBERICHTE DES MONATS (Kurzfassung)"]
        for w in weeks:
            content = json.loads(w["report_json"])
            monday = date.fromisoformat(w["week_start"])
            lines.append(f"- Woche ab {monday:%d.%m.}: {content.get('score')}/10 – {content.get('headline', '')}")

    previous = get(conn, user["id"], key(months[1]))
    goals = json.loads(previous["report_json"]).get("goals", []) if previous and previous["report_json"] else []
    lines += ["", "VORSÄTZE AUS DEM LETZTEN MONATSBERICHT"]
    lines += [f"- {g}" for g in goals] if goals else ["Keine – es gibt keinen Monatsbericht für den Vormonat."]

    lines += ["", f"ALLE MAHLZEITEN IM {label(first).upper()}"]
    lines += _diary(conn, user["id"], first, now) or ["(keine)"]
    lines += ["", "Schreibe jetzt den Monatsbericht."]
    return "\n".join(lines)


# ---------------------------------------------------------------- Speichern und Erstellen


def _lock(user_id: int, month: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault((user_id, month), threading.Lock())


def get(conn: sqlite3.Connection, user_id: int, month: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM month_reports WHERE user_id = ? AND month = ?", (user_id, month)).fetchone()


def out(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "status": row["status"],
        "error": row["error"],
        "content": json.loads(row["report_json"]) if row["report_json"] else None,
        "model_label": ai.model_label(row["ai_model"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def generate(
    conn: sqlite3.Connection, user: sqlite3.Row, first: date, unless_newer_than: str | None = None
) -> sqlite3.Row:
    """Erstellt (oder erneuert) den Bericht eines Monats – wie beim Wochenbericht bleibt ein alter
    Bericht erhalten, wenn die KI diesmal fehlschlägt (ai.AIError wird dann weitergereicht)."""
    month = key(first)
    with _lock(user["id"], month):
        existing = get(conn, user["id"], month)
        if (
            unless_newer_than
            and existing is not None
            and existing["status"] == "ok"
            and existing["updated_at"] >= unless_newer_than
        ):
            return existing

        now = datetime.now()
        current = stats(conn, user, first, today=now.date())
        if not current["days_logged"]:
            raise NoData("In diesem Monat ist noch nichts eingetragen.")

        conn.execute(
            """INSERT INTO month_reports (user_id, month, status) VALUES (?, ?, 'pending')
               ON CONFLICT(user_id, month) DO UPDATE SET status = 'pending', updated_at = datetime('now')""",
            (user["id"], month),
        )
        conn.commit()
        report_id = get(conn, user["id"], month)["id"]
        settings = ai.current_settings(conn)
        try:
            result = ai.monthly_report(
                month_text(conn, user, first, now), model=settings["model"], effort=settings["effort"]
            )
        except ai.AIError as exc:
            ai.record_usage(conn, user["id"], "month", report_id, exc.usage)
            if existing is not None and existing["report_json"]:
                conn.execute(
                    "UPDATE month_reports SET status = 'ok', updated_at = ? WHERE id = ?",
                    (existing["updated_at"], existing["id"]),
                )
                conn.commit()
                raise
            conn.execute(
                "UPDATE month_reports SET status = 'error', error = ?, updated_at = datetime('now') WHERE id = ?",
                (str(exc), report_id),
            )
            conn.commit()
            return get(conn, user["id"], month)

        model = result.pop("model", None)
        ai.record_usage(conn, user["id"], "month", report_id, result.pop("usage", None))
        conn.execute(
            """UPDATE month_reports SET status = 'ok', error = NULL, stats_json = ?, report_json = ?, ai_model = ?,
                      seen_at = NULL, created_at = datetime('now'), updated_at = datetime('now')
               WHERE id = ?""",
            (json.dumps(current, ensure_ascii=False), json.dumps(result, ensure_ascii=False), model, report_id),
        )
        conn.commit()
        return get(conn, user["id"], month)


def due_month(now: datetime) -> date:
    """Der Monat, dessen Bericht jetzt fällig ist: der Vormonat, ab dem 1. um 6 Uhr."""
    return add_months(first_of((now - timedelta(hours=AUTO_AFTER_HOURS)).date()), -1)


def notify(conn: sqlite3.Connection, user: sqlite3.Row, first: date, row: sqlite3.Row) -> dict | None:
    """Mitteilung aufs Handy: der Monatsbericht ist da."""
    try:
        content = json.loads(row["report_json"]) if row["report_json"] else {}
        body = "Tippen zum Ansehen."
        if user["push_details"] and content.get("headline"):
            body = f"{content.get('score', '?')}/10 – {content['headline']}"
        return push.send_to_user(
            conn,
            user["id"],
            f"🗓️ Dein Monatsbericht für {MONTHS[first.month - 1]} ist da",
            body[:180],
            url=f"/?monat={key(first)}",
            tag=f"monat-{key(first)}",
        )
    except Exception:  # Mitteilungen dürfen den Bericht nie verhindern
        log.exception("Mitteilung zum Monatsbericht für %s fehlgeschlagen", user["username"])
        return None


def run_due(now: datetime | None = None) -> int:
    """Erstellt fällige Monatsberichte für alle Benutzer. Gibt die Anzahl neuer Berichte zurück."""
    now = now or datetime.now()
    first = due_month(now)
    month = key(first)
    created = 0
    conn = db.connect()
    try:
        for user in conn.execute("SELECT * FROM users ORDER BY id").fetchall():
            row = conn.execute(
                """SELECT status, updated_at < datetime('now', '-15 minutes') AS stale
                   FROM month_reports WHERE user_id = ? AND month = ?""",
                (user["id"], month),
            ).fetchone()
            if row is not None and not (row["status"] == "pending" and row["stale"]):
                continue
            if stats(conn, user, first, today=now.date())["days_logged"] < AUTO_MIN_DAYS:
                continue
            try:
                result = generate(conn, user, first)
            except (ai.AIError, NoData) as exc:
                log.warning("Monatsbericht für %s nicht erstellt: %s", user["username"], exc)
                continue
            if result["status"] == "ok":
                created += 1
                log.info("Monatsbericht %s für %s erstellt", month, user["username"])
                notify(conn, user, first, result)
            else:
                log.warning("Monatsbericht für %s fehlgeschlagen: %s", user["username"], result["error"])
    finally:
        conn.close()
    return created
