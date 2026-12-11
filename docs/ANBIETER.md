# KI-Anbieter: Gemini und Claude

ASTRA kann zwei verschiedene „Gehirne“ benutzen. Alles andere – Oberfläche, Stimme,
Werkzeuge, Gedächtnis, Grafiken – bleibt gleich.

| | **Google Gemini** (aktiv) | **Anthropic Claude** (auskommentiert) |
|---|---|---|
| Code | `astra/brain_gemini.py` | `astra/brain_claude.py` |
| Schlüssel | `GEMINI_API_KEY` von <https://aistudio.google.com/apikey> | `ANTHROPIC_API_KEY` oder `ant auth login` |
| Websuche | Google-Suche (als Werkzeug `web_search`) | Claudes eingebaute Websuche |
| Kosten | kostenlose Stufe mit Limits, danach nach Verbrauch | nach Verbrauch |

Aktuelle Preise und Limits: Gemini <https://ai.google.dev/gemini-api/docs/pricing> ·
Claude <https://platform.claude.com/docs/en/about-claude/pricing>

> **Datenschutz-Hinweis:** Bei kostenlosen Diensten können die Bedingungen erlauben, dass Eingaben
> zur Verbesserung der Produkte genutzt werden. Lies die aktuellen Gemini-API-Nutzungsbedingungen,
> bevor du ASTRA private Dinge erzählst.

---

## Gemini einrichten (Standard)

1. Auf <https://aistudio.google.com/apikey> mit deinem Google-Konto anmelden und
   **„API-Schlüssel erstellen“** klicken.
2. `.env.example` nach `.env` kopieren und eintragen:
   ```
   GEMINI_API_KEY=dein-schlüssel
   ```
3. ASTRA starten (`start.bat` / `./start.sh`).

### Modell wählen

In `config.yaml`:
```yaml
gemini:
  model: "gemini-flash-latest"
```
Alle Modelle, die dein Schlüssel nutzen kann, zeigt:
```bash
python -m astra --models
```
- `gemini-flash-latest` – zeigt immer auf das aktuelle Flash-Modell: schnell und günstig. Guter Standard.
- `gemini-flash-lite-latest` – noch günstiger, etwas weniger klug.
- `gemini-pro-latest` – klüger, aber teurer und langsamer.

Die `-latest`-Namen wandern automatisch auf neue Modelle. Wenn du ein festes Verhalten
willst, trag eine genaue Modell-ID aus `--models` ein.

---

## Zurück zu Claude wechseln

Der Claude-Code ist vollständig erhalten und getestet, nur auskommentiert.

1. **`astra/brain_claude.py`**: bei allen Zeilen unter dem Kopf-Kommentar das führende `# `
   entfernen. In VS Code: alles ab der ersten Code-Zeile markieren → `Strg+K`, `Strg+U`.
2. **`astra/brain.py`**: die drei Stellen mit `CLAUDE (auskommentiert)` einkommentieren.
3. **`requirements.txt`**: `# anthropic>=2.20` → `anthropic>=2.20`, dann
   `pip install -r requirements.txt`.
4. **`config.yaml`**: `provider: "claude"` setzen und den Abschnitt `# claude:` einkommentieren.
5. **`.env`**: `ANTHROPIC_API_KEY=…` eintragen (oder einmal `ant auth login`).
6. **`astra/__main__.py`**: in `check_credentials` gibt es nur eine Prüfung für Gemini – für
   Claude ist keine nötig.
7. Optional: in `tests/test_astra.py` den Block „CLAUDE-TESTS“ einkommentieren.

Danach kannst du jederzeit nur über `provider:` in `config.yaml` zwischen beiden wechseln.

**Günstig mit Claude:** `claude.model: "claude-haiku-5-5"` kostet nur einen Bruchteil von Opus.

---

## Wie die Gehirne aufgebaut sind

Beide Klassen (`GeminiBrain`, `ClaudeBrain`) haben dieselbe Schnittstelle:

```python
brain.ask(text, on_text=..., on_status=..., confirm=...) -> str
brain.reset()
```

- Gemeinsamer System-Prompt: `astra/brain_common.py`
- Auswahl per `provider`: `astra/brain.py` → `create_brain(...)`
- Werkzeuge kommen aus derselben Registry (`astra/tools/`) – für Gemini übersetzt
  `registry.gemini_declarations()` sie ins Google-Format.

Einen weiteren Anbieter hinzufügen: neue Datei `astra/brain_xyz.py` mit derselben Schnittstelle
schreiben und in `create_brain` eintragen.
