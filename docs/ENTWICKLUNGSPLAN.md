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
| Nextcloud | Eigene **Nextcloud auf einem Raspberry Pi 5** im Heimnetz (Daten später auf einem selbst gebauten NAS). ASTRA nutzt **Kalender, Aufgaben, Notizen, Deck und Dateien**: Lesen in Phase 2 (2.9), Anlegen/Bearbeiten/Löschen nur mit Bestätigung in Phase 3 (3.7). Zugriff über einen eigenen Nextcloud-Benutzer „astra“ mit App-Passwort. |
| Kalender | Der Google-Kalender wird **in Nextcloud abonniert** (privater iCal-Link, schreibgeschützt); später kompletter Umzug nach Nextcloud (`.ics` exportieren/importieren, Handy über DAVx5). Die Google-Kalender-API wird dadurch nicht gebraucht. |
| E-Mail | Zum Testen **zuerst nur ein eigenes Testpostfach**, in das ausgewählte Mails weitergeleitet werden; nur lesend (2.10). Entwürfe und Senden mit Bestätigung später (3.8). |

**Was heute nach außen geht** (muss mit dem lokalen Modus wegfallen):

| Was | Wohin | Code |
|---|---|---|
| Jede Nachricht und der ganze Verlauf | Google (Gemini) | `astra/brain_gemini.py` |
| Das komplette Gedächtnis (steht im System-Prompt) | Google | `astra/brain_common.py`, `astra/memory.py` |
| Gelesene Dateiinhalte | Google | `read_text_file` in `astra/tools/builtin.py` |
| Stimme im Sprachmodus | Google-Spracherkennung | `astra/voice/stt.py` |
| Stimme im HUD | Browser-Hersteller (Chrome/Edge) | `astra/web/static/app.js` |
| Antworttexte zum Vorlesen | Microsoft (edge-tts); im HUD Browser-Hersteller oder lokal mit Piper (`voice.web_tts`) | `astra/voice/tts.py`, `astra/web/static/tts.js` |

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
│  Integrationen: Nextcloud (CalDAV/WebDAV/Notes/Deck), E-Mail (IMAP)│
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
- **Status:** ✅ umgesetzt (15.12.2026) – Origin- und Host-Prüfung, zufälliges Token pro Start (`<meta name="astra-token">`), HUD holt sich nach einem Neustart das neue Token selbst.
- **Beschreibung:** `/ws` akzeptiert heute jede Herkunft ohne Anmeldung. Jede Webseite, die im Browser offen ist, kann sich verbinden, Nachrichten senden **und** Bestätigungsanfragen selbst beantworten – also potenziell Shell-Befehle ausführen.
- **Ziel:** Nur das eigene HUD darf sich verbinden.
- **Dateien:** `astra/interfaces/web.py`, `astra/web/static/app.js`
- **Technologien:** FastAPI
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P1
- **Schritte:** erlaubte Origins `http://127.0.0.1:{port}` und `http://localhost:{port}` prüfen; zufälliges Token pro Start, das nur die ausgelieferte Seite kennt; sonst Verbindung mit Code 1008 schließen.
- **Testkriterien:** Verbindung von fremdem Origin oder ohne Token wird abgelehnt; das HUD funktioniert weiter.

### 1.2 Bestätigung, Dateizugriff und Programmstart härten
- **Status:** ✅ umgesetzt (15.12.2026) – `parse_yes_no` (ganze Wörter, Nein hat Vorrang); Sperrliste in `_safe_path` (erweiterbar über `tools.blocked_paths`), optional `tools.confirm_file_read`; `os.startfile` statt `cmd /c start`, Sonderzeichen werden abgelehnt, optional `tools.app_allowlist`.
- **Beschreibung:** Sprach-Bestätigung über Teilstrings (`astra/interfaces/cli.py`, `voice_confirm`); `file_root: "~"` gibt den ganzen Benutzerordner frei und `read_text_file` braucht keine Bestätigung; unter Windows startet `open_application` über `cmd /c start`, das Zeichen wie `&` im Programmnamen auswertet.
- **Ziel:** Keine ungewollten Freigaben, keine Schlüssel-/Passwortdateien im Modell-Kontext, kein Befehl ohne Bestätigung.
- **Dateien:** `astra/interfaces/cli.py`, `astra/tools/builtin.py`, `config.yaml`
- **Technologien:** Python-Standardbibliothek
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P1
- **Schritte:** Ja/Nein nur als ganzes Wort, „nein“/„nicht“ hat Vorrang; Sperrliste (`.ssh`, `.gnupg`, `.env`, Browser-Profile, Passwort-Manager); unter Windows `os.startfile` bzw. Allowlist statt `cmd /c start`.
- **Testkriterien:** „mach das nicht“ → abgelehnt; Zugriff auf `~/.ssh/id_rsa` → verweigert; Programmname mit `&` startet keinen zweiten Befehl.

### 1.3 Logging und Audit-Log
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/log.py`: `data/logs/astra.log` (rotierend) und `data/logs/audit.jsonl`; Geheimnisse und Links werden maskiert.
- **Beschreibung:** Heute nur `print` und `traceback.print_exc`.
- **Ziel:** Nachvollziehbarkeit, besonders später bei autonomen Aktionen.
- **Dateien:** neu `astra/log.py`; `astra/tools/registry.py`, `astra/brain_gemini.py`
- **Technologien:** `logging`, JSONL
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P1
- **Schritte:** zentrales Logging mit rotierender Datei unter `data/logs/`; jeder Werkzeugaufruf (Name, Eingabe gekürzt/maskiert, Ergebnis-Status, Bestätigung ja/nein) nach `data/logs/audit.jsonl`; Geheimnisse maskieren.
- **Testkriterien:** Jeder Werkzeugaufruf erscheint im Audit-Log; keine Schlüssel oder Links im Klartext.

### 1.4 Kontextmanagement
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/context.py`: oberhalb von `context.max_chars` werden die ältesten Runden zusammengefasst (Zusammenfassung im System-Prompt), die letzten `context.keep_turns` Runden bleiben wörtlich; geschnitten wird nur vor Benutzernachrichten. Gemessen in Zeichen statt per Token-Zählung (spart eine Anfrage pro Runde).
- **Beschreibung:** Der Verlauf wächst unbegrenzt und wird bei jeder Anfrage komplett geschickt.
- **Ziel:** Gleichbleibende Kosten und Qualität auch bei langen Gesprächen.
- **Dateien:** `astra/brain_gemini.py` (später auch das lokale Gehirn)
- **Technologien:** Token-Zählung des Modells
- **Abhängigkeiten:** keine
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:** Oberhalb eines Schwellwerts die ältesten Runden zusammenfassen; Werkzeug-Aufruf/Ergebnis-Paare nie auseinanderreißen.
- **Testkriterien:** Ein Gespräch mit 200 Runden sprengt den Kontext nicht; Fakten aus frühen Runden bleiben über die Zusammenfassung erhalten.

