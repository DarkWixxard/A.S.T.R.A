# Schreibtisch-Wetterstation (ESP32 + BME280 + LCD)

Wetterstation für den Schreibtisch. Sie zeigt die Werte auf einem 16×2-LCD an, hat eine
Webseite mit 24-Stunden-Diagrammen und eine Schnittstelle, über die ASTRA sie per Sprache abfragt
und steuert.

## Verkabelung

LCD und BME280 hängen beide am selben I2C-Bus (parallel anschließen).

| Gerät | VCC | GND | SDA | SCL |
|---|---|---|---|---|
| BME280 | 3V3 | GND | GPIO 21 | GPIO 22 |
| LCD 16×2 mit I2C-Modul | 5V (VIN) | GND | GPIO 21 | GPIO 22 |

Das LCD-Modul hat meist die Adresse `0x27`, manche auch `0x3F`. Die steht oben im Sketch bei
`LCD_ADDRESS`. Der BME280 wird unter `0x76` und `0x77` automatisch gesucht.

## Einrichten (Arduino IDE)

1. **Boardpaket**: *Datei → Einstellungen → Zusätzliche Boardverwalter-URLs*:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`,
   dann im Boardverwalter **esp32** (von Espressif) installieren.
2. **Bibliotheken** im Bibliotheksverwalter installieren:
   - **Adafruit BME280 Library** (die Abhängigkeit *Adafruit Unified Sensor* mitinstallieren)
   - **LiquidCrystal I2C** (von Frank de Brabander)
3. `secrets.example.h` kopieren und die Kopie **`secrets.h`** nennen. WLAN-Name, Passwort,
   Token und Gerätenamen eintragen. `secrets.h` wird nicht ins Git hochgeladen.
4. Oben im Sketch `STANDORT_HOEHE_M` auf die Höhe deines Wohnorts setzen (optional, aber dann
   stimmen Wetter-Symbol und Luftdruck auf Meereshöhe).
5. Board **ESP32 Dev Module** wählen, Port wählen, hochladen.

## Was die Station kann

- **LCD** mit 4 Seiten, die alle 5 Sekunden wechseln: Temperatur/Feuchte mit Wetter-Symbol,
  Luftdruck, Uhrzeit/Datum und WLAN-Signal/IP-Adresse.
- **Webseite** `http://schreibtisch.local/` mit aktuellen Werten, Min/Max der letzten 24 h,
  Luftdruck-Tendenz und Diagrammen. Sie aktualisiert sich jede Minute.
- **Verlauf:** alle 4 Minuten ein Messpunkt, bis zu 24 Stunden. Nach einem Neustart fängt er
  von vorne an.
- **Alarme** bei Temperatur unter 0 °C oder über 35 °C und bei starkem Luftdruckabfall
  (5 hPa in etwa 30 Minuten).

## Schnittstelle für ASTRA

Alle Adressen antworten mit JSON. Das Token wird als `?token=…` oder Header `X-Token` mitgeschickt.

| Adresse | Was passiert |
|---|---|
| `/messen` | misst sofort |
| `/start` | schaltet die Anzeige ein („Astra, mach die Wetterstation an“) |
| `/stop` | schaltet die Anzeige aus, gemessen wird weiter |
| `/status` | Zustand, Alarme, letzter Messwert |
| `/daten` | Werte und Verlauf für die Webseite (ohne Token) |

Testen im Browser:

```
http://schreibtisch.local/messen?token=DEIN_TOKEN
```

Klappt `.local` nicht (z. B. unter Windows ohne Bonjour), nimm die IP-Adresse. Das LCD zeigt
sie auf der vierten Seite an. Reservier sie am besten im Router fest.

In ASTRA trägst du dasselbe Token in die `.env` ein (`ESP32_TOKEN=…`), siehe Haupt-README.

## Hinweise

- **Zu warm gemessen?** ESP32 und LCD-Beleuchtung heizen das Gehäuse auf. Setz den BME280
  möglichst weit weg davon, idealerweise hinter Lüftungsschlitze.
- **Höhe auf dem LCD** wird aus dem Luftdruck geschätzt und schwankt mit dem Wetter. Ist
  `STANDORT_HOEHE_M` gesetzt, zeigt das LCD stattdessen den Luftdruck auf Meereshöhe.
- Für die Diagramme lädt die Webseite *Chart.js* aus dem Internet. Dein Handy oder PC
  braucht dafür Internet, der ESP32 nicht.
