<p align="center">
  <img src="assets/png/astra-banner-violett.png" alt="A.S.T.R.A Banner" width="100%">
</p>

<h1 align="center">A.S.T.R.A</h1>
<p align="center"><b>Advanced System for Tactical Reasoning &amp; Assistance</b><br>
Dein persönlicher KI-Assistent im Stil eines Film-Supercomputers – mit <b>Google Gemini</b> als Gehirn (Claude optional).</p>

---

## Inhalt

1. [Was ist ASTRA?](#was-ist-astra)
2. [Vorschau](#vorschau)
3. [Farbvarianten – such dir eine aus](#farbvarianten--such-dir-eine-aus)
4. [Schnellstart](#schnellstart)
5. [Zugang zu Gemini einrichten](#zugang-zu-gemini-einrichten)
6. [Die Modi](#die-modi)
7. [Was ASTRA kann (Werkzeuge)](#was-astra-kann-werkzeuge)
8. [Konfiguration](#konfiguration)
9. [Sicherheit](#sicherheit)
10. [Projektstruktur](#projektstruktur)
11. [Grafiken neu erzeugen / eigene Farbe](#grafiken-neu-erzeugen--eigene-farbe)
12. [Kosten](#kosten)
13. [Fehlerbehebung](#fehlerbehebung)
14. [Ideen für später](#ideen-für-später)

Weitere Dokumente: [Architektur](docs/ARCHITEKTUR.md) · [ASTRA erweitern](docs/ERWEITERN.md)

---

## Was ist ASTRA?

ASTRA ist ein Sprach- und Text-Assistent, der **auf deinem eigenen Computer** läuft. Die
Intelligenz kommt von **Google Gemini** – alles andere (Mikrofon, Lautsprecher, Programme
starten, Dateien, Timer, Gedächtnis) passiert lokal bei dir.

| Funktion | Beschreibung |
|---|---|
| 🧠 **Gemini als Gehirn** | Standardmäßig *Gemini Flash* (schnell, günstig). Claude ist eingebaut, aber auskommentiert – siehe [docs/ANBIETER.md](docs/ANBIETER.md) |
| 🎙 **Sprachsteuerung** | Aktivierungswort „Hey Astra …“, Spracherkennung und natürliche Stimme |
| 🖥 **Web-HUD** | Futuristische Oberfläche im Browser mit animiertem Kern, 7 Farbthemen |
| 🛠 **Werkzeuge** | Uhrzeit, Wetter, Systemstatus, Programme/Webseiten öffnen, Dateien, Terminal, Timer, Erinnerungen |
| 🌐 **Websuche** | Aktuelle Infos über die Google-Suche |
| 💾 **Langzeitgedächtnis** | ASTRA merkt sich Vorlieben, Namen, Termine – auch nach einem Neustart |
| 🔒 **Rückfrage bei heiklen Aktionen** | Terminal-Befehle und Datei-Schreiben nur nach deiner Bestätigung |

---

## Vorschau

<p align="center">
  <img src="docs/screenshots/hud-start.png" alt="Web-HUD in Violett" width="49%">
  <img src="docs/screenshots/hud-recherche.png" alt="Recherche-Dashboard in Violett (Beispieldaten)" width="49%">
</p>

Der HUD-Kern in der Mitte – leuchtender Ring, weißer Pinsel-Schriftzug, drehende Skalen –
zeigt, was ASTRA gerade tut: **langsam drehend** (bereit), **Wellen** (hört zu),
**schnell drehende Ringe** (denkt nach), **pulsierender Ring** (spricht).

---

## Farbvarianten – such dir eine aus

<p align="center"><img src="assets/vorschau/farbuebersicht.png" alt="Alle Farbvarianten" width="100%"></p>

Jede Grafik gibt es in **7 Farben** – als **SVG** (beliebig skalierbar) und **PNG**:

| Farbe | Logo | App-Icon | Wallpaper (1920×1080) |
|---|---|---|---|
| **cyan** | <img src="assets/png/astra-logo-cyan-512.png" width="80"> | <img src="assets/png/astra-icon-cyan-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-cyan-1920x1080.png) |
| **gold** | <img src="assets/png/astra-logo-gold-512.png" width="80"> | <img src="assets/png/astra-icon-gold-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-gold-1920x1080.png) |
| **violett** (Standard) | <img src="assets/png/astra-logo-violett-512.png" width="80"> | <img src="assets/png/astra-icon-violett-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-violett-1920x1080.png) |
| **rot** | <img src="assets/png/astra-logo-rot-512.png" width="80"> | <img src="assets/png/astra-icon-rot-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-rot-1920x1080.png) |
| **smaragd** | <img src="assets/png/astra-logo-smaragd-512.png" width="80"> | <img src="assets/png/astra-icon-smaragd-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-smaragd-1920x1080.png) |
| **eis** (Silber) | <img src="assets/png/astra-logo-eis-512.png" width="80"> | <img src="assets/png/astra-icon-eis-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-eis-1920x1080.png) |
| **magenta** | <img src="assets/png/astra-logo-magenta-512.png" width="80"> | <img src="assets/png/astra-icon-magenta-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-magenta-1920x1080.png) |

**Welche Dateien gibt es?**

| Ordner | Inhalt |
|---|---|
| `assets/logo/` | Emblem ohne Hintergrund (SVG) |
| `assets/icon/` | App-Icon mit abgerundetem Hintergrund (SVG) – z. B. für eine Desktop-Verknüpfung |
| `assets/hud/` | **Animierter** HUD-Kern (SVG, im Browser öffnen – er dreht sich!) |
| `assets/banner/` | Banner mit Schriftzug, 1600×420 (SVG) |
| `assets/wallpaper/` | Desktop-Hintergrund 1920×1080 (SVG) |
| `assets/png/` | Alles oben als fertige PNG-Bilder |
| `assets/vorschau/` | Farbübersicht (PNG + HTML) |
| `assets/fonts/` | Die verwendeten Schriften (frei nutzbar, siehe `LIZENZEN.md`) |

**Schlafmodus:** Wartet ASTRA auf das Aktivierungswort oder passiert eine Weile nichts
(`web.schlaf_nach_sekunden`, Standard 120), spaltet sich der Kern in einzelne Ringe auf, die
schräg im Raum entlang einer Lichtachse schweben. Beim Aufwecken (Aktivierungswort, Klick,
Tippen) fliegen die Ringe wieder zusammen und der Schriftzug blitzt auf.
„Geh schlafen“, „Gute Nacht“ oder „Schlafmodus“ schickt ASTRA sofort schlafen – das
erledigt das HUD selbst, ohne Gemini, und wartet deshalb auf keine andere Antwort.

**Minimal-Ansicht (Standard):** Beim Öffnen ist nur der ASTRA-Kern zu sehen. Was du sagst und
was ASTRA antwortet, erscheint kurz als Untertitel darunter. ASTRA hört gleich auf
„Hey Astra“ (`web.aktivierungswort_beim_start`) und schläft wieder ein, wenn nichts passiert.

| Was | Wie |
|---|---|
| Alles einblenden | „Hey Astra, zeig das HUD“ · Taste **H** · **Enter** (Cursor springt ins Eingabefeld) · Doppelklick auf den Hintergrund |
| Wieder nur den Kern | „Hey Astra, versteck das HUD“ · Taste **H** · Knopf **Minimal** oben |

Die Befehle wirken nur als ganzer Satz – „Zeig mir alles über Tesla“ geht ganz normal an ASTRA.
Wer lieber die volle Ansicht beim Start möchte: `web.ansicht: "voll"` in `config.yaml`.

**Bestätigen per Sprache:** Bei heiklen Aktionen erscheint kein Fenster. ASTRA fragt laut
(„Im Brain speichern: ‚Solar‘. Soll ich das machen?“), du antwortest einfach **„ja“** oder
**„nein“**, ohne Aktivierungswort. Tippen geht auch. Ein Nein gewinnt immer, Unklares fragt
ASTRA nach, nichts gilt als Ja. Was ASTRA während ihrer eigenen Frage hört, zählt nicht.
Ohne Antwort ist es nach 2 Minuten abgelehnt. Ist das Mikrofon stumm oder nicht verfügbar,
kommt ersatzweise das Fenster. Immer Fenster: `web.bestaetigung: "fenster"`.

**Farbe des HUD wechseln:** in `config.yaml` bei `web.theme` eintragen (Standard: `violett`)
und die Seite neu laden.

---

## Schnellstart

### 1. Voraussetzungen
- **Python 3.10 oder neuer** → <https://www.python.org/downloads/>
  (Windows: beim Installieren „Add Python to PATH“ anhaken!)
- Ein **Google-Konto** für den Gemini-API-Schlüssel (siehe nächster Abschnitt)
- Für Sprache im Browser: **Chrome** oder **Edge**

### 2. Projekt holen
```bash
git clone https://github.com/darkwixxard/a.s.t.r.a.git
cd a.s.t.r.a
```

### 3. Starten
**Windows:** Doppelklick auf `start.bat`
**macOS / Linux:**
```bash
./start.sh
```
Beim ersten Start wird automatisch alles installiert. Danach öffnet sich das HUD unter
<http://127.0.0.1:8765>.

<details>
<summary><b>Manuelle Installation (ohne Startskript)</b></summary>

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
python -m astra --web
```
</details>

---

## Zugang zu Gemini einrichten

1. Auf <https://aistudio.google.com/apikey> mit deinem Google-Konto anmelden.
2. **„API-Schlüssel erstellen“** klicken und den Schlüssel kopieren.
3. Die Datei `.env.example` kopieren und in `.env` umbenennen.
4. Den Schlüssel eintragen: `GEMINI_API_KEY=dein-schlüssel`

Die `.env` steht in `.gitignore` und wird **nie** mit hochgeladen. Gib deinen Schlüssel niemals weiter.

Welche Modelle dein Schlüssel nutzen kann, zeigt `python -m astra --models`.

> Lieber wieder Claude? Der komplette Claude-Code ist noch da, nur auskommentiert.
> Anleitung zum Wechseln: [docs/ANBIETER.md](docs/ANBIETER.md)

---

## Die Modi

| Befehl | Modus | Beschreibung |
|---|---|---|
| `python -m astra --tray` | **Desktop-App** | HUD als eigenes Fenster + Tray-Icon, läuft im Hintergrund weiter (Autostart möglich). Auch per Doppelklick auf `ASTRA.pyw`. → [docs/DESKTOP.md](docs/DESKTOP.md) |
| `python -m astra --web` | **Web-HUD** | Oberfläche im Browser. Spracherkennung mit Whisper auf deinem Rechner (`voice.web_stt`). |
| `python -m astra --voice` | **Sprachmodus** | Reine Sprachsteuerung im Terminal (wie ein Smart-Speaker). |
| `python -m astra` | **Text-Chat** | Klassischer Chat im Terminal. |
| `python -m astra --models` | **Modelle** | Zeigt alle Gemini-Modelle, die du nutzen kannst. |
| `python -m astra --spotify-login` | **Spotify** | Einmalig mit Spotify verbinden (Musik suchen & abspielen). → [docs/SPOTIFY.md](docs/SPOTIFY.md) |

Mit Startskript: `start.bat` / `./start.sh` (Web), `… voice`, `… text`.

### Web-HUD bedienen
- **Schreiben**: unten ins Feld tippen, Enter.
- **Sprechen**: auf den Kern oder das Mikrofon klicken, oder **Leertaste** drücken.
- **Aktivierungswort**: Schalter „Aktivierungswort“ an → ASTRA hört dauerhaft zu und reagiert
  auf „**Hey Astra**, …“. Nach einer Antwort kannst du ~8 Sekunden ohne Aktivierungswort weiterreden.
- **Ins Wort fallen**: Redest du los, während ASTRA spricht, verstummt sie sofort und hört zu –
  ohne Aktivierungswort. Ein neuer Satz bricht die alte Antwort ab, „Stopp“, „Sei still“ oder
  „Danke, das reicht“ lässt sie einfach schweigen. War es nur Husten oder ein Geräusch, spricht sie
  an derselben Stelle weiter. Bei einer Rückfrage („Soll ich das machen?“) zählt mittendrin nur ein
  **Nein**; ein **Ja** gilt erst nach der ganzen Frage. Beim Dolmetschen ist es aus.
  Schalter unter „Optionen“; läuft oft der Fernseher: `voice.ins_wort_fallen: "astra"`.
- **Vorlesen** an/aus, **Neues Gespräch**. Das Farbthema stellst du in `config.yaml` ein.

### Sprachmodus (Terminal)
```bash
pip install -r requirements-voice.txt
python -m astra --voice
```
Dann einfach: *„Astra, wie wird das Wetter morgen?“*
Zum Beenden des Gesprächs: *„Stopp“*. Programm beenden: `Strg+C`.

> Linux braucht vorher `sudo apt install portaudio19-dev python3-dev` (für das Mikrofon).
> macOS: `brew install portaudio`.

### Text-Chat-Befehle
`/neu` neues Gespräch · `/gedaechtnis` gespeicherte Fakten anzeigen · `/hilfe` · `/ende`

### Beispiele, was du sagen kannst
- „Wie spät ist es und welche Kalenderwoche haben wir?“
- „Wie geht es meinem Computer?“ → CPU, RAM, Akku, Speicher
- „Wird es morgen in Hamburg regnen?“
- „Öffne YouTube“ / „Starte Spotify“
- „Mach das Licht blau“ / „Licht auf 30 Prozent“ / „Mach die Lichtleiste wie ein Kaminfeuer“ → WLED
- „Stell einen Timer auf 10 Minuten für die Pizza“
- „Erinner mich werktags um 9 Uhr an das Stand-up“
- „Merk dir, dass meine Schwester am 3. März Geburtstag hat“
- „Was weißt du über mich?“
- „Was sind die neuesten Nachrichten zu SpaceX?“ → Websuche
- „Such mir Restaurants in der Nähe“ → 3D-Karte, dann „Zeig mir Nummer 3“ und „Zeig mir eine Route dorthin“
- „Öffne mir den Kölner Dom auf der Karte“ / „Zeig mir Kemnath auf der Karte“ → einzelner Ort, Adresse oder Sehenswürdigkeit auf der 3D-Karte
- „Zeig mir das Sonnensystem“ / „Zeig mir den Saturn als Hologramm“ → drehbares 3D-Hologramm im HUD
- „Zeige mir Sehenswürdigkeiten in der Umgebung“ → Burgen, Museen, Aussichtspunkte … rund um den Ort auf der Karte
- „Schreib mir eine Einkaufsliste in die Datei einkauf.txt“ → mit Rückfrage
- „Wie viel Speicher belegt mein Download-Ordner?“ → Terminal, mit Rückfrage

---

## Was ASTRA kann (Werkzeuge)

Gemini entscheidet selbst, wann ein Werkzeug hilft. Alle Werkzeuge stehen in
[`astra/tools/builtin.py`](astra/tools/builtin.py).

| Werkzeug | Was es tut | Rückfrage? |
|---|---|---|
| `get_datetime` | Datum, Uhrzeit, Wochentag, Kalenderwoche | – |
| `system_status` | Betriebssystem, CPU, RAM, Speicher, Akku | – |
| `get_weather` | Wetter + Vorhersage (open-meteo.com, ohne Schlüssel) | – |
| `open_url` | Webseite im Browser öffnen | – |
| `open_application` | Programm starten | – |
| `list_directory` | Ordnerinhalt anzeigen | – |
| `read_text_file` | Textdatei lesen | – |
| `write_text_file` | Textdatei schreiben/anhängen | ✅ |
| `run_shell_command` | Terminal-Befehl ausführen | ✅ |
| `set_timer` / `cancel_timer` | Timer (überleben einen Neustart) | – |
| `remind_at` / `list_reminders` / `cancel_reminder` | Erinnerungen zu festen Zeiten, auch wiederkehrend | – |
| `fetch_url` | Webseite vollständig als Text lesen | – |
| `todo_list` / `todo_add` / `todo_done` / `todo_update` / `todo_delete` | ToDo-Liste (siehe unten) | – |
| `remember` / `recall` / `forget` | Langzeitgedächtnis | – |
| `web_search` | Websuche über Google | – |
| `start_research` / `stop_research` | Recherche-Agent mit Live-Dashboard im HUD (siehe unten) | – |
| `find_places` / `find_trails` / `show_on_map` / `show_place` / `place_route` / `close_map` | Restaurants & Co., Wanderwege oder einen bestimmten Ort auf einer 3D-Karte finden, zeigen, Route mit Dauer → [docs/ORTE.md](docs/ORTE.md) | – |
| `show_hologram` / `close_hologram` | Drehbares 3D-Hologramm im HUD: Sonnensystem, Planeten, Sonne, Mond, DNA, Atom (siehe unten) | – |
| `desk_sensor` | Schreibtischsensor (ESP32 + BME280): messen, starten, stoppen, Status | – |
| `wled_control` / `wled_status` | Lichtleiste mit WLED: an/aus, Helligkeit, Farbe, Effekt, Preset → [docs/WLED.md](docs/WLED.md) | – |

### ToDo-Liste

*„Erstelle mir eine ToDo-Liste von den Sachen, die ich noch machen soll oder möchte“* – ASTRA
sammelt, was du im Gespräch gesagt hast, was im Gedächtnis und in den Erinnerungen steht (und in den
Nextcloud-Aufgaben, falls eingerichtet), und sortiert es nach **Muss ich** und **Möchte ich**.

| Was | Wie |
|---|---|
| Dazuschreiben | „Setz Milch kaufen auf die Liste“ · „Ich muss bis Freitag die Steuer machen“ · Feld im Fenster |
| Abhaken | „Die Steuer ist erledigt“ · Häkchen im Fenster |
| Ändern / streichen | „Verschieb die Steuer auf Montag“ · „Streich Milch von der Liste“ · ✕ |
| Zeigen / schließen | „Zeig meine ToDo-Liste“ · „Schließ die ToDo-Liste“ (ohne KI) · Knopf **ToDo** oben |

Die Liste liegt nur auf deinem Rechner (`data/astra.db`) und bleibt nach einem Neustart erhalten. Beim
Sprechen darüber sieht das KI-Modell die Punkte. Ein Datum erinnert dich nicht von selbst – sag dafür
„erinner mich daran“.

### Schreibtischsensor (ESP32 + BME280)

Die Firmware und die Bauanleitung liegen in [`firmware/schreibtisch_sensor`](firmware/schreibtisch_sensor/README.md).
So verbindest du den Sensor mit ASTRA:

1. In der `.env` eintragen: `ESP32_TOKEN=…`. Es muss dasselbe Token sein wie `API_TOKEN` in `secrets.h`.
2. In `config.yaml` bei `schreibtisch.url` die Adresse prüfen. Standard ist `http://schreibtisch.local`,
   alternativ die IP-Adresse des ESP32.
3. ASTRA neu starten und fragen:
   - *„Astra, wie warm ist es an meinem Schreibtisch?“*
   - *„Astra, ist die Luft zu trocken?“*
   - *„Astra, mach den Schreibtischsensor an“* (startet das regelmäßige Messen)
   - *„Astra, schalte den Sensor aus“*

Hast du keinen Sensor, stell `schreibtisch.aktiv: false` ein.

### Recherche-Agent mit Dashboard

Sag zum Beispiel *„Astra, recherchiere den aktuellen Stand von VR-Brillen“*. Dann passiert
Folgendes:

1. In der Mitte erscheint die Karte **RECHERCHE // AKTIV** mit Titel, Fortschrittsbalken,
   Blöcken, Quellen und Laufzeit. Der Kern wandert dabei in die rechte untere Ecke.
2. Im Hintergrund zerlegt Gemini das Thema in Unterfragen und durchsucht für jede das Web.
3. Das Dashboard füllt sich Block für Block mit **Textkarten**, großen **Kennzahlen**,
   **Balkendiagrammen**, **Fotos** (Wikimedia Commons) und optional **YouTube-Videos**.
4. Zum Schluss liest ASTRA ein kurzes **Fazit** vor.

Die Werkzeugleiste oben rechts:

| Knopf | Was er tut |
|---|---|
| **Verlauf** | Frühere Recherchen wieder öffnen (gespeichert in `data/research/`) |
| **Aufräumen** | Kacheln nach Art sortieren: Videos, Bilder, Kennzahlen, Diagramme, Text |
| **Freie Sicht** | Dashboard aus- und einblenden, der Kern kehrt in die Mitte zurück |

**Anordnung der Karten:** Standardmäßig ein **Mosaik** (`web.dashboard_layout: "mosaik"`):
viele verschieden große Kacheln bündig aneinander wie auf einem Kontrollraum-Bildschirm – jede
Reihe füllt die ganze Breite, Videos und Bilder groß, Kennzahlen klein. `"frei"` = leicht
versetzte Karten, `"raster"` = alle gleich groß in Reihen.

**Karte vergrößern:** Klick auf eine Karte zeigt sie groß in der Mitte – mit ganzem Text bzw.
großem Diagramm. Schließen mit Klick daneben, ✕ oder Escape.

**Erst die Antwort, dann das Dashboard:** Startet ASTRA eine Recherche, sagt sie zuerst, dass sie
loslegt – erst danach öffnet sich das Dashboard (höchstens 20 Sekunden Wartezeit).

**Per Sprache schließen:** „Astra, schließ die Recherche“ (auch „Recherche zu“, „mach die
Recherche zu“, „weg mit der Recherche“) – Dashboard und Statusleiste verschwinden, ASTRA ist
wieder allein in der Mitte. Solange die Recherche offen ist, geht „Schließe die Recherche“ auch
ohne „Astra“ davor. Mit „zeig die Recherche wieder“ holst du sie zurück; ältere
findest du unter **Verlauf**. Läuft eine Recherche noch, arbeitet sie im Hintergrund weiter
und ASTRA liest das Fazit trotzdem vor.

Unten links zeigt die Sprachleiste den Mikrofonpegel (LVL/PK in dB), eine **Mute**-Taste und
live, was erkannt wurde.

**Videos:** Dafür brauchst du einen kostenlosen Schlüssel für die *YouTube Data API v3*. Trag
ihn als `YOUTUBE_API_KEY` in die `.env` ein. Ohne Schlüssel gibt es nur Bilder.
**Einstellungen** (Anzahl der Unterfragen, Bilder, Videos, parallele Suchen) findest du in
`config.yaml` unter `research`. Standard ist der **Spar-Modus** (`modus: "spar"`): eine einzige
Gemini-Anfrage pro Recherche, das schont das Gratis-Limit. Mit `modus: "gruendlich"` bekommt jedes
Unterthema eine eigene Suche (ausführlicher, braucht aber mehr Anfragen).
Eine Recherche-Anfrage darf `research.timeout_sekunden` lang dauern (Standard 600 = 10 Minuten) –
mit Google-Suche und vielen Karten braucht Gemini oft 1–4 Minuten, mehr als bei einer Chat-Antwort.
Klappt ein Modell nicht – egal warum –, nimmt die Recherche automatisch das nächste
(`research.modelle`, danach `gemini.model` und `gemini.reserve_modelle`). Geht die Google-Suche
bei keinem Modell, recherchiert ASTRA notfalls ohne Websuche (`research.ohne_websuche_notfalls`).

**Erst das Brain, dann das Web:** Ist ASTRA BRAIN eingerichtet, sucht jede Recherche zuerst dort.
Die Treffer erscheinen sofort als Karten („BRAIN · …“). Danach ergänzt die Websuche, was fehlt oder
neuer ist – sie bekommt mit, was schon im Brain steht, wiederholt es nicht und weist auf Widersprüche
hin. Klappt die Websuche nicht, bleiben die Brain-Karten stehen. Einstellungen: `research.brain_zuerst`,
`research.brain_treffer` (Standard 6).

**Gratis-Limit voll?** Unter `gemini.reserve_modelle` stehen Reservemodelle. Ist das Tageslimit
eines Modells aufgebraucht, wechselt ASTRA automatisch zum nächsten – jedes Modell hat ein eigenes Limit.

**ASTRA BRAIN (Wissensnetz):** Läuft dein Brain (Repo *A.S.T.R.A-Brain*), kann ASTRA darin
suchen, Einträge mit Verknüpfungen lesen und auf Wunsch Neues ablegen („merk dir das im Brain“).
Einrichtung in drei Schritten → [docs/BRAIN.md](docs/BRAIN.md)

### Was ist schiefgegangen? – die Logdateien

ASTRA schreibt **pro Tag eine eigene Logdatei**, z. B. **`data/logs/astra-2026-12-29.log`**. Darin
steht alles Wichtige mit Uhrzeit: jeden Start (Trennlinie
`=====`), deine Fragen, Antwortzeiten, Modellwechsel, Recherchen mit Ergebnis, Fehler mit allen
Details – auch alles, was im schwarzen Konsolenfenster steht, und Fehler aus dem HUD im Browser
(z. B. „Verbindung zum Server getrennt“). Schlüssel und Passwörter werden dabei unkenntlich gemacht.

- **Öffnen:** Doppelklick auf **`log-ordner-oeffnen.bat`** im ASTRA-Ordner – öffnet den Ordner und
  die Datei von heute im Editor. Das Neueste steht ganz unten.
- Läuft ASTRA über Mitternacht, geht es automatisch in der Datei des neuen Tages weiter.
- Tages-Logs werden 30 Tage aufgehoben, ältere gelöscht (`logging.tage` in `config.yaml`).
- Zum Zeigen eines Problems: die Zeilen rund um die Uhrzeit des Fehlers kopieren.

### Tages-Briefing

„Astra, gib mir ein Briefing“, „Was steht heute an?“ oder „Wie sieht mein Tag aus?“ –
ASTRA zeigt im Dashboard Wetter (mit Temperaturen der nächsten Tage), heutige Termine,
fällige und überfällige Aufgaben, Erinnerungen für heute, ungelesene Mails und die
wichtigsten Schlagzeilen (RSS, Standard tagesschau.de) und liest eine kurze
Zusammenfassung vor. Das läuft **ohne Gemini**, ist also sofort da und kostet nichts.
Was nicht eingerichtet ist (z. B. kein Postfach), fällt einfach weg. Einstellungen unter
`briefing:` in `config.yaml` (z. B. nur bestimmte Teile mit `inhalte: [wetter, termine]`).

### Übersetzer und Dolmetscher

*„Astra, übersetze Wo ist der Bahnhof ins Spanische.“* oder *„Was heißt danke auf Italienisch?“* –
ASTRA zeigt Original und Übersetzung groß an (zum Hinhalten) und spricht sie mit einer Stimme der
Zielsprache. Mit **Nochmal** und **Langsamer** hörst du sie erneut.

*„Astra, dolmetsche ab jetzt auf Spanisch.“* – Ab dann wird **jeder** Satz übersetzt, ohne
Aktivierungswort, bis du *„Dolmetscher aus“* sagst. Nach 10 Minuten Pause geht er von selbst aus
(`uebersetzer.aus_nach_minuten`). Im HUD muss dafür das Aktivierungswort eingeschaltet sein, sonst
klickst du wie gewohnt vor jedem Satz aufs Mikrofon.

<p align="center"><img src="docs/screenshots/dolmetscher.jpg" alt="Dolmetscher mit Original und spanischer Übersetzung" width="70%"></p>

- **Sprachen:** 37, von Albanisch bis Vietnamesisch. Andere beantwortet weiter das Modell im Chat.
- **Stimmen im HUD** kommen vom Browser; Edge hat am meisten. Mit `voice.web_tts: "server"` spricht
  Piper auf deinem Rechner (weitere Sprachen über `voice.piper_stimmen`). Fehlt eine, sagt ASTRA das und zeigt
  nur den Text. Im Sprachmodus spricht `edge` alle Sprachen, offline geht es mit
  `voice.piper_stimmen` oder den Stimmen von Windows (siehe [docs/LOKAL.md](docs/LOKAL.md)).
- **Nur eine Richtung:** Die Spracherkennung hört Deutsch. Antwortet dein Gegenüber in seiner
  Sprache, kommt Unsinn heraus – drück solange **Mute**.
- „Übersetze das“ oder „Übersetze meine letzte Mail“ beantwortet wie bisher das Modell im Chat.
- WhatsApp-Sätze gehen auch beim Dolmetschen nicht an die KI.

### Orte-Suche mit 3D-Karte

*„Astra, such mir Restaurants in Erlangen.“* – Ein Globus erscheint, die Kamera zoomt aus dem All
auf die Stadt, die Treffer leuchten als nummerierte Marker auf, rechts steht die Liste.
*„Zeig mir Nummer 3“* fliegt schräg auf das Lokal zu und zeigt die Detailkarte (Küche, Entfernung,
Fußweg, geöffnet oder nicht). *„Zeig mir eine Route dorthin“* zeichnet den Weg ein und ASTRA sagt,
wie lange du brauchst (auch *„und zu Fuß?“*). *„Schließ die Karte“* – fertig.

<p align="center">
  <img src="docs/screenshots/karte-stadt.jpg" alt="Treffer als Marker über Erlangen" width="32%">
  <img src="docs/screenshots/karte-detail.jpg" alt="Detailkarte mit Bewertung" width="32%">
  <img src="docs/screenshots/karte-route.jpg" alt="Route mit Fahrzeit" width="32%">
</p>
<p align="center"><sub>Echtes Satellitenbild und echte Route, die Lokale sind Beispieldaten.</sub></p>

Alles kostenlos, ohne Schlüssel und ohne Zahlungsmethode (OpenStreetMap, Esri-Satellitenbild,
OSRM). Deinen Startpunkt trägst du in `config.yaml` unter `orte.heimat` ein. Optional zeigt die
Detailkarte mit einem Google-Schlüssel auch die Google-Bewertung, mit Tageslimit als Kostenschutz
→ [docs/ORTE.md](docs/ORTE.md)

### 3D-Hologramme

*„Astra, zeig mir das Sonnensystem.“* – Die acht Planeten kreisen als Hologramm um die Sonne,
daneben steht eine Karte mit Fakten. Das geht auch mit jedem einzelnen Planeten, der Sonne, dem
Mond, der DNA und einem Atom (*„Zeig mir den Saturn als Hologramm“*).

<p align="center">
  <img src="docs/screenshots/hologramm-sonnensystem.jpg" alt="Sonnensystem als Hologramm" width="49%">
  <img src="docs/screenshots/hologramm-saturn.jpg" alt="Saturn als Hologramm" width="49%">
</p>

| Was | Maus / Tasten | Sprache |
|---|---|---|
| Drehen | ziehen · Pfeiltasten | „Dreh es nach links“ (rechts, oben, unten) |
| Zoom | Mausrad, zwei Finger · **+** / **−** | „Näher“ · „Weiter weg“ |
| Planet groß zeigen | im Sonnensystem anklicken | „Zeig mir den Mars“ |
| Bewegung an/aus | Knopf **Drehung** | „Stopp die Drehung“ · „Dreh es weiter“ |
| Schließen | **Escape** | „Schließ das Hologramm“ |

Das HUD erledigt diese Sätze selbst: kein Gemini, keine Kosten, und es klappt auch ohne Internet.
Die Planeten stehen beim Öffnen etwa dort, wo sie heute wirklich stehen; Größen und Abstände sind
nicht maßstäblich. Namen und Fakten stehen in `astra/web/static/holo.json`.

Eigene Werkzeuge hinzufügen? → [docs/ERWEITERN.md](docs/ERWEITERN.md)

---

## Konfiguration

Alles steht in [`config.yaml`](config.yaml) und ist kommentiert. Die wichtigsten Punkte:

| Einstellung | Bedeutung |
|---|---|
| `assistant.user_name` | Wie ASTRA dich nennt (z. B. „Emil“, „Chef“, „Sir“) |
| `assistant.personality` | Charakter von ASTRA – frei formulierbar |
| `provider` | KI-Gehirn: `gemini` (aktiv) oder `claude` (erst einkommentieren, siehe [docs/ANBIETER.md](docs/ANBIETER.md)) |
| `gemini.model` | Standard `gemini-flash-latest`. Günstiger: `gemini-flash-lite-latest`, klüger: `gemini-pro-latest` |
| `gemini.web_search` | Websuche an/aus |
| `uebersetzer.modell` / `uebersetzer.aus_nach_minuten` | Eigenes Modell für Übersetzungen (leer = wie im Gespräch) / Pause, nach der der Dolmetscher ausgeht |
| `voice.tts_engine` | `edge` (natürliche Stimme) oder `pyttsx3` (offline) |
| `voice.whisper_woerter` | Eigene Wörter, die Whisper oft falsch versteht, z. B. `["Kubernetes", "Kemnath"]` |
| `voice.web_tts` | Stimme im HUD: `browser` (Standard) oder `server` (Piper auf deinem Rechner, offline, siehe [docs/LOKAL.md](docs/LOKAL.md)) |
| `voice.edge_voice` | Stimme, z. B. `de-DE-SeraphinaMultilingualNeural`, `de-DE-ConradNeural` |
| `voice.stt_engine` / `voice.web_stt` | Spracherkennung im Sprachmodus / im HUD: `whisper` / `server` (auf deinem Rechner, Standard) oder `google` / `browser` (online) |
| `whatsapp.enabled` | WhatsApp vorbereiten, ohne dass die KI Text oder Kontakte sieht – Anleitung in [docs/WHATSAPP.md](docs/WHATSAPP.md) |
| `voice.wake_word` | Aktivierungswort (Standard `hey astra`); Verhörer in `voice.wake_word_variants` |
| `voice.ins_wort_fallen` | Im HUD dazwischenreden: `true` (jeder Satz), `"astra"` (nur mit Aktivierungswort) oder `false` |
| `wled.url` | Adresse deiner WLED-Lichtleiste (oder `WLED_URL` in der `.env`), siehe [docs/WLED.md](docs/WLED.md) |
| `orte.heimat` | Startpunkt für „Restaurants in der Nähe“ und für Routen (Adresse oder „Breite, Länge“) |
| `tools.blocked_paths` | Weitere gesperrte Ordner/Dateimuster (Schlüssel, `.env`, Browser-Profile sind immer gesperrt) |
| `provider: "ollama"` + `privacy.local_only` | Lokaler Modus ohne Cloud – Anleitung in [docs/LOKAL.md](docs/LOKAL.md) |
| `storage.path` | Datenbank für Gedächtnis und Gesprächsverlauf (Standard `data/astra.db`; `memory.json` wird automatisch übernommen) |
| `context.max_chars` / `context.keep_turns` | Ab welcher Länge ältere Runden zusammengefasst werden und wie viele Runden wörtlich bleiben |
| `context.resume_hours` | Letztes Gespräch nach einem Neustart fortsetzen, wenn es höchstens so lange her ist (`0` = immer neu) |
| `notifications.desktop` / `notifications.ntfy_url` | Desktop-Benachrichtigung, wenn kein HUD offen ist; optional aufs Handy über einen eigenen ntfy-Server |
| `scheduler.heartbeat_minutes` | Wie oft der Heartbeat für spätere Prüfungen (Termine, Mails) läuft |
| `logging.path` | Tages-Logdateien `astra-JJJJ-MM-TT.log` und Audit-Log `audit.jsonl` aller Werkzeugaufrufe (Standard `data/logs`, siehe „Was ist schiefgegangen?“) |
| `logging.konsole` | Alles aus dem Konsolenfenster und Fehler aus dem HUD zusätzlich in die Tages-Logdatei schreiben (Standard an) |
| `logging.tage` | Wie viele Tage die Tages-Logdateien aufgehoben werden (Standard 30) |
| `tools.shell` | Terminal-Werkzeug erlauben |
| `tools.file_root` | Nur in diesem Ordner darf ASTRA Dateien lesen/schreiben |
| `tools.default_location` | Standardort fürs Wetter |
| `web.theme` | Farbthema des HUD |

---

### Persönliche Angaben in die .env

Wohnort, Nextcloud-Adresse, Mail-Adresse, Spotify-Client-ID usw. müssen nicht in
`config.yaml` stehen. Trag sie in die `.env` ein – die wird nie hochgeladen, und dort
gesetzte Werte gelten **vor** `config.yaml`. Alle möglichen Namen stehen in `.env.example`
unter „Persönliche Angaben“ (z. B. `ASTRA_LOCATION`, `NEXTCLOUD_URL`, `MAIL_USER`).

## Sicherheit

- **Heikle Aktionen nur mit Bestätigung**: Terminal-Befehle und Datei-Schreiben musst du jedes
  Mal erlauben (per Sprache mit „Ja“; ohne Mikrofon im HUD per Fenster).
- **Dateizugriff begrenzt** auf `tools.file_root` – Pfade außerhalb werden blockiert.
- **HUD nur lokal**: Der Server lauscht auf `127.0.0.1`, ist also nur von deinem Rechner aus
  erreichbar. Stell das **nicht** auf `0.0.0.0`, solange es keine Anmeldung gibt – sonst könnte
  jeder im Netzwerk ASTRA Befehle geben.
- **Schlüssel geschützt**: `.env` und dein Gedächtnis (`data/`) sind in `.gitignore`.
- Blockiert Gemini eine Anfrage (Sicherheitsfilter), wird sie verworfen und der Verlauf bleibt sauber.

---

## Projektstruktur

```
A.S.T.R.A/
├── astra/                    # Der Python-Code
│   ├── __main__.py           # Startpunkt (python -m astra)
│   ├── brain.py              # Wählt das Gehirn aus (provider in config.yaml)
│   ├── brain_gemini.py       # Gemini: Gespräch + Werkzeug-Schleife (aktiv)
│   ├── brain_claude.py       # Claude: Gespräch + Werkzeug-Schleife (auskommentiert)
│   ├── brain_common.py       # Gemeinsamer System-Prompt
│   ├── config.py             # Lädt config.yaml und .env
│   ├── memory.py             # Langzeitgedächtnis (data/memory.json)
│   ├── places.py             # Orte-Suche: OpenStreetMap, Öffnungszeiten, Routen
│   ├── hologram.py           # 3D-Hologramme: Satzerkennung und Ereignisse fürs HUD
│   ├── tools/
│   │   ├── registry.py       # Werkzeug-System (Schema, Prüfung, Ausführung)
│   │   └── builtin.py        # Alle eingebauten Werkzeuge
│   ├── voice/
│   │   ├── stt.py            # Spracherkennung (Mikrofon -> Text)
│   │   └── tts.py            # Sprachausgabe (Text -> Stimme)
│   ├── interfaces/
│   │   ├── cli.py            # Terminal: Text- und Sprachmodus
│   │   └── web.py            # Web-Server + WebSocket fürs HUD
│   └── web/static/           # HUD: index.html, style.css, app.js, orb.svg, themes.css, geo.js/geo.css (3D-Karte),
│                             #      holo.js/holo.css/holo.json (3D-Hologramme)
├── assets/                   # Alle Grafiken (SVG + PNG, 7 Farben)
├── scripts/generate_assets.py# Erzeugt alle Grafiken, Farbthemen und den HUD-Kern
├── tests/                    # Automatische Tests (ohne API-Kosten)
├── docs/                     # Architektur, Erweitern, Screenshots
├── config.yaml               # Deine Einstellungen
├── .env.example              # Vorlage für den API-Schlüssel
├── requirements.txt          # Pakete (Basis)
├── requirements-voice.txt    # Pakete (Sprachmodus)
├── requirements-dev.txt      # Pakete (Tests + Grafiken erzeugen)
├── start.bat / start.sh      # Startskripte
└── data/                     # Gedächtnis (wird nicht hochgeladen)
```

---

## Grafiken neu erzeugen / eigene Farbe

Alle Grafiken werden per Code erzeugt – du kannst sie also beliebig anpassen.

```bash
pip install -r requirements-dev.txt         # einmalig (fonttools, playwright, pytest)
playwright install chromium                 # einmalig, nur für --png
python scripts/generate_assets.py           # SVGs + HUD-Farbthemen + HUD-Kern fürs Web
python scripts/generate_assets.py --png     # zusätzlich PNGs + Farbübersicht
```
Die Schriften werden dabei in Vektorpfade umgewandelt – die SVGs sehen daher überall gleich aus.
Den Schriftzug im Kern kannst du in `emblem(..., word="ASTRA")` ändern, die Pinsel-Schrift über
`BRUSH_FONT` austauschen (jede `.ttf`-Datei funktioniert).

**Eigene Farbe** (z. B. Orange-Türkis): in `scripts/generate_assets.py` bei `PALETTES` eine Zeile
ergänzen:
```python
"tuerkis": {"label": "Türkis", "primary": "#1DE9B6", "secondary": "#FF6D00",
            "accent": "#D0FFF4", "bg": "#021010", "bg2": "#072A26"},
```
Skript ausführen → Logo, Icon, HUD-Kern, Banner, Wallpaper **und** das neue Farbthema im HUD sind fertig.

---

## Kosten

Für den Gemini-API-Schlüssel gibt es eine **kostenlose Stufe** mit Limits (Anfragen pro Minute
und pro Tag). Wer mehr braucht, schaltet im Google AI Studio die Abrechnung ein und zahlt nach
Verbrauch. Die Flash-Modelle gehören dabei zu den günstigsten. Aktuelle Preise und Limits:
<https://ai.google.dev/gemini-api/docs/pricing>

Tipps zum Sparen:
- `gemini.model: gemini-flash-latest` oder `gemini-flash-lite-latest` verwenden
- mit `/neu` bzw. „Neues Gespräch“ lange Verläufe beenden (der ganze Verlauf wird jedes Mal mitgeschickt)
- `gemini.web_search: false`, wenn du keine Websuche brauchst

> **Datenschutz:** Bei der kostenlosen Stufe können Googles Bedingungen erlauben, dass Eingaben
> zur Produktverbesserung genutzt werden. Bitte die aktuellen Gemini-API-Bedingungen lesen.

---

## Fehlerbehebung

| Problem | Lösung |
|---|---|
| „Kein Gemini-API-Schlüssel gefunden“ / „Schlüssel ungültig“ | `GEMINI_API_KEY` in `.env` prüfen (keine Leerzeichen, keine Anführungszeichen) |
| „Gemini-Limit erreicht“ | Kostenloses Kontingent aufgebraucht – kurz warten, morgen weiter, oder Abrechnung im AI Studio aktivieren |
| „Gemini-Modell nicht gefunden“ | `python -m astra --models` ausführen und eine ID davon in `config.yaml` eintragen |
| Mikrofon-Knopf im HUD tut nichts | Chrome oder Edge verwenden, Mikrofon-Zugriff erlauben |
| Keine deutsche Stimme im Browser | Unter Windows: Einstellungen → Zeit & Sprache → Sprache → Deutsch + Sprachpaket installieren |
| `PyAudio` lässt sich nicht installieren | Linux: `sudo apt install portaudio19-dev`, macOS: `brew install portaudio`, Windows: `pip install pipwin && pipwin install pyaudio` |
| Sprachmodus versteht nichts | Mikrofon in den Systemeinstellungen prüfen; bei Lärm `voice.stt_engine: whisper` testen |
| Port 8765 belegt | In `config.yaml` → `web.port` ändern |
| Tests ausführen | `pip install -r requirements-dev.txt && python -m pytest -q` (kostet nichts, ruft keine API auf) |

---

## Ideen für später

- 📅 Kalender (Google/Outlook) und E-Mails per MCP-Server anbinden
- 🏠 Smart Home (Home Assistant, Philips Hue)
- 👁 Bildschirm/Kamera an ASTRA zeigen („Was siehst du?“)
- 🔊 Lokales Aktivierungswort ohne Dauer-Spracherkennung (z. B. openWakeWord)
- 📱 Zugriff vom Handy (mit Passwortschutz!)

Anleitung dazu: [docs/ERWEITERN.md](docs/ERWEITERN.md)

---

<p align="center"><img src="assets/png/astra-icon-violett-512.png" width="72"><br>
<sub>A.S.T.R.A – Gehirn: Gemini (oder Claude) · Lizenz: MIT</sub></p>
