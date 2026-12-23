"""Kalorien-Tagebuch: Web-Server (FastAPI)."""

import asyncio
import csv
import io
import json
import logging
import sqlite3
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.middleware.sessions import SessionMiddleware

from . import ai, auth, backup, config, db, energy, health, images, learn, monthly, products, push, recipes, reports
from . import items as meal_items

log = logging.getLogger("kalorien")

MEAL_TYPES = ("fruehstueck", "mittag", "abend", "snack")
TIME_FORMAT = "%Y-%m-%dT%H:%M"


async def background_jobs() -> None:
    """Prüft stündlich, ob etwas fällig ist: die nächtliche Sicherung (ab 3 Uhr), die
    Wochenberichte (montags ab 6 Uhr für die Vorwoche) und die Monatsberichte (am 1. ab 6 Uhr)."""
    jobs = [(backup.run_due, "der Datensicherung")]
    if config.AUTO_REPORTS:
        jobs.append((reports.run_due, "den Wochenberichten"))
        jobs.append((monthly.run_due, "den Monatsberichten"))
    await asyncio.sleep(60)
    while True:
        for job, name in jobs:
            try:
                await asyncio.to_thread(job)
            except Exception:
                log.exception("Fehler bei %s", name)
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    task = asyncio.create_task(background_jobs()) if (config.AUTO_REPORTS or config.AUTO_BACKUP) else None
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Kalorien", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.secret_key(),
    session_cookie="kalorien_session",
    max_age=config.SESSION_DAYS * 24 * 3600,
    same_site="lax",
    https_only=config.HTTPS_ONLY,
)
class RevalidatingStaticFiles(StaticFiles):
    """Browser sollen nach einem Update sofort die neuen Dateien laden (ETag-Prüfung, meist nur 304)."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", RevalidatingStaticFiles(directory=config.STATIC_DIR), name="static")

limiter = auth.LoginLimiter()


# ---------------------------------------------------------------- Hilfsfunktionen


def now_local() -> str:
    return datetime.now().strftime(TIME_FORMAT)


def parse_time(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip()[:16], TIME_FORMAT).strftime(TIME_FORMAT)
    except ValueError:
        raise HTTPException(400, "Ungültiger Zeitpunkt.") from None


def parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, "Ungültiges Datum.") from None


def guess_meal_type(eaten_at: str) -> str:
    hour = int(eaten_at[11:13])
    if 4 <= hour < 11:
        return "fruehstueck"
    if 11 <= hour < 15:
        return "mittag"
    if 17 <= hour < 22:
        return "abend"
    return "snack"


def user_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "daily_goal": row["daily_goal"],
        "protein_goal_g": row["protein_goal_g"],
    }


def optional_grams(value) -> float | None:
    """Grammwert aus der KI-Antwort; None, wenn er fehlt oder unbrauchbar ist."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, 1) if 0 <= number <= 2000 else None


def share_ratio(copy: sqlite3.Row, source: sqlite3.Row) -> float:
    """Portion der Kopie im Vergleich zur Vorlage: gespeichert, bei älteren Kopien aus der KI-Schätzung abgeleitet."""
    factor = copy["share_factor"]
    if not factor and copy["kcal_ai"] and source["kcal_ai"]:
        factor = copy["kcal_ai"] / source["kcal_ai"]
    if not factor or not 0.1 <= factor <= 10:
        return 1.0
    return 1.0 if abs(factor - 1) < 0.03 else round(factor, 2)


def linked_meals(conn: sqlite3.Connection, meal: sqlite3.Row) -> list[dict]:
    """Dieselbe Mahlzeit bei den anderen („Gemeinsam gegessen“, in beide Richtungen) – jeweils mit deren Portion
    im Vergleich zu dieser (0,5 = halb so viel)."""
    query = """SELECT m.*, u.display_name, u.username FROM meals m JOIN users u ON u.id = m.user_id
               WHERE {} AND m.user_id != ? ORDER BY m.id"""
    links = [
        {"row": r, "factor": share_ratio(r, meal)}
        for r in conn.execute(query.format("m.shared_from = ?"), (meal["id"], meal["user_id"]))
    ]
    if meal["shared_from"]:
        source = conn.execute(query.format("m.id = ?"), (meal["shared_from"], meal["user_id"])).fetchone()
        if source is not None:
            links.append({"row": source, "factor": round(1 / share_ratio(meal, source), 2)})
    return links


def meal_out(conn: sqlite3.Connection | None, row: sqlite3.Row) -> dict:
    """Mahlzeit für die App. Mit `conn` steht in `shared_to`, bei wem sie (per „Gemeinsam gegessen“) auch steht,
    und in `linked`, bei wem dieselbe Mahlzeit steht (auch die Vorlage, wenn das hier eine Kopie ist)."""
    shared_to, linked, also_at = [], [], {}
    if conn is not None:
        for link in linked_meals(conn, row):
            other = link["row"]
            entry = {"user_id": other["user_id"], "name": person_name(other), "meal_id": other["id"]}
            if other["shared_from"] == row["id"]:
                shared_to.append(entry)
            if other["status"] == "ok" and other["kcal"] is not None:
                linked.append({**entry, "factor": link["factor"]})
            for item in json.loads(other["items_json"] or "[]"):
                if isinstance(item, dict) and item.get("added") and item.get("add_id"):
                    also_at.setdefault(item["add_id"], []).append(entry["name"])
    items = []
    for item in json.loads(row["items_json"] or "[]"):
        if isinstance(item, dict):
            shown = meal_items.view(item)
            shown["also_at"] = also_at.get(shown["add_id"], []) if shown["add_id"] else []
            items.append(shown)
    image_url = thumb_url = None
    if row["image_file"]:
        version = row["image_file"][:8]
        image_url = f"/api/meals/{row['id']}/image?v={version}"
        thumb_url = f"/api/meals/{row['id']}/image?thumb=1&v={version}"
    return {
        "id": row["id"],
        "eaten_at": row["eaten_at"],
        "meal_type": row["meal_type"],
        "description": row["description"] or "",
        "image_url": image_url,
        "thumb_url": thumb_url,
        "status": row["status"],
        "error": row["error"],
        "is_food": None if row["is_food"] is None else bool(row["is_food"]),
        "dish_name": row["dish_name"],
        "kcal": row["kcal"],
        "kcal_ai": row["kcal_ai"],
        "kcal_min": row["kcal_min"],
        "kcal_max": row["kcal_max"],
        "protein_g": row["protein_g"],
        "carbs_g": row["carbs_g"],
        "fat_g": row["fat_g"],
        "fiber_g": row["fiber_g"],
        "sugar_g": row["sugar_g"],
        "confidence": row["confidence"],
        "items": items,
        "notes": row["ai_notes"],
        "model": row["ai_model"],
        "model_label": ai.model_label(row["ai_model"]),
        "ai_cost_usd": row["ai_cost_usd"],
        "recipe_id": row["recipe_id"],
        "shared_from": bool(row["shared_from"]),
        "shared_to": shared_to,
        "linked": linked,
    }


def get_meal(conn: sqlite3.Connection, meal_id: int, user_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM meals WHERE id = ? AND user_id = ?", (meal_id, user_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Mahlzeit nicht gefunden.")
    return row


ai_settings = ai.current_settings


def run_analysis(conn: sqlite3.Connection, meal: sqlite3.Row) -> None:
    """Fragt die KI und speichert das Ergebnis (oder den Fehler) in der Mahlzeit."""
    image_bytes = None
    if meal["image_file"]:
        path = config.IMAGE_DIR / meal["image_file"]
        if path.is_file():
            image_bytes = path.read_bytes()
    settings = ai_settings(conn)
    try:
        result = ai.estimate(
            image_bytes,
            meal["description"],
            meal["meal_type"],
            meal["eaten_at"],
            model=settings["model"],
            effort=settings["effort"],
            hints=learn.hints(conn, meal["user_id"]),
            dishes=learn.dishes_text(conn),
        )
    except ai.AIError as exc:
        ai.record_usage(conn, meal["user_id"], "meal", meal["id"], exc.usage)
        conn.execute(
            "UPDATE meals SET status = 'error', error = ?, updated_at = datetime('now') WHERE id = ?",
            (str(exc), meal["id"]),
        )
        conn.commit()
        return

    ai.record_usage(conn, meal["user_id"], "meal", meal["id"], result.pop("usage", None))
    kcal = max(0, int(result["kcal_total"]))
    conn.execute(
        """UPDATE meals SET status = 'ok', error = NULL, is_food = ?, dish_name = ?,
               kcal = ?, kcal_ai = ?, kcal_min = ?, kcal_max = ?,
               protein_g = ?, carbs_g = ?, fat_g = ?, fiber_g = ?, sugar_g = ?, confidence = ?,
               items_json = ?, ai_notes = ?, ai_model = ?, updated_at = datetime('now')
           WHERE id = ?""",
        (
            int(bool(result["is_food"])),
            result["dish_name"].strip()[:120],
            kcal,
            kcal,
            max(0, int(result["kcal_min"])),
            max(0, int(result["kcal_max"])),
            round(float(result["protein_g"]), 1),
            round(float(result["carbs_g"]), 1),
            round(float(result["fat_g"]), 1),
            optional_grams(result.get("fiber_g")),
            optional_grams(result.get("sugar_g")),
            result["confidence"],
            json.dumps(meal_items.clean_ai(result["items"]), ensure_ascii=False),
            result["notes"].strip(),
            result.get("model"),
            meal["id"],
        ),
    )
    # Neue Schätzung, neue Zutaten: frühere Korrekturen an dieser Mahlzeit gelten nicht mehr
    conn.execute("DELETE FROM item_corrections WHERE meal_id = ?", (meal["id"],))
    conn.commit()


# ---------------------------------------------------------------- Anmeldung


