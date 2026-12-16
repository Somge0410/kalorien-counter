"""Benutzerverwaltung auf der Kommandozeile.

    python manage.py add-user        Neuen Benutzer anlegen
    python manage.py passwd NAME     Passwort zurücksetzen
    python manage.py list-users      Alle Benutzer anzeigen
    python manage.py delete-user NAME  Benutzer samt Einträgen löschen
    python manage.py backup          Jetzt eine Datensicherung erstellen
"""

import argparse
import getpass
import re
import sys

from app import auth, backup, config, db, images

USERNAME_RE = re.compile(r"^[a-z0-9._-]{2,30}$")


def ask_password() -> str:
    while True:
        pw = getpass.getpass("Passwort (mind. 8 Zeichen): ")
        if len(pw) < 8:
            print("Zu kurz.")
            continue
        if pw != getpass.getpass("Passwort wiederholen: "):
            print("Stimmt nicht überein.")
            continue
        return pw


def add_user(args) -> None:
    username = (args.username or input("Benutzername (klein, ohne Leerzeichen): ")).strip().lower()
    if not USERNAME_RE.match(username):
        sys.exit("Benutzername: 2–30 Zeichen, nur a–z, 0–9, Punkt, Binde- oder Unterstrich.")
    display = input(f"Anzeigename [{username.capitalize()}]: ").strip() or username.capitalize()
    goal_raw = input("Tägliches Kalorienziel [2000]: ").strip() or "2000"
    try:
        goal = int(goal_raw)
    except ValueError:
        sys.exit("Das Kalorienziel muss eine Zahl sein.")
    password = ask_password()

    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO users (username, display_name, password_hash, daily_goal) VALUES (?, ?, ?, ?)",
            (username, display, auth.hash_password(password), goal),
        )
        conn.commit()
    except Exception as exc:  # sqlite3.IntegrityError bei doppeltem Namen
        sys.exit(f"Konnte Benutzer nicht anlegen: {exc}")
    finally:
        conn.close()
    print(f"Benutzer „{username}“ angelegt.")


def passwd(args) -> None:
    conn = db.connect()
    try:
        row = conn.execute("SELECT id FROM users WHERE username = ?", (args.username,)).fetchone()
        if row is None:
            sys.exit("Benutzer nicht gefunden.")
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (auth.hash_password(ask_password()), row["id"]))
        conn.commit()
    finally:
        conn.close()
    print("Passwort geändert. Bestehende Anmeldungen dieses Benutzers sind abgemeldet.")


def list_users(_args) -> None:
    conn = db.connect()
    try:
        rows = conn.execute(
            """SELECT u.username, u.display_name, u.daily_goal, COUNT(m.id) AS meals
               FROM users u LEFT JOIN meals m ON m.user_id = u.id GROUP BY u.id ORDER BY u.username"""
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        print("Noch keine Benutzer. Anlegen mit: python manage.py add-user")
    for r in rows:
        print(f"{r['username']:<20} {r['display_name']:<20} Ziel {r['daily_goal']} kcal, {r['meals']} Einträge")


def delete_user(args) -> None:
    conn = db.connect()
    try:
        row = conn.execute("SELECT id FROM users WHERE username = ?", (args.username,)).fetchone()
        if row is None:
            sys.exit("Benutzer nicht gefunden.")
        if input(f"„{args.username}“ und ALLE Einträge und Fotos endgültig löschen? (ja/nein) ").strip().lower() != "ja":
            sys.exit("Abgebrochen.")
        files = [r["image_file"] for r in conn.execute("SELECT image_file FROM meals WHERE user_id = ?", (row["id"],))]
        conn.execute("DELETE FROM meals WHERE user_id = ?", (row["id"],))
        conn.execute("DELETE FROM users WHERE id = ?", (row["id"],))
        conn.commit()
    finally:
        conn.close()
    for f in files:
        images.delete(f)
    print("Gelöscht.")


def make_backup(_args) -> None:
    try:
        target = backup.create()
    except backup.BackupError as exc:
        sys.exit(str(exc))
    print(f"Gesichert: {target}")
    print(f"Fotos: {target.parent / 'images'}  ·  es bleiben die neuesten {config.BACKUP_KEEP} Stände")


def main() -> None:
    parser = argparse.ArgumentParser(description="Kalorien-Tagebuch: Benutzerverwaltung")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add-user", help="Neuen Benutzer anlegen")
    p.add_argument("username", nargs="?")
    p.set_defaults(func=add_user)
    p = sub.add_parser("passwd", help="Passwort zurücksetzen")
    p.add_argument("username")
    p.set_defaults(func=passwd)
    sub.add_parser("list-users", help="Benutzer anzeigen").set_defaults(func=list_users)
    p = sub.add_parser("delete-user", help="Benutzer samt Daten löschen")
    p.add_argument("username")
    p.set_defaults(func=delete_user)
    sub.add_parser("backup", help="Jetzt eine Datensicherung erstellen").set_defaults(func=make_backup)

    args = parser.parse_args()
    db.init()
    args.func(args)


if __name__ == "__main__":
    main()
