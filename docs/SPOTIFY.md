# Spotify-Steuerung

„Astra, spiel Lo-Fi“, „Pause“, „nächstes Lied“, „lauter“, „was läuft gerade?“ – ASTRA steuert Musik auf zwei Wegen und wählt selbst den passenden.

| | Ohne Spotify-Konto (Medientasten) | Mit Spotify verbunden (Web API) |
|---|---|---|
| Play/Pause, Weiter, Zurück | ✅ (jeder Player) | ✅ |
| Lauter / Leiser | ✅ (Systemlautstärke) | ✅ (Spotify-Lautstärke) |
| Genaue Lautstärke („auf 30 %“) | – | ✅ |
| Suchen & abspielen (Lied, Album, Playlist, Künstler) | – | ✅ |
| „Was läuft gerade?“ | – | ✅ |
| Voraussetzung | Windows (Linux: `playerctl`) | Spotify **Premium** (Spotify-Regel für die Steuerung) |

## Medientasten (sofort nutzbar)

Nichts einzurichten. ASTRA drückt unter Windows die virtuellen Medientasten – das funktioniert mit dem Spotify-Programm, aber auch mit YouTube im Browser und anderen Playern.

## Mit Spotify verbinden (einmalig, ca. 3 Minuten)

1. Auf <https://developer.spotify.com/dashboard> anmelden → **Create app**.
   - Name/Beschreibung beliebig, z. B. „ASTRA“
   - **Redirect URI:** `http://127.0.0.1:8888/callback` (genau so – Spotify erlaubt `localhost` nicht mehr)
   - API: **Web API** anhaken
2. Die **Client ID** der App kopieren und in `config.yaml` eintragen:
   ```yaml
   spotify:
     client_id: "deine-client-id"
   ```
   (oder in die `.env`: `SPOTIFY_CLIENT_ID=…`). Ein Client-Secret wird **nicht** gebraucht – ASTRA meldet sich per PKCE an.
3. Einmal ausführen:
   ```
   python -m astra --spotify-login
   ```
   Der Browser öffnet sich, du stimmst zu, fertig. Danach ASTRA neu starten.

Solange eine App im „Development mode“ ist, darf sie nur von Konten genutzt werden, die du im Dashboard unter **User Management** einträgst – dein eigenes Konto als Besitzer geht immer.

## Schnellbefehle (ohne KI-Modell)

Kurze Befehle führt ASTRA direkt aus, ohne Gemini zu fragen. Das geht schneller, kostet keine
Anfrage und klappt auch, wenn das Gemini-Tageslimit aufgebraucht ist:

| Beispiel | Wirkung |
|---|---|
| „Nächstes Lied“, „Spiel nächstes Lied“, „Überspring das Lied“ | nächstes Lied |
| „Vorheriges Lied“, „Letztes Lied nochmal“ | vorheriges Lied |
| „Pause“, „Stopp die Musik“, „Musik aus“ | Pause |
| „Spiel weiter“, „Musik wieder an“ | weiterspielen |
| „Lauter“, „etwas leiser“, „viel lauter“, „Lautstärke auf 40“ | Lautstärke |
| „Was läuft gerade?“, „Welches Lied ist das?“ | aktueller Titel |
| „Spiel Lo-Fi Beats **auf Spotify**“ | suchen und abspielen |

Erkannt wird nur, wenn der ganze Satz so ein Befehl ist. Alles andere, z. B. „Spiel Lo-Fi Beats“
ohne „auf Spotify“, beantwortet wie bisher das Modell. Abschalten: `quick_commands: false` in `config.yaml`.

## Sicherheit

- ASTRA bekommt nur die Rechte `user-read-playback-state`, `user-modify-playback-state` und `user-read-currently-playing` – keine Playlists ändern, kein Zugriff auf Profil oder Bibliothek.
- Der Zugangs-Token liegt in `data/spotify_token.json` (wird von Git ignoriert) und erscheint in keinem Log. Abmelden: Datei löschen und unter <https://www.spotify.com/account/apps/> den Zugriff entfernen.
- `music_play` schickt einen Suchbegriff an Spotify. Hat ASTRA im Gespräch vorher E-Mails, Bilder oder Nextcloud-Dateien gelesen, fragt es deshalb vorher nach (Schutz vor eingeschleusten Anweisungen).
- Im Nur-lokal-Modus (`privacy.local_only: true`) gibt es nur die Medientasten.

## Ausschalten

```yaml
spotify:
  enabled: false
```
