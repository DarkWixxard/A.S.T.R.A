# Orte-Suche mit 3D-Karte

„Astra, such mir Restaurants in der Nähe.“ Auf dem Bildschirm erscheint ein Globus. Die Kamera
zoomt aus dem All auf deine Stadt, die Treffer leuchten als nummerierte Marker auf und rechts
steht die Liste. Das Satellitenbild bleibt in natürlichen Farben, Marker, Liste und Karten sind in
der Farbe deines HUD-Themas gehalten.

![Treffer als Marker über Erlangen](screenshots/karte-stadt.jpg)

![Detailkarte mit Google-Bewertung](screenshots/karte-detail.jpg)

![Route mit Fahrzeit](screenshots/karte-route.jpg)

*Echtes Satellitenbild und echte Route; Namen und Bewertungen der Lokale sind Beispieldaten.*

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
Läuft die Karte im HUD, öffnet ASTRA auch keine Karten-Webseite (Google Maps, OpenStreetMap …)
zusätzlich im Browser. Willst du ein Lokal doch bei Google Maps sehen, klick auf der Detailkarte
auf „Quelle Google Maps“.

## Sehenswürdigkeiten

| Du sagst | Was passiert |
|---|---|
| „Zeig mir Kemnath auf der Karte“, danach „Zeige mir Sehenswürdigkeiten in der Umgebung“ | Burgen, Museen, Aussichtspunkte … rund um den Ort auf der Karte |
| „Sehenswürdigkeiten in Nürnberg“ | dasselbe direkt für einen Ort |
| „Zeig mir Nummer 3“ | Anflug mit Detailkarte, ASTRA erzählt kurz, was das ist |
| „Route dorthin“ | Weg von zu Hause |

„In der Umgebung“ meint den Ort, der gerade auf der Karte zu sehen ist. Ist keine Karte offen, sucht
ASTRA rund um dein Zuhause. Das geht genauso mit „Restaurants in der Umgebung“ und Wanderwegen.
Der Umkreis ist 10 km (`orte.sehenswert_radius_km`). Bekanntes mit Wikipedia-Artikel steht weiter
vorn, Privates fehlt. Kleine Denkmäler erscheinen nur, wenn es einen Artikel dazu gibt.

## Wanderwege

„Astra, such mir Wanderwege in Kemnath raus.“ öffnet dieselbe Karte. Jeder Weg ist als Linie
eingezeichnet, in der Liste stehen Länge, Gehzeit und ob es ein Rundweg ist.

| Du sagst | Was passiert |
|---|---|
| „Such mir Wanderwege in Kemnath raus“ / „…in der Nähe“ | bis zu 12 markierte Wege im Umkreis von 5 km |
| „Nur Rundwege, höchstens 2 Stunden“ / „zwischen 5 und 10 km“ | Filter nach Art, Gehzeit oder Länge |
| „Zeig mir Nummer 2 genauer“ | der Weg leuchtet, Detailkarte mit Länge, Gehzeit, Höhenmetern und Markierung; ASTRA sagt, wie lange die Tour dauert |
| „Zeig mir die Route dorthin“ | Anfahrt von zu Hause zum Einstieg |

**So entsteht die Gehzeit:** Die Länge kommt aus dem eingezeichneten Verlauf, die Höhenmeter aus
einem freien Höhenmodell. Gerechnet wird nach DIN 33466: 4 km/h in der Ebene, 300 Höhenmeter pro
Stunde bergauf und 500 bergab. Pausen sind nicht enthalten. Gehst du schneller oder langsamer,
ändere `orte.wander_tempo_kmh`. Die Höhenmeter sind Näherungswerte. Sind keine Höhendaten
erreichbar, steht auf der Karte „Gehzeit ohne Steigungen“.

**Einstieg:** Bei Rundwegen ist das der Punkt, der am nächsten an der Ortsmitte liegt, sonst das
nähere Ende des Weges. Ein Parkplatz ist dort nicht unbedingt.

