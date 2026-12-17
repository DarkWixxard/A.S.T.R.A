# Orte-Suche mit 3D-Karte

„Astra, such mir Restaurants in der Nähe.“ Auf dem Bildschirm erscheint ein Globus. Die Kamera
zoomt aus dem All auf deine Stadt, die Treffer leuchten als nummerierte Marker auf und rechts
steht die Liste. Alles ist in der Farbe deines HUD-Themas gehalten.

| Du sagst | Was passiert |
|---|---|
| „Such mir Restaurants in der Nähe“ | Globus, Zoom auf deinen Startpunkt, bis zu 20 Treffer |
| „Such mir Restaurants in Erlangen“ / „…in Nürnberg Gostenhof“ | dasselbe für einen anderen Ort |
| „Wo gibt es Sushi in der Nähe, das jetzt offen hat?“ | nur Sushi, nur gerade geöffnet |
| „Ein Café in der Nähe“, „eine Bar“, „Biergarten“, „Eisdiele“, „Apotheke“, „Tankstelle“ | andere Arten von Orten |
| „Zeig mir Nummer 3“ / „Zeig mir den Italiener“ | schräger 3D-Anflug mit Kreisfahrt, links die Detailkarte |
| „Zeig mir eine Route dorthin“ | leuchtende Route von zu Hause, oben die Dauer („9 MIN“), ASTRA sagt sie an |
| „Und zu Fuß?“ / „Mit dem Rad?“ | neue Route für Fuß- oder Radweg |
| „Schließ die Karte“ / „Karte zu“ | Karte weg, ASTRA wieder allein in der Mitte (geht sofort, ohne KI) |
| „Zeig die Karte wieder“ | letzte Suche wieder einblenden |

Du kannst auch auf einen Marker oder einen Eintrag in der Liste klicken. „Route dorthin“ meint
danach diesen Ort. Mit der Maus kannst du die Karte drehen, kippen und zoomen.

ASTRA ruft nirgends an und bucht nichts. Die Karte ist nur zum Schauen.

## Einrichten

Nichts zu installieren und kein Schlüssel nötig. Trag in `config.yaml` deinen Startpunkt ein:

```yaml
orte:
  heimat: "Hauptstraße 1, 91054 Erlangen"   # oder genauer und ohne Adresse: "49.5897, 11.0039"
```

Ist `heimat` leer, nimmt ASTRA `tools.default_location` (die Stadtmitte).

## Woher die Daten kommen (alles kostenlos)

| Was | Dienst |
|---|---|
| Restaurants, Küche, Öffnungszeiten, Adresse, Website | [OpenStreetMap](https://www.openstreetmap.org) über die Overpass API |
| Ort/Adresse → Koordinaten | Nominatim (OpenStreetMap) |
| Route und Dauer (Auto, Rad, zu Fuß) | OSRM auf routing.openstreetmap.de |
| Satellitenbild | Esri World Imagery |
| 3D-Globus | [CesiumJS](https://cesium.com/platform/cesiumjs/) (Open Source, wird beim ersten Öffnen der Karte geladen) |

**Was es nicht gibt: Sternebewertungen.** Die stehen bei Google und Co. und gibt es dort nur mit
Zahlungsmethode. ASTRA zeigt stattdessen Entfernung, Fußweg und ob gerade geöffnet ist.
Wie vollständig Öffnungszeiten und Küche sind, hängt davon ab, was in OpenStreetMap eingetragen
ist. In Städten ist das meistens gut. Fehlt etwas, kannst du es selbst auf openstreetmap.org
ergänzen.

Die Fahrzeiten von OSRM rechnen ohne Verkehr. Im Berufsverkehr dauert es länger.

## Optional: echte 3D-Gebäude

Ohne weitere Einrichtung ist die Stadt ein (gekipptes) Satellitenbild. Für echte 3D-Häuser und
Gelände:

1. Kostenloses Konto bei <https://ion.cesium.com> anlegen. Eine Zahlungsmethode ist nicht nötig.
2. Unter **Access Tokens** den „Default Token“ kopieren.
3. In die `.env` eintragen: `CESIUM_ION_TOKEN=…` und ASTRA neu starten.

## Datenschutz

Zu OpenStreetMap gehen nur der Suchort und die Koordinaten der Suche. Für Routen gehen Start-
und Zielkoordinaten an den Routing-Dienst. Wenn deine Adresse gar nicht hinausgehen soll, trag
bei `heimat` grobe Koordinaten ein (z. B. die Straßenecke). Dann wird nichts geokodiert.

## Einstellungen (`config.yaml` → `orte`)

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `heimat` | leer | Startpunkt für „in der Nähe“ und Routen |
| `radius_km` | `3` | Suchradius, wenn du keinen nennst („im Umkreis von 10 km“ geht auch) |
| `max_treffer` | `20` | so viele Marker höchstens |
| `aktiv` | `true` | Orte-Suche ganz abschalten |
| `nominatim_url`, `overpass_urls`, `routing_url`, `routing_fallback_url` | öffentliche Server | eigene Server, falls du welche betreibst |
| `satellit_url` | Esri World Imagery | anderes Kachel-Bild (`{z}/{y}/{x}`) |
| `cesium_url` | jsDelivr, feste Version | Ort der Cesium-Bibliothek |

## Fehlerbehebung

- **„3D-Karte konnte nicht geladen werden – ich zeige nur die Liste.“** Die Cesium-Bibliothek war
  nicht erreichbar (kein Internet, Firewall). Die Liste und die Route funktionieren trotzdem.
- **„Die Kartendaten sind gerade nicht erreichbar.“** Die öffentlichen Overpass-Server sind
  manchmal überlastet. ASTRA probiert zwei Server. Einfach kurz danach noch einmal fragen.
- **Die Karte ruckelt.** Die Karte braucht eine Grafikkarte mit WebGL. In Chrome/Edge unter
  `chrome://gpu` prüfen, ob „WebGL: Hardware accelerated“ steht.
