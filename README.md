# Kalorien-Tagebuch

Private Web-App für den Raspberry Pi: Essen fotografieren, optional kurz beschreiben – die KI
(Claude von Anthropic) schätzt Kalorien und Nährwerte. Alles wird auf dem Pi gespeichert und
übersichtlich dokumentiert.

- 📷 Foto aufnehmen oder aus der Galerie wählen, optional Beschreibung („halbe Portion“, „mit Hafermilch“)
- 🔢 Schätzung mit Kalorien, Spanne, Eiweiß/Kohlenhydraten/Fett, Ballaststoffen und Zucker und den
  einzelnen Bestandteilen
- ✏️ Werte korrigieren oder mit einem Hinweis neu schätzen lassen; die Menge einzelner Zutaten
  ändern („125 g statt 100 g Kichererbsen“) oder eine vergessene ergänzen („1 EL Olivenöl“) –
  Kalorien und Nährwerte rechnen sich mit
- 🧠 Die KI lernt mit: Was du immer wieder gleich korrigierst, bekommt sie bei künftigen Schätzungen
  als Hinweis – ebenso die Größe eures Geschirrs
- 🔁 Kürzlich Gegessenes mit einem Tipp nochmal eintragen – ohne Foto und ohne KI-Kosten, auf Wunsch
  mit anderer Portion, mit „Rückgängig“; alle bisherigen Gerichte lassen sich durchsuchen („Lasagne“)
- ▥ Verpacktes per Barcode: genaue Nährwerte von Open Food Facts, ohne KI-Kosten; kennt Open Food
  Facts das Produkt nicht, die Nährwerttabelle fotografieren – die App merkt es sich
- ⭐ Favoriten: eigene Gerichte aus Zutaten speichern, beim Eintragen die Mengen mit +/−
  anpassen – die App rechnet selbst, ohne KI-Kosten
- 🍽️ Gemeinsam gegessen: einmal eintragen (Foto oder Barcode), bei beiden speichern – jeder mit
  eigener Portion, auch nachträglich
- 🎯 Kalorienziel aus dem echten Verbrauch ausrechnen lassen, Eiweißziel mit Fortschrittsbalken
- 📅 Wochenbudget unter *Woche*: das Kalorienziel über die ganze Woche gerechnet
- 📅 Tagesansicht mit Kalorienziel, Verlauf der letzten 30 Tage, CSV-Export für Excel
- ⚖️ Gewichtsverlauf: gewogenes Gewicht neben dem, was die Kalorienbilanz erwarten lässt; dazu
  Körperfett und Magermasse von der Waage mit 7-Tage-Durchschnitt
- 🎯 Zielgewicht mit Prognose: wann du es erreichst – so wie du gerade isst und mit deinem
  Kalorienziel; Mitteilung bei jeder Etappe (alle 2 kg, Halbzeit, Ziel erreicht)
- 📱 Widget für den iPhone-Homescreen: wie viele kcal heute noch übrig sind
- 🗓️ Essen für jeden Tag eintragen – auch nachträglich oder im Voraus (geplante Mahlzeiten)
- 🔥 Kalorienverbrauch und -bilanz pro Tag, Aktivität aus Apple Health per Kurzbefehl (oder von Hand)
- 📊 Wöchentlicher KI-Bericht: Wie gesund war die Woche, was reduzieren, was fehlte – plus
  geschätzte Gewichtsveränderung
- 👥 Mehrere Benutzer mit eigenem Login – jeder sieht nur seine eigenen Einträge
- 🗓️ Monatlicher KI-Bericht: Wie haben sich Essen und Bewegung gegenüber den Vormonaten verändert,
  und was bedeutet das für die Gesundheit – im Guten wie im Schlechten
- 💾 Automatische Datensicherung jede Nacht, dazu Download als ZIP
- 🔔 Mitteilung aufs Handy, sobald ein Wochen- oder Monatsbericht fertig ist, wenn jemand etwas für
  dich mit eingetragen hat, bei Etappen zum Zielgewicht – und eine Warnung, falls die nächtliche
  Sicherung fehlschlägt
- 💶 Ungefähre KI-Kosten pro Monat und pro Mahlzeit
- 📱 Läuft im Handy-Browser und lässt sich wie eine App auf den Homescreen legen

## Was du brauchst

- Raspberry Pi 3, 4 oder 5 mit **Raspberry Pi OS (64-bit) „Bookworm“ oder neuer**, mit Internet.
  Die App braucht rund 100 MB RAM (kurz bis ~200 MB bei großen Fotos), im Leerlauf keine CPU,
  und pro Foto etwa 200–300 KB Speicherplatz.
