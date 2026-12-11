<p align="center">
  <img src="assets/png/astra-banner-cyan.png" alt="A.S.T.R.A Banner" width="100%">
</p>

<h1 align="center">A.S.T.R.A</h1>
<p align="center"><b>Advanced System for Tactical Reasoning &amp; Assistance</b><br>
Dein persönlicher KI-Assistent im Stil eines Film-Supercomputers – mit <b>Claude</b> als Gehirn.</p>

---

## Inhalt

1. [Was ist ASTRA?](#was-ist-astra)
2. [Vorschau](#vorschau)
3. [Farbvarianten – such dir eine aus](#farbvarianten--such-dir-eine-aus)
4. [Schnellstart](#schnellstart)
5. [Zugang zu Claude einrichten](#zugang-zu-claude-einrichten)
6. [Die drei Modi](#die-drei-modi)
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
Intelligenz kommt von Claude (Anthropic) – alles andere (Mikrofon, Lautsprecher, Programme
starten, Dateien, Timer, Gedächtnis) passiert lokal bei dir.

| Funktion | Beschreibung |
|---|---|
| 🧠 **Claude als Gehirn** | Standardmäßig *Claude Opus 5.5* mit adaptivem Denken |
| 🎙 **Sprachsteuerung** | Aktivierungswort „Astra …“, Spracherkennung und natürliche Stimme |
| 🖥 **Web-HUD** | Futuristische Oberfläche im Browser mit animiertem Kern, 7 Farbthemen |
| 🛠 **Werkzeuge** | Uhrzeit, Wetter, Systemstatus, Programme/Webseiten öffnen, Dateien, Terminal, Timer |
| 🌐 **Websuche** | Aktuelle Infos über Claudes eingebaute Websuche |
| 💾 **Langzeitgedächtnis** | ASTRA merkt sich Vorlieben, Namen, Termine – auch nach einem Neustart |
| 🔒 **Rückfrage bei heiklen Aktionen** | Terminal-Befehle und Datei-Schreiben nur nach deiner Bestätigung |

---

## Vorschau

<p align="center">
  <img src="docs/screenshots/hud-start.png" alt="Web-HUD in Cyan" width="49%">
  <img src="docs/screenshots/hud-gold.png" alt="Web-HUD in Gold" width="49%">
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
| **cyan** (Klassisch) | <img src="assets/png/astra-logo-cyan-512.png" width="80"> | <img src="assets/png/astra-icon-cyan-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-cyan-1920x1080.png) |
| **gold** | <img src="assets/png/astra-logo-gold-512.png" width="80"> | <img src="assets/png/astra-icon-gold-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-gold-1920x1080.png) |
| **violett** | <img src="assets/png/astra-logo-violett-512.png" width="80"> | <img src="assets/png/astra-icon-violett-512.png" width="60"> | [ansehen](assets/png/astra-wallpaper-violett-1920x1080.png) |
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

**Farbe im HUD wechseln:** oben rechts auf einen der farbigen Punkte klicken (wird gespeichert),
oder dauerhaft in `config.yaml` → `web.theme`.

---

## Schnellstart

### 1. Voraussetzungen
- **Python 3.10 oder neuer** → <https://www.python.org/downloads/>
  (Windows: beim Installieren „Add Python to PATH“ anhaken!)
- Ein **Anthropic-Konto** für die Claude-API (siehe nächster Abschnitt)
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

## Zugang zu Claude einrichten

> ⚠️ Ein **claude.ai-Abo (Pro/Max)** ist **nicht** dasselbe wie die **Claude-API**. ASTRA braucht
> ein Konto in der **Claude Console** (<https://platform.claude.com>) mit Guthaben. Die Abrechnung
> läuft dort nach Verbrauch. (Max-, Ultra- und Team-Abos enthalten teilweise monatliches
> API-Guthaben, das man unter claude.ai → Einstellungen → Abrechnung einlösen kann.)

**Variante A – Browser-Anmeldung (empfohlen, kein Schlüssel nötig)**

Installiere die Anthropic-CLI `ant` (macOS: `brew install anthropics/tap/ant`, sonst
siehe <https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart>) und führe einmal aus:
```bash
ant auth login
```
Im Browser anmelden, fertig – ASTRA findet die Anmeldung automatisch.

**Variante B – API-Schlüssel (am einfachsten unter Windows)**

1. Auf <https://platform.claude.com/keys/api-keys> einen Schlüssel erstellen.
2. Die Datei `.env.example` kopieren und in `.env` umbenennen.
3. Den Schlüssel eintragen: `ANTHROPIC_API_KEY=sk-ant-...`

Die `.env` steht in `.gitignore` und wird **nie** mit hochgeladen. Gib deinen Schlüssel niemals weiter.

---

## Die drei Modi

| Befehl | Modus | Beschreibung |
|---|---|---|
| `python -m astra --web` | **Web-HUD** | Oberfläche im Browser. Sprache läuft über den Browser – keine Zusatzpakete nötig. |
| `python -m astra --voice` | **Sprachmodus** | Reine Sprachsteuerung im Terminal (wie ein Smart-Speaker). |
| `python -m astra` | **Text-Chat** | Klassischer Chat im Terminal. |

Mit Startskript: `start.bat` / `./start.sh` (Web), `… voice`, `… text`.

### Web-HUD bedienen
- **Schreiben**: unten ins Feld tippen, Enter.
- **Sprechen**: auf den Kern oder das Mikrofon klicken, oder **Leertaste** drücken.
- **Aktivierungswort**: Schalter „Aktivierungswort“ an → ASTRA hört dauerhaft zu und reagiert
  auf „**Astra**, …“. Nach einer Antwort kannst du ~8 Sekunden ohne Aktivierungswort weiterreden.
- **Vorlesen** an/aus, **Neues Gespräch**, **Farbthema** oben rechts.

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
- „Stell einen Timer auf 10 Minuten für die Pizza“
- „Merk dir, dass meine Schwester am 3. März Geburtstag hat“
- „Was weißt du über mich?“
- „Was sind die neuesten Nachrichten zu SpaceX?“ → Websuche
- „Schreib mir eine Einkaufsliste in die Datei einkauf.txt“ → mit Rückfrage
- „Wie viel Speicher belegt mein Download-Ordner?“ → Terminal, mit Rückfrage

---

## Was ASTRA kann (Werkzeuge)

Claude entscheidet selbst, wann ein Werkzeug hilft. Alle Werkzeuge stehen in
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
| `set_timer` / `cancel_timer` | Timer & Erinnerungen | – |
| `remember` / `recall` / `forget` | Langzeitgedächtnis | – |
| `web_search` | Websuche (läuft bei Anthropic) | – |

Eigene Werkzeuge hinzufügen? → [docs/ERWEITERN.md](docs/ERWEITERN.md)

---

## Konfiguration

Alles steht in [`config.yaml`](config.yaml) und ist kommentiert. Die wichtigsten Punkte:

| Einstellung | Bedeutung |
|---|---|
| `assistant.user_name` | Wie ASTRA dich nennt (z. B. „Emil“, „Chef“, „Sir“) |
| `assistant.personality` | Charakter von ASTRA – frei formulierbar |
| `claude.model` | Standard `claude-opus-5-5`. Schneller/günstiger: `claude-sonnet-5-5` oder `claude-haiku-5-5` |
| `claude.effort` | Denk-Tiefe: `low` (schnell, gut für Gespräche) bis `max` |
| `claude.web_search` | Websuche an/aus |
| `voice.tts_engine` | `edge` (natürliche Stimme) oder `pyttsx3` (offline) |
| `voice.edge_voice` | Stimme, z. B. `de-DE-SeraphinaMultilingualNeural`, `de-DE-ConradNeural` |
| `voice.stt_engine` | `google` (online) oder `whisper` (offline, `pip install faster-whisper`) |
| `voice.wake_word` | Aktivierungswort (Standard `astra`) |
| `tools.shell` | Terminal-Werkzeug erlauben |
| `tools.file_root` | Nur in diesem Ordner darf ASTRA Dateien lesen/schreiben |
| `tools.default_location` | Standardort fürs Wetter |
| `web.theme` | Farbthema des HUD |

---

## Sicherheit

- **Heikle Aktionen nur mit Bestätigung**: Terminal-Befehle und Datei-Schreiben musst du jedes
  Mal erlauben (im HUD per Dialog, im Sprachmodus mit „Ja“).
- **Dateizugriff begrenzt** auf `tools.file_root` – Pfade außerhalb werden blockiert.
- **HUD nur lokal**: Der Server lauscht auf `127.0.0.1`, ist also nur von deinem Rechner aus
  erreichbar. Stell das **nicht** auf `0.0.0.0`, solange es keine Anmeldung gibt – sonst könnte
  jeder im Netzwerk ASTRA Befehle geben.
- **Schlüssel geschützt**: `.env` und dein Gedächtnis (`data/`) sind in `.gitignore`.
- Wenn Claude eine Anfrage ablehnt, springt automatisch ein Ersatzmodell ein (`claude.fallbacks`).

---

## Projektstruktur

```
A.S.T.R.A/
├── astra/                    # Der Python-Code
│   ├── __main__.py           # Startpunkt (python -m astra)
│   ├── brain.py              # Gehirn: Gespräch mit Claude + Werkzeug-Schleife
│   ├── config.py             # Lädt config.yaml und .env
│   ├── memory.py             # Langzeitgedächtnis (data/memory.json)
│   ├── tools/
│   │   ├── registry.py       # Werkzeug-System (Schema, Prüfung, Ausführung)
│   │   └── builtin.py        # Alle eingebauten Werkzeuge
│   ├── voice/
│   │   ├── stt.py            # Spracherkennung (Mikrofon -> Text)
│   │   └── tts.py            # Sprachausgabe (Text -> Stimme)
│   ├── interfaces/
│   │   ├── cli.py            # Terminal: Text- und Sprachmodus
│   │   └── web.py            # Web-Server + WebSocket fürs HUD
│   └── web/static/           # HUD: index.html, style.css, app.js, orb.svg, themes.css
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

Die Claude-API rechnet pro Token ab (grob: ~¾ Wort = 1 Token). Claude Opus 5.5 kostet
$4 / Mio. Eingabe-Tokens und $20 / Mio. Ausgabe-Tokens. Eine typische kurze Sprachfrage liegt
im Bereich von Bruchteilen eines Cents bis wenigen Cents; Websuchen und lange Gespräche kosten
mehr. ASTRA nutzt **Prompt-Caching**, damit wiederholte Teile (Systemprompt, Verlauf) günstiger
werden. Tipps zum Sparen:
- `claude.effort: low` lassen
- für den Alltag `claude.model: claude-sonnet-5-5` (halber Preis) oder `claude-haiku-5-5` (sehr günstig)
- mit `/neu` bzw. „Neues Gespräch“ lange Verläufe beenden
- in der Console ein **Ausgabenlimit** setzen

Aktuelle Preise: <https://platform.claude.com/docs/en/about-claude/pricing>

---

## Fehlerbehebung

| Problem | Lösung |
|---|---|
| „Keine gültigen Zugangsdaten“ | `ant auth login` ausführen oder `ANTHROPIC_API_KEY` in `.env` prüfen |
| „credit balance is too low“ | In der Claude Console unter *Billing* Guthaben aufladen |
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
- 🎵 Spotify-Steuerung
- 👁 Bildschirm/Kamera an Claude zeigen („Was siehst du?“)
- 🔊 Lokales Aktivierungswort ohne Dauer-Spracherkennung (z. B. openWakeWord)
- 📱 Zugriff vom Handy (mit Passwortschutz!)
- 🖥 Desktop-App mit Tray-Icon (die App-Icons liegen schon bereit)

Anleitung dazu: [docs/ERWEITERN.md](docs/ERWEITERN.md)

---

<p align="center"><img src="assets/png/astra-icon-cyan-512.png" width="72"><br>
<sub>A.S.T.R.A – gebaut mit Claude · Lizenz: MIT</sub></p>
