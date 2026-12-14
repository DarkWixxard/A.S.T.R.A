/*
  ASTRA – Schreibtischsensor
  ESP32 + BME280 als kleiner Webserver im lokalen WLAN.

  Adressen (alle antworten mit JSON):
    GET /         Kurze Übersicht
    GET /status   Aktiv? Letzter Messwert, Laufzeit, WLAN-Signal
    GET /messen   Sofort eine Messung durchführen
    GET /start    Regelmäßiges Messen starten
    GET /stop     Regelmäßiges Messen stoppen (Sensor schläft)

  Token mitschicken (wenn in secrets.h gesetzt), entweder als
    ?token=...              (bequem im Browser)
  oder als HTTP-Header
    X-Token: ...            (für ASTRA)

  Benötigte Bibliotheken (Arduino-Bibliotheksverwalter):
    - "Adafruit BME280 Library"   (zieht "Adafruit Unified Sensor" mit)
  Board: "ESP32 Dev Module" (esp32-Boardpaket von Espressif)
*/

#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <Wire.h>
#include <Adafruit_BME280.h>
#include <math.h>

#include "secrets.h"   // aus secrets.example.h erstellen!

// ---------------------------------------------------------------- Einstellungen
constexpr int      I2C_SDA              = 21;      // Standard-Pins beim ESP32 DevKit
constexpr int      I2C_SCL              = 22;
constexpr uint32_t MESS_INTERVALL_MS    = 30000;   // Intervall im aktiven Modus
constexpr float    TEMPERATUR_KORREKTUR = 0.0;     // z. B. -1.5, falls das Gehäuse den Sensor aufheizt
constexpr uint32_t WLAN_TIMEOUT_MS      = 20000;

// ---------------------------------------------------------------- Zustand
Adafruit_BME280 bme;
WebServer server(80);

bool     sensorGefunden   = false;
uint8_t  sensorAdresse    = 0;
bool     aktiv            = false;   // regelmäßiges Messen an/aus
uint32_t letzteMessungMs  = 0;
bool     hatMesswert      = false;

struct Messwert {
  float temperatur;   // °C
  float feuchte;      // % rF
  float druck;        // hPa
};
Messwert letzter = {NAN, NAN, NAN};

// ---------------------------------------------------------------- Sensor
bool sensorStarten() {
  Wire.begin(I2C_SDA, I2C_SCL);
  // Je nach Modul hat der BME280 die Adresse 0x76 oder 0x77.
  const uint8_t adressen[] = {0x76, 0x77};
  for (uint8_t adr : adressen) {
    if (bme.begin(adr, &Wire)) {
      sensorAdresse = adr;
      // Forced Mode: misst nur auf Anfrage und schläft dazwischen
      // -> spart Strom und vermeidet Eigenerwärmung.
      bme.setSampling(Adafruit_BME280::MODE_FORCED,
                      Adafruit_BME280::SAMPLING_X1,   // Temperatur
                      Adafruit_BME280::SAMPLING_X1,   // Druck
                      Adafruit_BME280::SAMPLING_X1,   // Feuchte
                      Adafruit_BME280::FILTER_OFF);
      return true;
    }
  }
  return false;
}

bool messen() {
  if (!sensorGefunden) return false;
  if (!bme.takeForcedMeasurement()) return false;

  Messwert m;
  m.temperatur = bme.readTemperature() + TEMPERATUR_KORREKTUR;
  m.feuchte    = bme.readHumidity();
  m.druck      = bme.readPressure() / 100.0F;

  if (isnan(m.temperatur) || isnan(m.feuchte) || isnan(m.druck)) return false;

  letzter         = m;
  hatMesswert     = true;
  letzteMessungMs = millis();
  return true;
}

// ---------------------------------------------------------------- JSON-Helfer
String zahl(float wert, int stellen) {
  return isnan(wert) ? String("null") : String(wert, stellen);
}

String messwertJson() {
  if (!hatMesswert) return "null";
  String s = "{";
  s += "\"temperatur_c\":"  + zahl(letzter.temperatur, 1) + ",";
  s += "\"luftfeuchte_prozent\":" + zahl(letzter.feuchte, 1) + ",";
  s += "\"luftdruck_hpa\":" + zahl(letzter.druck, 1) + ",";
  s += "\"alter_sekunden\":" + String((millis() - letzteMessungMs) / 1000);
  s += "}";
  return s;
}

void sendeJson(int code, const String& json) {
  server.sendHeader("Cache-Control", "no-store");
  server.send(code, "application/json; charset=utf-8", json);
}

void sendeFehler(int code, const String& text) {
  sendeJson(code, "{\"ok\":false,\"fehler\":\"" + text + "\"}");
}

// ---------------------------------------------------------------- Zugriffsschutz
bool tokenOk() {
  const String erwartet = API_TOKEN;
  if (erwartet.length() == 0) return true;                 // Prüfung abgeschaltet
  if (server.header("X-Token") == erwartet) return true;
  if (server.arg("token") == erwartet) return true;
  sendeFehler(401, "Falsches oder fehlendes Token");
  return false;
}

