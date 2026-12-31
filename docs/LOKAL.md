# Lokaler Modus – ASTRA ohne Cloud

Im lokalen Modus läuft das Sprachmodell auf deinem eigenen Rechner. Gespräche, Gedächtnis,
gelesene Dateien und Erinnerungen verlassen das Haus nicht. Nach außen geht nur, was du
ausdrücklich willst: die **Suchbegriffe** einer Websuche.

| Teil | Cloud-Modus | Lokaler Modus |
|---|---|---|
| Gehirn | Google Gemini | Ollama (z. B. Qwen3) |
| Spracherkennung (Sprachmodus) | Google | Whisper (`faster-whisper`) |
| Sprachausgabe (Sprachmodus) | Microsoft edge-tts | Piper oder Stimme von Windows |
| Websuche | Gemini + Google | SearXNG (eigener Server) oder DuckDuckGo, nur Suchbegriffe |
| HUD-Spracheingabe | Browser (geht an Google) | Whisper auf diesem Rechner (`voice.web_stt: "server"`) |
| HUD-Stimme | Browser-Stimmen | Piper, sonst nur lokale Browser-Stimmen |

## 1. Ollama installieren

1. Ollama für Windows von <https://ollama.com/download> installieren (läuft danach im Hintergrund).
2. Ein Modell laden, das **Werkzeuge** kann. Richtwerte nach Grafikkarten-Speicher:

   | Grafikkarte (VRAM) | Modell | Befehl |
   |---|---|---|
   | ohne / bis 8 GB | `qwen3:8b` | `ollama pull qwen3:8b` |
   | 12–16 GB | `qwen3:14b` | `ollama pull qwen3:14b` |
   | 24 GB und mehr | `qwen3:32b` | `ollama pull qwen3:32b` |

   Ohne passende Grafikkarte läuft das Modell auf dem Prozessor – das geht, ist aber langsam.
3. Prüfen: `python -m astra --models` zeigt die installierten Modelle (wenn `provider: "ollama"`).

## 2. ASTRA umstellen

In `config.yaml`:

```yaml
provider: "ollama"

privacy:
  local_only: true      # sorgt dafür, dass nichts Privates hinausgeht

ollama:
  model: "qwen3:8b"
```

`local_only: true` stellt automatisch um: Spracherkennung auf Whisper, Sprachausgabe auf
Piper (oder die Windows-Stimme), Handy-Benachrichtigungen nur an einen Server im Heimnetz.
Ist `provider` nicht `ollama`, startet ASTRA gar nicht erst – so kann nichts versehentlich
in die Cloud gehen.

## 3. Sprache lokal (für `python -m astra --voice`)

```
pip install -r requirements-voice.txt
pip install faster-whisper piper-tts
```

**Piper-Stimme** laden (im ASTRA-Ordner ausführen, piper-tts ab 1.9):

```
python -m piper_tts.download_voices de_DE-thorsten-medium --data-dir data/piper
```

Das legt `de_DE-thorsten-medium.onnx` und `de_DE-thorsten-medium.onnx.json` nach `data/piper/`
(Pfad in `voice.piper_model`). Andere Stimmen zum Anhören: <https://rhasspy.github.io/piper-samples>.
Fehlt die Stimme, nimmt ASTRA im Sprachmodus automatisch die Windows-Stimme.

**Andere Sprachen (Übersetzer):** Jede Sprache braucht eine eigene Stimme. Entweder eine weitere
Piper-Stimme laden und eintragen, oder in Windows unter *Zeit und Sprache → Spracherkennung* eine
Stimme der Sprache hinzufügen. Fehlt sie, zeigt ASTRA die Übersetzung nur an.

```yaml
voice:
  piper_stimmen: {es: "data/piper/es_ES-davefx-medium.onnx"}
```

## 4. Websuche ohne Google (optional)

Am privatesten ist eine eigene [SearXNG](https://docs.searxng.org/)-Instanz, z. B. auf dem
Raspberry Pi. In den SearXNG-Einstellungen das Format `json` erlauben und in `config.yaml`
eintragen:

```yaml
search:
  searxng_url: "http://pi.lan:8888"
```

Ohne SearXNG sucht ASTRA bei DuckDuckGo. Abschalten: `ollama.web_search: false`.

## 5. Bilder und Bildschirm lokal (optional)

Für „Was ist auf meinem Bildschirm?“ und angehängte Bilder braucht es ein Modell, das Bilder
versteht:

```
ollama pull qwen2.5vl:7b
```

```yaml
ollama:
  vision_model: "qwen2.5vl:7b"
```

PDFs werden lokal ohne Modell mit `pypdf` als Text gelesen. Jedes Bildschirmfoto musst du bestätigen.

## Was (noch) nicht lokal geht

- **Recherche-Agent** („recherchiere …“): braucht derzeit Gemini und ist im lokalen Modus aus.

## Spracheingabe im HUD

Im Nur-lokal-Modus nimmt das HUD selbst auf und schickt die Aufnahme nur an ASTRA, wo Whisper
sie erkennt (`pip install faster-whisper`). Das geht auch ohne Nur-lokal-Modus mit
`voice.web_stt: "server"`. Das Aktivierungswort funktioniert weiter: aufgenommen und erkannt
wird nur, was nach Sprache klingt. Das Whisper-Modell (`voice.whisper_model`) wird beim
ersten Mal heruntergeladen; danach läuft alles offline.

## Piper-Stimme im HUD

Mit `voice.web_tts: "server"` erzeugt Piper auch im HUD die Stimme – auf diesem Rechner, ohne
Internet und in jedem Browser gleich. Paket und Stimme wie in Abschnitt 3 einrichten, dann:

```yaml
voice:
  web_tts: "server"
  piper_speed: 1.0      # Tempo (web_rate und web_pitch gelten nur für Browser-Stimmen)
```

Im Nur-lokal-Modus geht das von selbst an, sobald beides da ist. Unter *Optionen → Stimme* kannst du
jederzeit zwischen „Piper (lokal)“ und den Browser-Stimmen wechseln. Klappt Piper nicht, sagt das HUD
einmal warum und spricht mit der Browser-Stimme weiter. Übersetzungen spricht Piper in den Sprachen aus
`voice.piper_stimmen`, alle anderen der Browser.

## Prüfen, dass nichts hinausgeht

Internet am Router oder in der Windows-Firewall für Python sperren (Ollama läuft lokal):
Chat, Werkzeuge, Gedächtnis, Erinnerungen und der Sprachmodus funktionieren weiter. Nur die
Websuche meldet dann, dass sie nichts erreicht.