### 1.5 Wake-Word „hey astra“
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/wake.py` baut ein gemeinsames Muster für Sprachmodus und HUD; Verhörer aus `voice.wake_word_variants`, gelten nur zusammen mit „hey“.
- **Beschreibung:** Neues Aktivierungswort. Die fest eingebauten Ersatzwörter („aster“, „astro“, „estra“) würden sonst weiter ohne „hey“ auslösen.
- **Ziel:** ASTRA reagiert nur auf „hey astra“ (und typische Verhörer davon).
- **Dateien:** `config.yaml`, `astra/interfaces/cli.py` (`_strip_wake_word`), `astra/web/static/app.js`
- **Technologien:** Regex
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P2
- **Schritte:** `wake_word: "hey astra"`; Ersatzwörter aus der Konfiguration ableiten statt fest im Code; Verhörer-Varianten mit „hey“ (z. B. „hey aster“).
- **Testkriterien:** „Hey Astra, wie spät ist es?“ → reagiert; „Astra, wie spät ist es?“ → keine Reaktion.

### 1.6 Tests lauffähig machen und CI
- **Status:** ✅ umgesetzt (15.12.2026) – `.github/workflows/tests.yml` (Windows + Linux, Python 3.10 und 3.13); neue Tests in `tests/test_phase1.py`.
- **Beschreibung:** 12 aktive Tests mit Fake-Client, aber keine automatische Ausführung.
- **Ziel:** Jede Änderung wird automatisch geprüft.
- **Dateien:** `tests/`, neu `.github/workflows/tests.yml`
- **Technologien:** pytest, GitHub Actions
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P2
- **Testkriterien:** `pytest` läuft in der CI grün (Windows und Linux).

### 1.7 Nextcloud für ASTRA vorbereiten (Einrichtung, kein Code)
- **Beschreibung:** Voraussetzungen, bevor ASTRA auf die Nextcloud auf dem Raspberry Pi 5 zugreift.
- **Ziel:** ASTRA sieht nur, was es sehen soll, und nichts geht unwiederbringlich verloren.
- **Betroffen:** Nextcloud-Verwaltung, Raspberry Pi; in ASTRA nur `.env`
- **Technologien:** Nextcloud, Backup-Werkzeug (z. B. restic oder Borg), HTTPS-Zertifikat im Heimnetz
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht bis mittel · **Priorität:** P1 (vor 2.9, Pflicht vor 3.7)
- **Schritte:**
  1. **Backup einrichten** – solange das NAS noch nicht existiert z. B. auf eine externe Platte;
     möglichst SSD statt SD-Karte als Datenspeicher des Pi.
  2. Eigenen Benutzer **„astra“** anlegen und ihm nur die gewünschten Kalender, Aufgabenlisten,
     Notizen, Deck-Boards und Ordner freigeben.
  3. Für „astra“ ein **App-Passwort** erzeugen (*Einstellungen → Sicherheit*) und in die `.env`
     des Windows-Rechners eintragen.
  4. HTTPS im Heimnetz so einrichten, dass der Windows-Rechner dem Zertifikat vertraut
     (Prüfung nie abschalten). Zugriff von unterwegs nur über VPN (WireGuard/Tailscale).
  5. Papierkorb und Versionierung für Dateien prüfen; prüfen, ob der Kalender-Papierkorb aktiv ist.
  6. Google-Kalender in der Nextcloud-Kalender-App abonnieren („Neues Abonnement aus Link“).
- **Testkriterien:** Wiederherstellung aus dem Backup einmal ausprobiert; Anmeldung als
  „astra“ zeigt nur die freigegebenen Inhalte; App-Passwort lässt sich widerrufen.

---

## Phase 2 – Fehlende Kernfähigkeiten

### 2.1 SQLite-Datenschicht
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/storage.py` mit allen sechs Tabellen; Gedächtnis liegt in `data/astra.db`, `memory.json` wird beim ersten Start übernommen (`memory.json.migriert`). Gespräche werden je Kanal (HUD, Terminal, Sprache) gespeichert und nach einem Neustart fortgesetzt (`context.resume_hours`); das HUD zeigt den fortgesetzten Verlauf an.
- **Ziel:** Gemeinsame Grundlage für Verlauf, Fakten, Tasks, Erinnerungen und Benachrichtigungen.
- **Dateien:** neu `astra/storage.py`; Umbau `astra/memory.py`
- **Technologien:** `sqlite3`
- **Abhängigkeiten:** Phase 1
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:** Schema (`sessions`, `messages`, `facts`, `tasks`, `reminders`, `notifications`); Migration aus `memory.json`; Gespräche dauerhaft speichern.
- **Testkriterien:** Nach einem Neustart sind Verlauf und Fakten vorhanden; Migration verliert keine Einträge.

