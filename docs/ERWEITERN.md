# ASTRA erweitern

## 1. Ein neues Werkzeug hinzufügen

Werkzeuge sind normale Python-Funktionen. Öffne `astra/tools/builtin.py` und füge innerhalb von
`build_registry(...)` (vor `return registry`) etwas hinzu:

```python
    @registry.tool(
        "flip_coin",                                   # Name (nur a-z, _)
        "Wirft eine Münze und sagt Kopf oder Zahl.",    # Beschreibung – Claude liest das!
        status="Werfe Münze",                          # Text im HUD während der Ausführung
    )
    def flip_coin() -> str:
        import random
        return random.choice(["Kopf", "Zahl"])
```

Mit Parametern:

```python
    @registry.tool(
        "convert_currency",
        "Rechnet einen Betrag von Euro in eine andere Währung um.",
        properties={
            "amount": {"type": "number", "description": "Betrag in Euro"},
            "currency": {"type": "string", "description": "Zielwährung, z. B. USD",
                         "enum": ["USD", "GBP", "CHF", "JPY"]},
        },
        required=["amount", "currency"],
    )
    def convert_currency(amount: float, currency: str) -> dict:
        rates = {"USD": 1.08, "GBP": 0.85, "CHF": 0.95, "JPY": 160.0}  # Beispielwerte
        return {"ergebnis": round(amount * rates[currency], 2), "waehrung": currency}
```

**Tipps**
- Gute **Beschreibungen** sind das Wichtigste – Claude entscheidet anhand der Beschreibung, wann
  es ein Werkzeug benutzt.
- Gib ein `dict` oder einen `str` zurück. Dicts werden automatisch zu JSON.
- Fehler einfach als Exception werfen – ASTRA meldet sie Claude, und Claude erklärt es dir.
- Alles, was etwas verändert, löscht, kauft oder verschickt, bekommt `confirm=True`.
- Unterstützte Typen im Schema: `string`, `integer`, `number`, `boolean`, `array`, `object`, `enum`.

Danach ASTRA neu starten – fertig.

## 2. Beispiele für größere Erweiterungen

### Smart Home (Home Assistant)
```python
    @registry.tool(
        "set_light",
        "Schaltet ein Licht im Haus ein oder aus.",
        properties={"room": {"type": "string"}, "on": {"type": "boolean"}},
        required=["room", "on"],
    )
    def set_light(room: str, on: bool) -> str:
        import json, os, urllib.request
        url = f"{os.environ['HA_URL']}/api/services/light/{'turn_on' if on else 'turn_off'}"
        req = urllib.request.Request(url, method="POST",
            data=json.dumps({"entity_id": f"light.{room}"}).encode(),
            headers={"Authorization": f"Bearer {os.environ['HA_TOKEN']}",
                     "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5)
        return f"Licht {room} {'an' if on else 'aus'}."
```
`HA_URL` und `HA_TOKEN` in die `.env` eintragen.

### Bildschirm zeigen („Was siehst du?“)
Ein Screenshot kann als Bild an Claude geschickt werden. Werkzeug-Ergebnisse dürfen Bilder
enthalten – dafür in `brain.py` bei `_run_tools` statt Text eine Liste mit
`{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": ...}}`
zurückgeben (z. B. mit `pip install mss`).

### Kalender, E-Mail, Notion & Co.
Viele Dienste bieten **MCP-Server** an. Das Anthropic-SDK kann MCP-Werkzeuge direkt einbinden
(`anthropic.lib.tools.mcp`). Siehe <https://modelcontextprotocol.io>.

## 3. Persönlichkeit ändern

In `config.yaml` → `assistant.personality`. Beispiele:

```yaml
  personality: |
    Du bist förmlich und britisch-höflich, wie ein Butler, mit einem Hauch Ironie.
```
```yaml
  personality: |
    Du bist locker, motivierend und duzt den Benutzer wie ein guter Kumpel.
```

Den kompletten Grund-Prompt findest du in `astra/brain.py` (`BASE_PROMPT`).

## 4. Andere Stimme

Alle deutschen Edge-Stimmen anzeigen:
```bash
pip install edge-tts
edge-tts --list-voices | grep de-
```
Dann in `config.yaml` → `voice.edge_voice` eintragen.

## 5. Anderes Modell oder anderer Anbieter

`config.yaml` → `gemini.model`. Welche Modelle verfügbar sind, zeigt `python -m astra --models`.

| Modell | Wann? |
|---|---|
| `gemini-flash-latest` | Standard – schnell und günstig |
| `gemini-flash-lite-latest` | Noch günstiger, für einfache Befehle |
| `gemini-pro-latest` | Klüger, teurer und langsamer |

Zurück zu Claude oder einen weiteren Anbieter einbauen: [ANBIETER.md](ANBIETER.md)

## 6. Tests

```bash
pip install pytest
python -m pytest -q
```
Die Tests benutzen einen simulierten Claude-Client und kosten nichts.
