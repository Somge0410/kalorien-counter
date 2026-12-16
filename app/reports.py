"""Wochenberichte: Tagebuch aufbereiten, die KI fragen und das Ergebnis speichern."""

import json
import logging
import sqlite3
import threading
from datetime import date, datetime, timedelta

from . import ai, db, energy, health, push

log = logging.getLogger("kalorien.reports")

WEEKDAYS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
AUTO_MIN_DAYS = 3  # automatische Berichte nur, wenn an mindestens 3 Tagen etwas eingetragen wurde
AUTO_AFTER_HOURS = 6  # ... und frühestens montags um 6 Uhr für die Vorwoche

_locks: dict[tuple[int, str], threading.Lock] = {}
_locks_guard = threading.Lock()


class NoData(Exception):
    pass


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _lock(user_id: int, week: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault((user_id, week), threading.Lock())


def get(conn: sqlite3.Connection, user_id: int, week: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM reports WHERE user_id = ? AND week_start = ?", (user_id, week)).fetchone()


def out(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "status": row["status"],
        "error": row["error"],
        "content": json.loads(row["report_json"]) if row["report_json"] else None,
        "stats": json.loads(row["stats_json"]) if row["stats_json"] else None,
        "model_label": ai.model_label(row["ai_model"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# ---------------------------------------------------------------- Tagebuch als Text für die KI


def _n(value: float | None, digits: int = 0) -> str:
    if value is None:
        return "–"
    text = f"{value:,.{digits}f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _signed(value: float, digits: int = 0) -> str:
    return ("+" if value > 0 else "−" if value < 0 else "±") + _n(abs(value), digits)


def diary_text(conn: sqlite3.Connection, user: sqlite3.Row, monday: date, stats: dict, now: datetime) -> str:
    sunday = monday + timedelta(days=6)
    lines = [f"Wochenbericht für {monday:%d.%m.} bis {sunday:%d.%m.%Y}."]
    if week_start(now.date()) == monday:
        lines.append(f"Die Woche läuft noch (heute ist {WEEKDAYS[now.weekday()]}, {now:%d.%m.}) – es ist ein Zwischenstand.")

    person = []
    if user["sex"] in ("m", "w"):
        person.append("männlich" if user["sex"] == "m" else "weiblich")
    if user["birth_year"]:
        person.append(f"{monday.year - user['birth_year']} Jahre")
    if user["height_cm"]:
        person.append(f"{user['height_cm']} cm")
    weight = stats["weight_to"] or stats["weight_from"] or health.latest_weight(conn, user["id"])
    if weight:
        person.append(f"{_n(weight, 1)} kg")
    lines.append("Person: " + (", ".join(person) if person else "keine Körperdaten angegeben") + ".")
    lines.append(f"Selbst gesetztes Kalorienziel: {_n(user['daily_goal'])} kcal pro Tag.")
    if user["protein_goal_g"]:
        lines.append(f"Selbst gesetztes Eiweißziel: {_n(user['protein_goal_g'])} g pro Tag.")
    lines.append("")
    lines.append("TAGEBUCH")

    meals = conn.execute(
        """SELECT * FROM meals WHERE user_id = ? AND eaten_at >= ? AND eaten_at < ? AND eaten_at <= ?
           ORDER BY eaten_at, id""",
        (user["id"], monday.isoformat(), (sunday + timedelta(days=1)).isoformat(), now.strftime("%Y-%m-%dT%H:%M")),
    ).fetchall()
    by_day: dict[str, list[sqlite3.Row]] = {}
    for meal in meals:
        by_day.setdefault(meal["eaten_at"][:10], []).append(meal)

    for info in stats["days"]:
        if info["status"] == "zukunft":
            continue
        d = date.fromisoformat(info["date"])
        head = f"{WEEKDAYS[d.weekday()]} {d:%d.%m.}: "
        if info["meals"]:
            head += (
                f"{_n(info['intake'])} kcal gegessen (Eiweiß {info['protein_g']} g, Kohlenhydrate "
                f"{info['carbs_g']} g, Fett {info['fat_g']} g"
                + (f", Ballaststoffe {info['fiber_g']} g" if info["fiber_g"] is not None else "")
                + (f", Zucker {info['sugar_g']} g" if info["sugar_g"] is not None else "")
                + ")"
            )
        else:
            head += "nichts eingetragen"
        extra = []
        if info["active_measured"]:
            extra.append(f"aktive Energie {_n(info['active_kcal'])} kcal")
        if info["steps"]:
            extra.append(f"{_n(info['steps'])} Schritte")
        if info["weight_kg"]:
            extra.append(f"gewogen {_n(info['weight_kg'], 1)} kg")
        if info["body_fat_pct"]:
            extra.append(f"Körperfett laut Waage {_n(info['body_fat_pct'], 1)} %")
        if info["status"] == "unvollstaendig":
            extra.append("vermutlich nicht alles eingetragen")
        if info["status"] == "heute":
            extra.append("Tag läuft noch")
        lines.append(head + (" · " + " · ".join(extra) if extra else ""))

        for meal in by_day.get(info["date"], []):
            name = meal["dish_name"] or meal["description"] or "Mahlzeit"
            kind = ai.MEAL_TYPE_LABELS.get(meal["meal_type"], meal["meal_type"])
            if meal["kcal"] is None:
                lines.append(f"  - {meal['eaten_at'][11:16]} {kind}: {name} (nicht geschätzt)")
                continue
            line = (
                f"  - {meal['eaten_at'][11:16]} {kind}: {name} ({_n(meal['kcal'])} kcal, "
                f"E {_n(meal['protein_g'])} g, KH {_n(meal['carbs_g'])} g, F {_n(meal['fat_g'])} g"
                + (f", Ballaststoffe {_n(meal['fiber_g'])} g" if meal["fiber_g"] is not None else "")
                + (f", Zucker {_n(meal['sugar_g'])} g" if meal["sugar_g"] is not None else "")
                + ")"
            )
            items = json.loads(meal["items_json"]) if meal["items_json"] else []
            if items:
                line += " – " + "; ".join(f"{i['name']} ({i['portion']})" for i in items)
            if meal["description"] and meal["description"] != name:
                line += f" – Notiz: {meal['description']}"
            lines.append(line)

    lines.append("")
    lines.append("BERECHNETE ZAHLEN (vom Programm, bitte so übernehmen)")
    elapsed = stats["days_elapsed"]
    lines.append(
        f"- Vergangene Tage dieser Woche: {elapsed}; davon vollständig erfasst: {stats['days_counted']}"
        + (f", vermutlich unvollständig: {stats['days_incomplete']}" if stats["days_incomplete"] else "")
        + "."
    )
    if stats["avg_intake"] is not None:
        lines.append(
            f"- Durchschnitt an vollständig erfassten Tagen: {_n(stats['avg_intake'])} kcal gegessen, "
            f"Eiweiß {_n(stats['avg_protein_g'])} g, Kohlenhydrate {_n(stats['avg_carbs_g'])} g, "
            f"Fett {_n(stats['avg_fat_g'])} g"
            + (f", Ballaststoffe {_n(stats['avg_fiber_g'])} g" if stats["avg_fiber_g"] is not None else "")
            + (f", Zucker {_n(stats['avg_sugar_g'])} g" if stats["avg_sugar_g"] is not None else "")
            + "."
        )
    if stats["avg_expenditure"] is not None:
        lines.append(
            f"- Geschätzter Verbrauch: im Schnitt {_n(stats['avg_expenditure'])} kcal pro Tag "
            "(Grundumsatz + Aktivität + Verdauung). "
            + (
                f"Aktive Energie an {stats['active_days_measured']} Tagen gemessen (Ø {_n(stats['avg_active_kcal'])} kcal), "
                "an den übrigen Tagen geschätzt."
                if stats["active_days_measured"]
                else "Keine Aktivitätsdaten – leicht aktiver Alltag angenommen."
            )
        )
    if stats["avg_steps"]:
        lines.append(f"- Schritte: Ø {_n(stats['avg_steps'])} pro Tag.")
    if stats["est_change_kg"] is not None:
        lines.append(
            f"- Energiebilanz: Ø {_signed(stats['avg_balance'])} kcal pro Tag. Hochgerechnet auf die {elapsed} "
            f"vergangenen Tage ergibt das geschätzt {_signed(stats['est_change_kg'], 2)} kg "
            "(Faustregel 7.700 kcal ≈ 1 kg)."
        )
    elif stats["profile_missing"]:
        lines.append("- Energiebilanz: nicht berechenbar, weil Körperdaten (Größe, Geburtsjahr, Gewicht) fehlen.")
    else:
        lines.append("- Energiebilanz: nicht berechenbar, zu wenige vollständig erfasste Tage.")
    if stats["measured_change_kg"] is not None:
        lines.append(
            f"- Gewogen: von {_n(stats['weight_from'], 1)} kg auf {_n(stats['weight_to'], 1)} kg "
            f"({_signed(stats['measured_change_kg'], 1)} kg)."
        )
    else:
        lines.append("- Gewogen: keine zwei Messungen, also keine gemessene Veränderung.")
    lines.append("")
    lines.append("Schreibe jetzt den Wochenbericht.")
    return "\n".join(lines)


# ---------------------------------------------------------------- Erstellen


def generate(
    conn: sqlite3.Connection, user: sqlite3.Row, monday: date, unless_newer_than: str | None = None
) -> sqlite3.Row:
    """Erstellt (oder erneuert) den Bericht einer Woche.

    Schlägt die KI fehl und gab es schon einen Bericht, bleibt der alte erhalten und ai.AIError
    wird weitergereicht. Ohne alten Bericht wird der Fehler am Bericht gespeichert.
    """
    week = monday.isoformat()
    with _lock(user["id"], week):
        existing = get(conn, user["id"], week)
        if (
            unless_newer_than
            and existing is not None
            and existing["status"] == "ok"
            and existing["updated_at"] >= unless_newer_than
        ):
            return existing  # wurde gerade eben schon (z. B. automatisch) erstellt

        now = datetime.now()
        stats = energy.summarize(conn, user, monday, 7, today=now.date())
        if not stats["days_logged"]:
            raise NoData("In dieser Woche ist noch nichts eingetragen.")

        conn.execute(
            """INSERT INTO reports (user_id, week_start, status) VALUES (?, ?, 'pending')
               ON CONFLICT(user_id, week_start) DO UPDATE SET status = 'pending', updated_at = datetime('now')""",
            (user["id"], week),
        )
        conn.commit()

        settings = ai.current_settings(conn)
        report_id = get(conn, user["id"], week)["id"]
        try:
            result = ai.weekly_report(
                diary_text(conn, user, monday, stats, now), model=settings["model"], effort=settings["effort"]
            )
        except ai.AIError as exc:
            ai.record_usage(conn, user["id"], "report", report_id, exc.usage)
            if existing is not None and existing["report_json"]:
                conn.execute(
                    "UPDATE reports SET status = 'ok', updated_at = ? WHERE id = ?",
                    (existing["updated_at"], existing["id"]),
                )
                conn.commit()
                raise
            conn.execute(
                """UPDATE reports SET status = 'error', error = ?, updated_at = datetime('now')
                   WHERE user_id = ? AND week_start = ?""",
                (str(exc), user["id"], week),
            )
            conn.commit()
            return get(conn, user["id"], week)

        model = result.pop("model", None)
        ai.record_usage(conn, user["id"], "report", report_id, result.pop("usage", None))
        conn.execute(
            """UPDATE reports SET status = 'ok', error = NULL, stats_json = ?, report_json = ?, ai_model = ?,
                      seen_at = NULL, created_at = datetime('now'), updated_at = datetime('now')
               WHERE user_id = ? AND week_start = ?""",
            (json.dumps(stats, ensure_ascii=False), json.dumps(result, ensure_ascii=False), model, user["id"], week),
        )
        conn.commit()
        return get(conn, user["id"], week)


def due_week(now: datetime) -> date:
    """Die Woche, deren Bericht jetzt fällig ist: die Vorwoche, ab Montag 6 Uhr."""
    return week_start((now - timedelta(hours=AUTO_AFTER_HOURS)).date()) - timedelta(days=7)


def notify(conn: sqlite3.Connection, user: sqlite3.Row, monday: date, row: sqlite3.Row) -> dict | None:
    """Mitteilung aufs Handy: der Wochenbericht ist da (wenn Geräte eingeschaltet sind)."""
    try:
        content = json.loads(row["report_json"]) if row["report_json"] else {}
        body = "Tippen zum Ansehen."
        if user["push_details"] and content.get("headline"):
            body = f"{content.get('score', '?')}/10 – {content['headline']}"
        return push.send_to_user(
            conn,
            user["id"],
            "📊 Dein Wochenbericht ist da",
            body[:180],
            url=f"/?woche={monday.isoformat()}",
            tag=f"bericht-{monday.isoformat()}",
        )
    except Exception:  # Mitteilungen dürfen den Bericht nie verhindern
        log.exception("Mitteilung zum Wochenbericht für %s fehlgeschlagen", user["username"])
        return None


def run_due(now: datetime | None = None) -> int:
    """Erstellt fällige Wochenberichte für alle Benutzer. Gibt die Anzahl neuer Berichte zurück."""
    now = now or datetime.now()
    monday = due_week(now)
    week = monday.isoformat()
    created = 0
    conn = db.connect()
    try:
        for user in conn.execute("SELECT * FROM users ORDER BY id").fetchall():
            row = conn.execute(
                """SELECT status, updated_at < datetime('now', '-15 minutes') AS stale
                   FROM reports WHERE user_id = ? AND week_start = ?""",
                (user["id"], week),
            ).fetchone()
            if row is not None and not (row["status"] == "pending" and row["stale"]):
                continue
            stats = energy.summarize(conn, user, monday, 7, today=now.date())
            if stats["days_logged"] < AUTO_MIN_DAYS:
                continue
            try:
                result = generate(conn, user, monday)
            except (ai.AIError, NoData) as exc:
                log.warning("Wochenbericht für %s nicht erstellt: %s", user["username"], exc)
                continue
            if result["status"] == "ok":
                created += 1
                log.info("Wochenbericht %s für %s erstellt", week, user["username"])
                notify(conn, user, monday, result)
            else:
                log.warning("Wochenbericht für %s fehlgeschlagen: %s", user["username"], result["error"])
    finally:
        conn.close()
    return created