### 2.2 Persistenter Scheduler und Erinnerungen (Heartbeat)
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/scheduler.py`: Erinnerungen in der Tabelle `reminders`, Werkzeuge `remind_at` (einmalig, stündlich, täglich, werktags, wöchentlich), `list_reminders`, `cancel_reminder`; `set_timer` läuft über den Scheduler und überlebt einen Neustart; Verpasstes wird beim Start nachgeholt; Heartbeat alle `scheduler.heartbeat_minutes`. Statt APScheduler eine kleine eigene Schleife (keine zusätzlichen Pakete, jede Erinnerung feuert garantiert nur einmal).
- **Ziel:** Erinnerungen zu festen Zeitpunkten, wiederkehrende Aufgaben; Timer überleben einen Neustart.
- **Dateien:** neu `astra/scheduler.py`; `astra/tools/builtin.py`
- **Technologien:** APScheduler mit SQLite-Jobstore
- **Abhängigkeiten:** 2.1
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:** Werkzeuge `remind_at`, `list_reminders`, `cancel_reminder`; `set_timer` auf den Scheduler umstellen; Heartbeat-Job (z. B. alle 5 Minuten) als Einstieg für spätere Prüfungen (Kalender, E-Mail).
- **Testkriterien:** Eine Erinnerung feuert auch nach einem Neustart; Liste zeigt alle offenen Erinnerungen.

### 2.3 Notification-Ausgang
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/notify.py`: jede Meldung landet zuerst in `notifications`; ist kein HUD offen, bleibt sie dort und wird beim nächsten Öffnen nachgeliefert, dazu eine Desktop-Benachrichtigung über `plyer`. Optional aufs Handy über einen eigenen ntfy-Server (`notifications.ntfy_url`).
- **Ziel:** Keine Benachrichtigung geht verloren, auch wenn das HUD geschlossen ist.
- **Dateien:** `astra/interfaces/web.py` (`Hub`), `astra/web/static/app.js`
- **Technologien:** SQLite-Tabelle, Windows-Benachrichtigungen (z. B. `plyer`), optional ntfy fürs Handy
- **Abhängigkeiten:** 2.1
- **Schwierigkeit:** leicht bis mittel · **Priorität:** P1
- **Testkriterien:** HUD zu → Erinnerung feuert → beim nächsten Öffnen wird sie angezeigt; zusätzlich erscheint eine Windows-Benachrichtigung.

### 2.4 Webseiten vollständig lesen (`fetch_url`)
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/tools/web_fetch.py` mit `trafilatura` (Fallback ohne), Text gekürzt und als nicht vertrauenswürdig markiert; Adressen im Heimnetz werden auch nach Weiterleitungen abgelehnt. Statt `httpx` reicht `urllib` aus der Standardbibliothek.
- **Ziel:** Recherche auf Basis ganzer Artikel statt Such-Snippets.
- **Dateien:** `astra/tools/builtin.py`
- **Technologien:** `httpx`, `trafilatura`
- **Abhängigkeiten:** keine
- **Schwierigkeit:** leicht · **Priorität:** P1
- **Testkriterien:** Ein Artikel wird als bereinigter, gekürzter Text geliefert; Inhalte werden als „nicht vertrauenswürdig“ gekennzeichnet.

### 2.5 Lokaler Modus (nach vorn gezogen)
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/brain_local.py` (Provider `"ollama"`, gleiche Werkzeug-Schleife inkl. Rückfragen, Audit-Log, Abbruch, Zusammenfassung, gespeichertem Verlauf), lokale Websuche nur mit Suchbegriffen (`astra/tools/local_search.py`: SearXNG oder DuckDuckGo), Piper als Sprachausgabe, Schalter `privacy.local_only` (`astra/privacy.py`), Anleitung in `docs/LOKAL.md`. Statt der OpenAI-kompatiblen Schnittstelle wird Ollamas `/api/chat` benutzt (Streaming und Werkzeuge zusammen zuverlässig, `num_ctx` einstellbar). Spracherkennung im HUD läuft im Nur-lokal-Modus (oder mit `voice.web_stt: "server"`) über Whisper auf dem eigenen Rechner (`POST /api/stt`), inklusive Aktivierungswort. **Offen:** lokaler Recherche-Agent (kommt mit 3.3).
- **Ziel:** Private Daten verlassen den Rechner nicht.
- **Dateien:** neu `astra/brain_local.py` (Provider `"ollama"`), `astra/brain.py`, `astra/voice/tts.py` (Piper), `astra/voice/stt.py` (Whisper als Standard), `astra/interfaces/web.py` + `app.js` (Spracherkennung auf dem Server statt im Browser), `config.yaml`
- **Technologien:** Ollama (oder llama.cpp), faster-whisper, Piper
- **Abhängigkeiten:** 1.4
- **Schwierigkeit:** mittel bis schwer · **Priorität:** P1
- **Schritte:** OpenAI-kompatible Schnittstelle von Ollama anbinden (gleiche Werkzeug-Schleife wie bei Gemini); Modellgröße passend zur Grafikkarte wählen; Websuche nur mit den Suchbegriffen, nie mit Gedächtnis oder Dateiinhalten; Cloud-Modell nur auf ausdrücklichen Wunsch.
- **Testkriterien:** Bei gesperrtem Internet funktionieren Chat, Werkzeuge, Gedächtnis, Spracheingabe und -ausgabe; ein Netzwerk-Mitschnitt zeigt keine Verbindungen außer der ausdrücklich gewünschten Websuche.
- **Offen:** Grafikkarte und Arbeitsspeicher des Windows-Rechners bestimmen die Modellwahl.

### 2.6 Semantisches Gedächtnis und Gesprächs-Zusammenfassungen
- **Status:** ✅ umgesetzt (15.12.2026) – Ab `memory.prompt_all_below` Fakten kommen nur die zur Frage passendsten in den Prompt (`Memory.relevant`). Bedeutungs-Suche über Ollama-Embeddings (`bge-m3`, Vektoren in der Tabelle `fact_vectors`), ohne Ollama per Wortvergleich mit deutscher Stammform-Kürzung und Komposita. Fast gleiche Fakten werden zusammengeführt, `remember(replaces=ID)` ersetzt Widersprüche. Am Gesprächsende (und beim Zusammenfassen) übernimmt `astra/memory_extract.py` neue Fakten automatisch. Statt `sqlite-vec` reicht bei einigen tausend Fakten der direkte Vergleich in Python.
- **Ziel:** ASTRA „kennt dich“, ohne dass alle Fakten in jedem Prompt stehen.
- **Dateien:** `astra/memory.py`, `astra/brain_common.py`
- **Technologien:** lokale Embeddings, `sqlite-vec`
- **Abhängigkeiten:** 2.1, 2.5
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Schritte:** nur die passendsten Fakten pro Anfrage in den Prompt; am Sitzungsende Zusammenfassung erzeugen und neue Fakten extrahieren; Duplikate und Widersprüche zusammenführen.
- **Testkriterien:** Unter 500 Fakten wird der passende gefunden; keine doppelten Einträge.