// ---------------------------------------------------------------- Routen
void routeUebersicht() {
  sendeJson(200,
    "{\"geraet\":\"ASTRA Schreibtischsensor\","
    "\"adressen\":[\"/status\",\"/messen\",\"/start\",\"/stop\"]}");
}

void routeStatus() {
  if (!tokenOk()) return;
  String s = "{\"ok\":true,";
  s += "\"aktiv\":" + String(aktiv ? "true" : "false") + ",";
  s += "\"sensor_gefunden\":" + String(sensorGefunden ? "true" : "false") + ",";
  s += "\"intervall_sekunden\":" + String(MESS_INTERVALL_MS / 1000) + ",";
  s += "\"laufzeit_sekunden\":" + String(millis() / 1000) + ",";
  s += "\"wlan_signal_dbm\":" + String(WiFi.RSSI()) + ",";
  s += "\"letzte_messung\":" + messwertJson();
  s += "}";
  sendeJson(200, s);
}

void routeMessen() {
  if (!tokenOk()) return;
  if (!sensorGefunden) return sendeFehler(503, "BME280 nicht gefunden – Verkabelung pruefen");
  if (!messen())       return sendeFehler(500, "Messung fehlgeschlagen");
  sendeJson(200, "{\"ok\":true,\"messung\":" + messwertJson() + "}");
}

void routeStart() {
  if (!tokenOk()) return;
  if (!sensorGefunden) return sendeFehler(503, "BME280 nicht gefunden – Verkabelung pruefen");
  aktiv = true;
  messen();   // sofort ein erster Wert
  sendeJson(200, "{\"ok\":true,\"aktiv\":true,\"messung\":" + messwertJson() + "}");
}

void routeStop() {
  if (!tokenOk()) return;
  aktiv = false;   // im Forced Mode schläft der Sensor automatisch
  sendeJson(200, "{\"ok\":true,\"aktiv\":false}");
}

void routeNichtGefunden() {
  sendeFehler(404, "Unbekannte Adresse");
}

// ---------------------------------------------------------------- WLAN
void wlanVerbinden() {
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(MDNS_NAME);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WLAN_SSID, WLAN_PASSWORT);

  Serial.print("Verbinde mit WLAN");
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED) {
    if (millis() - start > WLAN_TIMEOUT_MS) {
      Serial.println("\nWLAN nicht erreichbar – Neustart.");
      delay(1000);
      ESP.restart();
    }
    delay(500);
    Serial.print(".");
  }
  Serial.printf("\nVerbunden. IP: %s\n", WiFi.localIP().toString().c_str());
}

// ---------------------------------------------------------------- Setup / Loop
void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\nASTRA Schreibtischsensor startet ...");

  sensorGefunden = sensorStarten();
  if (sensorGefunden) {
    Serial.printf("BME280 gefunden (Adresse 0x%02X).\n", sensorAdresse);
  } else {
    Serial.println("WARNUNG: BME280 nicht gefunden! Verkabelung (SDA=21, SCL=22, 3.3V, GND) pruefen.");
  }

  wlanVerbinden();

  if (MDNS.begin(MDNS_NAME)) {
    MDNS.addService("http", "tcp", 80);
    Serial.printf("Erreichbar unter http://%s.local\n", MDNS_NAME);
  }

  const char* kopfzeilen[] = {"X-Token"};
  server.collectHeaders(kopfzeilen, 1);

  server.on("/",       HTTP_GET, routeUebersicht);
  server.on("/status", HTTP_GET, routeStatus);
  server.on("/messen", HTTP_GET, routeMessen);
  server.on("/start",  HTTP_GET, routeStart);
  server.on("/stop",   HTTP_GET, routeStop);
  server.onNotFound(routeNichtGefunden);
  server.begin();
  Serial.println("Webserver laeuft.");
}

void loop() {
  server.handleClient();

  // Aktiver Modus: in festem Abstand messen.
  if (aktiv && millis() - letzteMessungMs >= MESS_INTERVALL_MS) {
    if (messen()) {
      Serial.printf("%.1f °C  %.1f %%  %.1f hPa\n",
                    letzter.temperatur, letzter.feuchte, letzter.druck);
    } else {
      letzteMessungMs = millis();   // nicht im Dauerfeuer erneut versuchen
      Serial.println("Messung fehlgeschlagen.");
    }
  }

  // WLAN verloren? Nach 30 s ohne Verbindung neu starten.
  static uint32_t offlineSeit = 0;
  if (WiFi.status() != WL_CONNECTED) {
    if (offlineSeit == 0) offlineSeit = millis();
    if (millis() - offlineSeit > 30000) ESP.restart();
  } else {
    offlineSeit = 0;
  }

  delay(2);
}
