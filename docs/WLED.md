# Lichtleiste mit WLED steuern

ASTRA spricht direkt mit der JSON-Schnittstelle von [WLED](https://kno.wled.ge) in deinem WLAN.
Du brauchst dafür kein Konto, keine Cloud und kein zusätzliches Paket.

## Einrichten

1. Adresse der Lichtleiste herausfinden: in der WLED-App oder in der Geräteliste deines Routers.
   Öffne sie im Browser – es muss die WLED-Oberfläche erscheinen.
2. In der `.env` eintragen (oder in `config.yaml` bei `wled.url`):
   ```
   WLED_URL=http://192.168.178.60
   ```
3. ASTRA neu starten.

Gib der Lichtleiste im Router am besten eine feste IP-Adresse, sonst kann sie sich ändern.
Ausschalten: Adresse leer lassen oder `wled.aktiv: false`.

## Was du sagen kannst

| Satz | Wirkung |
|---|---|
| „Licht an“ · „Mach die Lichtleiste aus“ | Ein- und ausschalten |
| „Licht auf 30 Prozent“ · „Mach das Licht heller“ | Helligkeit |
| „Mach das Licht blau“ · „Licht auf Warmweiß“ | Farbe (beendet einen laufenden Effekt) |
| „Mach die Lichtleiste wie ein Kaminfeuer“ · „Regenbogen, aber langsam“ | Effekt und Tempo |
| „Starte das Preset Filmabend“ | In WLED gespeichertes Preset |
| „Ist das Licht an?“ · „Welche Presets gibt es?“ | Zustand abfragen |

Die Sätze aus den ersten drei Zeilen erledigt ASTRA als **Schnellbefehl** selbst, ohne KI-Modell
(`quick_commands: true`). Alles andere versteht das Modell.

ASTRA fragt beim Licht nicht nach. Hat deine Leiste in WLED mehrere Abschnitte (Segmente), gelten
Farbe und Effekt für alle.

## Wenn es nicht klappt

| Meldung | Lösung |
|---|---|
| „… antwortet nicht“ | Strom und WLAN der Leiste prüfen, Adresse im Browser öffnen. Klappt `.local` nicht, die IP-Adresse nehmen |
| „… etwas anderes als WLED“ | Die Adresse gehört zu einem anderen Gerät, z. B. dem Router |
| ASTRA sagt, sie könne kein Licht steuern | `WLED_URL` fehlt, oder ASTRA wurde danach nicht neu gestartet |