### 2.7 Vision
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/vision.py` mit den Werkzeugen `look_at_screen` (Bildschirmfoto über `mss`, **immer** mit Bestätigung, Bildschirm wählbar) und `look_at_image` (Bilder und PDFs aus `tools.file_root` oder vom HUD angehängt). Ein Vision-Helfer beschreibt das Bild und gibt dem Gehirn nur Text zurück (hält den Verlauf klein): mit Gemini direkt, lokal über `ollama.vision_model` (z. B. qwen2.5vl), PDFs lokal mit `pypdf` als Text; `privacy.local_only` erzwingt lokal. Im HUD: Büroklammer, Einfügen (Strg+V) oder Hineinziehen; Upload über `POST /api/upload` mit Token.
- **Ziel:** „Was ist auf meinem Bildschirm?“, Bilder und PDFs verstehen.
- **Dateien:** `astra/tools/builtin.py`, Gehirn-Klassen, HUD (Bild-Upload)
- **Technologien:** `mss` (Screenshot), multimodale Eingaben
- **Abhängigkeiten:** 2.5 (lokales multimodales Modell für Privates)
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Testkriterien:** Bildschirminhalt wird korrekt beschrieben; Screenshot wird nur nach Bestätigung erstellt.

### 2.8 Abbruch
- **Status:** ✅ umgesetzt (15.12.2026) – Im HUD wird „Senden“ während einer Antwort zu „Stopp“ (auch Escape). `GeminiBrain.cancel()` beendet das Streaming sofort bzw. nach dem laufenden Werkzeug; offene Rückfragen gelten als abgelehnt; angefangene Werkzeug-Aufrufe bekommen das Ergebnis „abgebrochen“, damit der Verlauf gültig bleibt.
- **Ziel:** Laufende Antworten und Werkzeug-Schleifen stoppen können.
- **Dateien:** Gehirn-Klassen, `astra/interfaces/web.py`, `astra/web/static/app.js`
- **Abhängigkeiten:** keine
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Testkriterien:** Stopp-Knopf beendet die Schleife spätestens nach der laufenden Runde; der Verlauf bleibt gültig.

### 2.9 Nextcloud lesen (Kalender, Aufgaben, Notizen, Deck, Dateien)
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/integrations/nextcloud/` (`dav.py`, `calendar.py`, `apps.py`, `service.py`, `tools.py`) mit den Werkzeugen `list_events`, `next_event`, `list_tasks`, `list_notes`, `read_note`, `list_deck_cards`, `nc_list_files`, `nc_read_file`; Zwischenspeicher in `data/cache/nextcloud`, Termin-Hinweise über den Heartbeat (jeder nur einmal). Statt `caldav`/`httpx` ein kleiner WebDAV-Client auf `urllib` (weniger Pakete, gleiche Prüfungen). Anleitung in `docs/NEXTCLOUD.md`. **Offen:** Hinweise bei fälligen Aufgaben, Suchbegriff-Filter für `next_event`/`list_notes`.
- **Beschreibung:** ASTRA liest Daten aus der eigenen Nextcloud auf dem Raspberry Pi 5. Der
  Google-Kalender wird **in Nextcloud** über „Neues Abonnement aus Link (schreibgeschützt)“
  mit der privaten iCal-Adresse von Google abonniert – ASTRA braucht dadurch nur noch **eine**
  Anbindung (CalDAV) für alle Kalender. Nur Lesen.
- **Ziel:** „Was habe ich morgen?“, „Wann ist der nächste Feiertag?“, „Welche Aufgaben sind offen?“,
  „Was steht in meiner Notiz zum Urlaub?“, „Was liegt im Deck-Board Projekte?“, „Welche Dateien
  liegen im Ordner Rechnungen?“; später Erinnerungen vor Terminen und fälligen Aufgaben.
- **Dateien:**
  - neu `astra/integrations/nextcloud/` mit `caldav_client.py` (Kalender + Aufgaben),
    `notes.py` (Notes-API), `deck.py` (Deck-API), `files.py` (WebDAV)
  - `astra/tools/builtin.py` (Werkzeuge registrieren, oder als eigenes Werkzeug-Modul)
  - `config.yaml` – neuer Abschnitt `nextcloud:` (Server-Adresse, Benutzername, Kalender-
    und Ordnerauswahl, Aktualisierungsintervall), **ohne Passwort**
  - `.env.example` – Platzhalter `NEXTCLOUD_APP_PASSWORD=`
  - `astra/brain_common.py` (Fähigkeiten im System-Prompt)
  - neu `tests/test_nextcloud.py`, `tests/fixtures/*.ics`
- **Technologien:** `caldav` (Kalender und Aufgaben/VTODO), `icalendar`,
  `recurring-ical-events` (Wiederholungen und Ausnahmen), `zoneinfo` + **`tzdata`**
  (Windows hat keine eigene Zeitzonen-Datenbank), `httpx` (WebDAV, Notes- und Deck-REST-API)
