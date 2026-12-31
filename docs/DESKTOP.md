# Desktop-App mit Tray-Icon

ASTRA als richtiges Programm unter Windows: eigenes Fenster, Icon unten rechts in der Taskleiste, läuft im Hintergrund weiter und startet auf Wunsch mit Windows.

## Starten

- **Doppelklick auf `ASTRA.pyw`** im ASTRA-Ordner (ohne Konsolenfenster; nutzt automatisch die `.venv` von `start.bat`), oder `start.bat tray`, oder
- `python -m astra --tray`

Beim ersten Start einmal `pip install -r requirements.txt` ausführen (neu: `pystray`).

## Was passiert

- Unten rechts erscheint das ASTRA-Icon in der Farbe deines HUD-Themas (`web.theme`).
- Das HUD öffnet sich als **eigenes App-Fenster** (Edge oder Chrome im App-Modus, ohne Adressleiste). Es nutzt ein eigenes Profil unter `data/browser-profile` – die Mikrofon-Freigabe bleibt also gespeichert und die Spracheingabe funktioniert wie im Browser.
- **Fenster schließen beendet ASTRA nicht.** Erinnerungen, Timer und Hintergrund-Aufgaben laufen weiter und melden sich als Windows-Benachrichtigung am Tray-Icon. Verpasste Meldungen siehst du beim nächsten Öffnen im HUD.
- Läuft ASTRA schon (z. B. per Autostart), öffnet ein erneuter Doppelklick nur das Fenster. Hast du inzwischen die `.env` oder `config.yaml` geändert (z. B. ein neues Passwort oder eine andere Stimme) oder ein Update geholt, startet er ASTRA stattdessen neu.

## Tray-Menü (Rechtsklick)

| Eintrag | Wirkung |
|---|---|
| **HUD öffnen** | Öffnet das Fenster (auch per Linksklick aufs Icon) |
| **Autostart mit Windows** | Haken setzen = ASTRA startet nach der Anmeldung automatisch im Hintergrund (Eintrag unter `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, keine Admin-Rechte) |
| **Verknüpfung auf dem Desktop** | Legt „ASTRA“ mit dem passenden Icon auf den Desktop |
| **Beenden** | Beendet ASTRA komplett |

## Einstellungen (`config.yaml`)

```yaml
desktop:
  app_window: true      # false = HUD im normalen Standardbrowser öffnen
  open_on_start: true   # false = beim Start nur das Tray-Icon (praktisch beim Autostart)
  notifications: true   # Meldungen am Tray-Icon anzeigen
```

## Probleme

| Problem | Lösung |
|---|---|
| Doppelklick auf `ASTRA.pyw` tut nichts | `.pyw`-Dateien mit „Python“ öffnen lassen, oder `python -m astra --tray` in der Konsole starten, um Fehler zu sehen. Ausgaben stehen in `data/astra-desktop.log`. |
| Kein eigenes Fenster, sondern ein Browser-Tab | Edge/Chrome nicht gefunden – funktioniert trotzdem; sonst `desktop.app_window: false` |
| Fehlender API-Schlüssel | Beim Start per Doppelklick erscheint ein Hinweisfenster – `.env` wie im README einrichten |
