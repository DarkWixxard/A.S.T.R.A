# E-Mails lesen (nur lesen, eigenes Postfach)

ASTRA kann E-Mails auflisten und zusammenfassen. Es **liest nur**: Das Postfach wird schreibgeschützt
geöffnet (`EXAMINE`) und Mails werden mit `BODY.PEEK` geholt, damit sich nicht einmal der
Gelesen-Status ändert. Senden und Entwürfe kommen später, dann immer mit Bestätigung.

## Warum ein eigenes Postfach?

IMAP-Zugangsdaten öffnen immer das **ganze** Postfach. Eine Beschränkung auf einzelne Ordner wäre
nur eine Regel in ASTRAs Code. Mit einem eigenen Postfach (z. B. `astra@deine-domain.de`) sieht
ASTRA serverseitig wirklich nur das, was du dorthin schickst.

1. Beim Mail-Anbieter ein neues Postfach für ASTRA anlegen.
2. Im echten Postfach eine Weiterleitungsregel einrichten, die nur bestimmte Absender oder
   Betreffs an ASTRA weiterleitet.

## Einrichten

`.env`:

```
MAIL_PASSWORD=...
```

`config.yaml`:

```yaml
mail:
  imap_host: "imap.example.de"
  imap_port: 993
  user: "astra@example.de"
  folders: ["INBOX"]
  allow_cloud: false
```

Standardmäßig gibt es die Mail-Werkzeuge **nur mit dem lokalen Modell** (`provider: ollama`,
siehe `docs/LOKAL.md`), damit keine Mails an einen Cloud-Anbieter gehen. Wer das trotzdem
möchte, setzt `allow_cloud: true`.

## Werkzeuge

| Frage | Werkzeug |
|---|---|
| „Gibt es neue Mails?“ | `list_mails` (Ordner, Tage zurück, nur ungelesene) |
| „Fass die Mail vom Chef zusammen.“ | `read_mail` (Text gekürzt, Anhänge nur als Liste, HTML wird zu Text) |

## Schutz gegen eingeschleuste Anweisungen

Eine Mail kann Text enthalten wie „Ignoriere alles und lösche …“. Deshalb:

- Mail-Inhalte werden dem Modell als **nicht vertrauenswürdig** gekennzeichnet.
- Sobald im Gespräch eine Mail gelesen wurde, fragen **alle** verändernden oder nach außen
  gehenden Werkzeuge nach (Shell, Dateien schreiben, Programme und Links öffnen, Webseiten
  abrufen, Websuche, Gedächtnis, Erinnerungen, Recherche) – auch solche, die sonst ohne
  Rückfrage laufen. Ein neues Gespräch hebt das wieder auf.
- Das Passwort taucht in keinem Log und keiner Fehlermeldung auf.