def current_user(request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> sqlite3.Row:
    uid = request.session.get("uid")
    if uid is None:
        raise HTTPException(401, "Nicht angemeldet.")
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if row is None or request.session.get("pw") != auth.session_marker(row["password_hash"]):
        request.session.clear()
        raise HTTPException(401, "Nicht angemeldet.")
    return row


class LoginIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


@app.post("/api/login")
def login(body: LoginIn, request: Request, conn: sqlite3.Connection = Depends(db.get_db)):
    ip = request.client.host if request.client else "?"
    wait = limiter.blocked_for(ip)
    if wait:
        raise HTTPException(429, f"Zu viele Fehlversuche. Bitte in {wait // 60 + 1} Minuten erneut versuchen.")
    row = conn.execute("SELECT * FROM users WHERE username = ?", (body.username.strip(),)).fetchone()
    ok = auth.verify_password(body.password, row["password_hash"] if row else auth.DUMMY_HASH)
    if not row or not ok:
        limiter.failure(ip)
        raise HTTPException(401, "Benutzername oder Passwort falsch.")
    limiter.reset(ip)
    request.session.clear()
    request.session["uid"] = row["id"]
    request.session["pw"] = auth.session_marker(row["password_hash"])
    return user_out(row)


@app.post("/api/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


def me_out(conn: sqlite3.Connection, user: sqlite3.Row) -> dict:
    unread = conn.execute(
        """SELECT week_start FROM reports WHERE user_id = ? AND status = 'ok' AND seen_at IS NULL
           ORDER BY week_start DESC LIMIT 1""",
        (user["id"],),
    ).fetchone()
    unread_month = conn.execute(
        """SELECT month FROM month_reports WHERE user_id = ? AND status = 'ok' AND seen_at IS NULL
           ORDER BY month DESC LIMIT 1""",
        (user["id"],),
    ).fetchone()
    return {
        **user_out(user),
        "sex": user["sex"],
        "birth_year": user["birth_year"],
        "height_cm": user["height_cm"],
        "weight_kg": health.latest_weight(conn, user["id"]),
        "target_weight_kg": user["target_weight_kg"],
        "has_health_token": bool(user["health_token_hash"]),
        "unread_report": unread["week_start"] if unread else None,
        "unread_month": unread_month["month"] if unread_month else None,
        "is_owner": is_owner(conn, user),
    }


def is_owner(conn: sqlite3.Connection, user: sqlite3.Row) -> bool:
    """Der zuerst angelegte Benutzer verwaltet die Datensicherung (sie enthält die Daten aller)."""
    return user["id"] == conn.execute("SELECT MIN(id) FROM users").fetchone()[0]


def require_owner(
    conn: sqlite3.Connection, user: sqlite3.Row, message: str = "Die Datensicherung verwaltet der zuerst angelegte Benutzer."
) -> None:
    if not is_owner(conn, user):
        raise HTTPException(403, message)


def person_name(row: sqlite3.Row) -> str:
    return row["display_name"] or row["username"]


# ---------------------------------------------------------------- Mitteilungen (Web Push)


def push_out(conn: sqlite3.Connection, user: sqlite3.Row) -> dict:
    devices = conn.execute(
        "SELECT * FROM push_subscriptions WHERE user_id = ? ORDER BY id", (user["id"],)
    ).fetchall()
    out = {
        "available": push.available(),
        "public_key": None,
        "details": bool(user["push_details"]),
        "devices": [
            {
                "endpoint": d["endpoint"],
                "device": d["device"],
                "created_at": d["created_at"],
                "last_ok_at": d["last_ok_at"],
                "last_error": d["last_error"],
            }
            for d in devices
        ],
    }
    if out["available"]:
        try:
            out["public_key"] = push.public_key()
        except push.PushError:
            out["available"] = False
    return out


@app.get("/api/push")
def get_push(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    return push_out(conn, user)


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class PushSubscribeIn(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: PushKeys


@app.post("/api/push/subscribe")
def push_subscribe(
    body: PushSubscribeIn, request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    if not push.available():
        raise HTTPException(503, "Auf dem Pi fehlen die Pakete für Mitteilungen – bitte das Update einspielen.")
    if not push.check_endpoint(body.endpoint):
        raise HTTPException(400, "Unbekannter Mitteilungsdienst.")
    if not push.check_keys(body.keys.p256dh, body.keys.auth):
        raise HTTPException(400, "Ungültige Schlüssel vom Gerät.")
    # Ein Gerät gehört dem, der gerade angemeldet ist (z. B. nach Benutzerwechsel)
    conn.execute(
        """INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, device, created_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(endpoint) DO UPDATE SET user_id = excluded.user_id, p256dh = excluded.p256dh,
               auth = excluded.auth, device = excluded.device, last_error = NULL""",
        (
            user["id"],
            body.endpoint,
            body.keys.p256dh,
            body.keys.auth,
            push.device_label(request.headers.get("user-agent", "")),
            now_local(),
        ),
    )
    push.remember_origin(conn, request.headers.get("origin"))
    conn.commit()
    return push_out(conn, user)


class PushEndpointIn(BaseModel):
    endpoint: str = Field(max_length=1000)


@app.post("/api/push/unsubscribe")
def push_unsubscribe(
    body: PushEndpointIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ? AND user_id = ?", (body.endpoint, user["id"]))
    conn.commit()
    return push_out(conn, user)


class PushSettingsIn(BaseModel):
    details: bool


@app.put("/api/push")
def put_push(body: PushSettingsIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    conn.execute("UPDATE users SET push_details = ? WHERE id = ?", (int(body.details), user["id"]))
    conn.commit()
    return push_out(conn, conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone())


@app.post("/api/push/test")
def push_test(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    if not push.available():
        raise HTTPException(503, "Auf dem Pi fehlen die Pakete für Mitteilungen – bitte das Update einspielen.")
    if not conn.execute("SELECT 1 FROM push_subscriptions WHERE user_id = ?", (user["id"],)).fetchone():
        raise HTTPException(400, "Noch kein Gerät für Mitteilungen eingeschaltet.")
    result = push.send_to_user(
        conn,
        user["id"],
        "🔔 Kalorien: Test",
        "So sehen die Mitteilungen aus – montags kommt hier der Wochenbericht, am Monatsanfang der Monatsbericht.",
        url="/",
        tag="test",
    )
    return result


@app.get("/api/household")
def household(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Die anderen Benutzer (nur Namen) – für „Gemeinsam gegessen“."""
    rows = conn.execute("SELECT * FROM users WHERE id != ? ORDER BY id", (user["id"],)).fetchall()
    return [{"id": row["id"], "name": person_name(row)} for row in rows]


@app.get("/api/me")
def me(user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    return me_out(conn, user)


class SettingsIn(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=60)
    daily_goal: int | None = Field(default=None, ge=500, le=10000)
    sex: Literal["m", "w"] | None = None
    birth_year: int | None = Field(default=None, ge=1900, le=2030)
    height_cm: int | None = Field(default=None, ge=100, le=250)
    weight_kg: float | None = Field(default=None, ge=25, le=400)
    protein_goal_g: int | None = Field(default=None, ge=20, le=400)
    target_weight_kg: float | None = Field(default=None, ge=30, le=300)


@app.put("/api/me")
def update_me(
    body: SettingsIn,
    background: BackgroundTasks,
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    changes = body.model_dump(exclude_unset=True)
    if changes.get("display_name") is not None:
        conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (changes["display_name"].strip(), user["id"]))
    if changes.get("daily_goal") is not None:
        conn.execute("UPDATE users SET daily_goal = ? WHERE id = ?", (changes["daily_goal"], user["id"]))
    if "birth_year" in changes and changes["birth_year"] and changes["birth_year"] > date.today().year - 5:
        raise HTTPException(400, "Bitte ein gültiges Geburtsjahr angeben.")
    for column in ("sex", "birth_year", "height_cm", "protein_goal_g"):
        if column in changes:
            conn.execute(f"UPDATE users SET {column} = ? WHERE id = ?", (changes[column], user["id"]))
    conn.commit()
    # Ein geändertes Gewicht zählt als Messung von heute
    weight = changes.get("weight_kg")
    if weight is not None and weight != health.latest_weight(conn, user["id"]):
        health.save(conn, user["id"], date.today(), {"weight_kg": round(weight, 1)}, source="app")
        background.add_task(notify_milestone, user["id"])
    if "target_weight_kg" in changes:
        target = changes["target_weight_kg"]
        if target is None:
            conn.execute(
                """UPDATE users SET target_weight_kg = NULL, target_start_kg = NULL, target_set_on = NULL,
                       target_milestones = NULL WHERE id = ?""",
                (user["id"],),
            )
        elif target != user["target_weight_kg"]:  # neues Ziel: der Fortschritt zählt ab jetzt
            conn.execute(
                """UPDATE users SET target_weight_kg = ?, target_start_kg = ?, target_set_on = ?,
                       target_milestones = NULL WHERE id = ?""",
                (
                    round(target, 1),
                    health.latest_weight(conn, user["id"]),
                    date.today().isoformat(),
                    user["id"],
                ),
            )
        conn.commit()
    return me_out(conn, conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone())


@app.post("/api/me/health-token")
def create_health_token(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Neuer Schlüssel für den Kurzbefehl. Wird nur dieses eine Mal angezeigt; ein alter wird ungültig."""
    token = auth.new_token()
    conn.execute("UPDATE users SET health_token_hash = ? WHERE id = ?", (auth.token_hash(token), user["id"]))
    conn.commit()
    return {"token": token}


@app.delete("/api/me/health-token")
def delete_health_token(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    conn.execute("UPDATE users SET health_token_hash = NULL WHERE id = ?", (user["id"],))
    conn.commit()
    return {"ok": True}


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=8, max_length=200)


@app.post("/api/me/password")
def change_password(
    body: PasswordIn, request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    if not auth.verify_password(body.current, user["password_hash"]):
        raise HTTPException(400, "Aktuelles Passwort ist falsch.")
    new_hash = auth.hash_password(body.new)
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, user["id"]))
    conn.commit()
    request.session["pw"] = auth.session_marker(new_hash)
    return {"ok": True}


class ResetPasswordIn(BaseModel):
    new: str = Field(min_length=8, max_length=200)


@app.post("/api/users/{user_id}/password")
def reset_password(
    user_id: int, body: ResetPasswordIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    """Der Besitzer setzt ein vergessenes Passwort neu. Die Person wird überall abgemeldet; Sperren nach
    Fehlversuchen werden aufgehoben."""
    require_owner(conn, user, "Passwörter anderer setzt nur der zuerst angelegte Benutzer.")
    if user_id == user["id"]:
        raise HTTPException(400, "Dein eigenes Passwort änderst du unter „Passwort ändern“.")
    target = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if target is None:
        raise HTTPException(404, "Diesen Benutzer gibt es nicht.")
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (auth.hash_password(body.new), user_id))
    conn.commit()
    limiter.clear()
    log.info("Passwort von %s durch %s neu gesetzt", target["username"], user["username"])
    return {"ok": True, "name": person_name(target)}


# ---------------------------------------------------------------- KI-Einstellungen


@app.get("/api/ai-settings")
def get_ai_settings(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    current = ai_settings(conn)
    models = [{"id": key, "label": label, "hint": hint} for key, (label, hint) in ai.MODELS.items()]
    if current["model"] not in ai.MODELS:
        models.append({"id": current["model"], "label": current["model"], "hint": "Eigenes Modell aus der .env."})
    efforts = [{"id": key, "label": label} for key, label in ai.EFFORTS.items()]
    if current["effort"] not in ai.EFFORTS:
        efforts.append({"id": current["effort"], "label": "Standard des Modells"})
    return {**current, "models": models, "efforts": efforts}


class AISettingsIn(BaseModel):
    model: str = Field(max_length=100)
    effort: str = Field(max_length=20)


@app.put("/api/ai-settings")
def put_ai_settings(body: AISettingsIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    if body.model not in ai.MODELS and body.model != config.MODEL:
        raise HTTPException(400, "Unbekanntes Modell.")
    if body.effort not in ai.EFFORTS and body.effort != config.EFFORT:
        raise HTTPException(400, "Unbekannte Gründlichkeit.")
    conn.executemany(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        [("ai_model", body.model), ("ai_effort", body.effort)],
    )
    conn.commit()
    return get_ai_settings(user, conn)


@app.get("/api/ai-hints")
def get_ai_hints(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Was die KI zusätzlich mitbekommt: Geschirrgrößen (Haushalt) und die eigenen gelernten Korrekturen."""
    return {
        "dishes": learn.dishes(conn),
        "learned": [learn.describe(entry) for entry in learn.learned(conn, user["id"])],
    }


class DishesIn(BaseModel):
    dish_plate_cm: int | None = Field(default=None, ge=0, le=100)
    dish_bowl_ml: int | None = Field(default=None, ge=0, le=5000)
    dish_glass_ml: int | None = Field(default=None, ge=0, le=5000)


@app.put("/api/ai-hints/dishes")
def put_dishes(body: DishesIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    values = body.model_dump()
    for key, label, unit, low, high in learn.DISHES:
        value = values[key]
        if value and not low <= value <= high:
            raise HTTPException(400, f"{label}: bitte zwischen {low} und {high} {unit.split()[0]} angeben.")
    learn.save_dishes(conn, values)
    conn.commit()
    return get_ai_hints(user, conn)


@app.delete("/api/ai-hints/learned")
def forget_learned(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    learn.forget(conn, user["id"])
    conn.commit()
    return get_ai_hints(user, conn)


# ---------------------------------------------------------------- Mahlzeiten


@app.post("/api/meals")
def create_meal(
    background: BackgroundTasks,
    photo: UploadFile | None = File(default=None),
    description: str = Form(default=""),
    eaten_at: str = Form(default=""),
    meal_type: str = Form(default=""),
    share_with: str = Form(default=""),
    share_factor: str = Form(default="1"),
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    description = description.strip()[:1000]
    partner, factor = None, 1.0
    if share_with.strip():
        partner = share_partner(conn, user, share_with.strip())
        try:
            factor = float(share_factor.replace(",", "."))
        except ValueError:
            factor = 0
        if not SHARE_MIN <= factor <= SHARE_MAX:
            raise HTTPException(400, "Die Portion muss zwischen 25 % und 300 % liegen.")
    image_file = None
    if photo is not None:
        data = photo.file.read(config.MAX_UPLOAD_BYTES + 1)
        if len(data) > config.MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Das Foto ist zu groß (max. 25 MB).")
        if data:
            try:
                image_file = images.save_upload(data)
            except images.ImageError as exc:
                raise HTTPException(400, str(exc)) from None
    if not image_file and not description:
        raise HTTPException(400, "Bitte ein Foto oder eine Beschreibung angeben.")

    eaten_at = parse_time(eaten_at) or now_local()
    if meal_type not in MEAL_TYPES:
        meal_type = guess_meal_type(eaten_at)

    cur = conn.execute(
        "INSERT INTO meals (user_id, eaten_at, meal_type, description, image_file) VALUES (?, ?, ?, ?, ?)",
        (user["id"], eaten_at, meal_type, description or None, image_file),
    )
    conn.commit()
    meal = get_meal(conn, cur.lastrowid, user["id"])
    run_analysis(conn, meal)
    shared = share_meal(conn, get_meal(conn, meal["id"], user["id"]), user, partner, factor) if partner else None
    if shared:
        background.add_task(notify_shared, user["id"], shared["user_id"], shared["meal_id"])
    out = meal_out(conn, get_meal(conn, meal["id"], user["id"]))
    out["shared"] = shared
    return out


SHARE_MIN, SHARE_MAX = 0.25, 3.0
SHARE_NOTE_STARTS = ("Auch bei ", "Gemeinsam gegessen – von ", "Nochmal gegessen mit ")


def scaled_values(source: sqlite3.Row, factor: float) -> dict:
    """Kalorien, Spanne, Nährwerte und Bestandteile einer Mahlzeit × factor (für eine andere Portion)."""
    same = abs(factor - 1) < 1e-9
    factor_text = f"{factor:g}".replace(".", ",")

    def scaled(value):
        return None if value is None else round(value * factor, 1)

    items = json.loads(source["items_json"]) if source["items_json"] else []
    for item in items:
        item.pop("added_by", None)  # in der Kopie ist es der eigene Eintrag
        if isinstance(item.get("kcal"), (int, float)):
            item["kcal"] = round(item["kcal"] * factor)
        if not same:
            meal_items.scale(item, factor)
            if item.get("portion"):
                item["portion"] = f"{item['portion']} × {factor_text}"
    kcal = round(source["kcal"] * factor)
    return {
        "kcal": kcal,
        "kcal_ai": round(source["kcal_ai"] * factor) if source["kcal_ai"] is not None else kcal,
        "kcal_min": round(source["kcal_min"] * factor) if source["kcal_min"] is not None else None,
        "kcal_max": round(source["kcal_max"] * factor) if source["kcal_max"] is not None else None,
        "protein_g": scaled(source["protein_g"]),
        "carbs_g": scaled(source["carbs_g"]),
        "fat_g": scaled(source["fat_g"]),
        "fiber_g": scaled(source["fiber_g"]),
        "sugar_g": scaled(source["sugar_g"]),
        "items_json": json.dumps(items, ensure_ascii=False),
    }


def without_share_notes(notes: str | None) -> str | None:
    """Hinweise wie „Auch bei … eingetragen“ gehören zur ursprünglichen Mahlzeit, nicht zu einer Kopie."""
    if not notes:
        return notes
    parts = [p for p in notes.split("\n\n") if not p.strip().startswith(SHARE_NOTE_STARTS)]
    return "\n\n".join(parts) or None


def notify_shared(owner_id: int, partner_id: int, meal_id: int) -> None:
    """Mitteilung an den anderen: es wurde etwas für ihn mit eingetragen. Läuft nach der Antwort, mit eigener
    Verbindung – eine fehlgeschlagene Mitteilung ändert nichts am Eintrag."""
    conn = db.connect()
    try:
        owner = conn.execute("SELECT * FROM users WHERE id = ?", (owner_id,)).fetchone()
        partner = conn.execute("SELECT * FROM users WHERE id = ?", (partner_id,)).fetchone()
        meal = conn.execute("SELECT * FROM meals WHERE id = ? AND user_id = ?", (meal_id, partner_id)).fetchone()
        if owner is None or partner is None or meal is None:
            return
        day = meal["eaten_at"][:10]
        when = parse_day(day)
        today = date.today()
        when_text = (
            "heute" if when == today else "gestern" if when == today - timedelta(days=1) else f"am {when:%d.%m.}"
        )
        body = "Tippen zum Ansehen – die Portion lässt sich dort anpassen."
        if partner["push_details"]:
            what = meal["dish_name"] or meal["description"] or "Eine Mahlzeit"
            kcal = f" · {meal['kcal']} kcal" if meal["kcal"] is not None else ""
            body = f"{what}{kcal} ({when_text}). Tippen zum Ansehen oder Anpassen."
        result = push.send_to_user(
            conn,
            partner_id,
            f"🍽️ {person_name(owner)} hat etwas für dich eingetragen",
            body[:180],
            url=f"/?tag={day}&mahlzeit={meal_id}",
            tag=f"geteilt-{meal_id}",
        )
        log.info("Mitteilung an %s zur geteilten Mahlzeit %s: %s gesendet", partner["username"], meal_id, result["sent"])
    except Exception:  # Mitteilungen dürfen nie etwas anderes verhindern
        log.exception("Mitteilung zur geteilten Mahlzeit %s fehlgeschlagen", meal_id)
    finally:
        conn.close()


def notify_milestone(user_id: int) -> None:
    """Nach einem neuen Gewicht: ist eine Etappe zum Zielgewicht geschafft, gibt es eine Mitteilung (einmal je
    Etappe). Läuft nach der Antwort, mit eigener Verbindung."""
    conn = db.connect()
    try:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None or user["target_weight_kg"] is None:
            return
        notified = json.loads(user["target_milestones"] or "[]")
        current = energy.current_weight(conn, user_id, date.today())
        keys, due = energy.milestone_due(user["target_start_kg"], user["target_weight_kg"], current, notified)
        if set(keys) <= set(notified):
            return
        conn.execute(
            "UPDATE users SET target_milestones = ? WHERE id = ?", (json.dumps(sorted(set(notified) | set(keys))), user_id)
        )
        conn.commit()
        if due is not None:
            title, body = energy.milestone_text(due)
            result = push.send_to_user(conn, user_id, title, body, url="/?gewicht", tag="zielgewicht")
            log.info("Etappe zum Zielgewicht für %s: %s – %s gesendet", user["username"], title, result["sent"])
    except Exception:  # Mitteilungen dürfen nie etwas anderes verhindern
        log.exception("Etappen-Mitteilung für Benutzer %s fehlgeschlagen", user_id)
    finally:
        conn.close()


def share_partner(conn: sqlite3.Connection, user: sqlite3.Row, user_id) -> sqlite3.Row:
    partner = conn.execute("SELECT * FROM users WHERE id = ? AND id != ?", (user_id, user["id"])).fetchone()
    if partner is None:
        raise HTTPException(400, "Diesen Benutzer gibt es nicht.")
    return partner


def share_meal(
    conn: sqlite3.Connection, source: sqlite3.Row, owner: sqlite3.Row, partner: sqlite3.Row, factor: float
) -> dict:
    """„Gemeinsam gegessen“: legt die Mahlzeit auch bei `partner` an – mit eigener Portion, ohne neue KI-Schätzung."""
    owner_name, partner_name = person_name(owner), person_name(partner)
    percent = f"{round(factor * 100)} %"
    same = abs(factor - 1) < 1e-9
    note = f"Gemeinsam gegessen – von {owner_name} mit eingetragen" + (
        "." if same else f", Portion: {percent} von der von {owner_name}."
    )
    description = source["description"]
    if not same:
        what = "von dem auf dem Foto" if source["image_file"] else f"von der von {owner_name}"
        description = f"{description + ' – ' if description else ''}Portion: etwa {percent} {what}"
    image_file = images.copy(source["image_file"])

    if source["status"] == "ok" and source["kcal"] is not None:
        values = scaled_values(source, factor)
        base_notes = without_share_notes(source["ai_notes"])
        notes = (base_notes + "\n\n" if base_notes else "") + note
        kcal = values["kcal"]
        cur = conn.execute(
            """INSERT INTO meals (user_id, eaten_at, meal_type, description, image_file, status, is_food,
                                  dish_name, kcal, kcal_ai, kcal_min, kcal_max, protein_g, carbs_g, fat_g,
                                  fiber_g, sugar_g, confidence, items_json, ai_notes, ai_model, shared_from,
                                  share_factor)
               VALUES (?, ?, ?, ?, ?, 'ok', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                partner["id"],
                source["eaten_at"],
                source["meal_type"],
                description,
                image_file,
                source["is_food"],
                source["dish_name"],
                kcal,
                values["kcal_ai"],
                values["kcal_min"],
                values["kcal_max"],
                values["protein_g"],
                values["carbs_g"],
                values["fat_g"],
                values["fiber_g"],
                values["sugar_g"],
                source["confidence"],
                values["items_json"],
                notes,
                source["ai_model"],
                source["id"],
                factor,
            ),
        )
    else:
        kcal = None
        cur = conn.execute(
            """INSERT INTO meals (user_id, eaten_at, meal_type, description, image_file, status, error, ai_notes,
                                  shared_from)
               VALUES (?, ?, ?, ?, ?, 'error', ?, ?, ?)""",
            (
                partner["id"],
                source["eaten_at"],
                source["meal_type"],
                description,
                image_file,
                f"Die Schätzung bei {owner_name} hat nicht geklappt – bitte hier neu schätzen lassen.",
                note,
                source["id"],
            ),
        )
    own_note = f"Auch bei {partner_name} eingetragen" + ("." if same else f" (Portion: {percent} von deiner).")
    conn.execute(
        "UPDATE meals SET ai_notes = coalesce(ai_notes || char(10) || char(10), '') || ? WHERE id = ?",
        (own_note, source["id"]),
    )
    conn.commit()
    return {"user_id": partner["id"], "name": partner_name, "meal_id": cur.lastrowid, "kcal": kcal}


class ShareIn(BaseModel):
    user_id: int
    factor: float = Field(default=1, ge=SHARE_MIN, le=SHARE_MAX)


def already_shared(conn: sqlite3.Connection, source: sqlite3.Row, partner: sqlite3.Row) -> str | None:
    """Grund, warum die Mahlzeit nicht (noch einmal) bei `partner` eingetragen werden soll – sonst None."""
    name = person_name(partner)
    if conn.execute(
        "SELECT 1 FROM meals WHERE shared_from = ? AND user_id = ?", (source["id"], partner["id"])
    ).fetchone():
        return f"Diese Mahlzeit steht schon bei {name}."
    if source["shared_from"] and conn.execute(
        "SELECT 1 FROM meals WHERE id = ? AND user_id = ?", (source["shared_from"], partner["id"])
    ).fetchone():
        return f"Diese Mahlzeit hat {name} für dich mit eingetragen – bei {name} steht sie schon."
    # Ältere geteilte Einträge (ohne Verknüpfung): dasselbe Gericht zur selben Zeit steht schon bei `partner`
    if conn.execute(
        """SELECT 1 FROM meals WHERE user_id = ? AND eaten_at = ?
           AND lower(trim(coalesce(dish_name, ''))) = lower(trim(coalesce(?, '')))""",
        (partner["id"], source["eaten_at"], source["dish_name"]),
    ).fetchone():
        return f"Diese Mahlzeit steht schon bei {name}."
    return None


@app.post("/api/meals/{meal_id}/share")
def share_existing_meal(
    meal_id: int,
    body: ShareIn,
    background: BackgroundTasks,
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    """„Gemeinsam gegessen“ nachträglich: eine gespeicherte Mahlzeit auch bei jemand anderem eintragen."""
    source = get_meal(conn, meal_id, user["id"])
    partner = share_partner(conn, user, body.user_id)
    if source["status"] != "ok" or source["kcal"] is None:
        raise HTTPException(400, "Diese Mahlzeit hat noch keine Kalorien – bitte erst schätzen lassen.")
    reason = already_shared(conn, source, partner)
    if reason:
        raise HTTPException(409, reason)
    shared = share_meal(conn, source, user, partner, round(body.factor, 2))
    background.add_task(notify_shared, user["id"], shared["user_id"], shared["meal_id"])
    out = meal_out(conn, get_meal(conn, meal_id, user["id"]))
    out["shared"] = shared
    return out


class MealUpdate(BaseModel):
    kcal: int | None = Field(default=None, ge=0, le=20000)
    dish_name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    eaten_at: str | None = None
    meal_type: str | None = None


@app.patch("/api/meals/{meal_id}")
def update_meal(
    meal_id: int, body: MealUpdate, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    get_meal(conn, meal_id, user["id"])
    changes = body.model_dump(exclude_unset=True)
    if "eaten_at" in changes:
        changes["eaten_at"] = parse_time(changes["eaten_at"])
        if changes["eaten_at"] is None:
            raise HTTPException(400, "Ungültiger Zeitpunkt.")
    if "meal_type" in changes and changes["meal_type"] not in MEAL_TYPES:
        raise HTTPException(400, "Ungültige Mahlzeit-Art.")
    if "kcal" in changes and changes["kcal"] is None:
        raise HTTPException(400, "Bitte einen Kalorienwert angeben.")
    if "description" in changes:
        changes["description"] = (changes["description"] or "").strip() or None
    if "dish_name" in changes:
        changes["dish_name"] = (changes["dish_name"] or "").strip() or None
    if changes:
        assignments = ", ".join(f"{column} = ?" for column in changes)
        conn.execute(
            f"UPDATE meals SET {assignments}, updated_at = datetime('now') WHERE id = ?",
            (*changes.values(), meal_id),
        )
        conn.commit()
    return meal_out(conn, get_meal(conn, meal_id, user["id"]))


class ItemAmountIn(BaseModel):
    amount: float = Field(ge=0, le=10 * meal_items.MAX_AMOUNT)


@app.patch("/api/meals/{meal_id}/items/{index}")
def update_meal_item(
    meal_id: int,
    index: int,
    body: ItemAmountIn,
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    """Menge einer Zutat ändern (0 = weglassen): Kalorien und Nährwerte der Mahlzeit ändern sich mit."""
    meal = get_meal(conn, meal_id, user["id"])
    if meal["status"] != "ok":
        raise HTTPException(400, "Die Mahlzeit ist noch nicht geschätzt.")
    items = [item for item in json.loads(meal["items_json"] or "[]") if isinstance(item, dict)]
    if not 0 <= index < len(items):
        raise HTTPException(404, "Diesen Bestandteil gibt es nicht.")
    try:
        values = meal_items.set_amount(meal, items, index, body.amount)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return save_items(conn, meal, items, values)


def save_items(conn: sqlite3.Connection, meal: sqlite3.Row, items: list[dict], values: dict) -> dict:
    """Geänderte Zutaten speichern und die Mahlzeit für die App zurückgeben."""
    store_items(conn, meal, items, values)
    conn.commit()
    return meal_out(conn, get_meal(conn, meal["id"], meal["user_id"]))


def store_items(conn: sqlite3.Connection, meal: sqlite3.Row, items: list[dict], values: dict) -> None:
    """Geänderte Zutaten speichern (ohne commit); Korrekturen an KI-Schätzungen merken, damit die KI daraus lernt."""
    conn.execute(
        """UPDATE meals SET kcal = ?, protein_g = ?, carbs_g = ?, fat_g = ?, fiber_g = ?, sugar_g = ?,
               items_json = ?, updated_at = datetime('now') WHERE id = ?""",
        (
            values["kcal"],
            *(values[key] for key in meal_items.MACROS),
            json.dumps(items, ensure_ascii=False),
            meal["id"],
        ),
    )
    if meal["ai_model"] and meal["recipe_id"] is None:
        learn.sync(conn, meal["user_id"], meal["id"], items)


class ItemAddIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    also: list[int] = Field(default_factory=list, max_length=5)  # dieselbe Mahlzeit bei anderen: dort auch ergänzen


@app.post("/api/meals/{meal_id}/items")
def add_meal_item(
    meal_id: int, body: ItemAddIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    """Eine vergessene Zutat ergänzen („1 EL Olivenöl“): die KI schlägt nur diese Zutat nach. Mit `also` kommt sie
    auch in dieselbe Mahlzeit bei den anderen („Gemeinsam gegessen“) – passend zu deren Portion."""
    meal = get_meal(conn, meal_id, user["id"])
    if meal["status"] != "ok":
        raise HTTPException(400, "Die Mahlzeit ist noch nicht geschätzt.")
    text = " ".join(body.text.split())
    if not text:
        raise HTTPException(400, "Bitte die Zutat eintippen, z. B. „1 EL Olivenöl“.")
    links = {link["row"]["id"]: link for link in linked_meals(conn, meal)}
    targets = []
    for other_id in dict.fromkeys(body.also):
        link = links.get(other_id)
        if link is None:
            raise HTTPException(400, "Diese Mahlzeit steht nicht gemeinsam bei jemand anderem.")
        if link["row"]["status"] != "ok" or link["row"]["kcal"] is None:
            raise HTTPException(400, f"Bei {person_name(link['row'])} ist die Mahlzeit noch nicht geschätzt.")
        targets.append(link)
    try:
        result = ai.ingredients(text, ai_settings(conn)["model"])
    except ai.AIError as exc:
        ai.record_usage(conn, user["id"], "recipe", meal_id, exc.usage)
        conn.commit()
        raise HTTPException(502, str(exc)) from None
    usage = result.get("usage")
    ai.record_usage(conn, user["id"], "recipe", meal_id, usage)
    if usage:  # gehört zu den Kosten dieser Mahlzeit
        conn.execute(
            "UPDATE meals SET ai_cost_usd = coalesce(ai_cost_usd, 0) + ? WHERE id = ?", (usage["cost_usd"], meal_id)
        )
    conn.commit()
    found = [item for item in map(recipes.from_ai, result["items"]) if item][:5]
    if not found:
        raise HTTPException(422, "Darin hat die KI keine Zutat erkannt. Zum Beispiel: „1 EL Olivenöl“.")
    items = [item for item in json.loads(meal["items_json"] or "[]") if isinstance(item, dict)]
    if len(items) + len(found) > 40:
        raise HTTPException(400, "Mehr Zutaten passen in eine Mahlzeit nicht.")
    add_ids = [uuid.uuid4().hex[:12] for _ in found]  # dieselbe Zutat bei beiden wiederfinden (zum Entfernen)

    def with_ids(new_items: list[dict]) -> list[dict]:
        return [{**item, "add_id": add_id} for item, add_id in zip(new_items, add_ids)]

    store_items(conn, meal, items, meal_items.add(meal, items, with_ids(recipes.totals(found)["items"])))
    also = []
    for link in targets:
        other = link["row"]
        other_items = [item for item in json.loads(other["items_json"] or "[]") if isinstance(item, dict)]
        amounts = [ingredient["amount"] * link["factor"] for ingredient in found]
        values = meal_items.add(
            other, other_items, with_ids(recipes.totals(found, amounts)["items"]), {"added_by": person_name(user)}
        )
        store_items(conn, other, other_items, values)
        also.append({"name": person_name(other), "meal_id": other["id"], "kcal": values["kcal"] - other["kcal"]})
    conn.commit()
    out = meal_out(conn, get_meal(conn, meal_id, user["id"]))
    out["also"] = also
    return out


@app.delete("/api/meals/{meal_id}/items/{index}")
def remove_meal_item(
    meal_id: int,
    index: int,
    also: bool = False,
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    """Eine ergänzte Zutat wieder entfernen – mit `also` auch bei den anderen, wenn sie dort mit ergänzt wurde."""
    meal = get_meal(conn, meal_id, user["id"])
    items = [item for item in json.loads(meal["items_json"] or "[]") if isinstance(item, dict)]
    if not 0 <= index < len(items):
        raise HTTPException(404, "Diesen Bestandteil gibt es nicht.")
    add_id = items[index].get("add_id")
    try:
        values = meal_items.remove(meal, items, index)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    store_items(conn, meal, items, values)
    removed_at = []
    if also and add_id:
        for link in linked_meals(conn, meal):
            other = link["row"]
            other_items = [item for item in json.loads(other["items_json"] or "[]") if isinstance(item, dict)]
            found = [i for i, item in enumerate(other_items) if item.get("added") and item.get("add_id") == add_id]
            if not found:
                continue
            store_items(conn, other, other_items, meal_items.remove(other, other_items, found[0]))
            removed_at.append(person_name(other))
    conn.commit()
    out = meal_out(conn, get_meal(conn, meal_id, user["id"]))
    out["also"] = removed_at
    return out


class ReanalyzeIn(BaseModel):
    description: str | None = Field(default=None, max_length=1000)


@app.post("/api/meals/{meal_id}/analyze")
def reanalyze_meal(
    meal_id: int, body: ReanalyzeIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    meal = get_meal(conn, meal_id, user["id"])
    if body.description is not None:
        description = body.description.strip() or None
        if not description and not meal["image_file"]:
            raise HTTPException(400, "Ohne Foto wird eine Beschreibung gebraucht.")
        conn.execute("UPDATE meals SET description = ? WHERE id = ?", (description, meal_id))
        conn.commit()
        meal = get_meal(conn, meal_id, user["id"])
    run_analysis(conn, meal)
    return meal_out(conn, get_meal(conn, meal_id, user["id"]))


class RepeatIn(BaseModel):
    eaten_at: str | None = None
    meal_type: str | None = None
    factor: float = Field(default=1, ge=SHARE_MIN, le=SHARE_MAX)  # Portion im Vergleich zur Vorlage


# ---------------------------------------------------------------- Verpackungen (Barcode)

PRODUCT_NOT_FOUND = "Diese Nummer kennt Open Food Facts nicht (oder ohne Kalorienangabe)."


def product_or_error(conn: sqlite3.Connection, code: str) -> dict:
    try:
        return products.lookup(conn, code)
    except products.NotFound:
        raise HTTPException(404, PRODUCT_NOT_FOUND) from None
    except products.ProductError as exc:
        raise HTTPException(502, str(exc)) from None


@app.post("/api/products/scan")
def scan_product(
    photo: UploadFile = File(...), user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    """Barcode aus einem Foto lesen und gleich nachschlagen. Das Foto wird nicht gespeichert."""
    data = photo.file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Das Foto ist zu groß (max. 25 MB).")
    try:
        code = products.decode(data)
    except products.ProductError as exc:
        raise HTTPException(400, str(exc)) from None
    if not code:
        raise HTTPException(
            422,
            "Kein Barcode erkannt. Nah ran, scharf und gut beleuchtet fotografieren – "
            "oder die Nummer unter dem Strichcode eintippen.",
        )
    try:
        return {"code": code, "product": products.lookup(conn, code), "error": None}
    except products.NotFound:
        return {"code": code, "product": None, "error": PRODUCT_NOT_FOUND, "missing": True}
    except products.ProductError as exc:
        return {"code": code, "product": None, "error": str(exc)}


@app.post("/api/products/{code}/label")
def product_from_label(
    code: str,
    photo: UploadFile = File(...),
    name: str = Form(default=""),
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    """Unbekannter Barcode: die KI liest die Nährwerttabelle vom Foto ab, das Produkt wird für alle gespeichert.
    Das Foto selbst wird nicht gespeichert."""
    clean = products.clean_code(code)
    if not clean:
        raise HTTPException(400, "Bitte die 8 oder 13 Ziffern unter dem Strichcode eingeben.")
    data = photo.file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Das Foto ist zu groß (max. 25 MB).")
    try:
        image = images.to_jpeg(data)
    except images.ImageError as exc:
        raise HTTPException(400, str(exc)) from None
    name = " ".join(name.split())[:100] or None
    try:
        label = ai.read_label(image, name, ai_settings(conn)["model"])
    except ai.AIError as exc:
        ai.record_usage(conn, user["id"], "label", None, exc.usage)
        conn.commit()
        raise HTTPException(502, str(exc)) from None
    ai.record_usage(conn, user["id"], "label", None, label.get("usage"))
    product = products.from_label(clean, label, name)
    if product is None:
        conn.commit()
        raise HTTPException(
            422, "Auf dem Foto war keine lesbare Nährwerttabelle. Bitte gerade, scharf und gut beleuchtet fotografieren."
        )
    products.save_own(conn, product, user["id"])
    conn.commit()
    return {"code": clean, "product": product}


@app.get("/api/products/{code}")
def get_product(code: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    clean = products.clean_code(code)
    if not clean:
        raise HTTPException(400, "Bitte die 8 oder 13 Ziffern unter dem Strichcode eingeben.")
    return product_or_error(conn, clean)


class ProductMealIn(BaseModel):
    code: str = Field(max_length=20)
    amount: float = Field(gt=0, le=5000)
    eaten_at: str | None = None
    meal_type: str | None = None
    share_with: int | None = None  # „Gemeinsam gegessen“: auch bei diesem Benutzer eintragen …
    share_amount: float | None = Field(default=None, gt=0, le=5000)  # … mit dieser Menge (sonst dieselbe)


def insert_product_meal(
    conn: sqlite3.Connection,
    user_id: int,
    product: dict,
    code: str,
    amount: float,
    eaten_at: str,
    meal_type: str,
    extra_note: str = "",
    shared_from: int | None = None,
    share_factor: float | None = None,
) -> tuple[int, int]:
    """Legt eine Mahlzeit aus einer Packung an (ohne commit). Gibt (id, kcal) zurück."""
    values = products.portion(product, amount)
    amount = round(amount, 1)
    amount_text = f"{amount:g}".replace(".", ",") + f" {product['unit']}"
    name = products.title(product)
    unit = product["unit"]
    note = (
        f"Nährwerte von Open Food Facts (Barcode {code}): {product['kcal_100']:g} kcal pro 100 {unit}".replace(".", ",")
        + f", gerechnet für {amount_text}."
        + (f"\n\n{extra_note}" if extra_note else "")
    )
    cur = conn.execute(
        """INSERT INTO meals (user_id, eaten_at, meal_type, description, status, is_food, dish_name,
                              kcal, kcal_ai, kcal_min, kcal_max, protein_g, carbs_g, fat_g,
                              fiber_g, sugar_g, confidence, items_json, ai_notes, shared_from, share_factor)
           VALUES (?, ?, ?, ?, 'ok', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'hoch', ?, ?, ?, ?)""",
        (
            user_id,
            eaten_at,
            meal_type,
            f"{amount_text} {name}"[:1000],
            name,
            values["kcal"],
            values["kcal"],
            values["kcal"],
            values["kcal"],
            values["protein_g"],
            values["carbs_g"],
            values["fat_g"],
            values["fiber_g"],
            values["sugar_g"],
            json.dumps(
                [
                    {
                        "name": name,
                        "portion": amount_text,
                        "amount": amount,
                        "unit": unit,
                        "kcal": values["kcal"],
                        **{key: values[key] for key in meal_items.MACROS if values.get(key) is not None},
                    }
                ],
                ensure_ascii=False,
            ),
            note,
            shared_from,
            share_factor,
        ),
    )
    return cur.lastrowid, values["kcal"]


@app.post("/api/meals/product")
def create_product_meal(
    body: ProductMealIn,
    background: BackgroundTasks,
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    """Mahlzeit aus einer Packung: Nährwerte von Open Food Facts × Menge, ohne KI."""
    code = products.clean_code(body.code)
    if not code:
        raise HTTPException(400, "Ungültige Barcode-Nummer.")
    product = product_or_error(conn, code)
    eaten_at = parse_time(body.eaten_at) if body.eaten_at else now_local()
    if eaten_at is None:
        raise HTTPException(400, "Ungültiger Zeitpunkt.")
    meal_type = body.meal_type if body.meal_type in MEAL_TYPES else guess_meal_type(eaten_at)
    partner = share_partner(conn, user, body.share_with) if body.share_with else None

    meal_id, _ = insert_product_meal(conn, user["id"], product, code, body.amount, eaten_at, meal_type)
    shared = None
    if partner is not None:
        partner_amount = body.share_amount or body.amount
        amount_text = f"{round(partner_amount, 1):g}".replace(".", ",") + f" {product['unit']}"
        partner_id, partner_kcal = insert_product_meal(
            conn,
            partner["id"],
            product,
            code,
            partner_amount,
            eaten_at,
            meal_type,
            extra_note=f"Gemeinsam gegessen – von {person_name(user)} mit eingetragen.",
            shared_from=meal_id,
            share_factor=round(partner_amount / body.amount, 3),
        )
        conn.execute(
            "UPDATE meals SET ai_notes = ai_notes || char(10) || char(10) || ? WHERE id = ?",
            (f"Auch bei {person_name(partner)} eingetragen ({amount_text}).", meal_id),
        )
        shared = {"user_id": partner["id"], "name": person_name(partner), "meal_id": partner_id, "kcal": partner_kcal}
    conn.commit()
    if shared:
        background.add_task(notify_shared, user["id"], partner["id"], shared["meal_id"])
    out = meal_out(conn, get_meal(conn, meal_id, user["id"]))
    out["shared"] = shared
    return out


# ---------------------------------------------------------------- Meine Gerichte


class IngredientIn(BaseModel):
    name: str = Field(max_length=80)
    amount: float = Field(ge=0, le=recipes.MAX_AMOUNT)
    unit: Literal["g", "ml"] = "g"
    kcal_100: float = Field(ge=0, le=recipes.MAX_KCAL_100)
    protein_100: float | None = Field(default=None, ge=0, le=100)
    carbs_100: float | None = Field(default=None, ge=0, le=100)
    fat_100: float | None = Field(default=None, ge=0, le=100)
    fiber_100: float | None = Field(default=None, ge=0, le=100)
    sugar_100: float | None = Field(default=None, ge=0, le=100)
    source: Literal["ki", "barcode", "eigene"] = "eigene"
    code: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=200)


class RecipeIn(BaseModel):
    name: str = Field(max_length=80)
    ingredients: list[IngredientIn] = Field(max_length=30)
    from_meal_id: int | None = None  # aus einer Mahlzeit gespeichert: die Mahlzeit gehört dann zu diesem Favoriten


def recipe_out(row: sqlite3.Row) -> dict:
    ingredients = json.loads(row["ingredients_json"])
    total = recipes.totals(ingredients)
    return {
        "id": row["id"],
        "name": row["name"],
        "ingredients": ingredients,
        "kcal": total["kcal"],
        "protein_g": total["protein_g"],
        "carbs_g": total["carbs_g"],
        "fat_g": total["fat_g"],
        "fiber_g": total["fiber_g"],
        "sugar_g": total["sugar_g"],
        "times_used": row["times_used"],
        "last_used_at": row["last_used_at"],
    }


def get_recipe(conn: sqlite3.Connection, recipe_id: int, user_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM recipes WHERE id = ? AND user_id = ?", (recipe_id, user_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Dieses Gericht gibt es nicht (mehr).")
    return row


def clean_recipe(body: RecipeIn) -> tuple[str, list[dict]]:
    name = " ".join(body.name.split())
    if not name:
        raise HTTPException(400, "Bitte dem Gericht einen Namen geben.")
    ingredients = [recipes.clean(ingredient.model_dump()) for ingredient in body.ingredients]
    if not ingredients:
        raise HTTPException(400, "Bitte mindestens eine Zutat hinzufügen.")
    if any(not ingredient["name"] for ingredient in ingredients):
        raise HTTPException(400, "Jede Zutat braucht einen Namen.")
    if not any(ingredient["amount"] > 0 for ingredient in ingredients):
        raise HTTPException(400, "Bitte bei mindestens einer Zutat eine Menge angeben.")
    return name, ingredients


def now_precise() -> str:
    """Ortszeit mit Millisekunden – damit die Reihenfolge der Gerichte auch bei schnellen Klicks stimmt."""
    return datetime.now().isoformat(timespec="milliseconds")


@app.get("/api/recipes")
def list_recipes(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Eigene Gerichte, zuletzt benutzte (bzw. neu angelegte) zuerst."""
    rows = conn.execute(
        "SELECT * FROM recipes WHERE user_id = ? ORDER BY coalesce(last_used_at, created_at) DESC, id DESC",
        (user["id"],),
    ).fetchall()
    return [recipe_out(row) for row in rows]


def check_recipe_name(conn: sqlite3.Connection, user_id: int, name: str, recipe_id: int | None = None) -> None:
    """Zwei Favoriten mit demselben Namen wären verwirrend (und entstehen sonst leicht durch doppeltes Tippen)."""
    if conn.execute(
        "SELECT 1 FROM recipes WHERE user_id = ? AND lower(trim(name)) = lower(trim(?)) AND id IS NOT ?",
        (user_id, name, recipe_id),
    ).fetchone():
        raise HTTPException(409, f"„{name}“ gibt es schon bei deinen Favoriten – bitte einen anderen Namen wählen.")


@app.post("/api/recipes")
def create_recipe(body: RecipeIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    name, ingredients = clean_recipe(body)
    check_recipe_name(conn, user["id"], name)
    if conn.execute("SELECT COUNT(*) FROM recipes WHERE user_id = ?", (user["id"],)).fetchone()[0] >= 200:
        raise HTTPException(400, "Höchstens 200 Gerichte – bitte erst alte löschen.")
    meal = get_meal(conn, body.from_meal_id, user["id"]) if body.from_meal_id else None
    cur = conn.execute(
        "INSERT INTO recipes (user_id, name, ingredients_json, created_at) VALUES (?, ?, ?, ?)",
        (user["id"], name, json.dumps(ingredients, ensure_ascii=False), now_precise()),
    )
    if meal is not None:
        conn.execute("UPDATE meals SET recipe_id = ? WHERE id = ?", (cur.lastrowid, meal["id"]))
    conn.commit()
    return recipe_out(get_recipe(conn, cur.lastrowid, user["id"]))


@app.put("/api/recipes/{recipe_id}")
def update_recipe(
    recipe_id: int, body: RecipeIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    get_recipe(conn, recipe_id, user["id"])
    name, ingredients = clean_recipe(body)
    check_recipe_name(conn, user["id"], name, recipe_id)
    conn.execute(
        "UPDATE recipes SET name = ?, ingredients_json = ?, updated_at = ? WHERE id = ?",
        (name, json.dumps(ingredients, ensure_ascii=False), now_precise(), recipe_id),
    )
    conn.commit()
    return recipe_out(get_recipe(conn, recipe_id, user["id"]))


@app.delete("/api/recipes/{recipe_id}")
def delete_recipe(recipe_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Löscht nur das Gericht; schon eingetragene Mahlzeiten bleiben."""
    get_recipe(conn, recipe_id, user["id"])
    conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
    conn.commit()
    return {"ok": True}


class LookupIn(BaseModel):
    text: str = Field(max_length=2000)


@app.post("/api/recipes/lookup")
def lookup_ingredients(body: LookupIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Eingetippte Zutaten von der KI nachschlagen lassen: Menge in g/ml und Nährwerte pro 100 g/ml.
    Speichert nichts – die Zutaten kommen erst mit dem Gericht in die Datenbank."""
    lines = [line.strip() for line in body.text.splitlines() if line.strip()]
    if not lines:
        raise HTTPException(400, "Bitte die Zutaten eintippen, z. B. „60 g Haferflocken“.")
    if len(lines) > 30:
        raise HTTPException(400, "Höchstens 30 Zutaten auf einmal.")
    try:
        result = ai.ingredients("\n".join(lines), ai_settings(conn)["model"])
    except ai.AIError as exc:
        ai.record_usage(conn, user["id"], "recipe", None, exc.usage)
        conn.commit()
        raise HTTPException(502, str(exc)) from None
    usage = result.get("usage")
    ai.record_usage(conn, user["id"], "recipe", None, usage)
    conn.commit()
    found = [item for item in map(recipes.from_ai, result["items"]) if item]
    if not found:
        raise HTTPException(422, "Darin hat die KI keine Zutaten erkannt.")
    return {
        "ingredients": found,
        "cost_usd": usage["cost_usd"] if usage else None,
        "model_label": ai.model_label(result.get("model")),
    }


class EatRecipeIn(BaseModel):
    amounts: list[float] = Field(max_length=30)
    eaten_at: str | None = None
    meal_type: str | None = None
    remember: bool = False


@app.post("/api/recipes/{recipe_id}/eat")
def eat_recipe(
    recipe_id: int, body: EatRecipeIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    """Trägt das Gericht mit den (angepassten) Mengen als Mahlzeit ein – ohne KI.
    Mit `remember` werden die Mengen die neuen gewohnten Mengen."""
    recipe = get_recipe(conn, recipe_id, user["id"])
    ingredients = json.loads(recipe["ingredients_json"])
    if len(body.amounts) != len(ingredients):
        raise HTTPException(409, "Das Gericht wurde inzwischen geändert – bitte neu öffnen.")
    amounts = [round(amount, 1) for amount in body.amounts]
    if any(not 0 <= amount <= recipes.MAX_AMOUNT for amount in amounts):
        raise HTTPException(400, f"Die Mengen müssen zwischen 0 und {recipes.MAX_AMOUNT} liegen.")
    if not any(amount > 0 for amount in amounts):
        raise HTTPException(400, "Bitte bei mindestens einer Zutat eine Menge angeben.")
    eaten_at = parse_time(body.eaten_at) if body.eaten_at else now_local()
    if eaten_at is None:
        raise HTTPException(400, "Ungültiger Zeitpunkt.")
    meal_type = body.meal_type if body.meal_type in MEAL_TYPES else guess_meal_type(eaten_at)

    total = recipes.totals(ingredients, amounts)
    changed = any(abs(amount - ingredient["amount"]) > 1e-9 for amount, ingredient in zip(amounts, ingredients))
    note = "Aus „Meine Gerichte“: aus deinen Zutaten und Mengen berechnet, ohne KI-Kosten."
    if changed:
        note += " Neue gewohnte Mengen gemerkt." if body.remember else " Mengen diesmal angepasst."
    description = ", ".join(f"{item['portion']} {item['name']}" for item in total["items"])
    cur = conn.execute(
        """INSERT INTO meals (user_id, eaten_at, meal_type, description, status, is_food, dish_name,
                              kcal, kcal_ai, protein_g, carbs_g, fat_g, fiber_g, sugar_g, confidence,
                              items_json, ai_notes, recipe_id)
           VALUES (?, ?, ?, ?, 'ok', 1, ?, ?, ?, ?, ?, ?, ?, ?, 'hoch', ?, ?, ?)""",
        (
            user["id"],
            eaten_at,
            meal_type,
            description[:1000],
            recipe["name"],
            total["kcal"],
            total["kcal"],
            total["protein_g"],
            total["carbs_g"],
            total["fat_g"],
            total["fiber_g"],
            total["sugar_g"],
            json.dumps(total["items"], ensure_ascii=False),
            note,
            recipe_id,
        ),
    )
    if body.remember and changed:
        for ingredient, amount in zip(ingredients, amounts):
            ingredient["amount"] = amount
        conn.execute(
            "UPDATE recipes SET ingredients_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(ingredients, ensure_ascii=False), now_precise(), recipe_id),
        )
    conn.execute(
        "UPDATE recipes SET times_used = times_used + 1, last_used_at = ? WHERE id = ?", (now_precise(), recipe_id)
    )
    conn.commit()
    out = meal_out(conn, get_meal(conn, cur.lastrowid, user["id"]))
    out["recipe"] = recipe_out(get_recipe(conn, recipe_id, user["id"]))
    return out


@app.post("/api/meals/{meal_id}/repeat")
def repeat_meal(
    meal_id: int, body: RepeatIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    """„Nochmal essen“: übernimmt Gericht, Kalorien und Nährwerte ohne neue KI-Schätzung."""
    source = get_meal(conn, meal_id, user["id"])
    if source["status"] != "ok" or source["kcal"] is None:
        raise HTTPException(400, "Diese Mahlzeit hat noch keine Kalorien – bitte erst schätzen lassen.")
    eaten_at = parse_time(body.eaten_at) if body.eaten_at else now_local()
    if eaten_at is None:
        raise HTTPException(400, "Ungültiger Zeitpunkt.")
    meal_type = body.meal_type if body.meal_type in MEAL_TYPES else guess_meal_type(eaten_at)
    factor = round(body.factor, 2)
    values = scaled_values(source, factor)
    notes = without_share_notes(source["ai_notes"])
    if abs(factor - 1) > 1e-9:
        when = parse_day(source["eaten_at"][:10])
        portion = f"Nochmal gegessen mit {round(factor * 100)} % der Portion vom {when:%d.%m.}."
        notes = f"{notes}\n\n{portion}" if notes else portion
    image_file = images.copy(source["image_file"])
    cur = conn.execute(
        """INSERT INTO meals (user_id, eaten_at, meal_type, description, image_file, status, is_food,
                              dish_name, kcal, kcal_ai, kcal_min, kcal_max, protein_g, carbs_g, fat_g,
                              fiber_g, sugar_g, confidence, items_json, ai_notes, ai_model, recipe_id)
           SELECT user_id, ?, ?, description, ?, 'ok', is_food,
                  dish_name, ?, ?, ?, ?, ?, ?, ?, ?, ?, confidence, ?, ?, ai_model, recipe_id
           FROM meals WHERE id = ?""",
        (
            eaten_at,
            meal_type,
            image_file,
            values["kcal"],
            values["kcal_ai"],
            values["kcal_min"],
            values["kcal_max"],
            values["protein_g"],
            values["carbs_g"],
            values["fat_g"],
            values["fiber_g"],
            values["sugar_g"],
            values["items_json"],
            notes,
            meal_id,
        ),
    )
    conn.commit()
    return meal_out(conn, get_meal(conn, cur.lastrowid, user["id"]))


@app.get("/api/meals/frequent")
def frequent_meals(limit: int = 10, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Was in den letzten 90 Tagen gegessen wurde, das Neueste zuerst – für „Kürzlich gegessen“.
    Gerichte aus den Favoriten stehen dort, nicht hier."""
    now = now_local()
    since = (datetime.now() - timedelta(days=90)).strftime(TIME_FORMAT)
    groups = conn.execute(
        """SELECT lower(trim(dish_name)) AS dish, COUNT(*) AS times, MAX(eaten_at) AS last
           FROM meals
           WHERE user_id = ? AND status = 'ok' AND kcal IS NOT NULL AND is_food IS NOT 0 AND recipe_id IS NULL
             AND trim(coalesce(dish_name, '')) != '' AND eaten_at >= ? AND eaten_at <= ?
           GROUP BY dish ORDER BY last DESC, times DESC LIMIT ?""",
        (user["id"], since, now, max(1, min(limit, 20))),
    ).fetchall()
    result = []
    for group in groups:
        latest = conn.execute(
            """SELECT * FROM meals WHERE user_id = ? AND status = 'ok' AND lower(trim(dish_name)) = ?
               AND recipe_id IS NULL AND eaten_at <= ? ORDER BY eaten_at DESC, id DESC LIMIT 1""",
            (user["id"], group["dish"], now),
        ).fetchone()
        meal = meal_out(None, latest)
        result.append(
            {
                "id": meal["id"],
                "dish_name": meal["dish_name"],
                "kcal": meal["kcal"],
                "meal_type": meal["meal_type"],
                "eaten_at": meal["eaten_at"],
                "thumb_url": meal["thumb_url"],
                "times": group["times"],
            }
        )
    return result


@app.get("/api/meals/search")
def search_meals(q: str = "", user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Alle bisherigen Gerichte durchsuchen („Lasagne“) – je Gericht der neueste Eintrag, wie bei „Kürzlich“."""
    words = [w for w in q.casefold().split() if len(w) >= 2][:5]
    if not words:
        return []
    now = now_local()

    def like(word: str) -> str:
        return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

    conditions = " AND ".join(
        "(lower(dish_name) LIKE ? ESCAPE '\\' OR lower(description) LIKE ? ESCAPE '\\')" for _ in words
    )
    params = [value for word in words for value in (like(word), like(word))]
    # SQLite kennt bei lower() nur ASCII – Umlaute deshalb zusätzlich in Python prüfen
    rows = conn.execute(
        f"""SELECT * FROM meals WHERE user_id = ? AND status = 'ok' AND kcal IS NOT NULL AND is_food IS NOT 0
              AND recipe_id IS NULL AND trim(coalesce(dish_name, '')) != '' AND eaten_at <= ?
              AND ({conditions} OR 1 = ?)
            ORDER BY eaten_at DESC, id DESC LIMIT 3000""",
        (user["id"], now, *params, int(any(not w.isascii() for w in words))),
    ).fetchall()
    groups: dict[str, dict] = {}
    for row in rows:
        text = f"{row['dish_name']} {row['description'] or ''}".casefold()
        if not all(word in text for word in words):
            continue
        key = row["dish_name"].strip().casefold()
        if key in groups:
            groups[key]["times"] += 1
            continue
        if len(groups) >= 30:
            continue
        meal = meal_out(None, row)
        groups[key] = {
            "id": meal["id"],
            "dish_name": meal["dish_name"],
            "kcal": meal["kcal"],
            "meal_type": meal["meal_type"],
            "eaten_at": meal["eaten_at"],
            "thumb_url": meal["thumb_url"],
            "times": 1,
        }
    return list(groups.values())


@app.delete("/api/meals/{meal_id}")
def delete_meal(meal_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    meal = get_meal(conn, meal_id, user["id"])
    conn.execute("DELETE FROM meals WHERE id = ?", (meal_id,))
    conn.commit()
    images.delete(meal["image_file"])
    return {"ok": True}


@app.get("/api/meals/{meal_id}/image")
def meal_image(
    meal_id: int, thumb: int = 0, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)
):
    meal = get_meal(conn, meal_id, user["id"])
    if not meal["image_file"]:
        raise HTTPException(404, "Kein Foto vorhanden.")
    name = images.thumb_name(meal["image_file"]) if thumb else meal["image_file"]
    path = config.IMAGE_DIR / name
    if not path.is_file():
        raise HTTPException(404, "Foto-Datei fehlt.")
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"}
    )


# ---------------------------------------------------------------- Übersicht & Verlauf


@app.get("/api/days/{day}")
def day_view(day: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    d = parse_day(day)
    rows = conn.execute(
        "SELECT * FROM meals WHERE user_id = ? AND eaten_at >= ? AND eaten_at < ? ORDER BY eaten_at, id",
        (user["id"], d.isoformat(), (d + timedelta(days=1)).isoformat()),
    ).fetchall()
    meals = [meal_out(conn, r) for r in rows]
    counted = [m for m in meals if m["kcal"] is not None]
    summary = energy.summarize(conn, user, d, 1)
    return {
        "date": d.isoformat(),
        "health_unusual": health.unusual(conn, user["id"], d),
        "goal": user["daily_goal"],
        "protein_goal": user["protein_goal_g"],
        "total_kcal": sum(m["kcal"] for m in counted),
        "protein_g": round(sum(m["protein_g"] or 0 for m in counted)),
        "carbs_g": round(sum(m["carbs_g"] or 0 for m in counted)),
        "fat_g": round(sum(m["fat_g"] or 0 for m in counted)),
        "fiber_g": round(sum(m["fiber_g"] or 0 for m in counted)),
        "sugar_g": round(sum(m["sugar_g"] or 0 for m in counted)),
        # Mahlzeiten von vor der Ballaststoff-/Zucker-Schätzung (oder von Hand) zählen dort nicht mit
        "fiber_missing": sum(1 for m in counted if m["fiber_g"] is None),
        "meals": meals,
        "energy": summary["days"][0],
        "profile_missing": summary["profile_missing"],
    }


# ---------------------------------------------------------------- Aktivität & Gewicht


class HealthIn(BaseModel):
    active_kcal: int | None = Field(default=None, ge=0, le=10000)
    steps: int | None = Field(default=None, ge=0, le=200000)
    weight_kg: float | None = Field(default=None, ge=20, le=400)
    resting_kcal: int | None = Field(default=None, ge=0, le=6000)
    body_fat_pct: float | None = Field(default=None, ge=3, le=70)
    lean_mass_kg: float | None = Field(default=None, ge=10, le=200)


@app.put("/api/health/{day}")
def put_health(
    day: str,
    body: HealthIn,
    background: BackgroundTasks,
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    d = parse_day(day)
    values = body.model_dump(exclude_unset=True)
    for key in ("weight_kg", "body_fat_pct", "lean_mass_kg"):
        if values.get(key) is not None:
            values[key] = round(values[key], 1)
    health.save(conn, user["id"], d, values, source="app")
    if values.get("weight_kg") is not None:
        background.add_task(notify_milestone, user["id"])
    return day_view(day, user, conn)


def user_from_token(request: Request, conn: sqlite3.Connection) -> sqlite3.Row:
    header = request.headers.get("authorization", "").strip()
    token = header[7:].strip() if header.lower().startswith("bearer ") else header
    if not token:
        raise HTTPException(401, "Schlüssel fehlt. Im Kurzbefehl als Header „Authorization“ mitschicken.")
    row = conn.execute("SELECT * FROM users WHERE health_token_hash = ?", (auth.token_hash(token),)).fetchone()
    if row is None:
        raise HTTPException(401, "Schlüssel ungültig. In der App unter Einstellungen einen neuen erstellen.")
    return row


@app.post("/api/health/import")
async def import_health(
    request: Request, background: BackgroundTasks, conn: sqlite3.Connection = Depends(db.get_db)
):
    """Empfängt Aktivitätsdaten vom Apple-Health-Kurzbefehl (Anmeldung per Schlüssel statt Passwort)."""
    user = user_from_token(request, conn)
    try:
        data = await request.json()
    except ValueError:
        data = dict(await request.form())
    if not isinstance(data, dict):
        raise HTTPException(400, "Bitte die Werte als JSON-Objekt schicken.")
    try:
        day, values, notes = health.parse_import(data, date.today())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    if not values:
        received = ", ".join(f"{k}={v!r}" for k, v in list(data.items())[:6]) or "nichts"
        raise HTTPException(400, f"Keine verwertbaren Werte gefunden (empfangen: {received}).")
    health.save(conn, user["id"], day, values, source="kurzbefehl")
    if "weight_kg" in values:
        background.add_task(notify_milestone, user["id"])

    parts = []
    if "active_kcal" in values:
        parts.append(f"{values['active_kcal']} kcal aktiv")
    if "steps" in values:
        parts.append(f"{values['steps']:,} Schritte".replace(",", "."))
    if "weight_kg" in values:
        parts.append(f"{values['weight_kg']:.1f} kg".replace(".", ","))
    if "body_fat_pct" in values:
        parts.append(f"{values['body_fat_pct']:.1f} % Körperfett".replace(".", ","))
    if "lean_mass_kg" in values:
        parts.append(f"{values['lean_mass_kg']:.1f} kg Magermasse".replace(".", ","))
    if "resting_kcal" in values:
        parts.append(f"{values['resting_kcal']} kcal Ruheenergie")
    message = f"Gespeichert für {day:%d.%m.}: " + ", ".join(parts)
    if notes:
        message += " (" + " ".join(notes) + ")"
    found = health.unusual(conn, user["id"], day)
    if found:
        message += " " + health.unusual_text(found)
    return {"ok": True, "date": day.isoformat(), "saved": values, "message": message, "unusual": found}


@app.get("/api/widget")
def widget(request: Request, conn: sqlite3.Connection = Depends(db.get_db)):
    """Für ein Widget auf dem iPhone (Kurzbefehl oder Scriptable): was heute noch übrig ist.
    Anmeldung mit demselben Schlüssel wie der Health-Kurzbefehl (Header „Authorization“)."""
    user = user_from_token(request, conn)
    today = date.today()
    row = conn.execute(
        """SELECT coalesce(sum(kcal), 0) AS kcal, coalesce(sum(protein_g), 0) AS protein, count(*) AS n
           FROM meals WHERE user_id = ? AND kcal IS NOT NULL AND eaten_at >= ? AND eaten_at < ?""",
        (user["id"], today.isoformat(), (today + timedelta(days=1)).isoformat()),
    ).fetchone()
    eaten = int(row["kcal"])
    goal = user["daily_goal"]
    remaining = goal - eaten

    def num(value: int) -> str:
        return f"{value:,}".replace(",", ".")

    text = f"Noch {num(remaining)} kcal" if remaining >= 0 else f"{num(-remaining)} kcal über dem Ziel"
    return {
        "date": today.isoformat(),
        "goal": goal,
        "eaten": eaten,
        "remaining": remaining,
        "over": remaining < 0,
        "progress": round(eaten / goal, 3) if goal else None,
        "meals": row["n"],
        "protein_g": round(row["protein"]),
        "protein_goal": user["protein_goal_g"],
        "text": text,
        "detail": f"{num(eaten)} von {num(goal)} kcal gegessen",
    }


# ---------------------------------------------------------------- Wochenbericht


def week_out(conn: sqlite3.Connection, user: sqlite3.Row, monday: date, mark_seen: bool = True) -> dict:
    stats = energy.summarize(conn, user, monday, 7)
    row = reports.get(conn, user["id"], monday.isoformat())
    if row is not None and mark_seen and row["status"] == "ok" and not row["seen_at"]:
        conn.execute("UPDATE reports SET seen_at = datetime('now') WHERE id = ?", (row["id"],))
        conn.commit()
    today = date.today()
    return {
        "week_start": monday.isoformat(),
        "week_end": (monday + timedelta(days=6)).isoformat(),
        "iso_week": monday.isocalendar().week,
        "is_current": monday == reports.week_start(today),
        "is_future": monday > today,
        "goal": user["daily_goal"],
        "budget": energy.week_budget(stats["days"], user["daily_goal"]) if monday <= today else None,
        "protein_goal": user["protein_goal_g"],
        "stats": stats,
        "report": reports.out(row),
        "can_generate": stats["days_logged"] > 0,
    }


@app.get("/api/weeks/{day}")
def week_view(day: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    return week_out(conn, user, reports.week_start(parse_day(day)))


@app.post("/api/weeks/{day}/report")
def create_report(day: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    monday = reports.week_start(parse_day(day))
    if monday > date.today():
        raise HTTPException(400, "Für zukünftige Wochen gibt es noch keinen Bericht.")
    requested_at = conn.execute("SELECT datetime('now')").fetchone()[0]
    try:
        reports.generate(conn, user, monday, unless_newer_than=requested_at)
    except reports.NoData as exc:
        raise HTTPException(400, str(exc)) from None
    except ai.AIError as exc:
        raise HTTPException(502, f"{exc} Der bisherige Bericht bleibt erhalten.") from None
    return week_out(conn, user, monday)


# ---------------------------------------------------------------- Monatsbericht


def parse_month(value: str):
    try:
        return monthly.parse_month(value)
    except ValueError:
        raise HTTPException(400, "Ungültiger Monat (Format JJJJ-MM).") from None


def month_out(conn: sqlite3.Connection, user: sqlite3.Row, first: date, mark_seen: bool = True) -> dict:
    today = date.today()
    before = monthly.add_months(first, -1)
    current = monthly.stats(conn, user, first, today=today) if first <= today else None
    previous = monthly.stats(conn, user, before, today=today)
    row = monthly.get(conn, user["id"], monthly.key(first))
    if row is not None and mark_seen and row["status"] == "ok" and not row["seen_at"]:
        conn.execute("UPDATE month_reports SET seen_at = datetime('now') WHERE id = ?", (row["id"],))
        conn.commit()
    previous_row = monthly.get(conn, user["id"], monthly.key(before))
    previous_score = None
    if previous_row is not None and previous_row["report_json"]:
        previous_score = json.loads(previous_row["report_json"]).get("score")
    return {
        "month": monthly.key(first),
        "label": monthly.label(first),
        "previous_label": monthly.label(before),
        "is_current": first == monthly.first_of(today),
        "is_future": first > today,
        "stats": current,
        "compare": monthly.compare(current, previous) if current else [],
        "report": monthly.out(row),
        "previous_score": previous_score,
        "can_generate": bool(current and current["days_logged"]),
    }


@app.get("/api/months/{month}")
def month_view(month: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    return month_out(conn, user, parse_month(month))


@app.post("/api/months/{month}/report")
def create_month_report(month: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    first = parse_month(month)
    if first > date.today():
        raise HTTPException(400, "Für zukünftige Monate gibt es noch keinen Bericht.")
    requested_at = conn.execute("SELECT datetime('now')").fetchone()[0]
    try:
        monthly.generate(conn, user, first, unless_newer_than=requested_at)
    except monthly.NoData as exc:
        raise HTTPException(400, str(exc)) from None
    except ai.AIError as exc:
        raise HTTPException(502, f"{exc} Der bisherige Bericht bleibt erhalten.") from None
    return month_out(conn, user, first)


@app.get("/api/stats")
def stats(end: str | None = None, days: int = 30, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    days = max(1, min(days, 366))
    end_day = parse_day(end) if end else date.today()
    start_day = end_day - timedelta(days=days - 1)
    rows = conn.execute(
        """SELECT substr(eaten_at, 1, 10) AS day, SUM(kcal) AS kcal, COUNT(*) AS meals
           FROM meals WHERE user_id = ? AND eaten_at >= ? AND eaten_at < ?
           GROUP BY day""",
        (user["id"], start_day.isoformat(), (end_day + timedelta(days=1)).isoformat()),
    ).fetchall()
    by_day = {r["day"]: r for r in rows}
    result = []
    for i in range(days):
        d = (start_day + timedelta(days=i)).isoformat()
        r = by_day.get(d)
        result.append({"date": d, "kcal": (r["kcal"] or 0) if r else 0, "meals": r["meals"] if r else 0})
    summary = energy.summarize(conn, user, start_day, days)
    keys = ("days_counted", "days_elapsed", "avg_balance", "est_change_kg", "measured_change_kg",
            "weight_from", "weight_to", "profile_missing")
    return {"goal": user["daily_goal"], "days": result, "energy": {k: summary[k] for k in keys}}


@app.get("/api/ai-costs")
def ai_costs(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Ungefähre KI-Kosten (Listenpreis) für diesen und den letzten Monat – alle Benutzer und die eigenen."""
    now = datetime.now()

    def month(key: str) -> dict:
        total = mine = 0.0
        counts = {"meal": 0, "report": 0, "recipe": 0, "month": 0}
        for row in conn.execute(
            """SELECT user_id, kind, COUNT(*) AS n, SUM(cost_usd) AS cost FROM ai_usage
               WHERE created_at LIKE ? GROUP BY user_id, kind""",
            (key + "%",),
        ):
            total += row["cost"] or 0
            counts[row["kind"]] = counts.get(row["kind"], 0) + row["n"]
            if row["user_id"] == user["id"]:
                mine += row["cost"] or 0
        return {
            "month": key,
            "cost_usd": round(total, 4),
            "mine_usd": round(mine, 4),
            "meals": counts["meal"],
            "reports": counts["report"],
            "lookups": counts["recipe"] + counts.get("label", 0),
            "months": counts["month"],
        }

    last_month = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    since = conn.execute("SELECT MIN(created_at) FROM ai_usage").fetchone()[0]
    return {"this_month": month(now.strftime("%Y-%m")), "last_month": month(last_month), "since": since}


@app.get("/api/body")
def body_composition(days: int = 90, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Körperfett und Magermasse von der Waage mit gleitendem Durchschnitt."""
    return health.body_trend(conn, user["id"], max(14, min(days, 365)))


@app.get("/api/weight")
def weight(days: int = 90, user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Gewichtsverlauf: gewogen und laut Kalorienbilanz – dazu die Prognose zum Zielgewicht."""
    out = energy.weight_trend(conn, user, max(14, min(days, 365)))
    out["target"] = energy.target_forecast(conn, user)
    return out


@app.get("/api/goal-suggestion")
def goal_suggestion(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    """Vorschläge für Kalorien- und Eiweißziel aus dem tatsächlichen Verbrauch."""
    return energy.suggest_goals(conn, user)


@app.get("/api/export.csv")
def export_csv(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    rows = conn.execute("SELECT * FROM meals WHERE user_id = ? ORDER BY eaten_at, id", (user["id"],)).fetchall()
    buf = io.StringIO()
    buf.write("﻿")  # damit Excel die Umlaute erkennt
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(
        ["Datum", "Uhrzeit", "Mahlzeit", "Gericht", "kcal", "kcal (KI)", "kcal min", "kcal max",
         "Eiweiß g", "Kohlenhydrate g", "Fett g", "Ballaststoffe g", "Zucker g", "Sicherheit", "Beschreibung", "Bestandteile", "KI-Hinweis"]
    )

    def num(value):
        return "" if value is None else str(round(value))

    for r in rows:
        items = json.loads(r["items_json"]) if r["items_json"] else []
        writer.writerow(
            [
                r["eaten_at"][:10],
                r["eaten_at"][11:16],
                ai.MEAL_TYPE_LABELS.get(r["meal_type"], r["meal_type"]),
                r["dish_name"] or "",
                num(r["kcal"]),
                num(r["kcal_ai"]),
                num(r["kcal_min"]),
                num(r["kcal_max"]),
                num(r["protein_g"]),
                num(r["carbs_g"]),
                num(r["fat_g"]),
                num(r["fiber_g"]),
                num(r["sugar_g"]),
                r["confidence"] or "",
                r["description"] or "",
                ", ".join(f"{i['name']} ({i['portion']}, {i['kcal']} kcal)" for i in items),
                r["ai_notes"] or "",
            ]
        )
    filename = f"kalorien-{user['username']}-{date.today().isoformat()}.csv"
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------- Datensicherung


@app.get("/api/backup")
def backup_status(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    require_owner(conn, user)
    return backup.status()


@app.post("/api/backup")
def backup_now(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    require_owner(conn, user)
    try:
        backup.create()
    except backup.BackupError as exc:
        raise HTTPException(500, str(exc)) from None
    return backup.status()


@app.get("/api/backup.zip")
def backup_download(user=Depends(current_user), conn: sqlite3.Connection = Depends(db.get_db)):
    require_owner(conn, user)
    archive = backup.build_zip()
    return FileResponse(
        archive,
        media_type="application/zip",
        filename=f"kalorien-sicherung-{date.today().isoformat()}.zip",
        background=BackgroundTask(archive.unlink, missing_ok=True),
    )


# ---------------------------------------------------------------- Seiten


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def index(request: Request):
    if request.session.get("uid") is None:
        return RedirectResponse("/login", status_code=303)
    return FileResponse(config.STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """Service Worker für Mitteilungen – muss unter / liegen, damit er für die ganze App gilt."""
    return FileResponse(
        config.STATIC_DIR / "sw.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@app.get("/login", include_in_schema=False)
def login_page():
    return FileResponse(config.STATIC_DIR / "login.html", headers={"Cache-Control": "no-cache"})


@app.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
def healthz():
    return {"ok": True}
