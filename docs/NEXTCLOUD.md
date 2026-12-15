# Nextcloud anbinden (nur lesen)

ASTRA kann Termine, Aufgaben, Notizen, Deck-Karten und Dateien aus deiner eigenen Nextcloud lesen.
Ändern kann ASTRA dort noch nichts – das kommt später und dann immer nur mit deiner Bestätigung.

## 1. Benutzer für ASTRA anlegen

1. In Nextcloud als Admin einen eigenen Benutzer **`astra`** anlegen.
2. Als `astra` anmelden → *Persönliche Einstellungen → Sicherheit → Neues App-Passwort erstellen*.
3. Mit deinem eigenen Benutzer die Kalender, Aufgabenlisten, Deck-Boards und Ordner, die ASTRA
   sehen darf, mit `astra` **teilen**. Alles andere bleibt für ASTRA unsichtbar.

Tipp für den Google-Kalender: In Nextcloud-Kalender *„+ Neuer Kalender → Neues Abonnement aus
Link (schreibgeschützt)“* und die **private iCal-Adresse** aus den Google-Kalender-Einstellungen
einfügen, dann mit `astra` teilen. So braucht ASTRA nur eine Anbindung für alle Kalender.

## 2. ASTRA einrichten

`.env` (das Passwort steht **nur** hier, nie in `config.yaml`):

```
NEXTCLOUD_APP_PASSWORD=xxxxx-xxxxx-xxxxx-xxxxx-xxxxx
```

`config.yaml`:

```yaml
nextcloud:
  url: "https://cloud.example.de"   # nur HTTPS
  user: "astra"
  ca_file: ""            # eigene CA im Heimnetz, z. B. "C:/ASTRA/heimnetz-ca.pem"
  calendars: []          # leer = alle geteilten Kalender
  folders: ["/ASTRA"]    # Dateien nur in diesen Ordnern
  reminder_minutes: 15   # Hinweis vor Terminbeginn, 0 = aus
```

Hat deine Nextcloud ein selbst signiertes Zertifikat, trage die Datei deiner eigenen
Zertifizierungsstelle bei `ca_file` ein. Die Zertifikatsprüfung lässt sich bewusst **nicht**
abschalten.

Benötigte Pakete (in `requirements.txt` enthalten): `icalendar`, `recurring-ical-events`, `tzdata`.

## 3. Was ASTRA dann kann

| Frage | Werkzeug |
|---|---|
| „Was habe ich morgen?“, „Was steht diese Woche an?“ | `list_events` |
| „Wann ist mein nächster Termin?“ | `next_event` |
| „Welche Aufgaben sind offen?“ | `list_tasks` |
| „Was steht in meiner Notiz zum Urlaub?“ | `list_notes`, `read_note` |
| „Was liegt im Board Projekte unter In Arbeit?“ | `list_deck_cards` |
| „Welche Dateien liegen im Ordner Rechnungen?“ | `nc_list_files`, `nc_read_file` |

Zusätzlich meldet sich ASTRA `reminder_minutes` vor jedem Termin (jeder Termin nur einmal).

## Sicherheit und Offline

- Das App-Passwort taucht in keinem Log, keiner Fehlermeldung und nicht beim Modell auf.
- Inhalte aus Notizen und Dateien gelten als Daten, nicht als Anweisungen.
- Ist der Pi nicht erreichbar, antwortet ASTRA aus dem Zwischenspeicher `data/cache/nextcloud`
  und sagt dazu, von wann der Stand ist.
- Achtung: Mit Gemini als Anbieter gehen die gelesenen Termine/Notizen an Google. Wer das nicht
  will, nutzt den Nur-lokal-Modus (`docs/LOKAL.md`).