Gezeigt werden nur Wege, die in OpenStreetMap als Wanderweg eingetragen sind. Ob ein Weg gerade
gesperrt oder zugewachsen ist, weiß ASTRA nicht. Fernwege über 30 km fehlen in der Liste, außer du
nennst selbst eine größere Länge.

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
| Wanderwege mit Verlauf und Markierung | OpenStreetMap über die Overpass API |
| Höhenmeter der Wanderwege | [Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) (AWS Open Data, ohne Schlüssel) |
| Route und Dauer (Auto, Rad, zu Fuß) | OSRM auf routing.openstreetmap.de |
| Satellitenbild | Esri World Imagery |
| 3D-Globus | [CesiumJS](https://cesium.com/platform/cesiumjs/) (Open Source, wird beim ersten Öffnen der Karte geladen) |

**Sternebewertungen** gibt es in OpenStreetMap nicht. Ohne weitere Einrichtung zeigt ASTRA
stattdessen Entfernung, Fußweg und ob gerade geöffnet ist. Mit einem Google-Schlüssel kommen
die Google-Bewertungen dazu (siehe unten).
Wie vollständig Öffnungszeiten und Küche sind, hängt davon ab, was in OpenStreetMap eingetragen
ist. In Städten ist das meistens gut. Fehlt etwas, kannst du es selbst auf openstreetmap.org
ergänzen.

Die Fahrzeiten von OSRM rechnen ohne Verkehr. Im Berufsverkehr dauert es länger.

## Optional: Google-Bewertungen

Mit einem Google-Schlüssel zeigt die Detailkarte die Google-Bewertung wie im Film: Sterne,
Anzahl der Bewertungen und Preisniveau („★ 4,6 · 278 Bewertungen · €€“). ASTRA nennt sie auch,
wenn du „Zeig mir Nummer 3“ sagst.

**Wie viel abgefragt wird:** genau **ein Abruf pro Lokal, das du dir ansiehst** („Zeig mir Nummer
3“ oder „Route dorthin“), nie die ganze Liste. Dasselbe Lokal wird pro Sitzung nur einmal
abgefragt. Nach **25 Abrufen am Tag** ist Schluss (`orte.google_tageslimit`). Danach fehlen bis
morgen einfach die Sterne, alles andere läuft weiter.

**Kosten:** Google verlangt für die Places API ein Abrechnungskonto mit Zahlungsmethode. Jeden
Monat ist eine Menge kostenlos. Für Abrufe mit Bewertungen waren das laut der Google-Preisliste
vom März 2025 1.000 im Monat. Prüf die aktuelle Zahl bitte auf der
[Preisseite](https://developers.google.com/maps/billing-and-pricing/pricing). Mit 25 am Tag
bleibst du bei höchstens etwa 775 im Monat und damit darunter. ASTRA kann nichts buchen,
bestellen oder anrufen: Es liest nur.

### Schritt für Schritt (ca. 10 Minuten)

1. <https://console.cloud.google.com> öffnen, oben **Neues Projekt** anlegen (z. B. „ASTRA“).
2. **Abrechnung** einrichten und die Zahlungsmethode hinterlegen (das verlangt Google).
3. **APIs & Dienste → Bibliothek** → „**Places API (New)**“ suchen → **Aktivieren**.
   (Nicht die alte „Places API“.)
4. **APIs & Dienste → Anmeldedaten → Anmeldedaten erstellen → API-Schlüssel**.
5. Den Schlüssel **einschränken**: beim Schlüssel auf **Bearbeiten** → **API-Einschränkungen** →
   **Schlüssel einschränken** → nur „Places API (New)“ anhaken → Speichern. Damit kann der
   Schlüssel nichts anderes, selbst wenn er in falsche Hände gerät.
6. **Hartes Tageslimit bei Google** (der wichtigste Schutz): **APIs & Dienste → Places API (New) →
   Kontingente** (bzw. „Kontingente und Systemlimits“) → den Eintrag mit den Anfragen **pro Tag**
   für die Textsuche suchen (Bezeichnung z. B. „SearchTextRequest per day“) → bearbeiten → **30**
   eintragen. Danach lehnt Google ab, statt zu berechnen. Die Namen in der Console ändern sich
   gelegentlich. Wichtig ist nur: ein Tageslimit für die Places API (New), knapp über dem
   ASTRA-Limit.
7. **Budget-Warnung**: **Abrechnung → Budgets und Benachrichtigungen → Budget erstellen** → z. B.
   1 € → E-Mail-Benachrichtigung. Das ist nur eine Warnung, kein Stopp. Deshalb ist Schritt 6
   wichtig.
8. Den Schlüssel in die **`.env`** im ASTRA-Ordner eintragen (neue Zeile, ohne Leerzeichen):
   ```
   GOOGLE_MAPS_API_KEY=dein-schlüssel
   ```
   ASTRA neu starten. Die `.env` wird nie hochgeladen. Schick den Schlüssel niemandem, auch nicht
   in einen Chat.

**Abschalten:** in `config.yaml` `orte.google_bewertungen: false`, oder die Zeile in der `.env`
löschen.

**Datenschutz:** An Google gehen nur Name, Adresse und Koordinaten des Lokals, das du dir
ansiehst, nicht deine Adresse. Google-Daten speichert ASTRA nicht dauerhaft (so verlangen es die
Nutzungsbedingungen). Unter der Bewertung steht immer „Quelle Google Maps“ mit Link.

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
| `sehenswert_radius_km` | `10` | Suchradius für Sehenswürdigkeiten |
| `wander_radius_km` | `5` | Suchradius für Wanderwege |
| `wander_max_treffer` | `12` | so viele Wanderwege höchstens |
| `wander_max_km` | `30` | längere Wege weglassen, wenn du keine Länge nennst |
| `wander_tempo_kmh` | `4` | dein Gehtempo in der Ebene |
| `hoehen_url` | Terrain Tiles (AWS) | Höhenkacheln im Terrarium-Format; leer = Gehzeit ohne Steigungen |
| `google_bewertungen` | `true` | Google-Bewertungen nutzen, wenn `GOOGLE_MAPS_API_KEY` gesetzt ist |
| `google_tageslimit` | `25` | höchstens so viele Google-Abrufe pro Tag (`0` = nie) |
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
