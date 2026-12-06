# Kalorien-Tagebuch

Private Web-App für den Raspberry Pi: Essen fotografieren, optional kurz beschreiben – die KI
(Claude von Anthropic) schätzt Kalorien und Nährwerte. Alles wird auf dem Pi gespeichert und
übersichtlich dokumentiert.

- 📷 Foto aufnehmen oder aus der Galerie wählen, optional Beschreibung („halbe Portion“, „mit Hafermilch“)
- 🔢 Schätzung mit Kalorien, Spanne, Eiweiß/Kohlenhydraten/Fett und den einzelnen Bestandteilen
- ✏️ Werte korrigieren oder mit einem Hinweis neu schätzen lassen
- 📅 Tagesansicht mit Kalorienziel, Verlauf der letzten 30 Tage, CSV-Export für Excel
- 👥 Mehrere Benutzer mit eigenem Login – jeder sieht nur seine eigenen Einträge
- 📱 Läuft im Handy-Browser und lässt sich wie eine App auf den Homescreen legen

## Was du brauchst

- Raspberry Pi 3, 4 oder 5 mit **Raspberry Pi OS (64-bit) „Bookworm“ oder neuer**, mit Internet.
  Die App braucht rund 100 MB RAM (kurz bis ~200 MB bei großen Fotos), im Leerlauf keine CPU,
  und pro Foto etwa 200–300 KB Speicherplatz.
