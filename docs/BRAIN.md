# ASTRA BRAIN verbinden

ASTRA BRAIN (eigenes Repo **A.S.T.R.A-Brain**) ist dein Wissensnetz: Wissen, Projekte, Ideen
und Notizen mit Verknüpfungen. ASTRA spricht es über die REST-API an. Alles bleibt im Haus:
das Brain lauscht standardmäßig nur auf `127.0.0.1`.

## 1. Brain starten

Im Brain-Ordner (einmalig `scripts/setup.sh` bzw. die Windows-Variante aus dessen README):

```bash
./scripts/start.sh            # Windows: start.bat
```

Test im Browser: <http://127.0.0.1:8000/api/v1/health> → `{"status":"ok", ...}`

## 2. Schlüssel für ASTRA erstellen

Im Brain-Ordner:

```bash
python scripts/keys.py create ASTRA --actor astra \
  --scopes read,write,delete,execute --confirm delete,execute \
  --write-types memory,idea,experience
```

- `--write-types` sorgt dafür, dass ASTRA **nur** Erinnerungen, Ideen und Erfahrungen anlegen
  darf – dein geprüftes Wissen, Regeln und Funktionen bleiben unantastbar.
- `--confirm delete,execute`: Löschen und Ausführen wartet im Brain auf deine Freigabe.

Der Schlüssel (`ab_…`) wird **nur einmal** angezeigt. Trag ihn in ASTRAs `.env` ein:

```
ASTRA_BRAIN_KEY=ab_...
```

## 3. In ASTRA einschalten

`config.yaml`:

```yaml
brain:
  enabled: true
  url: "http://127.0.0.1:8000"
  functions: false     # true = Brain-Funktionen ausführen (immer mit Bestätigung)
```

ASTRA neu starten. Fertig.

## Was ASTRA dann kann

| Werkzeug | Was passiert | Bestätigung |
|---|---|---|
| `brain_search` | Hybrid-Suche (Text + Bedeutung + Verknüpfungen) | – |
| `brain_read` | Eintrag mit Inhalt und direkten Verknüpfungen lesen | – |
| `brain_remember` | Neuen Eintrag anlegen oder vorhandenen ergänzen | nur in „belasteten“ Gesprächen* |
| `brain_link` | Zwei Einträge verknüpfen (`origin: astra`, Sicherheit 0,6) | nur in „belasteten“ Gesprächen* |
| `brain_functions` / `brain_run_function` | Brain-Funktionen auflisten / ausführen (nur mit `functions: true`) | immer |

Bestätigt wird per Sprache: ASTRA fragt laut, du sagst „ja“ oder „nein“ (siehe README,
„Bestätigen per Sprache“).

\* Hat ASTRA im Gespräch fremde Inhalte gelesen (Web, Mails, Dateien – und auch Brain-Inhalte,
weil darin z. B. kopierte Webtexte stehen können), fragt sie vor jedem Schreiben nach.
Hintergrund-Aufgaben dürfen gar nicht ins Brain schreiben.

Beispiele: „Was weiß ich über mein Projekt Fabrik?“, „Merk dir im Brain: Idee – Solaranlage
aufs Garagendach“, „Verknüpf das mit dem Eintrag Garage“.

## Treffer im Dashboard – schnell und ohne Gemini

Fragen wie diese beantwortet ASTRA **direkt aus dem Brain**, ganz ohne Sprachmodell. Das kostet
keine Gemini-Anfrage und ist in Sekundenbruchteilen fertig:

- „Was weiß ich über das Projekt Fabrik?“
- „Such im Brain nach Garage“ / „Durchsuch mein Brain nach Kosten“
- „Was steht im Brain über Python?“
- „Zeig mir aus dem Brain alles über Urlaub“ / „Hol mir die Fabrik aus dem Brain raus“
- „Brain: Kündigung“

Die Treffer öffnen sich im **Recherche-Dashboard** des HUD: eine Kachel pro Eintrag (Art,
Schlagwörter, Inhalt, Verknüpfungen, unbestätigte Einträge sind markiert), dazu die Anzahl der
Treffer. ASTRA liest eine kurze Zusammenfassung vor, die nur aus den Brain-Daten gebaut wird.
Die Ansicht landet auch im **Verlauf** des Dashboards. Rückfragen („Erzähl mehr zum zweiten“)
gehen danach wie gewohnt an das Sprachmodell, das die Antwort kennt.

Sucht das Sprachmodell bei anderen Formulierungen selbst im Brain, öffnet sich das Dashboard
ebenfalls – die Antwort spricht dann das Modell.

„Was weißt **du** über …“ bleibt bewusst eine Frage an ASTRA (Allgemeinwissen), nicht ans Brain.

```yaml
brain:
  dashboard: true        # Treffer im Recherche-Dashboard zeigen
  schnellsuche: true     # die Sätze oben ohne Gemini beantworten
  ansicht_treffer: 30    # höchstens so viele Einträge im Dashboard (1–100)
```

## Regeln, die ASTRA einhält

- Neues ist nie „verified“: Ideen werden `hypothesis`, alles andere `ai_suggestion`. Du
  bestätigst Einträge im Brain selbst.
- Quelle wird gesetzt („ASTRA-Gespräch TT.MM.JJJJ“).
- Doppelte werden abgelehnt: Gibt es schon einen ähnlichen Eintrag, nennt ASTRA die Kandidaten
  und fragt, ob sie den vorhandenen ergänzen soll.
- Kurze persönliche Fakten („mein Lieblingsessen …“) landen weiter in ASTRAs eigenem
  Gedächtnis (`remember`); ins Brain nur, wenn du es sagst.

## Brain auf einem anderen Rechner (z. B. Raspberry Pi)

Das Brain bleibt auf `127.0.0.1`; davor kommt ein Reverse-Proxy mit TLS (z. B. Caddy mit
`tls internal`, siehe Brain-Doku). In ASTRA dann:

```yaml
brain:
  url: "https://brain.local"
  ca_file: "data/caddy-root.crt"   # Stammzertifikat von Caddy, die Prüfung bleibt immer an
```

Unverschlüsseltes `http://` akzeptiert ASTRA nur für Adressen auf diesem Rechner oder im
Heimnetz. Im Nur-lokal-Modus (`privacy.local_only`) muss das Brain im Heimnetz liegen.

## Fehlerbehebung

| Meldung | Lösung |
|---|---|
| „ASTRA BRAIN ist nicht erreichbar“ | Brain starten, `brain.url` prüfen |
| „lehnt den Schlüssel ab“ | `ASTRA_BRAIN_KEY` in der `.env` prüfen (abgelaufen/widerrufen?) |
| „Keine Berechtigung im Brain“ | Schlüssel-Rechte (`--scopes`, `--write-types`) prüfen |
| „bremst gerade“ | Ratenlimit des Brain – kurz warten |
| Keine `brain_…`-Werkzeuge | `brain.enabled: true` und Schlüssel gesetzt? Log beim Start ansehen |
