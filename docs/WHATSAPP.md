# WhatsApp schreiben – ohne dass die KI mitliest

„Hey Astra, schreibe eine WhatsApp an Anna: Dein 3D-Druck ist fertig.“ – ASTRA öffnet WhatsApp
Desktop mit dem fertigen Text im richtigen Chat. **Abschicken musst du selbst mit Enter.**

## Einrichten

1. **WhatsApp Desktop** installieren und mit dem Handy verbinden.
2. Kontakte in `data/whatsapp_kontakte.yaml` eintragen (ASTRA legt die Datei beim ersten
   WhatsApp-Befehl an), pro Zeile ein Name:
   ```yaml
   Anna: +49 171 1234567
   Max Mustermann: 0171 7654321
   ```
   Änderungen gelten sofort. Nummern mit 0 am Anfang bekommen die Vorwahl aus
   `whatsapp.landesvorwahl` (Standard 49).
3. Für die Spracheingabe Whisper installieren: `pip install -r requirements.txt`

## So kannst du es sagen

- „Schreibe eine WhatsApp an Anna: …“
- „Schick Anna eine WhatsApp, …“
- „Schreib Max per WhatsApp: …“

Fehlt Name oder Text, fragt ASTRA nach. „Abbrechen“ beendet das. Der Vorname reicht, solange er eindeutig ist.

## Was bleibt privat?

- Sätze mit „WhatsApp“ und deine Antwort auf eine Rückfrage gehen nie an Gemini oder Claude, auch
  wenn ASTRA sie nicht versteht. Sie stehen auch nicht im Gesprächsverlauf der KI.
- Die Kontaktdatei wird nicht zu GitHub hochgeladen und ist für ASTRAs Datei-Werkzeuge gesperrt.
- In der Logdatei steht nur „(WhatsApp)“, kein Name und kein Text.

Grenzen:

- Das Wort **„WhatsApp“ muss im Satz vorkommen**. „Schreib Anna eine Nachricht“ geht an das Modell.
  Das gilt auch, wenn die Spracherkennung das Wort falsch versteht.
- Mit `voice.stt_engine: "google"` oder `voice.web_stt: "browser"` geht deine Aufnahme an Google
  (in Edge an Microsoft).
- Fragst du ASTRA nach deinem Bildschirm, während WhatsApp offen ist, sieht das Modell den Chat im Bild.
- Terminal-Befehle der KI könnten die Datei lesen; sie laufen aber nur, wenn du sie bestätigst.
- `whatsapp.enabled: false` schaltet auch diesen Schutz ab: Sätze mit „WhatsApp“ gehen dann an das Modell.