- Einen **Anthropic API-Schlüssel** mit etwas Guthaben – siehe [KI einrichten](#ki-einrichten-schlüssel-guthaben-limit)

**Kosten (Schätzung):** Mit dem Standardmodell `claude-opus-5-5` etwa 3–6 Cent pro Foto.
Bei 2 Personen und 4 Mahlzeiten am Tag also grob 7–15 € im Monat. Günstiger geht es mit
Claude Sonnet 5.5 (etwa halber Preis) oder Claude Haiku 5.5 (ca. 0,1 Cent, aber ungenauer) –
umstellbar direkt in der App unter Einstellungen → *KI-Schätzung*.

## KI einrichten (Schlüssel, Guthaben, Limit)

Die KI läuft über die **Claude Console** von Anthropic. Das ist ein eigenes Konto, getrennt von
einem claude.ai-Abo; abgerechnet wird über vorab gekauftes Guthaben.

1. **Konto anlegen:** [platform.claude.com](https://platform.claude.com) öffnen und registrieren.
2. **Guthaben kaufen:** [platform.claude.com/settings/billing](https://platform.claude.com/settings/billing)
   → *Buy credits*, z. B. 10 $. Guthaben verfällt nach einem Jahr und wird nicht erstattet.
   Im Bereich *Credit balance* sollte **kein Auto-Reload** aktiv sein (steht dort *Manage
   auto-reload*, ist es an → *Turn off*). Dann kann nie mehr ausgegeben werden als aufgeladen ist.
3. **Monatslimit setzen:** [platform.claude.com/spending/spend-limits](https://platform.claude.com/spending/spend-limits)
   → neben *Monthly spend limit* auf *Set limit* bzw. *Adjust limit* → z. B. **15 $**.
   Ist das Limit erreicht, meldet die App das; ab dem 1. des Folgemonats geht es weiter.
4. **Schlüssel erstellen:** [platform.claude.com/keys/api-keys](https://platform.claude.com/keys/api-keys)
   → *Create key*, Name z. B. `kalorien-pi`. Der Schlüssel (`sk-ant-…`) wird **nur einmal**
   angezeigt – direkt kopieren. Das Installationsskript fragt danach; später ändern geht in
   `~/kalorien/.env` (danach `sudo systemctl restart kalorien`).
5. **Kosten im Blick:** [platform.claude.com/spending/api-usage](https://platform.claude.com/spending/api-usage)
   zeigt den tatsächlichen Verbrauch.

## Installation

Der Code liegt im privaten GitHub-Repo
[Somge0410/kalorien-counter](https://github.com/Somge0410/kalorien-counter). Damit der Pi ihn
herunterladen darf, bekommt er einen eigenen Schlüssel, der nur lesen kann („Deploy key“).

**1. Zugang für den Pi einrichten** – per SSH (`ssh BENUTZER@raspberrypi.local`) anmelden, dann:

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
ssh-keygen -t ed25519 -N "" -C "kalorien-pi" -f ~/.ssh/kalorien_deploy
cat >> ~/.ssh/config <<'EOF'

Host github-kalorien
  HostName github.com
  User git
  IdentityFile ~/.ssh/kalorien_deploy
  IdentitiesOnly yes
EOF
cat ~/.ssh/kalorien_deploy.pub
```

Die letzte Ausgabe (eine Zeile, beginnt mit `ssh-ed25519`) kopieren und auf GitHub unter
[Repo → Settings → Deploy keys → Add deploy key](https://github.com/Somge0410/kalorien-counter/settings/keys/new)
einfügen. Titel z. B. `pi5`, **„Allow write access“ nicht anhaken**.

**2. Herunterladen und installieren:**

```bash
sudo apt-get install -y git
git clone git@github-kalorien:Somge0410/kalorien-counter.git ~/kalorien
cd ~/kalorien && bash deploy/install.sh
```

Beim ersten Kontakt mit GitHub fragt der Pi `Are you sure you want to continue connecting` –
mit `yes` bestätigen.

Das Skript installiert alles, fragt nach dem API-Schlüssel, legt die Benutzer an (du und
deine Frau) und richtet einen Dienst ein, der beim Hochfahren automatisch startet.

**3. Öffnen** – im Heimnetz im Browser: `http://raspberrypi.local:8000`
(oder die IP-Adresse, die das Skript am Ende anzeigt).

**4. Auf den Homescreen legen**
- iPhone (Safari): Teilen-Symbol → „Zum Home-Bildschirm“
- Android (Chrome): Menü ⋮ → „Zum Startbildschirm hinzufügen“

## Von unterwegs nutzen

Die App ist erst einmal nur im Heimnetz erreichbar – das ist Absicht. Bitte **keine
Portfreigabe im Router** einrichten. Am einfachsten und sichersten ist
[Tailscale](https://tailscale.com) (für private Nutzung kostenlos):

1. Konto auf [tailscale.com](https://tailscale.com) anlegen (Anmeldung z. B. mit Google, Microsoft oder Apple).
2. Auf dem Pi: `curl -fsSL https://tailscale.com/install.sh | sh`, dann `sudo tailscale up` und
   den angezeigten Link im Browser öffnen und bestätigen.
3. In der [Tailscale-Verwaltung](https://console.tailscale.com/admin/machines) beim Pi über das
   „…“-Menü **„Disable key expiry“** wählen – sonst muss sich der Pi nach einigen Monaten neu anmelden.
4. Auf dem Pi: `sudo tailscale serve --bg 8000`. Beim ersten Mal kommt ein Link, um HTTPS für
   dein Tailnet freizuschalten – öffnen, bestätigen, Befehl ggf. wiederholen.
5. `tailscale serve status` zeigt die Adresse, z. B. `https://raspberrypi.tail1234.ts.net`.
6. Tailscale-App auf deinem Handy installieren und mit deinem Konto anmelden.
7. Für deine Frau: in der Verwaltung unter *Users* → **„Invite external users“** → „Copy invite link“.
   Sie öffnet den Link, legt ihr eigenes Tailscale-Konto an und meldet sich damit in der App an.
   (Tailscale-Konten dürfen nicht gemeinsam genutzt werden; bis 6 Personen ist es kostenlos.)

Die `ts.net`-Adresse funktioniert zu Hause und unterwegs, solange Tailscale auf dem Handy
eingeschaltet ist – am besten genau diese Adresse auf den Homescreen legen.

Hinweis: Über Tailscale kommen alle Anmeldungen für die App scheinbar von derselben Adresse.
Vertippt sich jemand 5-mal beim Passwort, ist der Login für 15 Minuten für beide gesperrt –
sofort aufheben mit `sudo systemctl restart kalorien`.

## Benutzer verwalten

Auf dem Pi im Ordner `~/kalorien`:

```bash
.venv/bin/python manage.py add-user          # neuen Benutzer anlegen
.venv/bin/python manage.py passwd NAME       # Passwort zurücksetzen
.venv/bin/python manage.py list-users        # Benutzer anzeigen
.venv/bin/python manage.py delete-user NAME  # Benutzer samt Einträgen löschen
```

Kalorienziel, Anzeigename und Passwort kann jeder auch selbst in der App ändern
(Kreis mit Anfangsbuchstaben oben rechts).

## Einstellungen

Die Datei `~/kalorien/.env` auf dem Pi (nach Änderungen: `sudo systemctl restart kalorien`):

| Einstellung | Bedeutung |
|---|---|
| `ANTHROPIC_API_KEY` | API-Schlüssel aus der Anthropic Console |
| `KALORIEN_MODEL` | Start-Modell: `claude-opus-5-5` (Standard), `claude-sonnet-5-5` oder `claude-haiku-5-5` |
| `KALORIEN_EFFORT` | Start-Gründlichkeit: `low`, `medium` (Standard), `high` |
| `KALORIEN_HTTPS_ONLY` | `1`, wenn die App nur über HTTPS (z. B. Tailscale) aufgerufen wird |

Modell und Gründlichkeit lassen sich bequemer in der App unter Einstellungen → *KI-Schätzung*
umstellen. Die Auswahl dort gilt für alle Benutzer und hat Vorrang vor der `.env`.

## Update einspielen

Änderungen werden am PC gemacht und nach GitHub hochgeladen (PowerShell):

```powershell
cd C:\Users\Aaron\source\repos\Kalorien-counter
git add -A
git commit -m "Kurz beschreiben, was sich geändert hat"
git push
```

Dann auf dem Pi die neue Version holen:

```bash
bash ~/kalorien/deploy/update.sh
```

Das Skript lädt die Änderungen, aktualisiert die Python-Pakete und startet die App neu.
Daten, Benutzer und `.env` liegen nicht im Repo und bleiben unverändert. Welche Versionen es
gibt, zeigt `git log --oneline` – oder die Commit-Liste auf GitHub.

## Datensicherung

Alle Daten liegen in `~/kalorien/data/` (Datenbank `kalorien.db` und der Ordner `images/`
mit den Fotos). Sicherung:

```bash
sudo systemctl stop kalorien
tar -czf ~/kalorien-backup-$(date +%F).tgz -C ~/kalorien data
sudo systemctl start kalorien
```

## Datenschutz

- Fotos werden auf dem Pi verkleinert und ohne Metadaten (z. B. GPS-Position) gespeichert.
- Zur Schätzung wird das Foto mit der Beschreibung an die Anthropic-API geschickt.
  Gespeichert wird alles nur auf deinem Pi.
- Passwörter werden nur als sicherer Hash (scrypt) gespeichert. Nach 5 falschen
  Anmeldeversuchen wird für 15 Minuten gesperrt.

## Fehlersuche

| Problem | Lösung |
|---|---|
| Seite lädt nicht | `systemctl status kalorien` – läuft der Dienst? Gleiches WLAN wie der Pi? |
| Schätzung schlägt fehl | Die Fehlermeldung in der App lesen; Logs: `journalctl -u kalorien -n 50` |
| „API-Schlüssel ungültig“ / „Kein Guthaben“ | Schlüssel in `.env` bzw. Guthaben in der Anthropic Console prüfen |
| Login klappt nicht trotz richtigem Passwort | `KALORIEN_HTTPS_ONLY=1` gesetzt, aber über `http://` geöffnet? Auf `0` setzen. |
| iPhone-Fotos (HEIC) werden abgelehnt | Passiert selten, da Safari beim Hochladen in JPG umwandelt. Sonst: `.venv/bin/pip install pillow-heif` und Dienst neu starten |

## Auf dem Windows-PC ausprobieren

```powershell
cd C:\Users\Aaron\source\repos\Kalorien-counter
$env:KALORIEN_FAKE_AI = "1"   # Testwerte statt echter KI – kostet nichts
.\.venv\Scripts\python.exe manage.py add-user
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

Dann `http://localhost:8000` öffnen. Ohne `KALORIEN_FAKE_AI` wird ein API-Schlüssel in einer
`.env`-Datei gebraucht (Vorlage: `.env.example`).

## Aufbau

```
app/main.py      Web-Server (FastAPI): Login, Mahlzeiten, Statistik, Export
app/ai.py        Kalorienschätzung mit Claude (Prompt + strukturierte Antwort)
app/images.py    Fotos drehen, verkleinern, Metadaten entfernen
app/db.py        SQLite-Datenbank
app/auth.py      Passwort-Hashing, Schutz vor Passwort-Raten
static/          Oberfläche (HTML/CSS/JavaScript, ohne Build-Schritt)
manage.py        Benutzerverwaltung auf der Kommandozeile
deploy/          Installations- und Update-Skript für den Raspberry Pi
```