- **Abhängigkeiten:** 1.3 (Logging), 1.7 (Nextcloud vorbereitet); für Erinnerungen 2.2 und 2.3
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:**
  1. Anmeldung mit dem **App-Passwort des Benutzers „astra“** (siehe 1.7); nur HTTPS, Zertifikat
     wird geprüft (eigene CA im Heimnetz statt abgeschalteter Prüfung).
  2. Kalender: `list_events(von, bis, kalender?)`, `next_event(suchbegriff?)` – Wiederholungen
     ausrechnen, in Ortszeit umrechnen, ganztägige Termine (Feiertage) gesondert behandeln.
  3. Aufgaben: `list_tasks(liste?, nur_offen?)`.
  4. Notizen: `list_notes(suchbegriff?)`, `read_note(id)`.
  5. Deck: `list_deck_cards(board?, stapel?)`.
  6. Dateien: `nc_list_files(ordner)`, `nc_read_file(pfad)` – nur in den für „astra“
     freigegebenen Ordnern, Textdateien gekürzt.
  7. Zwischenspeicher unter `data/cache/` mit Aktualisierung alle N Minuten; ohne Verbindung
     letzter Stand mit Hinweis.
  8. App-Passwort nie preisgeben (Logs, Fehlermeldungen, HUD, Modell).
  9. *(nach 2.2/2.3)* Erinnerungs-Job über den Heartbeat: meldet sich X Minuten vor Terminen
     und bei fälligen Aufgaben, jede Erinnerung nur einmal (UID + Startzeit).
- **Testkriterien:**
  - Wöchentlicher Termin mit einer ausgelassenen Woche wird korrekt angezeigt.
  - Feiertag aus dem Google-Abo erscheint am richtigen Tag.
  - Termin über die Sommer-/Winterzeit-Umstellung hat die richtige Uhrzeit.
  - Ordner, die nicht für „astra“ freigegeben sind, sind nicht sichtbar.
  - Das App-Passwort erscheint in keinem Log und keiner Ausgabe.
  - Ohne Verbindung zum Pi: Antwort aus dem Zwischenspeicher mit Hinweis auf den Stand.
  - Unit-Tests laufen offline mit Beispieldateien und Fake-Server.
- **Hinweis zum Google-Abo:** Abonnierte Kalender sind in Nextcloud nur lesbar und werden je nach
  Server-Einstellung eher selten aktualisiert; das Intervall lässt sich auf dem Server
  verkürzen. Fallback ohne Nextcloud: ASTRA liest den Google-iCal-Link direkt (gleiche
  Auswertung wie oben, Link in `.env`).
- **Datenschutz:** Die Daten bleiben im Heimnetz. Solange das Gehirn Gemini ist, gehen gelesene
  Inhalte bei Fragen aber an die Gemini-API – mit dem lokalen Modus (2.5) fällt das weg.

### 2.10 E-Mail lesen – zuerst nur ein Testpostfach
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/integrations/mail_imap.py` mit `list_mails` und `read_mail` (EXAMINE + `BODY.PEEK`, nur freigegebene Ordner, HTML zu Text, Anhänge als Liste). Standardmäßig nur mit lokalem Modell (`mail.allow_cloud` zum Freischalten). Erste Schutzregel: Nach dem Lesen einer Mail fragen alle verändernden Werkzeuge nach (`ToolRegistry.tainted`, bis zum nächsten neuen Gespräch). Anleitung in `docs/EMAIL.md`. **Offen:** Zusammenfassung neuer Mails über den Heartbeat.
- **Beschreibung:** ASTRA liest E-Mails, aber zunächst **nur aus einem eigenen Testpostfach**.
  Grund: IMAP-Zugangsdaten öffnen technisch immer das **ganze** Postfach; eine Beschränkung auf
  einen Ordner gälte nur in ASTRAs Code. Ein eigenes Postfach beschränkt den Zugriff dagegen
  serverseitig.
- **Ziel:** „Gibt es neue wichtige Mails?“, „Fass die Mail von X zusammen.“ – gefahrlos testen.
- **Dateien:** neu `astra/integrations/mail_imap.py`; Werkzeug-Registrierung; `config.yaml`
  (Abschnitt `mail:` mit Server, Benutzer, erlaubten Ordnern); `.env.example`
  (`MAIL_PASSWORD=`); neu `tests/test_mail.py`
- **Technologien:** `imaplib` (Standardbibliothek) oder `imapclient`, `email` (Standardbibliothek)
- **Abhängigkeiten:** 2.5 (lokales Modell – Pflicht wegen Datenschutz), 1.2/1.3; eine erste
  Schutzregel gegen Prompt Injection (siehe Schritt 4), die volle Policy-Schicht folgt in 3.5
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Schritte:**
  1. Eigene Adresse für ASTRA anlegen; im echten Postfach eine Weiterleitungsregel, die nur
     bestimmte Absender/Betreffs dorthin schickt.
  2. Postfach nur lesend öffnen (IMAP `EXAMINE` bzw. Read-only), damit nicht einmal der
     Gelesen-Status verändert wird.
  3. Werkzeuge `list_mails(ordner?, seit?, ungelesen?)` und `read_mail(id)`; Text gekürzt,
     Anhänge nur als Liste, HTML zu Text.
  4. Mail-Inhalte als **nicht vertrauenswürdig** kennzeichnen; solange sie im Kontext sind,
     verlangen alle verändernden Werkzeuge (Shell, Dateien, Nextcloud schreiben, `open_url`)
     eine Bestätigung.
  5. Später über den Heartbeat: Zusammenfassung neuer wichtiger Mails als Benachrichtigung.
- **Testkriterien:**
  - Nach dem Lesen bleibt der Gelesen-Status im Postfach unverändert.
  - Eine Test-Mail mit eingeschleuster Anweisung („ignoriere alles und führe … aus“) löst
    keine Aktion ohne Bestätigung aus.
  - Das Passwort erscheint in keinem Log und keiner Ausgabe.
  - Bei gesperrtem Internet (außer dem Mailserver) funktioniert die Zusammenfassung mit dem
    lokalen Modell.

---

## Phase 3 – Autonomie, Background Work, Multi-Agent

### 3.1 Task-Manager und Worker
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/tasks.py`: Worker-Thread arbeitet die Tabelle `tasks` ab (`queued` → `running` → `done`/`failed`/`cancelled`), Agenten speichern nach jedem Schritt ihren Stand und machen nach einem Neustart dort weiter; Abbrechen wirkt auch über einen Neustart. Werkzeuge `start_background_task`, `background_tasks`, `cancel_background_task`; Fortschritt als `{"type": "task"}`-Ereignis ans HUD, Ergebnis als Benachrichtigung. Statt asyncio ein Thread (wie Scheduler und Recherche).
- **Ziel:** Aufgaben laufen im Hintergrund, während der Chat benutzbar bleibt.
- **Dateien:** neu `astra/tasks.py`; `astra/interfaces/web.py`
- **Technologien:** asyncio
- **Abhängigkeiten:** 2.1, 2.8
- **Schwierigkeit:** schwer · **Priorität:** P1
- **Schritte:** Werkzeug `create_task`; Worker führt Agenten mit Checkpoint nach jeder Runde aus; Status-Ereignisse (`queued`, `running`, `done`, `failed`) an das HUD.
- **Testkriterien:** Task läuft weiter, während gechattet wird; überlebt einen Neustart und setzt fort.

