# Architektur von A.S.T.R.A

> **Hinweis:** Aktiv ist inzwischen **Google Gemini** (`astra/brain_gemini.py`). Die Abschnitte
> unten zu Claude beschreiben `astra/brain_claude.py`, das auskommentiert ist. Der Ablauf ist bei
> beiden gleich; die Unterschiede stehen am Ende dieser Datei und in [ANBIETER.md](ANBIETER.md).

## Überblick

```
          ┌──────────────┐      ┌──────────────┐      ┌───────────────┐
 Stimme → │  voice/stt   │      │  Web-HUD     │      │  Terminal     │
          └──────┬───────┘      │ (Browser)    │      │  (cli.py)     │
                 │              └──────┬───────┘      └──────┬────────┘
                 │       WebSocket /ws │                     │
                 ▼                     ▼                     ▼
            ┌─────────────────────────────────────────────────────┐
            │                  brain.py (AstraBrain)              │
            │  Verlauf · System-Prompt · Werkzeug-Schleife        │
            └───────┬───────────────────────────────┬─────────────┘
                    │ Claude-API (Streaming)        │ lokale Aufrufe
                    ▼                               ▼
            ┌──────────────┐               ┌─────────────────┐
            │   Claude     │               │ tools/builtin.py│ → System, Dateien,
            │ (+ Websuche) │               │ memory.py       │   Timer, Gedächtnis
            └──────────────┘               └─────────────────┘
```

## Der Ablauf einer Anfrage

1. Die Oberfläche (Terminal, Sprache oder HUD) ruft `brain.ask(text, on_text, on_status, confirm)` auf.
2. `AstraBrain` hängt die Nachricht an den Verlauf und schickt **alles** an Claude
   (`client.beta.messages.stream(...)`). Die Antwort wird **gestreamt** – jedes Textstück geht
   sofort an `on_text`, damit Text erscheint bzw. das HUD schon während der Antwort vorliest.
3. Endet Claudes Antwort mit `stop_reason == "tool_use"`, werden die gewünschten Werkzeuge
   ausgeführt:
   - Eingaben werden gegen das Schema geprüft (`registry.validate`).
   - Werkzeuge mit `confirm=True` rufen vorher `confirm(...)` auf → Dialog im HUD / Frage per Stimme.
   - Das Ergebnis geht als `tool_result` zurück an Claude.
4. Das wiederholt sich, bis Claude mit `end_turn` fertig ist (max. 25 Runden).
5. `pause_turn` (lange Websuche) wird automatisch fortgesetzt.

## Wichtige Details der Claude-Anbindung

| Thema | Umsetzung |
|---|---|
| Modell | `claude-opus-5-5` (änderbar in `config.yaml`) |
| Denken | `thinking: {"type": "adaptive"}` + `output_config.effort` (Standard `low` für schnelle Gespräche) |
| Streaming | `max_tokens: 64000`, Text wird live weitergereicht |
| Prompt-Caching | `cache_control: {"type": "ephemeral"}` – Systemprompt, Werkzeuge und Verlauf werden zwischengespeichert. Darum ist die Werkzeugliste sortiert und der Systemprompt pro Sitzung fest. |
| Websuche | Server-Werkzeug `web_search_20260318` (läuft bei Anthropic) |
| Ablehnungen | `fallbacks: "default"` (Beta `server-side-fallback-2026-07-01`): lehnt das Modell ab, beantwortet automatisch ein Ersatzmodell. Lehnt auch das ab (`stop_reason == "refusal"`), wird der Verlauf auf den Stand vor der Frage zurückgesetzt. |
| Verlauf | Antworten werden **unverändert** (inkl. Denk-Blöcken) an den Verlauf angehängt – nur nach einem Modellwechsel mitten in der Antwort werden Denk-/Werkzeug-Blöcke vor dem `fallback`-Block entfernt, wie die API es verlangt. |
| Werkzeug-Eingaben | `eager_input_streaming: true` → Eingaben kommen schneller; dafür prüft ASTRA sie selbst. Ungültiges JSON → Runde wird wiederholt. |
| Fehler | `friendly_error()` übersetzt API-Fehler in verständliche Hinweise. Bei einem Fehler wird der Verlauf zurückgesetzt, damit er gültig bleibt. |

## Warum kein „Managed Agent“?

Anthropic bietet auch *Managed Agents* an, bei denen die Agenten-Schleife auf Anthropics Servern
läuft. ASTRA steuert aber **deinen** Computer (Programme, Dateien, Mikrofon) und fragt bei
heiklen Aktionen **dich** – deshalb läuft die Schleife bewusst lokal über die Messages-API.

## Web-HUD

- `astra/interfaces/web.py` – FastAPI-Server. Jede Browser-Verbindung bekommt ein eigenes
  `AstraBrain` (eigener Verlauf), das Gedächtnis ist gemeinsam.
- `brain.ask` läuft in einem Thread (`asyncio.to_thread`), Rückmeldungen gehen per
  `run_coroutine_threadsafe` an den WebSocket.
- Bestätigungen: Server sendet `confirm_request`, wartet (max. 120 s) auf `confirm` vom Browser.
- Sprache im Browser: Web Speech API (Erkennung) + `speechSynthesis` (Ausgabe), satzweise
  vorgelesen, während die Antwort noch läuft.
- Ins Wort fallen: `barge.js` vergleicht während der Sprachausgabe den Mikrofon-Pegel mit dem
  erwarteten Echo (Lautstärke der Tonspur + gelernte Kopplung), hält die Ausgabe an
  (`Tts.hold`/`release`) und lässt den Satz erkennen. Jede Nachricht trägt eine Nummer (`turn`);
  Nachzügler einer abgebrochenen Antwort verwirft das HUD daran.
- Farbthemen: CSS-Variablen aus `themes.css` (erzeugt aus `scripts/generate_assets.py`).
- HUD-Kern: `orb.svg` wird vom Generator mit CSS-Variablen statt fester Farben erzeugt und per
  `fetch` direkt ins HTML eingesetzt. Dadurch wechselt die Farbe live mit dem Thema, und die
  Ebenen (`.spin-a` … `.spin-d`, `.core-ring`, `.halo`) lassen sich je nach Zustand per CSS
  unterschiedlich schnell animieren.

## Gemini-Gehirn (aktiv)

| Thema | Umsetzung |
|---|---|
| Auswahl | `astra/brain.py` → `create_brain()` liest `provider` aus `config.yaml` |
| SDK | `google-genai`, `client.models.generate_content_stream(...)` |
| Werkzeuge | `registry.gemini_declarations()` → `FunctionDeclaration` mit JSON-Schema. Das automatische Ausführen des SDKs ist **aus**, weil ASTRA vor heiklen Aktionen nachfragt. |
| Zahlen | Gemini liefert Ganzzahlen als `3.0` → `registry.coerce()` macht daraus wieder `3`. |
| Verlauf | Die Antwort-Teile werden **unverändert** angehängt, inkl. *thought signatures*, die Gemini in Werkzeug-Runden zurückbekommen muss. |
| Websuche | Eigenes Werkzeug `web_search`: eine separate Anfrage mit Google-Suche (funktioniert mit jedem Gemini-Modell). Liefert Text + Quellen. |
| Sicherheitsfilter | Blockierte Antworten (`SAFETY`, `PROHIBITED_CONTENT`, …) → Verlauf wird auf den Stand vor der Frage zurückgesetzt. |
| Fehler | `friendly_error()` übersetzt Schlüssel-, Limit- und Modellfehler. |
