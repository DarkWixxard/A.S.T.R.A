# Entwicklungsplan für A.S.T.R.A

> Stand: 14.12.2026 · Grundlage: vollständiges Code-Audit von ASTRA und Vergleich mit dem
> öffentlich bekannten Funktionsumfang von ROSE (Huw Prosser).
> Dieser Plan beschreibt **Ziele und Schritte** – er enthält bewusst keinen Code.

## Inhalt

1. [Ausgangslage](#1-ausgangslage)
2. [Getroffene Entscheidungen](#2-getroffene-entscheidungen)
3. [Zielarchitektur](#3-zielarchitektur)
4. [Phase 1 – Stabilisieren und absichern](#phase-1--stabilisieren-und-absichern)
5. [Phase 2 – Fehlende Kernfähigkeiten](#phase-2--fehlende-kernfähigkeiten)
6. [Phase 3 – Autonomie, Background Work, Multi-Agent](#phase-3--autonomie-background-work-multi-agent)
7. [Phase 4 – Fortgeschritten und Selbstoptimierung](#phase-4--fortgeschritten-und-selbstoptimierung)
8. [Fortschritt je Bereich](#8-fortschritt-je-bereich)
9. [ROSE als Referenz – was öffentlich bekannt ist](#9-rose-als-referenz--was-öffentlich-bekannt-ist)

---

## 1. Ausgangslage

ASTRA ist ein **sauber gebauter, reaktiver Sprach- und Chat-Assistent**, aber noch **kein
autonomer Agent**. Alles passiert innerhalb einer einzelnen Anfrage
(`GeminiBrain.ask()` in `astra/brain_gemini.py`); außer der Faktenliste
(`data/memory.json`) ist nichts dauerhaft gespeichert.

**Stärken**
- Saubere Werkzeug-Registry mit Schema-Prüfung (`astra/tools/registry.py`)
- Bestätigung für heikle Aktionen in allen drei Oberflächen (Terminal, Sprache, HUD)
- Verlauf wird bei Fehlern und Blockaden zurückgesetzt
- Satzweises Vorlesen im HUD, ansprechendes HUD mit 7 Farbthemen
- Anbieter austauschbar (`astra/brain.py`), Dateizugriff begrenzt (`_safe_path`), gute Doku, Tests mit Fake-Client

**Größte Schwächen**
- WebSocket `/ws` ohne Origin-Prüfung und ohne Token (Sicherheitslücke, siehe 1.1)
- Kein persistenter Zustand: Verlauf, Timer und Status gehen beim Neustart verloren
- Kein Background-, Scheduler- oder Task-System
- Gesprächsverlauf wächst unbegrenzt; das komplette Gedächtnis steht in jedem Prompt
- Recherche nur über Such-Snippets, keine vollständigen Webseiten
- Kein Logging, kein Audit-Log
- Sprach-Bestätigung über Teilstrings („mach das nicht“ zählt als „ja“)
- Private Daten gehen an Cloud-Dienste (Gemini, Google-Spracherkennung, edge-tts)

---

## 2. Getroffene Entscheidungen

| Thema | Entscheidung |
|---|---|
| Plattform | Entwicklung zuerst auf **Windows**. Später **Raspberry Pi mit AI HAT** als „Ohr und Mund“ im Raum (Wake-Word, Mikrofon, Lautsprecher, Kamera); das eigentliche Gehirn bleibt auf dem Windows-Rechner und wird über das Heimnetz angesprochen. Code deshalb plattformunabhängig halten (`pathlib`, Betriebssystem-Funktionen hinter einer kleinen Schnittstelle, keine Windows-only-Bibliotheken im Kern). |
| Datenschutz | **Private Daten sollen das Haus nicht verlassen.** Ziel: lokal als Standard, Cloud nur auf ausdrücklichen Wunsch (z. B. gründliche Recherche) und ohne private Daten im Kontext. Deshalb wird der lokale Modus nach vorn in Phase 2 gezogen. |
| Wake-Word | **„hey astra“** (in `config.yaml` jederzeit änderbar). |
| Kalender | **Lesen** über die privaten iCal-Links von Google Kalender (Phase 2). **Eintragen** optional über die Google-Kalender-API, immer mit Bestätigung (Phase 3). |

**Was heute nach außen geht** (muss mit dem lokalen Modus wegfallen):

| Was | Wohin | Code |
|---|---|---|
| Jede Nachricht und der ganze Verlauf | Google (Gemini) | `astra/brain_gemini.py` |
| Das komplette Gedächtnis (steht im System-Prompt) | Google | `astra/brain_common.py`, `astra/memory.py` |
| Gelesene Dateiinhalte | Google | `read_text_file` in `astra/tools/builtin.py` |
| Stimme im Sprachmodus | Google-Spracherkennung | `astra/voice/stt.py` |
| Stimme im HUD | Browser-Hersteller (Chrome/Edge) | `astra/web/static/app.js` |
| Antworttexte zum Vorlesen | Microsoft (edge-tts) | `astra/voice/tts.py` |

---

## 3. Zielarchitektur

Bestehende Teile werden weiterverwendet und erweitert – kein Neuschreiben.

```
                ┌─────────── Oberflächen (bestehend) ───────────┐
                │ Web-HUD (+Tasks/Notifs/Memory)  CLI  Voice     │
                │ später: Raspberry Pi als Sprach-Satellit       │
                └──────────────┬────────────────────────────────┘
                               │ WebSocket + Token/Origin-Check
┌──────────────────────────────▼──────────────────────────────────┐
│ Core-Service (FastAPI-Prozess, ein Event-Loop)                   │
│  ┌──────────────┐  ┌───────────────┐  ┌────────────────────────┐ │
│  │ Conversation │  │ Task-Manager  │  │ Scheduler (APScheduler) │ │
│  │ (GeminiBrain │─►│ Queue+Worker  │◄─│ Erinnerungen/Heartbeat  │ │
│  │  / lokal)    │  └──────┬────────┘  └──────────┬─────────────┘ │
│  └──────┬───────┘         │ delegiert            │               │
│         ▼                 ▼                      ▼               │
│  Agenten: Chat · Research · System · Planner · Verifier          │
│         │ (eigener Prompt + Werkzeug-Teilmenge, gleiche Basis)   │
│         ▼                                                        │
│  ToolRegistry (bestehend) + Plugins + MCP ── Policy/Freigabe     │
│  Integrationen: Kalender (iCal / Google-API), später E-Mail, HA   │
│         │                                                        │
│  Memory: Fakten · Profil · Gesprächs-Zusammenfassungen · Vektoren │
│  Event-Bus ──► Notification-Ausgang ──► HUD / Windows / Handy     │
│  Logging · Audit-Log · Kostenzähler                              │
└──────────────────────┬───────────────────────────────────────────┘
          SQLite (data/astra.db) + Vektor-Erweiterung
          Modelle: lokal (Ollama, Whisper, Piper) · Cloud nur optional
```

**Leitlinien**
- **Zuverlässigkeit:** Jeder Task speichert seinen Zustand nach jedem Schritt; Benachrichtigungen liegen im Ausgang, bis sie zugestellt sind.
- **Datenschutz:** Risikostufen für Werkzeuge (lesen / schreiben / extern senden / ausführen); sensible Daten nur an lokale Modelle; lokales Wake-Word.
- **Kosten:** Modell-Routing (kleines Modell für Chat und Zusammenfassungen, großes für Planung und Synthese), gekürzter Kontext, Top-k-Memory, Budget pro Background-Task.
- **Einfachheit:** Für eine Person reichen ein Prozess und SQLite – keine Microservices, kein Redis.

---

## Phase 1 – Stabilisieren und absichern

### 1.1 WebSocket absichern
- **Beschreibung:** `/ws` akzeptiert heute jede Herkunft ohne Anmeldung. Jede Webseite, die im Browser offen ist, kann sich verbinden, Nachrichten senden **und** Bestätigungsanfragen selbst beantworten – also potenziell Shell-Befehle ausführen.
- **Ziel:** Nur das eigene HUD darf sich verbinden.
- **Dateien:** `astra/interfaces/web.py`, `astra/web/static/app.js`
- **Technologien:** FastAPI
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P1
- **Schritte:** erlaubte Origins `http://127.0.0.1:{port}` und `http://localhost:{port}` prüfen; zufälliges Token pro Start, das nur die ausgelieferte Seite kennt; sonst Verbindung mit Code 1008 schließen.
- **Testkriterien:** Verbindung von fremdem Origin oder ohne Token wird abgelehnt; das HUD funktioniert weiter.

### 1.2 Bestätigung, Dateizugriff und Programmstart härten
- **Beschreibung:** Sprach-Bestätigung über Teilstrings (`astra/interfaces/cli.py`, `voice_confirm`); `file_root: "~"` gibt den ganzen Benutzerordner frei und `read_text_file` braucht keine Bestätigung; unter Windows startet `open_application` über `cmd /c start`, das Zeichen wie `&` im Programmnamen auswertet.
- **Ziel:** Keine ungewollten Freigaben, keine Schlüssel-/Passwortdateien im Modell-Kontext, kein Befehl ohne Bestätigung.
- **Dateien:** `astra/interfaces/cli.py`, `astra/tools/builtin.py`, `config.yaml`
- **Technologien:** Python-Standardbibliothek
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P1
- **Schritte:** Ja/Nein nur als ganzes Wort, „nein“/„nicht“ hat Vorrang; Sperrliste (`.ssh`, `.gnupg`, `.env`, Browser-Profile, Passwort-Manager); unter Windows `os.startfile` bzw. Allowlist statt `cmd /c start`.
- **Testkriterien:** „mach das nicht“ → abgelehnt; Zugriff auf `~/.ssh/id_rsa` → verweigert; Programmname mit `&` startet keinen zweiten Befehl.

### 1.3 Logging und Audit-Log
- **Beschreibung:** Heute nur `print` und `traceback.print_exc`.
- **Ziel:** Nachvollziehbarkeit, besonders später bei autonomen Aktionen.
- **Dateien:** neu `astra/log.py`; `astra/tools/registry.py`, `astra/brain_gemini.py`
- **Technologien:** `logging`, JSONL
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P1
- **Schritte:** zentrales Logging mit rotierender Datei unter `data/logs/`; jeder Werkzeugaufruf (Name, Eingabe gekürzt/maskiert, Ergebnis-Status, Bestätigung ja/nein) nach `data/logs/audit.jsonl`; Geheimnisse maskieren.
- **Testkriterien:** Jeder Werkzeugaufruf erscheint im Audit-Log; keine Schlüssel oder Links im Klartext.

### 1.4 Kontextmanagement
- **Beschreibung:** Der Verlauf wächst unbegrenzt und wird bei jeder Anfrage komplett geschickt.
- **Ziel:** Gleichbleibende Kosten und Qualität auch bei langen Gesprächen.
- **Dateien:** `astra/brain_gemini.py` (später auch das lokale Gehirn)
- **Technologien:** Token-Zählung des Modells
- **Abhängigkeiten:** keine
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:** Oberhalb eines Schwellwerts die ältesten Runden zusammenfassen; Werkzeug-Aufruf/Ergebnis-Paare nie auseinanderreißen.
- **Testkriterien:** Ein Gespräch mit 200 Runden sprengt den Kontext nicht; Fakten aus frühen Runden bleiben über die Zusammenfassung erhalten.

### 1.5 Wake-Word „hey astra“
- **Beschreibung:** Neues Aktivierungswort. Die fest eingebauten Ersatzwörter („aster“, „astro“, „estra“) würden sonst weiter ohne „hey“ auslösen.
- **Ziel:** ASTRA reagiert nur auf „hey astra“ (und typische Verhörer davon).
- **Dateien:** `config.yaml`, `astra/interfaces/cli.py` (`_strip_wake_word`), `astra/web/static/app.js`
- **Technologien:** Regex
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P2
- **Schritte:** `wake_word: "hey astra"`; Ersatzwörter aus der Konfiguration ableiten statt fest im Code; Verhörer-Varianten mit „hey“ (z. B. „hey aster“).
- **Testkriterien:** „Hey Astra, wie spät ist es?“ → reagiert; „Astra, wie spät ist es?“ → keine Reaktion.

### 1.6 Tests lauffähig machen und CI
- **Beschreibung:** 12 aktive Tests mit Fake-Client, aber keine automatische Ausführung.
- **Ziel:** Jede Änderung wird automatisch geprüft.
- **Dateien:** `tests/`, neu `.github/workflows/tests.yml`
- **Technologien:** pytest, GitHub Actions
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P2
- **Testkriterien:** `pytest` läuft in der CI grün (Windows und Linux).

---

## Phase 2 – Fehlende Kernfähigkeiten

### 2.1 SQLite-Datenschicht
- **Ziel:** Gemeinsame Grundlage für Verlauf, Fakten, Tasks, Erinnerungen und Benachrichtigungen.
- **Dateien:** neu `astra/storage.py`; Umbau `astra/memory.py`
- **Technologien:** `sqlite3`
- **Abhängigkeiten:** Phase 1
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:** Schema (`sessions`, `messages`, `facts`, `tasks`, `reminders`, `notifications`); Migration aus `memory.json`; Gespräche dauerhaft speichern.
- **Testkriterien:** Nach einem Neustart sind Verlauf und Fakten vorhanden; Migration verliert keine Einträge.

### 2.2 Persistenter Scheduler und Erinnerungen (Heartbeat)
- **Ziel:** Erinnerungen zu festen Zeitpunkten, wiederkehrende Aufgaben; Timer überleben einen Neustart.
- **Dateien:** neu `astra/scheduler.py`; `astra/tools/builtin.py`
- **Technologien:** APScheduler mit SQLite-Jobstore
- **Abhängigkeiten:** 2.1
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:** Werkzeuge `remind_at`, `list_reminders`, `cancel_reminder`; `set_timer` auf den Scheduler umstellen; Heartbeat-Job (z. B. alle 5 Minuten) als Einstieg für spätere Prüfungen (Kalender, E-Mail).
- **Testkriterien:** Eine Erinnerung feuert auch nach einem Neustart; Liste zeigt alle offenen Erinnerungen.

### 2.3 Notification-Ausgang
- **Ziel:** Keine Benachrichtigung geht verloren, auch wenn das HUD geschlossen ist.
- **Dateien:** `astra/interfaces/web.py` (`Hub`), `astra/web/static/app.js`
- **Technologien:** SQLite-Tabelle, Windows-Benachrichtigungen (z. B. `plyer`), optional ntfy fürs Handy
- **Abhängigkeiten:** 2.1
- **Schwierigkeit:** leicht bis mittel · **Priorität:** P1
- **Testkriterien:** HUD zu → Erinnerung feuert → beim nächsten Öffnen wird sie angezeigt; zusätzlich erscheint eine Windows-Benachrichtigung.

### 2.4 Webseiten vollständig lesen (`fetch_url`)
- **Ziel:** Recherche auf Basis ganzer Artikel statt Such-Snippets.
- **Dateien:** `astra/tools/builtin.py`
- **Technologien:** `httpx`, `trafilatura`
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P1
- **Testkriterien:** Ein Artikel wird als bereinigter, gekürzter Text geliefert; Inhalte werden als „nicht vertrauenswürdig“ gekennzeichnet.

### 2.5 Lokaler Modus (nach vorn gezogen)
- **Ziel:** Private Daten verlassen den Rechner nicht.
- **Dateien:** neu `astra/brain_local.py` (Provider `"ollama"`), `astra/brain.py`, `astra/voice/tts.py` (Piper), `astra/voice/stt.py` (Whisper als Standard), `astra/interfaces/web.py` + `app.js` (Spracherkennung auf dem Server statt im Browser), `config.yaml`
- **Technologien:** Ollama (oder llama.cpp), faster-whisper, Piper
- **Abhängigkeiten:** 1.4
- **Schwierigkeit:** mittel bis schwer · **Priorität:** P1
- **Schritte:** OpenAI-kompatible Schnittstelle von Ollama anbinden (gleiche Werkzeug-Schleife wie bei Gemini); Modellgröße passend zur Grafikkarte wählen; Websuche nur mit den Suchbegriffen, nie mit Gedächtnis oder Dateiinhalten; Cloud-Modell nur auf ausdrücklichen Wunsch.
- **Testkriterien:** Bei gesperrtem Internet funktionieren Chat, Werkzeuge, Gedächtnis, Spracheingabe und -ausgabe; ein Netzwerk-Mitschnitt zeigt keine Verbindungen außer der ausdrücklich gewünschten Websuche.
- **Offen:** Grafikkarte und Arbeitsspeicher des Windows-Rechners bestimmen die Modellwahl.

### 2.6 Semantisches Gedächtnis und Gesprächs-Zusammenfassungen
- **Ziel:** ASTRA „kennt dich“, ohne dass alle Fakten in jedem Prompt stehen.
- **Dateien:** `astra/memory.py`, `astra/brain_common.py`
- **Technologien:** lokale Embeddings, `sqlite-vec`
- **Abhängigkeiten:** 2.1, 2.5
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Schritte:** nur die passendsten Fakten pro Anfrage in den Prompt; am Sitzungsende Zusammenfassung erzeugen und neue Fakten extrahieren; Duplikate und Widersprüche zusammenführen.
- **Testkriterien:** Unter 500 Fakten wird der passende gefunden; keine doppelten Einträge.

### 2.7 Vision
- **Ziel:** „Was ist auf meinem Bildschirm?“, Bilder und PDFs verstehen.
- **Dateien:** `astra/tools/builtin.py`, Gehirn-Klassen, HUD (Bild-Upload)
- **Technologien:** `mss` (Screenshot), multimodale Eingaben
- **Abhängigkeiten:** 2.5 (lokales multimodales Modell für Privates)
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Testkriterien:** Bildschirminhalt wird korrekt beschrieben; Screenshot wird nur nach Bestätigung erstellt.

### 2.8 Abbruch
- **Ziel:** Laufende Antworten und Werkzeug-Schleifen stoppen können.
- **Dateien:** Gehirn-Klassen, `astra/interfaces/web.py`, `astra/web/static/app.js`
- **Abhängigkeiten:** keine
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Testkriterien:** Stopp-Knopf beendet die Schleife spätestens nach der laufenden Runde; der Verlauf bleibt gültig.

### 2.9 Kalender lesen über den privaten iCal-Link
- **Beschreibung:** ASTRA liest Termine und Feiertage aus Google Kalender über die „Privatadresse im iCal-Format“ (calendar.google.com → Einstellungen des Kalenders → „Kalender integrieren“). Nur Lesen.
- **Ziel:** „Was habe ich morgen?“, „Wann ist der nächste Feiertag?“; später Erinnerungen vor Terminen.
- **Dateien:**
  - neu `astra/integrations/calendar_ics.py` (Laden, Zwischenspeichern, Auswerten)
  - `astra/tools/builtin.py` (Werkzeuge registrieren)
  - `config.yaml` – neuer Abschnitt `calendar:` (Kalendernamen, Aktualisierungsintervall), **ohne Links**
  - `.env.example` – Platzhalter, z. B. `CALENDAR_ICS_PRIVAT=`, `CALENDAR_ICS_FEIERTAGE=`
  - `astra/brain_common.py` (Fähigkeit im System-Prompt)
  - neu `tests/test_calendar.py`, `tests/fixtures/*.ics`
- **Technologien:** `icalendar`, `recurring-ical-events` (Wiederholungen und Ausnahmen), `zoneinfo` + **`tzdata`** (Windows hat keine eigene Zeitzonen-Datenbank), `urllib`
- **Abhängigkeiten:** 1.3 (Logging); für Erinnerungen zusätzlich 2.2 und 2.3
- **Schwierigkeit:** leicht bis mittel · **Priorität:** P1
- **Schritte:**
  1. Mehrere benannte Kalender; die Links stehen nur in `.env` (sie wirken wie ein Passwort).
  2. Abruf mit Timeout, Zwischenspeicher unter `data/cache/`, Aktualisierung alle N Minuten (Standard 15); ohne Netz letzter Stand mit Hinweis.
  3. Termine im Zeitraum aufbereiten: Wiederholungen ausrechnen, in Ortszeit umrechnen, ganztägige Termine gesondert behandeln.
  4. Werkzeug `list_events(von, bis, kalender?)` – kompakte Liste, max. 50 Einträge, ohne Bestätigung.
  5. Werkzeug `next_event(suchbegriff?)`.
  6. Link nie preisgeben: in Logs, Fehlermeldungen, HUD und gegenüber dem Modell nur maskiert.
  7. Hinweis im System-Prompt.
  8. *(nach 2.2/2.3)* Erinnerungs-Job über den Heartbeat: meldet sich X Minuten vor einem Termin, jede Erinnerung nur einmal (Termin-ID + Startzeit).
- **Testkriterien:**
  - Wöchentlicher Termin mit einer ausgelassenen Woche wird korrekt angezeigt.
  - Feiertag erscheint am richtigen Tag (nicht um einen Tag verschoben).
  - Termin über die Sommer-/Winterzeit-Umstellung hat die richtige Uhrzeit.
  - Neuer Termin vom Handy erscheint spätestens nach dem Aktualisierungsintervall.
  - Der Link erscheint in keinem Log und keiner Ausgabe.
  - Ohne Internet: Antwort aus dem Zwischenspeicher mit Hinweis auf den Stand.
  - Alle Tests laufen offline mit Beispieldateien.
- **Datenschutz:** Die Termine liegen ohnehin bei Google; das Abholen gibt Google nichts Neues. Solange das Gehirn Gemini ist, gehen die Termine bei Fragen aber zusätzlich an die Gemini-API – mit dem lokalen Modus (2.5) fällt das weg.

---

## Phase 3 – Autonomie, Background Work, Multi-Agent

### 3.1 Task-Manager und Worker
- **Ziel:** Aufgaben laufen im Hintergrund, während der Chat benutzbar bleibt.
- **Dateien:** neu `astra/tasks.py`; `astra/interfaces/web.py`
- **Technologien:** asyncio
- **Abhängigkeiten:** 2.1, 2.8
- **Schwierigkeit:** schwer · **Priorität:** P1
- **Schritte:** Werkzeug `create_task`; Worker führt Agenten mit Checkpoint nach jeder Runde aus; Status-Ereignisse (`queued`, `running`, `done`, `failed`) an das HUD.
- **Testkriterien:** Task läuft weiter, während gechattet wird; überlebt einen Neustart und setzt fort.

### 3.2 Agenten-Basis und Orchestrator
- **Ziel:** Spezialisierte Agenten mit eigenem Prompt und eigener Werkzeug-Teilmenge.
- **Dateien:** neu `astra/agents/`; Gehirn-Klassen werden zur gemeinsamen Basis
- **Abhängigkeiten:** 3.1
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Testkriterien:** `delegate("research", …)` nutzt nur Recherche-Werkzeuge.

### 3.3 Research-Agent
- **Ziel:** Mehrstufige, auch längere Recherche mit Bericht – die wichtigste öffentlich gezeigte ROSE-Fähigkeit.
- **Dateien:** `astra/agents/research.py`
- **Abhängigkeiten:** 3.1, 2.4
- **Schwierigkeit:** schwer · **Priorität:** P1
- **Schritte:** Plan → Suche → Seiten lesen → Notizen (Datenbank) → Synthese → Bericht unter `data/reports/` → Benachrichtigung; Budget für Zeit, Tokens und Schritte; parallele Werkzeugaufrufe für Werkzeuge ohne Bestätigung.
- **Testkriterien:** Bericht mit mindestens 5 Quellen und Zitaten; Fortsetzen nach Abbruch funktioniert.

### 3.4 Verifier
- **Ziel:** Ergebnisse vor der Ausgabe gegen Ziel und Quellen prüfen.
- **Abhängigkeiten:** 3.3
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Testkriterien:** Eine absichtlich falsche Behauptung im Entwurf wird erkannt.

### 3.5 Policy-Schicht
- **Ziel:** Autonomie ohne Kontrollverlust.
- **Dateien:** neu `astra/policy.py`; `astra/tools/registry.py`
- **Abhängigkeiten:** 1.3, 3.1
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:** Risikostufen je Werkzeug; Hintergrund-Tasks dürfen nie Shell, Schreiben oder Senden ohne Freigabe – stattdessen Benachrichtigung „Freigabe ausstehend“; solange nicht vertrauenswürdige Inhalte (Webseiten, E-Mails) im Kontext sind, sind sendende/schreibende Werkzeuge gesperrt oder bestätigungspflichtig.
- **Testkriterien:** Ein Background-Task kann keinen Shell-Befehl und keinen Kalendereintrag ohne Freigabe ausführen.

### 3.6 Task- und Notification-Panel im HUD
- **Ziel:** Sichtbarkeit von Hintergrundarbeit, Erinnerungen und Gedächtnis.
- **Dateien:** `astra/web/static/index.html`, `app.js`, `style.css`; `astra/interfaces/web.py`
- **Abhängigkeiten:** 3.1, 2.3
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Testkriterien:** Laufende Tasks mit Fortschritt sichtbar; Abbrechen aus dem Panel möglich.

### 3.7 Termine eintragen über die Google-Kalender-API
- **Beschreibung:** ASTRA kann Termine anlegen, ändern und löschen – **immer nur nach Bestätigung**.
- **Ziel:** „Trag Zahnarzt am Dienstag um 15 Uhr ein.“
- **Dateien:**
  - neu `astra/integrations/google_calendar.py`
  - `astra/tools/builtin.py`
  - `astra/__main__.py` – neuer Befehl `--google-login` für die einmalige Anmeldung
  - `config.yaml` (Ziel-Kalender), `.gitignore` (Anmeldedaten)
  - neu `tests/test_google_calendar.py`
- **Technologien:** `google-api-python-client`, `google-auth-oauthlib`; nur die eingeschränkte Berechtigung **`calendar.events`**; optional `keyring` (Token in der Windows-Anmeldeinformationsverwaltung statt als Datei)
- **Abhängigkeiten:** 2.9 (gleiches Terminformat, Überschneidungsprüfung, Cache), 1.3 (Audit-Log), **3.5 (Policy-Schicht)**
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Schritte:**
  1. Eigenes Google-Cloud-Projekt, Calendar-API aktivieren, OAuth-Client vom Typ „Desktop-App“. Achtung: Im Testmodus laufen Anmeldungen laut Google-Doku nach etwa 7 Tagen ab – vorher prüfen und einplanen.
  2. `python -m astra --google-login`: einmal im Browser anmelden, Token unter `data/` speichern (über `.gitignore` ausgeschlossen).
  3. Werkzeuge `add_event`, `update_event`, `delete_event` – alle mit `confirm=True`; der Dialog zeigt Titel, Datum, Uhrzeit und Kalender in Klartext.
  4. Vor dem Anlegen Überschneidungen über 2.9 prüfen und darauf hinweisen.
  5. Nach jeder Änderung den Cache aus 2.9 leeren.
  6. Keine Einladungen an andere verschicken (`sendUpdates="none"`), außer ausdrücklich gewünscht.
  7. Policy: keine Schreibzugriffe aus Hintergrund-Tasks und nicht, solange fremde Inhalte im Kontext sind.
  8. Jede Änderung ins Audit-Log.
- **Testkriterien:**
  - Bestätigung abgelehnt → **kein** API-Aufruf (Fake-Client).
  - „Morgen 15 Uhr“ ergibt den richtigen Zeitpunkt mit Zeitzone.
  - Abgelaufener Token → verständliche Meldung mit Hinweis auf `--google-login`.
  - Integrationstest gegen einen separaten Kalender „ASTRA-Test“, nie gegen den echten.
  - Ein Hintergrund-Task kann keinen Termin anlegen.

### 3.8 E-Mail lesen und zusammenfassen (später)
- **Ziel:** „Gibt es wichtige neue Mails?“ – zunächst nur lesen und zusammenfassen, dann Entwürfe, Senden nur mit Bestätigung.
- **Technologien:** IMAP (direkt zum Mailanbieter) oder Gmail-API / Microsoft Graph
- **Abhängigkeiten:** 2.2 (Heartbeat), 2.5 (lokales Modell – Pflicht wegen Datenschutz), 3.5 (Policy, Schutz vor Prompt Injection)
- **Schwierigkeit:** mittel bis schwer · **Priorität:** P2

---

## Phase 4 – Fortgeschritten und Selbstoptimierung

| Aufgabe | Ziel | Schwierigkeit |
|---|---|---|
| 4.1 Plugins und MCP-Client | Neue Werkzeuge ohne Kernänderung, zur Laufzeit mit Bestätigung | mittel |
| 4.2 Integrationen als Plugins | Home Assistant, Spotify, ggf. Messenger | mittel |
| 4.3 Lokales Wake-Word-Modell | openWakeWord, eigenes Modell für „hey astra“ (Training mit synthetischen Sprachaufnahmen); VAD; Barge-in; Streaming-Sprachausgabe im Terminal | schwer |
| 4.4 Raspberry Pi als Sprach-Satellit | Pi mit AI HAT übernimmt Wake-Word, Mikrofon, Lautsprecher, Kamera; spricht das Gehirn auf dem Windows-Rechner über das Heimnetz an | schwer |
| 4.5 Modell-Routing und Kostenbudget | Kleines Modell für Alltägliches, großes für Planung; Cloud nur optional | mittel |
| 4.6 Ereignis-Trigger | Dateiänderungen, Systemwerte, RSS | mittel |
| 4.7 Selbstreflexion | Fehlgeschlagene Tasks auswerten, Lehren ins Gedächtnis; Eval-Suite | schwer |
| 4.8 Desktop-App mit Tray | Icons liegen bereits unter `assets/` | mittel |

---

## 8. Fortschritt je Bereich

Qualitative Einschätzung zum Stand des Audits, keine exakte Messung.

| # | Bereich | % | Kurzbegründung |
|---|---|---|---|
| 1 | KI-Kern und Modelle | 60 | Gemini stabil angebunden; kein Routing, Claude inaktiv |
| 2 | Reasoning | 30 | Werkzeug-Schleife; keine Planung oder Prüfung |
| 3 | Autonomie | 10 | Nur innerhalb einer Anfrage |
| 4 | Memory | 25 | JSON-Fakten; kein Retrieval, Verlauf flüchtig |
| 5 | Research | 25 | Einzelne Suchanfragen, keine Seiten, kein Agent |
| 6 | Voice | 55 | STT/TTS in drei Varianten, Nachfrage-Fenster; kein echtes Wake-Word, kein Barge-in |
| 7 | Vision | 0 | – |
| 8 | Computer Control | 30 | Shell, Programme, URLs, Dateien; keine UI-Steuerung |
| 9 | Werkzeug-System | 65 | Solide; seriell, ohne Plugins oder MCP |
| 10 | Background Tasks | 5 | Nur Daemon-Timer |
| 11 | Scheduler | 15 | Relative Timer, nicht persistent |
| 12 | Notifications | 20 | HUD-Toast und Sprache; geht ohne HUD verloren |
| 13 | Multi-Agent | 0 | – |
| 14 | Erweiterbarkeit | 35 | Gut dokumentierter Dekorator; keine Plugins |
| 15 | Wissensmanagement | 5 | – |
| 16 | UI und HUD | 70 | Ansprechend und funktional; keine Task- oder Memory-Ansicht |
| 17 | Sicherheit und Datenschutz | 35 | Gute Bestätigungen, aber WebSocket-Lücke, weiter Dateizugriff, Cloud-Dienste |
| 18 | Selbstüberwachung | 20 | Gute Fehlertexte und Rücksetzen; kein Logging oder Monitoring |

---

## 9. ROSE als Referenz – was öffentlich bekannt ist

Es gibt **keine technische Dokumentation** zu ROSE. Bekannt ist nur:

- **ROSE (TikTok-Posts):** deutlich bessere Recherche als JARVIS, kann stundenlang an einem Thema arbeiten; angebunden an Alert-, Notification-, Zeit- und Background-Work-Systeme; hat sich selbst mit einem weiteren Werkzeug verbunden. Auf huwprosser.com wird ROSE nur im Newsletter-Formular erwähnt. **Ob ROSE Kalender, E-Mails oder Nachrichten nutzt, ist nicht öffentlich bekannt.**
- **JARVIS (Blogpost auf huwprosser.com):** kein API-Wrapper, sondern drei selbst trainierte Offline-Modelle (kleines Interaktionsmodell für Gespräch und UI-Steuerung, größeres langsames Modell, eigenes TTS) auf einem MacBook Pro M1 mit 32 GB.
- **jarvis-mlx (GitHub, laut README veraltet):** Whisper, Phi-3 und MeloTTS offline mit MLX.
- **fury-sdk (Huws Agenten-Bibliothek):** parallele Werkzeugaufrufe, Ansagen der Werkzeugnutzung, Unterbrechung, Bild- und Audio-Eingaben, Kontext-Kürzung, Sitzungen als JSONL/Datenbank, Skills über `SKILL.md`, CRON-Beispiel für ein „OpenClaw-style heartbeat system“. Dass ROSE darauf aufbaut, ist nicht belegt.

Das Ziel ist nicht, ROSE nachzubauen, sondern ASTRA zu einem eigenständigen, privaten und
autonomen Assistenten weiterzuentwickeln.
