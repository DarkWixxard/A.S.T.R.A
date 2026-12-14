# Schreibtischsensor (ESP32 + BME280)

Kleiner Webserver für den ESP32, den ASTRA später per Sprache ansprechen kann.

## Verkabelung

| BME280 | ESP32 |
|---|---|
| VIN / VCC | 3V3 |
| GND | GND |
| SDA | GPIO 21 |
| SCL | GPIO 22 |

## Einrichten (Arduino IDE)

1. **Boardpaket**: *Datei → Einstellungen → Zusätzliche Boardverwalter-URLs*:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`,
   dann im Boardverwalter **esp32** (von Espressif) installieren.
2. **Bibliothek**: im Bibliotheksverwalter **Adafruit BME280 Library** installieren
   (die Abhängigkeit *Adafruit Unified Sensor* mitinstallieren).
3. `secrets.example.h` kopieren und die Kopie **`secrets.h`** nennen.
   WLAN, Token und Namen eintragen.
4. Board **ESP32 Dev Module** wählen, Port wählen, hochladen.
5. Seriellen Monitor auf **115200 Baud** stellen. Dort erscheinen die IP-Adresse
   und die Meldung, ob der Sensor gefunden wurde.

## Testen im Browser

```
http://schreibtisch.local/status?token=DEIN_TOKEN
http://schreibtisch.local/messen?token=DEIN_TOKEN
http://schreibtisch.local/start?token=DEIN_TOKEN
http://schreibtisch.local/stop?token=DEIN_TOKEN
```

Klappt `.local` nicht (z. B. unter Windows ohne Bonjour oder auf manchen Android-Geräten),
nimm die IP-Adresse aus dem seriellen Monitor. Am besten reservierst du sie im Router fest.

Beispielantwort von `/messen`:

```json
{"ok":true,"messung":{"temperatur_c":22.4,"luftfeuchte_prozent":41.2,"luftdruck_hpa":1013.6,"alter_sekunden":0}}
```

## Hinweise

- **Zu warm gemessen?** Der ESP32 heizt das Gehäuse auf. Vergleiche mit einem
  Thermometer und trag die Abweichung als `TEMPERATUR_KORREKTUR` ein (z. B. `-1.5`).
- **Sensor nicht gefunden?** Prüfe die Kabel. Manche Module sind in Wahrheit ein
  BMP280 ohne Feuchtesensor. Die werden von dieser Bibliothek nicht erkannt.
- Der ESP32 ist **nur im lokalen Netz** erreichbar. Richte keine Portweiterleitung im Router ein.