- Einen **Anthropic API-Schlüssel** mit etwas Guthaben – siehe [KI einrichten](#ki-einrichten-schlüssel-guthaben-limit)

**Kosten (Schätzung):** Mit dem Standardmodell `claude-opus-5-5` etwa 3–6 Cent pro Foto.
Bei 2 Personen und 4 Mahlzeiten am Tag also grob 7–15 € im Monat. Ein Wochenbericht kostet mit
Opus etwa 5–15 Cent, also unter 1 € im Monat für beide; ein Monatsbericht etwa 10–20 Cent.
Günstiger geht es mit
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
   zeigt den tatsächlichen Verbrauch. Eine ungefähre Übersicht steht auch in der App unter
   Einstellungen → *KI-Schätzung* (dieser und letzter Monat, beide Benutzer zusammen und die
   eigenen), die Kosten einer einzelnen Schätzung unten in der Mahlzeit. Gerechnet wird mit dem
   Listenpreis des Modells; gezählt wird ab dem Update, das diese Anzeige gebracht hat.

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
sofort aufheben mit `sudo systemctl restart kalorien` oder indem der zuerst angelegte Benutzer in der App
das Passwort neu setzt (siehe unten).

## Benutzer verwalten

Auf dem Pi im Ordner `~/kalorien`:

```bash
.venv/bin/python manage.py add-user          # neuen Benutzer anlegen
.venv/bin/python manage.py passwd NAME       # Passwort zurücksetzen
.venv/bin/python manage.py list-users        # Benutzer anzeigen
.venv/bin/python manage.py delete-user NAME  # Benutzer samt Einträgen löschen
.venv/bin/python manage.py backup            # jetzt eine Datensicherung erstellen
```

Kalorienziel, Anzeigename und Passwort kann jeder auch selbst in der App ändern
(Kreis mit Anfangsbuchstaben oben rechts).

**Passwort vergessen?** Der zuerst angelegte Benutzer kann es in der App neu setzen: Einstellungen →
*Passwort für jemand anderen neu setzen* → Person wählen, ein neues Passwort eintippen oder auf
*Vorschlag* tippen und *Passwort neu setzen*. Die Person ist danach auf allen Geräten abgemeldet und
meldet sich mit dem neuen Passwort an; eine Sperre wegen Fehlversuchen ist damit auch aufgehoben.

## Verbrauch, Aktivität und Gewicht

Unter Einstellungen → *Körperdaten* Geschlecht, Geburtsjahr, Größe und Gewicht eintragen. Dann
zeigt die Tagesansicht unter dem Kalorienring den geschätzten **Verbrauch** und die **Bilanz**
(gegessen minus verbraucht; negativ heißt: Defizit).

So wird gerechnet:

- **Grundumsatz** nach der Mifflin-St-Jeor-Formel aus den Körperdaten (mit dem jeweils zuletzt
  gemessenen Gewicht)
- **Aktivität**: die „Aktive Energie“ aus Apple Health. Fehlt sie, rechnet die App mit einem leicht
  aktiven Tag (30 % des Grundumsatzes) und schreibt „geschätzt“ dazu.
- **Verdauung**: 10 % der gegessenen Kalorien
- **Gewicht**: 7.700 kcal Überschuss oder Defizit ≈ 1 kg. Tage, an denen offensichtlich nicht
  alles eingetragen wurde (weniger als 40 % des Verbrauchs), zählen nicht mit.

Das sind Schätzungen. Kurzfristig schwankt das Gewicht durch Wasser leicht um 1–2 kg. Eine
Waage zeigt deshalb nicht jeden Tag dasselbe wie die Rechnung, über Wochen sollte es aber passen.

Im **Verlauf** (Bereich *Trends*) zeigt „Gewicht · letzte 90 Tage“ oben das letzte Gewicht und
die Veränderung – gewogen und laut Kalorienbilanz –, darunter die gewogenen Werte (grün) neben der
gestrichelten Linie, die sich aus der Kalorienbilanz ergibt (sie startet beim ersten Wiegen;
Tage ohne vollständige Einträge zählen mit der durchschnittlichen Bilanz). Laufen beide über
Wochen deutlich auseinander, wird vermutlich nicht alles eingetragen oder der Verbrauch ist
anders als gedacht – dann das Kalorienziel anpassen.

**Zielgewicht:** Unter Einstellungen → *Körperdaten* (oder in der Gewichtskarte auf
„🎯 Zielgewicht festlegen“ tippen) ein Zielgewicht eintragen. Die Gewichtskarte zeigt dann, wie viel
noch fehlt, einen Fortschrittsbalken ab dem Tag, an dem das Ziel gesetzt wurde, und zwei Prognosen:

- **So wie du isst:** mit dem, was du in den letzten 4 Wochen im Schnitt gegessen hast (nur
  vollständig erfasste Tage, mindestens 7).
- **Mit Kalorienziel:** wenn du dein Kalorienziel jeden Tag genau einhältst.

Beide rechnen mit deinem Verbrauch der letzten 4 Wochen. Weil man mit weniger Gewicht auch etwas
weniger verbraucht, wird es zum Ende hin langsamer. Isst man immer gleich viel, pendelt sich das Gewicht
irgendwann ein; reicht das nicht bis zum Ziel, steht dort „pendelt sich bei … kg ein“. Das Datum ist
bewusst grob („Anfang März“). Ziel ändern oder löschen: auf „🎯 Ziel“ tippen bzw. das Feld leeren.

**Etappen:** Mit eingeschalteten [Mitteilungen](#mitteilung-aufs-handy) gibt es eine Mitteilung, sobald
du eine Etappe schaffst: alle 2 kg („👏 2 kg geschafft“), bei der Hälfte (bei Zielen ab 3 kg) und am
Ziel. Gerechnet wird mit dem Durchschnitt der letzten 7 Tage, damit nicht ein einzelnes gutes Wiegen
eine Mitteilung auslöst; jede Etappe kommt nur einmal, auch wenn das Gewicht danach wieder schwankt.
Ein neues Zielgewicht fängt wieder von vorn an.

**Körperfett und Magermasse:** Misst deine Waage auch das (per Strom, „Bioimpedanz“), zeigt der
Verlauf darunter beides: oben der aktuelle Wert (Durchschnitt der letzten 7 Tage) mit der Veränderung
(grün = günstig), darunter die einzelnen Messungen (Punkte) und der 7-Tage-Durchschnitt (Linie).
Die Erklärungen stehen jeweils unter *Wie lese ich das?*. Die Einzelwerte sind ungenau und schwanken je nach Wasserhaushalt, der Trend über Wochen
ist trotzdem brauchbar – am besten immer zur gleichen Zeit wiegen, z. B. morgens nach dem
Aufstehen. Schickt die Waage keine Magermasse, rechnet die App sie aus: Gewicht minus Fettmasse
(so rechnen es die Waagen auch). Das Körperwasser gibt es in Apple Health nicht, es bleibt in der
App der Waage.

**Ballaststoffe und Zucker** schätzt die KI bei jedem Foto mit (kostet praktisch nichts extra),
bei Barcodes kommen sie von Open Food Facts. Die Tagesansicht zeigt sie unter den Nährwerten
(„davon Zucker“ ist der gesamte Zucker, auch aus Obst und Milch; die DGE empfiehlt mindestens
30 g Ballaststoffe am Tag). Mahlzeiten von vor diesem Update haben keine Werte – dann steht „≥“ davor.

Aktivität, Schritte, Gewicht und Körperfett lassen sich pro Tag von Hand eintragen („Aktivität
eintragen“ in der Tagesansicht) – oder automatisch vom iPhone holen:

### Apple Health verbinden (iPhone-Kurzbefehl)

Der Kurzbefehl liest heutige aktive Energie, Schritte, Gewicht und Körperfett aus Health und
schickt sie an die App. Einmal einrichten, dann läuft er jeden Abend von selbst.

**1. Schlüssel holen:** In der App unter Einstellungen → *Apple Health verbinden* →
**„Schlüssel erstellen“**. Der Schlüssel (`Bearer kal_…`) und die Adresse werden nur einmal
angezeigt – am besten direkt auf dem iPhone machen und mit „Kopieren“ übernehmen. Öffne die App
dafür über die Tailscale-Adresse (`https://…ts.net`), dann zeigt sie gleich die richtige Adresse.

**2. Kurzbefehl bauen:** App *Kurzbefehle* → **+** → Name z. B. „Health an Kalorien“. Dann diese
Aktionen hinzufügen (über die Suche unten, z. B. „Health“ eintippen). Gewicht und Körperfett kommen
jeweils in einen eigenen **Wenn**-Block mit eigener Anfrage: An Tagen ohne Wiegen wird der Teil
einfach übersprungen, Aktivität und Schritte kommen trotzdem an.

1. **Health-Messungen suchen** (engl. *Find Health Samples*): Typ **Aktive Energie**
   (*Active Energy*), Filter **Startdatum ist heute**, **Gruppieren nach: Tag**.
2. **Statistik berechnen** (*Calculate Statistics*): **Summe**.
3. Noch einmal **Health-Messungen suchen**: Typ **Schritte** (*Steps*), **Startdatum ist heute**,
   **Gruppieren nach: Tag**.
4. **Statistik berechnen**: **Summe**.
5. **Inhalte von URL abrufen** (*Get Contents of URL*):
   - URL: die Adresse aus der App, z. B. `https://pi5.tailXXXX.ts.net/api/health/import`
   - Aufklappen → **Methode: POST**
   - **Header** hinzufügen: Schlüssel `Authorization`, Wert: der kopierte `Bearer kal_…`
   - **Hauptteil der Anforderung: JSON**, zwei Felder vom Typ **Zahl**:
     `active_kcal` = Ergebnis aus Schritt 2, `steps` = Ergebnis aus Schritt 4 (jeweils über
     „Variable auswählen“; den Namen links ins Feld *Schlüssel* tippen, die Variable rechts
     ins Feld *Wert*)
6. **Health-Messungen suchen**: Typ **Gewicht** (*Weight*), **Startdatum ist heute**, ohne Gruppieren.
7. **Wenn** (*If*): Eingabe = die **Health-Messungen** aus Schritt 6, Bedingung **hat einen Wert**
   (*has any value*). Kurzbefehle fügt *Wenn … Sonst … Ende* als Block ein.
8. Zwischen *Wenn* und *Sonst*: **Statistik berechnen** → **Durchschnitt**, darunter eine Kopie
   der Anfrage aus Schritt 5 (lange drücken → *Duplizieren*, dann hineinziehen). In der Kopie die
   beiden Felder löschen und ein Feld **Zahl** `weight_kg` = **Statistik** anlegen.
9. Nach *Ende* dasselbe noch einmal für das Körperfett: **Health-Messungen suchen** mit Typ
   **Körperfettanteil** (*Body Fat Percentage*), **Startdatum ist heute**; **Wenn** … **hat einen
   Wert**; darin **Statistik berechnen** → **Durchschnitt** und eine Kopie der Anfrage mit dem Feld
   **Zahl** `body_fat_pct` = **Statistik**. Ob 22,4 oder 0,224 ankommt, ist egal – die App
   versteht beides.
10. Optional ganz am Ende **Ergebnis anzeigen** mit dem Ergebnis der ersten Anfrage – dann meldet
    die App z. B. „Gespeichert für 16.12.: 520 kcal aktiv, 8.432 Schritte“.

Am Ende sieht der Kurzbefehl so aus:

```
Health-Messungen suchen (Aktive Energie, heute, nach Tag) → Statistik: Summe
Health-Messungen suchen (Schritte, heute, nach Tag)       → Statistik: Summe
Inhalte von URL abrufen (active_kcal, steps)
Health-Messungen suchen (Gewicht, heute)
Wenn Health-Messungen hat einen Wert
    Statistik: Durchschnitt
    Inhalte von URL abrufen (weight_kg)
Sonst
Ende
Health-Messungen suchen (Körperfettanteil, heute)
Wenn Health-Messungen hat einen Wert
    Statistik: Durchschnitt
    Inhalte von URL abrufen (body_fat_pct)
Sonst
Ende
```

Die Magermasse muss der Kurzbefehl nicht schicken – die App rechnet sie aus Gewicht und Körperfett
aus. Wer den Wert der Waage selbst haben will: noch ein Block wie in Schritt 9 mit
**Fettfreie Körpermasse** (*Lean Body Mass*) und dem Feld `lean_mass_kg`.

Einmal mit ▶︎ testen. Beim ersten Mal fragt das iPhone, ob der Kurzbefehl Health lesen darf –
erlauben (auch für Gewicht und Körperfett).

**3. Automatisch jeden Abend:** *Kurzbefehle* → *Automation* → **+** → **Tageszeit**, z. B.
22:30, täglich → **Sofort ausführen** → den Kurzbefehl auswählen.

Gut zu wissen:

- Tailscale muss auf dem iPhone verbunden sein, sonst erreicht der Kurzbefehl den Pi nicht.
- „Gruppieren nach: Tag“ liefert die Tagessumme wie in der Health-App. Sind die Werte in der
  Kalorien-App etwa doppelt so hoch wie in Health (iPhone und Apple Watch zählen beide), bei
  „Health-Messungen suchen“ zusätzlich den Filter **Quelle ist** *Apple Watch* setzen.
  Die App merkt so etwas: Liegen Schritte oder aktive Energie vom Kurzbefehl bei fast dem Doppelten
  des Üblichen (Mittel der letzten 4 Wochen), steht in der Tagesansicht ein Hinweis „⚠️ Ungewöhnlich
  hoch“, und die Antwort an den Kurzbefehl sagt es auch. Von Hand eingetragene Werte gelten als gewollt.
- Ist das iPhone im Moment der Automation gesperrt, gibt iOS die Health-Daten manchmal nicht
  heraus. Dann kommen leere Werte an, und die App ignoriert sie (es wird nichts überschrieben).
  Den Kurzbefehl einfach später von Hand starten – jeder Lauf ersetzt die Werte von heute.
- Für die Frau: eigener Schlüssel aus ihrem Login, eigener Kurzbefehl auf ihrem iPhone.
- Auf Android gibt es keinen solchen Kurzbefehl – dort die Werte von Hand eintragen.

### Widget „kcal übrig“ (iPhone)

Mit demselben Schlüssel wie beim Health-Kurzbefehl verrät die App, wie viel heute noch übrig ist –
ohne die App zu öffnen. Die Adresse ist dieselbe wie beim Health-Kurzbefehl, nur mit `/api/widget`
am Ende, z. B. `https://pi5.tailXXXX.ts.net/api/widget`, Methode **GET**, Header `Authorization` mit
dem `Bearer kal_…` aus dem Health-Kurzbefehl (dort in der Aktion *Inhalte von URL abrufen* kopieren).
Die Antwort enthält u. a. `text` („Noch 850 kcal“ bzw. „120 kcal über dem Ziel“), `detail`
(„1.500 von 2.350 kcal gegessen“), `remaining`, `eaten`, `goal` und `protein_g`.

**Einfach: Kurzbefehl auf dem Homescreen.** Neuer Kurzbefehl „kcal übrig“ mit drei Aktionen:
**Inhalte von URL abrufen** (Adresse und Header wie oben, Methode GET) → **Wörterbuchwert abrufen**
(*Get Dictionary Value*) für `text` → **Mitteilung anzeigen**. Dann über *Teilen → Zum Home-Bildschirm*
ablegen oder in das Kurzbefehle-Widget ziehen: Antippen zeigt die Zahl als Mitteilung.

**Immer sichtbar: Widget mit Scriptable.** Die kostenlose App
[Scriptable](https://scriptable.app) zeigt eigene Widgets. Dort ein neues Skript anlegen, Adresse und
Schlüssel oben eintragen:

```js
const ADDRESS = "https://pi5.tailXXXX.ts.net/api/widget";
const KEY = "Bearer kal_…";

const req = new Request(ADDRESS);
req.headers = { Authorization: KEY };
const w = new ListWidget();
try {
  const d = await req.loadJSON();
  if (d.remaining === undefined) throw new Error(d.detail);
  const big = w.addText(d.over ? `+${-d.remaining}` : `${d.remaining}`);
  big.font = Font.boldSystemFont(34);
  big.textColor = d.over ? Color.orange() : Color.green();
  w.addText(d.over ? "kcal über dem Ziel" : "kcal übrig").font = Font.systemFont(13);
  w.addSpacer(6);
  const small = w.addText(d.detail);
  small.font = Font.systemFont(11);
  small.textColor = Color.gray();
} catch (e) {
  w.addText(e.message || "Pi nicht erreichbar").font = Font.systemFont(12);
}
w.url = ADDRESS.replace("/api/widget", "/");
w.refreshAfterDate = new Date(Date.now() + 15 * 60 * 1000);
if (!config.runsInWidget) await w.presentSmall(); // Vorschau beim Ausführen in Scriptable
Script.setWidget(w);
Script.complete();
```

Dann auf dem Homescreen ein *Scriptable*-Widget (klein) hinzufügen, gedrückt halten → *Widget
bearbeiten* → das Skript wählen. iOS aktualisiert Widgets etwa alle 15–30 Minuten von selbst; Antippen
öffnet die App. Wie beim Health-Kurzbefehl muss **Tailscale auf dem iPhone verbunden** sein – sonst
steht dort eine Fehlermeldung (z. B. dass keine Verbindung möglich ist). Der Schlüssel liegt dann im Skript auf dem iPhone; wer ihn
neu erstellt, muss ihn in beiden Kurzbefehlen und im Skript ersetzen.

## Menge einer Zutat ändern

Die KI listet in den Details einer Mahlzeit die einzelnen Zutaten mit Menge und Kalorien auf. Stimmt
eine Menge nicht – z. B. hat sie 100 g Kichererbsen erkannt, es waren aber 125 g –, **lange auf die
Zutat drücken** (am PC: Rechtsklick). Dann die richtige Menge eintragen oder ½ · ¾ · 1¼ · 1½ · 2×
antippen und *Übernehmen*. Kalorien, Eiweiß, Kohlenhydrate und Fett der Mahlzeit ändern sich um den
Unterschied, ganz ohne neue KI-Schätzung. *Weglassen* nimmt eine Zutat ganz heraus (z. B. die Soße, die
gar nicht dabei war); lange drücken und *Wieder dazu* holt sie zurück.

- Geänderte Zutaten stehen grün da, mit der ursprünglichen Schätzung daneben („300 g · statt 250 g“).
  Die ursprüngliche Menge wieder eintragen ergibt genau die alten Werte.
- Hast du die Kalorien vorher von Hand korrigiert, bleibt deine Zahl die Grundlage – es kommt nur der
  Unterschied der Zutat dazu.
- Neue Schätzungen liefern Nährwerte pro Zutat. Bei älteren Mahlzeiten rechnet die App die Nährwerte
  anteilig (als hätte die Zutat dieselbe Zusammensetzung wie das ganze Gericht). Zutaten ohne
  Grammangabe („1 Tasse“) ändert man als Vielfaches („× 1,5“).
- „Mit KI neu schätzen“ ersetzt alle Zutaten wieder durch eine neue Schätzung.

**Zutat ergänzen:** Hat die KI etwas übersehen (das Öl in der Pfanne, die Soße unter dem Fleisch), unter
den Zutaten auf **＋ Zutat ergänzen** tippen und mit Menge eintippen, z. B. „1 EL Olivenöl“ oder
„30 g Feta“. Die KI schlägt nur diese eine Zutat nach (mit geringer Gründlichkeit, etwa 0,1–0,5 Cent),
Kalorien und Nährwerte kommen zur Mahlzeit dazu. Danach steht unten kurz *Rückgängig*; später entfernt
man eine ergänzte Zutat mit langem Drücken → *Entfernen*.

Steht die Mahlzeit per *Gemeinsam gegessen* auch beim anderen, gibt es beim Ergänzen den Haken
**Auch bei … ergänzen** (vorausgewählt). Die Menge passt die App an dessen Portion an: Hatte der andere
die halbe Portion, kommen dort 5 g statt 10 g Öl dazu. Die KI wird dafür nur einmal gefragt. Beim
anderen steht die Zutat dann als „ergänzt von …“. Das geht in beide Richtungen – auch aus der Kopie
heraus, die jemand für einen mit eingetragen hat. *Rückgängig* nimmt die Zutat bei beiden wieder heraus;
beim späteren *Entfernen* entscheidet der Haken **Auch bei … entfernen**, ob sie beim anderen bleibt.

**Die KI lernt mit:** Jede geänderte, weggelassene oder ergänzte Zutat merkt sich die App. Kommt dieselbe
Korrektur mindestens zweimal vor (im letzten halben Jahr), bekommt die KI sie bei deinen künftigen
Schätzungen als Hinweis mit – z. B. „Haferflocken: tatsächlich meist 70 g, geschätzt 50 g“, „Parmesan
meist weggelassen“ oder „Olivenöl meist ergänzt (10 g)“. Sie nutzt das nur, wenn die Zutat in der
Mahlzeit vorkommt; was auf dem Foto klar zu sehen ist, hat Vorrang. Jeder hat seine eigenen Hinweise.
Was gelernt wurde, steht unter Einstellungen → *Was die KI über euch weiß*; dort lässt es sich auch
vergessen. Dort kann man außerdem die Größe des **Geschirrs** eintragen (Teller-Durchmesser,
Schüssel, Glas) – die KI nimmt das als Größenvergleich, wenn ein Teller oder Glas auf dem Foto ist. Die
Hinweise machen eine Schätzung nur um Bruchteile eines Cents teurer.

## Kürzlich gegessen und Favoriten

Oben im Dialog „Mahlzeit erfassen“ gibt es zwei Reiter:

- **🕘 Kürzlich gegessen**: die letzten Gerichte, das Neueste zuerst („· 3×“ = so oft in den
  letzten 90 Tagen). Antippen trägt das Gericht sofort noch einmal ein – ohne Foto und ohne KI.
  **Lange drücken** (am PC: Rechtsklick) öffnet die Portionswahl: ½, ¾, wie sonst, 1¼, 1½ oder 2×.
  Danach steht unten kurz **Rückgängig** – falls man aus Versehen getippt hat.
- **⭐ Favoriten**: nur die gespeicherten Gerichte. Antippen öffnet sie zum Anpassen der Mengen.

Die App merkt sich, welcher Reiter zuletzt offen war.

**Suchen:** Über der Liste *Kürzlich gegessen* steht ein Suchfeld. Ab zwei Buchstaben („lasa“) zeigt
es passende Gerichte aus **allen** bisherigen Einträgen, nicht nur aus den letzten 90 Tagen – gesucht
wird im Namen und in der Beschreibung; mehrere Wörter müssen alle vorkommen. Die Treffer funktionieren
wie oben: antippen trägt sie nochmal ein, lange drücken wählt die Portion. Feld leeren zeigt wieder
die letzten Gerichte.

Favoriten sind für das, was du oft aus denselben Zutaten machst (Müsli, Bowl, Salat …): unter
*Favoriten* auf *＋ Neues Gericht* tippen oder bei einer eingetragenen Mahlzeit *⭐ Als Favorit
speichern*, einen Namen geben und die Zutaten mit der Menge eintragen, die du meistens nimmst:

- **Eintippen**, eine Zutat pro Zeile („60 g Haferflocken“, „1 Banane“), dann *Nährwerte von der KI
  holen*: Die KI rechnet Stückangaben in Gramm um und ergänzt kcal, Eiweiß, Kohlenhydrate, Fett,
  Ballaststoffe und Zucker pro 100 g. Das kostet einmalig etwa 1 Cent (mit Opus) und läuft mit geringer Gründlichkeit.
- **Packung scannen**: Werte von Open Food Facts, wie beim Barcode.
- **Selbst eintragen**: z. B. die Werte von der Packung abschreiben.

Jede Zutat lässt sich antippen und korrigieren. Danach steht das Gericht unter *Favoriten*:
antippen, die Mengen mit − / + anpassen (0 = diesmal weggelassen) und *Eintragen*. Das rechnet die
App selbst, ohne KI. Mit *Diese Mengen fürs nächste Mal merken* werden die angepassten Mengen die
neuen gewohnten Mengen.

Bei *⭐ Als Favorit speichern* aus einer Mahlzeit schlägt die App die Bestandteile der KI-Schätzung
gleich nach (einmalig etwa 1 Cent); bei einer Packung vom Barcode übernimmt sie die genauen Werte,
ganz ohne KI. Jeder Name kommt pro Benutzer nur einmal vor – ein zweiter Favorit mit demselben Namen
wird abgelehnt. Jeder Benutzer hat seine eigenen Favoriten.

## Barcode und gemeinsames Essen

**Verpackungen:** Im Dialog „Mahlzeit erfassen“ auf *Barcode scannen* tippen und den Strichcode
fotografieren (nah ran, scharf) – oder die Nummer darunter eintippen. Die App liest den Code auf dem
Pi und holt die Nährwerte pro 100 g/ml bei [Open Food Facts](https://world.openfoodfacts.org), einer
freien Datenbank. Dann die Menge eingeben oder antippen (Portion, 100 g, ganze Packung) – fertig,
ohne KI und ohne Kosten. Geschickt wird nur die Barcode-Nummer; das Foto bleibt nicht gespeichert,
gefundene Produkte merkt sich die App 30 Tage.

**Unbekannte Packung:** Kennt Open Food Facts die Nummer nicht, bietet die App an, die
**Nährwerttabelle zu fotografieren** (optional mit Namen, z. B. „Proteinriegel Schoko“). Die KI liest
die Werte pro 100 g bzw. 100 ml ab (etwa 1–2 Cent), und die App speichert das Produkt dauerhaft unter
dieser Nummer – beim nächsten Scan ist es sofort da, für alle Benutzer und ohne KI. Danach geht es
weiter wie bei jedem Produkt (Menge wählen, eintragen). Das Foto selbst wird nicht gespeichert. Ist
eine abgelesene Zahl falsch, die Tabelle einfach noch einmal fotografieren – das ersetzt die Werte.

**Gemeinsam gegessen:** Beim Eintragen unter *Gemeinsam gegessen?* den anderen Benutzer wählen
und dessen Portion im Vergleich zur eigenen (½ bis 1½). Die KI schätzt einmal – die eigene Portion
auf dem Foto –, und der andere bekommt die Mahlzeit mit umgerechneten Werten und eigenem Foto ins
eigene Tagebuch. Dort lässt sie sich wie jede andere korrigieren oder löschen.

- **Beim Barcode** gibt es dieselbe Auswahl; dort trägt man die Menge des anderen in Gramm ein
  (vorgegeben ist dieselbe).
- **Nachträglich:** In den Details einer gespeicherten Mahlzeit auf *👥 Auch bei … eintragen*
  tippen, die Portion wählen und *Eintragen*. Danach steht dort „Auch bei … eingetragen“, und
  dieselbe Mahlzeit lässt sich nicht versehentlich ein zweites Mal teilen. Löscht der andere seine
  Kopie, geht es wieder.
- **Mitteilung:** Wer Mitteilungen eingeschaltet hat, bekommt eine, sobald der andere etwas für ihn
  mit eingetragen hat („🍽️ … hat etwas für dich eingetragen“). Antippen öffnet die Mahlzeit,
  dort lässt sich die Portion anpassen.

## Wochenbudget

Unter *Woche* steht unter den Wochenwerten das **Wochenbudget**: das Tagesziel × 7 und wie viel davon
schon gegessen ist. In der laufenden Woche steht darunter, wie viel für die restlichen Tage bleibt
(und im Schnitt pro Tag), bei vergangenen Wochen, ob die Woche darunter oder darüber lag. Wer unter
der Woche etwas weniger isst, hat am Wochenende mehr Spielraum – und umgekehrt. Die Tagesansicht
zeigt weiter nur das normale Tagesziel.

Tage ohne Einträge oder mit offensichtlich unvollständigen Einträgen zählen mit dem Tagesziel,
damit Vergessenes das Budget nicht aufbläht.

## Ziele

Unter Einstellungen → **„Ziele ausrechnen lassen“** schlägt die App Kalorienziele vor – zum Halten,
für +0,25 kg oder −0,25 / −0,5 / −0,75 kg pro Woche. Grundlage sind Körperdaten und die aktive Energie
der letzten 14 Tage aus Health (mit weniger als 3 Tagen Health-Daten wird ein leicht aktiver Alltag
angenommen). Ein Tipp auf „Übernehmen“ setzt das Ziel. Weniger als 1.500 kcal (Männer) bzw. 1.200 kcal
(Frauen) schlägt die App nicht vor.

Dort steht auch, was das jetzige Ziel bedeutet („etwa −0,3 kg pro Woche“), und ein Vorschlag fürs
**Eiweißziel**: 1,2 oder 1,6 g pro kg Körpergewicht (die DGE empfiehlt mindestens 0,8 g). Mit
Eiweißziel zeigt die Tagesansicht einen Balken „Noch 40 g Eiweiß“, und der Wochenbericht berücksichtigt es.

Die Vorschläge sind Schätzungen nach Formel. Nach 2–3 Wochen mit der Waage vergleichen und das Ziel bei
Bedarf um 100–200 kcal anpassen.

## Wochenbericht

Im Tab **Woche** gibt es die Zahlen der Woche (Durchschnitt, Verbrauch, Schritte, geschätzte und
gemessene Gewichtsveränderung) und den Bericht der KI: Note von 1 bis 10, was gut lief, wovon es
zu viel gab, was gefehlt hat und Vorsätze für die nächste Woche.

- Der Bericht für die Vorwoche entsteht **montags ab 6 Uhr automatisch**, wenn an mindestens
  3 Tagen etwas eingetragen ist. Ein Punkt am Tab „Woche“ zeigt einen neuen Bericht an.
- Mit „Bericht erstellen“ geht es jederzeit von Hand, auch als Zwischenstand für die laufende
  Woche. „Neu erstellen“ berücksichtigt nachgetragene Mahlzeiten.
- Es gilt dasselbe KI-Modell wie für die Fotos (Einstellungen → *KI-Schätzung*).
- Wer keine automatischen Berichte will: `KALORIEN_AUTO_REPORTS=0` in die `.env`.

## Monatsbericht

Unter **Verlauf → Monatsbericht** steht der Bericht, mit Pfeilen für die Monate davor. Die App
rechnet die Zahlen selbst aus und vergleicht sie mit dem Vormonat (grün = günstige Veränderung,
orange = ungünstige, ≈ = kaum verändert): Kalorien, Eiweiß, Ballaststoffe, Zucker, Schritte, aktive
Energie, Gewicht, Körperfett und Magermasse.

Die KI deutet die Zahlen der letzten drei Monate, die häufigsten Gerichte, die Mahlzeiten des
Monats und die Wochenberichte: Note von 1 bis 10, gute und ungünstige Entwicklungen mit ihren
Auswirkungen auf die Gesundheit (nach den Empfehlungen von DGE und WHO, ohne Diagnosen), ein
Abschnitt zu Gewicht und Körper, wie es mit den Vorsätzen vom letzten Monat lief, und 2–3 neue
Vorsätze.

- Der Bericht für den Vormonat entsteht **am 1. ab 6 Uhr automatisch**, wenn an mindestens
  7 Tagen etwas eingetragen ist. Ein Punkt an „Verlauf“ und „Monatsbericht“ zeigt einen neuen
  Bericht an.
- Von Hand geht es jederzeit, auch als Zwischenstand für den laufenden Monat.
- Echte Vergleiche gibt es erst ab dem zweiten vollständig erfassten Monat; vorher beschreibt der
  Bericht den aktuellen Stand.
- `KALORIEN_AUTO_REPORTS=0` schaltet auch die automatischen Monatsberichte ab.

### Mitteilung aufs Handy

Ist ein automatischer Bericht fertig, kommt eine Mitteilung wie bei jeder App
(„📊 Dein Wochenbericht ist da – 7/10: …“ bzw. „🗓️ Dein Monatsbericht für November ist da“);
Antippen öffnet den Bericht. Dazu kommen Etappen zum [Zielgewicht](#verbrauch-aktivität-und-gewicht). Wer die Datensicherung verwaltet (der zuerst angelegte Benutzer),
bekommt außerdem eine Warnung, falls die nächtliche Sicherung fehlschlägt – siehe
[Datensicherung](#datensicherung).

1. **iPhone:** Die App muss auf dem Home-Bildschirm liegen und **von dort** geöffnet werden
   (Safari → Teilen → „Zum Home-Bildschirm“). Im normalen Safari-Tab erlaubt Apple keine
   Mitteilungen. Nötig ist iOS 16.4 oder neuer.
2. Einstellungen → *Mitteilungen* → **Mitteilungen auf diesem Gerät erlauben** und bei der
   Nachfrage „Erlauben“ tippen.
3. **Testmitteilung senden** – kommt sie an, ist alles eingerichtet.

- Jedes Handy wird einzeln eingeschaltet; jeder bekommt nur seinen eigenen Bericht.
- Die Mitteilung läuft über den Mitteilungsdienst von Apple (bzw. Google/Mozilla), verschlüsselt –
  der Dienst kann den Inhalt nicht lesen. Wer trotzdem keine Note darin will: Haken bei
  *Note und Überschrift in der Mitteilung zeigen* entfernen, dann steht dort nur „Tippen zum Ansehen“.
- Zum Empfangen braucht das Handy kein Tailscale, zum Öffnen der App schon. Am Router muss nichts
  eingestellt werden: Der Pi schickt die Mitteilung nur nach außen.
- Kommt nichts mehr an (z. B. nachdem das App-Symbol gelöscht und neu angelegt wurde): in den
  Einstellungen *Auf diesem Gerät ausschalten* und wieder erlauben. Dasselbe nach einer
  Wiederherstellung auf einem neuen Pi, denn der Pi-Schlüssel (`data/vapid_private.pem`) ist dann neu.

## Einstellungen

Die Datei `~/kalorien/.env` auf dem Pi (nach Änderungen: `sudo systemctl restart kalorien`):

| Einstellung | Bedeutung |
|---|---|
| `ANTHROPIC_API_KEY` | API-Schlüssel aus der Anthropic Console |
| `KALORIEN_MODEL` | Start-Modell: `claude-opus-5-5` (Standard), `claude-sonnet-5-5` oder `claude-haiku-5-5` |
| `KALORIEN_EFFORT` | Start-Gründlichkeit: `low`, `medium` (Standard), `high` |
| `KALORIEN_HTTPS_ONLY` | `1`, wenn die App nur über HTTPS (z. B. Tailscale) aufgerufen wird |
| `KALORIEN_AUTO_REPORTS` | `0` = Wochen- und Monatsberichte nur auf Knopfdruck (Standard `1`: montags bzw. am 1. automatisch) |
| `KALORIEN_BACKUP_DIR` | Ordner für die nächtliche Sicherung, z. B. auf einem USB-Stick (Standard: `data/backups`) |
| `KALORIEN_BACKUP_KEEP` | Wie viele Tagesstände der Datenbank bleiben (Standard `14`) |
| `KALORIEN_AUTO_BACKUP` | `0` = keine nächtliche Sicherung |
| `KALORIEN_PUSH_CONTACT` | Absender-Angabe für Mitteilungen (`mailto:…` oder `https://…`); leer = die https-Adresse der App |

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

Alle Daten liegen in `~/kalorien/data/`: die Datenbank `kalorien.db` und der Ordner `images/`
mit den Fotos. Die App sichert sie **jede Nacht ab 3 Uhr** von selbst:

- Datenbank: eine Kopie pro Tag (`kalorien-JJJJ-MM-TT.db`), die neuesten 14 bleiben
- Fotos: werden in den Unterordner `images/` kopiert und dort nicht gelöscht

Den Stand siehst du in der App unter Einstellungen → *Datensicherung* (nur beim zuerst
angelegten Benutzer). Dort gibt es auch **„Jetzt sichern“** und **„Sicherung herunterladen“**:
eine ZIP-Datei mit allen Einträgen und Fotos aller Benutzer.

**Wichtig:** Ohne weitere Einstellung landet die Sicherung in `~/kalorien/data/backups` – also
auf derselben SD-Karte. Das schützt vor versehentlichem Löschen, aber nicht vor einer kaputten
Karte. Dafür gibt es zwei Wege:

**A) Ab und zu die ZIP-Datei herunterladen** – z. B. einmal im Monat auf dem iPhone in „Dateien“
(iCloud Drive) oder auf dem PC speichern. Kein Aufwand am Pi.

**B) Automatisch auf einen USB-Stick sichern.** Stick einstecken, dann auf dem Pi:

```bash
lsblk -f                                   # Stick finden, z. B. sda1 mit UUID 1234-ABCD
sudo mkdir -p /mnt/sicherung
echo 'UUID=1234-ABCD /mnt/sicherung auto defaults,nofail,uid=aaron_elgin,gid=aaron_elgin 0 0' | sudo tee -a /etc/fstab
sudo mount -a
mkdir -p /mnt/sicherung/kalorien
echo 'KALORIEN_BACKUP_DIR=/mnt/sicherung/kalorien' >> ~/kalorien/.env
sudo systemctl restart kalorien
cd ~/kalorien && .venv/bin/python manage.py backup   # gleich einmal testen
```

UUID und Benutzername (`aaron_elgin`) durch deine ersetzen. `nofail` sorgt dafür, dass der Pi
auch ohne Stick startet. Fehlt der Ordner auf dem Stick (Stick nicht eingesteckt), sichert die App
**nicht** heimlich auf die SD-Karte, sondern zeigt in den Einstellungen eine Warnung.

**Wenn die Sicherung fehlschlägt** (Stick fehlt, Speicher voll, …), versucht die App es stündlich
erneut und schickt dem zuerst angelegten Benutzer eine Mitteilung „⚠️ Datensicherung
fehlgeschlagen“ – höchstens eine pro Tag. Dafür müssen auf seinem Handy Mitteilungen eingeschaltet
sein (siehe [Mitteilung aufs Handy](#mitteilung-aufs-handy)). Antippen öffnet die Einstellungen
mit dem Sicherungsstand.

**Wiederherstellen** (aus einer Sicherung oder der entpackten ZIP-Datei):

```bash
sudo systemctl stop kalorien
cp /mnt/sicherung/kalorien/kalorien-2026-12-16.db ~/kalorien/data/kalorien.db
rm -f ~/kalorien/data/kalorien.db-wal ~/kalorien/data/kalorien.db-shm
cp -n /mnt/sicherung/kalorien/images/* ~/kalorien/data/images/
sudo systemctl start kalorien
```

## Datenschutz

- Fotos werden auf dem Pi verkleinert und ohne Metadaten (z. B. GPS-Position) gespeichert.
- Zur Schätzung wird das Foto mit der Beschreibung an die Anthropic-API geschickt.
  Gespeichert wird alles nur auf deinem Pi.
- Beim Barcode wird nur die Nummer an Open Food Facts geschickt, nicht das Foto.
- Bei den Favoriten geht nur der Zutaten-Text an die Anthropic-API, und nur, wenn
  du *Nährwerte von der KI holen* antippst oder eine Mahlzeit *Als Favorit speichern* lässt.
- „Gemeinsam gegessen“ legt einen Eintrag im Tagebuch des anderen Benutzers an. Sonst sieht
  jeder nur seine eigenen Einträge; die App zeigt die Namen der anderen Benutzer für die Auswahl.
- Passwörter werden nur als sicherer Hash (scrypt) gespeichert. Nach 5 falschen
  Anmeldeversuchen wird für 15 Minuten gesperrt.

## Fehlersuche

| Problem | Lösung |
|---|---|
| Seite lädt nicht | `systemctl status kalorien` – läuft der Dienst? Gleiches WLAN wie der Pi? |
| Schätzung schlägt fehl | Die Fehlermeldung in der App lesen; Logs: `journalctl -u kalorien -n 50` |
| „API-Schlüssel ungültig“ / „Kein Guthaben“ | Schlüssel in `.env` bzw. Guthaben in der Anthropic Console prüfen |
| Login klappt nicht trotz richtigem Passwort | `KALORIEN_HTTPS_ONLY=1` gesetzt, aber über `http://` geöffnet? Auf `0` setzen. |
| Kurzbefehl: „Schlüssel ungültig“ | In der App einen neuen Schlüssel erstellen und im Kurzbefehl ersetzen |
| Kurzbefehl: „Keine verwertbaren Werte“ | Im JSON-Teil die Felder als **Zahl** anlegen und die Statistik-Ergebnisse einsetzen; heute schon Daten in Health? |
| Kurzbefehl: Server nicht erreichbar | Tailscale auf dem iPhone verbinden; Adresse mit `https://…ts.net` prüfen |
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
app/ai.py        Kalorienschätzung, Zutaten-Nährwerte, Wochen- und Monatsbericht mit Claude (Prompts + strukturierte Antworten)
app/recipes.py   Favoriten (eigene Gerichte): Zutaten prüfen, Mengen und Nährwerte ausrechnen
app/products.py  Barcode lesen, Nährwerte bei Open Food Facts nachschlagen
app/push.py      Mitteilungen aufs Handy (Web Push)
app/energy.py    Verbrauch, Kalorienbilanz und geschätzte Gewichtsveränderung
app/health.py    Aktivitätsdaten speichern, Daten vom Health-Kurzbefehl einlesen
app/reports.py   Wochenberichte erstellen (auch automatisch montags)
app/monthly.py   Monatsberichte: Monatszahlen vergleichen, Bericht erstellen (auch automatisch am 1.)
app/backup.py    Nächtliche Datensicherung, Warnung bei Fehlern und ZIP-Download
app/images.py    Fotos drehen, verkleinern, Metadaten entfernen
app/db.py        SQLite-Datenbank
app/auth.py      Passwort-Hashing, Schutz vor Passwort-Raten
static/          Oberfläche (HTML/CSS/JavaScript, ohne Build-Schritt)
manage.py        Benutzerverwaltung auf der Kommandozeile
deploy/          Installations- und Update-Skript für den Raspberry Pi
```