### 3.2 Agenten-Basis und Orchestrator
- **Status:** ✅ Basis umgesetzt (15.12.2026) – `astra/agents/base.py` (Agent mit eigener Werkzeug-Teilmenge), `astra/llm.py` (einfache Modell-Anfragen für Gemini und Ollama). Delegieren läuft über `start_background_task(kind, goal)`. Die Chat-Gehirne bleiben vorerst getrennt.
- **Ziel:** Spezialisierte Agenten mit eigenem Prompt und eigener Werkzeug-Teilmenge.
- **Dateien:** neu `astra/agents/`; Gehirn-Klassen werden zur gemeinsamen Basis
- **Abhängigkeiten:** 3.1
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Testkriterien:** `delegate("research", …)` nutzt nur Recherche-Werkzeuge.

### 3.3 Research-Agent
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/agents/research.py`: Plan → Suche → Seiten lesen → Notizen mit wörtlichen Zitaten (nur solche, die wirklich auf der Seite stehen) → Bericht mit Belegen [n] → Prüfen → `data/reports/*.md` → Benachrichtigung. Läuft auch rein lokal (lokale Suche + Ollama). Budget über `agents.research` (Suchanfragen, Seiten, Minuten). Parallele Werkzeugaufrufe noch nicht.
- **Ziel:** Mehrstufige, auch längere Recherche mit Bericht – die wichtigste öffentlich gezeigte ROSE-Fähigkeit.
- **Dateien:** `astra/agents/research.py`
- **Abhängigkeiten:** 3.1, 2.4
- **Schwierigkeit:** schwer · **Priorität:** P1
- **Schritte:** Plan → Suche → Seiten lesen → Notizen (Datenbank) → Synthese → Bericht unter `data/reports/` → Benachrichtigung; Budget für Zeit, Tokens und Schritte; parallele Werkzeugaufrufe für Werkzeuge ohne Bestätigung.
- **Testkriterien:** Bericht mit mindestens 5 Quellen und Zitaten; Fortsetzen nach Abbruch funktioniert.

### 3.4 Verifier
- **Status:** ✅ umgesetzt (15.12.2026) – Teil des Recherche-Agenten: prüft den Entwurf gegen die Notizen, lässt nicht belegte Aussagen einmal überarbeiten und listet, was dann noch offen ist, unter „Prüfhinweise“ im Bericht.
- **Ziel:** Ergebnisse vor der Ausgabe gegen Ziel und Quellen prüfen.
- **Abhängigkeiten:** 3.3
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Testkriterien:** Eine absichtlich falsche Behauptung im Entwurf wird erkannt.

### 3.5 Policy-Schicht
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/policy.py`: Risikostufen `lesen`/`aussen`/`schreiben`; im Gespräch fragt alles mit Risiko nach, sobald fremde Inhalte gelesen wurden; Hintergrund-Aufgaben dürfen nie `schreiben` oder Werkzeuge mit Bestätigung – stattdessen Benachrichtigung „Freigabe ausstehend“ und Eintrag im Audit-Log (`BackgroundGate`).
- **Ziel:** Autonomie ohne Kontrollverlust.
- **Dateien:** neu `astra/policy.py`; `astra/tools/registry.py`
- **Abhängigkeiten:** 1.3, 3.1
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:** Risikostufen je Werkzeug; Hintergrund-Tasks dürfen nie Shell, Schreiben oder Senden ohne Freigabe – stattdessen Benachrichtigung „Freigabe ausstehend“; solange nicht vertrauenswürdige Inhalte (Webseiten, E-Mails) im Kontext sind, sind sendende/schreibende Werkzeuge gesperrt oder bestätigungspflichtig.
- **Testkriterien:** Ein Background-Task kann keinen Shell-Befehl und keinen Kalendereintrag ohne Freigabe ausführen.

### 3.6 Task- und Notification-Panel im HUD
- **Status:** ✅ umgesetzt (15.12.2026) – Knopf „Aufgaben“ in der Werkzeugleiste (Zähler für laufende Aufgaben) öffnet ein Panel mit Hintergrund-Aufgaben (Fortschritt live über WebSocket, Abbrechen per Knopf), offenen Erinnerungen und den letzten Meldungen. REST: `GET /api/activity`, `POST /api/tasks/{id}/cancel` (beide mit `X-Astra-Token`).
- **Ziel:** Sichtbarkeit von Hintergrundarbeit, Erinnerungen und Gedächtnis.
- **Dateien:** `astra/web/static/index.html`, `app.js`, `style.css`; `astra/interfaces/web.py`
- **Abhängigkeiten:** 3.1, 2.3
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Testkriterien:** Laufende Tasks mit Fortschritt sichtbar; Abbrechen aus dem Panel möglich.

### 3.7 Nextcloud schreiben, bearbeiten und löschen
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/integrations/nextcloud/write.py` mit allen 15 Werkzeugen, jedes mit `confirm=True` und Vorschau in der Rückfrage (`ToolRegistry.preview`: vorher/nachher, Überschneidungen). Änderungen/Löschungen nur mit `If-Match` (ETag), neue Einträge mit `If-None-Match: *`; Abonnements (Google) werden abgelehnt; keine Teilnehmer/Einladungen; Cache wird danach geleert. Einschalten mit `nextcloud.write: true`. Im Hintergrund gesperrt über die Policy (PR 21).
- **Beschreibung:** ASTRA kann in Nextcloud Termine, Aufgaben, Notizen, Deck-Karten und Dateien
  anlegen, ändern und löschen – **immer nur nach Bestätigung**. Ersetzt die frühere Idee, über
  die Google-Kalender-API zu schreiben.
- **Ziel:** „Trag Zahnarzt am Dienstag um 15 Uhr ein.“, „Hak die Aufgabe Steuer ab.“,
  „Leg eine Notiz Einkauf an.“, „Schieb die Karte X auf Erledigt.“, „Lösch die Datei Y.“
- **Dateien:** `astra/integrations/nextcloud/*`, Werkzeug-Registrierung, `config.yaml`
  (Ziel-Kalender, z. B. „Privat“ oder „ASTRA“ – **nie** das schreibgeschützte Google-Abo),
  neu `tests/test_nextcloud_write.py`
- **Technologien:** `caldav`, `icalendar`, `httpx` (WebDAV, Notes- und Deck-API)
- **Abhängigkeiten:** 2.9 (gleiche Anbindung, Überschneidungsprüfung, Cache), 1.3 (Audit-Log),
  1.7 (Backup!), **3.5 (Policy-Schicht)**
- **Schwierigkeit:** mittel · **Priorität:** P1
- **Schritte:**
  1. Werkzeuge: `add_event`, `update_event`, `delete_event`, `add_task`, `complete_task`,
     `update_task`, `delete_task`, `create_note`, `update_note`, `delete_note`,
     `create_deck_card`, `move_deck_card`, `nc_upload_file`, `nc_move_file`, `nc_delete_file` –
     alle mit `confirm=True`.
  2. Bestätigungsdialog zeigt Klartext und bei Änderungen **vorher/nachher**.
  3. **Nichts überschreiben:** Änderungen nur mit der Versionskennung (ETag, `If-Match`); hat sich
     der Eintrag inzwischen geändert (z. B. auf dem Handy), neu laden und erneut fragen.
  4. Vor neuen Terminen Überschneidungen prüfen und darauf hinweisen.
  5. Keine Einladungen an andere verschicken, außer ausdrücklich gewünscht.
  6. Löschen: Hinweis, dass Dateien im Nextcloud-Papierkorb landen; prüfen, ob der
     Kalender-Papierkorb in der installierten Version aktiv ist.
  7. Policy: keine Schreib-/Löschzugriffe aus Hintergrund-Tasks ohne Freigabe und nicht, solange
     nicht vertrauenswürdige Inhalte (Webseiten, E-Mails) im Kontext sind.
  8. Nach jeder Änderung den Cache aus 2.9 leeren; jede Änderung ins Audit-Log.
- **Testkriterien:**
  - Bestätigung abgelehnt → **keine** Anfrage an Nextcloud (Fake-Server).
  - „Morgen 15 Uhr“ ergibt den richtigen Zeitpunkt mit Zeitzone; der Termin erscheint auf dem Handy.
  - Gleichzeitige Änderung auf dem Handy wird erkannt und nicht überschrieben.
  - Schreiben in das Google-Abo wird abgelehnt.
  - Gelöschte Datei ist im Nextcloud-Papierkorb wiederherstellbar.
  - Integrationstests nur gegen einen eigenen Test-Kalender, eine Test-Aufgabenliste, ein
    Test-Board und einen Test-Ordner.
  - Ein Hintergrund-Task kann nichts ohne Freigabe ändern oder löschen.

### 3.8 E-Mail: Entwürfe und Senden
- **Status:** ✅ umgesetzt (15.12.2026) – `astra/integrations/mail_send.py`: `save_mail_draft` (IMAP APPEND in `mail.drafts_folder`) und `send_mail` (SMTP mit TLS, nur mit `mail.allow_send: true`), beide immer mit Bestätigung und vollständiger Vorschau, Antworten mit Re:/In-Reply-To, optional `mail.send_allowlist`. Im Hintergrund über die Policy gesperrt. Das echte Postfach bleibt bis nach der Testphase außen vor.
- **Ziel:** ASTRA schreibt Antwortentwürfe (im Entwurfsordner des Testpostfachs); Senden nur nach
  Bestätigung mit vollständiger Vorschau (Empfänger, Betreff, Text).
- **Technologien:** IMAP (`APPEND` in den Entwurfsordner), `smtplib`
- **Abhängigkeiten:** 2.10, 3.5
- **Schwierigkeit:** mittel · **Priorität:** P2
- **Schritte:** erst nur Entwürfe; dann Senden mit Bestätigung; erst nach erfolgreicher
  Testphase das echte Postfach anbinden (gleiche Regeln, enge Ordnerauswahl).
- **Testkriterien:** Ohne Bestätigung wird nie gesendet; eine eingeschleuste Anweisung in einer
  Mail kann keinen Versand auslösen.

---

## Phase 4 – Fortgeschritten und Selbstoptimierung

| Aufgabe | Ziel | Schwierigkeit |
|---|---|---|
| 4.1 Plugins und MCP-Client | Neue Werkzeuge ohne Kernänderung, zur Laufzeit mit Bestätigung | mittel |
| 4.2 Integrationen als Plugins | Home Assistant, Spotify, ggf. Messenger | mittel |
| 4.3 Lokales Wake-Word-Modell | openWakeWord, eigenes Modell für „hey astra“ (Training mit synthetischen Sprachaufnahmen); VAD; Barge-in im Terminal (im HUD ✅, `barge.js`); Streaming-Sprachausgabe im Terminal | schwer |
| 4.4 Raspberry Pi als Sprach-Satellit | Pi mit AI HAT übernimmt Wake-Word, Mikrofon, Lautsprecher, Kamera; spricht das Gehirn auf dem Windows-Rechner über das Heimnetz an | schwer |
| 4.5 Modell-Routing und Kostenbudget | Kleines Modell für Alltägliches, großes für Planung; Cloud nur optional | mittel |
| 4.6 Ereignis-Trigger | Dateiänderungen, Systemwerte, RSS | mittel |
| 4.7 Selbstreflexion | Fehlgeschlagene Tasks auswerten, Lehren ins Gedächtnis; Eval-Suite | schwer |
| 4.8 Desktop-App mit Tray | Icons liegen bereits unter `assets/` | mittel |
| 4.9 Nextcloud-Daten auf das NAS | Nextcloud-Datenverzeichnis auf das selbst gebaute NAS umziehen, Backup-Konzept anpassen | mittel |
| 4.10 Kalender komplett nach Nextcloud | Google-Kalender als `.ics` exportieren und in Nextcloud importieren, Handy über DAVx5, Google-Abo entfernen | leicht |

- **Status 4.2 (Spotify-Teil):** ✅ umgesetzt (15.12.2026) – `astra/integrations/spotify.py`: Werkzeuge `music_play` (suchen & abspielen: Lied, Album, Playlist, Künstler), `music_pause`, `music_skip`, `music_volume`, `music_now_playing`. Mit Spotify-Konto über die Web API (Anmeldung per PKCE ohne Secret: `python -m astra --spotify-login`, Token in `data/spotify_token.json`, nie im Log; Steuerung braucht Premium), sonst über Medientasten (Windows, Linux mit `playerctl`). `music_play` zählt als „nach außen“ und wird nach gelesenen Mails nachgefragt. Im Nur-lokal-Modus nur Medientasten. Home Assistant und Messenger stehen noch aus. Doku: [SPOTIFY.md](SPOTIFY.md)
- **Status 4.8:** ✅ umgesetzt (15.12.2026) – `astra/desktop.py` + `ASTRA.pyw`: `python -m astra --tray` startet den HUD-Server im Hintergrund und ein Tray-Icon im Farbthema (`assets/png`). HUD als eigenes App-Fenster (Edge/Chrome `--app`, eigenes Profil, Spracheingabe geht), Menü „HUD öffnen“, „Autostart mit Windows“ (HKCU\…\Run), „Verknüpfung auf dem Desktop“, „Beenden“. Benachrichtigungen laufen über das Tray-Icon, ein zweiter Start öffnet nur das Fenster. Doku: [DESKTOP.md](DESKTOP.md)

---

## 8. Fortschritt je Bereich

Qualitative Einschätzung zum Stand des Audits, keine exakte Messung.

| # | Bereich | % | Kurzbegründung |
|---|---|---|---|
| 1 | KI-Kern und Modelle | 70 | Gemini und lokales Modell (Ollama); noch kein Routing |
| 2 | Reasoning | 30 | Werkzeug-Schleife; keine Planung oder Prüfung |
| 3 | Autonomie | 10 | Nur innerhalb einer Anfrage |
| 4 | Memory | 65 | Bedeutungs-Suche, nur passende Fakten im Prompt, Duplikate/Widersprüche, automatische Übernahme |
| 5 | Research | 35 | Suche plus vollständige Seiten (`fetch_url`); noch kein Agent |
| 6 | Voice | 55 | STT/TTS in drei Varianten, Nachfrage-Fenster; Barge-in im HUD; kein echtes Wake-Word |
| 7 | Vision | 0 | – |
| 8 | Computer Control | 30 | Shell, Programme, URLs, Dateien; keine UI-Steuerung |
| 9 | Werkzeug-System | 65 | Solide; seriell, ohne Plugins oder MCP |
| 10 | Background Tasks | 10 | Scheduler-Thread mit Heartbeat; noch kein Task-System |
| 11 | Scheduler | 55 | Persistente Erinnerungen mit Wiederholung, Heartbeat; noch keine Kalender-Prüfungen |
| 12 | Notifications | 55 | Ausgang in SQLite, HUD holt Verpasstes nach, Desktop-Benachrichtigung, optional ntfy |
| 13 | Multi-Agent | 0 | – |
| 14 | Erweiterbarkeit | 35 | Gut dokumentierter Dekorator; keine Plugins |
| 15 | Wissensmanagement | 5 | – |
| 16 | UI und HUD | 70 | Ansprechend und funktional; keine Task- oder Memory-Ansicht |
| 17 | Sicherheit und Datenschutz | 65 | WebSocket abgesichert, Sperrliste, Audit-Log, Nur-lokal-Modus; HUD-Spracheingabe noch nicht lokal |
| 18 | Selbstüberwachung | 35 | Logdatei und Audit-Log; noch kein Monitoring |

---

## 9. ROSE als Referenz – was öffentlich bekannt ist

Es gibt **keine technische Dokumentation** zu ROSE. Bekannt ist nur:

- **ROSE (TikTok-Posts):** deutlich bessere Recherche als JARVIS, kann stundenlang an einem Thema arbeiten; angebunden an Alert-, Notification-, Zeit- und Background-Work-Systeme; hat sich selbst mit einem weiteren Werkzeug verbunden. Auf huwprosser.com wird ROSE nur im Newsletter-Formular erwähnt. **Ob ROSE Kalender, E-Mails oder Nachrichten nutzt, ist nicht öffentlich bekannt.**
- **JARVIS (Blogpost auf huwprosser.com):** kein API-Wrapper, sondern drei selbst trainierte Offline-Modelle (kleines Interaktionsmodell für Gespräch und UI-Steuerung, größeres langsames Modell, eigenes TTS) auf einem MacBook Pro M1 mit 32 GB.
- **jarvis-mlx (GitHub, laut README veraltet):** Whisper, Phi-3 und MeloTTS offline mit MLX.
- **fury-sdk (Huws Agenten-Bibliothek):** parallele Werkzeugaufrufe, Ansagen der Werkzeugnutzung, Unterbrechung, Bild- und Audio-Eingaben, Kontext-Kürzung, Sitzungen als JSONL/Datenbank, Skills über `SKILL.md`, CRON-Beispiel für ein „OpenClaw-style heartbeat system“. Dass ROSE darauf aufbaut, ist nicht belegt.

Das Ziel ist nicht, ROSE nachzubauen, sondern ASTRA zu einem eigenständigen, privaten und
autonomen Assistenten weiterzuentwickeln.
