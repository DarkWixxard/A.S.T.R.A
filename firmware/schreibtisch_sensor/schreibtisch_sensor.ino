/*
  ASTRA – Schreibtisch-Wetterstation
  ESP32 + BME280 + LCD 16x2 (I2C) + Webseite mit 24-Stunden-Diagrammen
  + Schnittstelle für ASTRA (Werkzeug "desk_sensor").

  Webseite (ohne Token, nur lesen):
    http://schreibtisch.local/          Werte + Diagramme (24 h)
    http://schreibtisch.local/daten     Werte + Verlauf als JSON

  Für ASTRA (Token nötig, als Header "X-Token: ..." oder ?token=...):
    /messen   sofort messen
    /start    Anzeige (LCD) einschalten
    /stop     Anzeige (LCD) ausschalten – gemessen wird trotzdem weiter
    /status   Status, Alarme, letzter Messwert

  Bibliotheken (Arduino-Bibliotheksverwalter):
    - "Adafruit BME280 Library" (+ "Adafruit Unified Sensor")
    - "LiquidCrystal I2C" (von Frank de Brabander)
  Board: "ESP32 Dev Module"
*/

#include <Wire.h>
#include <Adafruit_Sensor.h>
#include <Adafruit_BME280.h>
#include <LiquidCrystal_I2C.h>
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <math.h>
#include "time.h"

#include "secrets.h"   // WLAN, Token, Name – aus secrets.example.h erstellen!

// ================================================================ Einstellungen
#define LCD_ADDRESS 0x27
#define SEALEVELPRESSURE_HPA 1013.25

// Höhe deines Wohnorts über dem Meer in Metern (z. B. Berlin ≈ 34, München ≈ 520).
// Damit werden Wetter-Symbol und Luftdruck auf Meereshöhe richtig berechnet. 0 = unbekannt.
const float STANDORT_HOEHE_M = 0;

const char* NTP_SERVER = "pool.ntp.org";
const char* ZEITZONE   = "CET-1CEST,M3.5.0,M10.5.0/3";   // Deutschland inkl. Sommerzeit

const uint32_t MESS_INTERVALL_MS     = 2000;     // Sensor auslesen
const uint32_t LCD_INTERVALL_MS      = 1000;     // Anzeige auffrischen
const uint32_t SEITEN_INTERVALL_MS   = 5000;     // LCD-Seite wechseln
const uint32_t SPEICHER_INTERVALL_MS = 240000;   // alle 4 Minuten in den Verlauf

#define DATA_SIZE 360          // 360 Werte x 4 min = 24 h
const int TREND_FENSTER = 45;  // 45 x 4 min = 3 h  (Luftdruck-Tendenz)
const int ALARM_FENSTER = 8;   //  8 x 4 min = 32 min (schneller Druckabfall)

// Alarmgrenzen
const float TEMP_MIN_ALARM    = 0.0;    // °C
const float TEMP_MAX_ALARM    = 35.0;   // °C
const float DRUCKABFALL_ALARM = -5.0;   // hPa innerhalb von ~30 min

// ================================================================ Objekte & Zustand
Adafruit_BME280 bme;
LiquidCrystal_I2C lcd(LCD_ADDRESS, 16, 2);
WebServer server(80);

bool  sensorOk = false;
bool  anzeigeAn = true;      // per ASTRA /start und /stop schaltbar
float temp = NAN, hum = NAN, pres = NAN, alt = NAN, presNN = NAN;
uint32_t letzteMessungMs = 0;

float tempHistory[DATA_SIZE];
float presHistory[DATA_SIZE];
int dataIndex = 0;     // nächster Schreibplatz
int dataCount = 0;     // wie viele Werte schon gespeichert sind

String trend = "-";
String alarme = "";    // Alarmtexte, durch ";" getrennt

// Wetter-Symbole fürs LCD
byte sun[8]   = {0b00100,0b10101,0b01110,0b11111,0b01110,0b10101,0b00100,0b00000};
byte cloud[8] = {0b00000,0b01110,0b11111,0b11111,0b01110,0b00000,0b00000,0b00000};
byte rain[8]  = {0b01110,0b11111,0b11111,0b01110,0b00100,0b01010,0b00100,0b00000};

// ================================================================ Sensor
bool sensorStarten() {
  const uint8_t adressen[] = {0x76, 0x77};
  for (uint8_t adr : adressen) {
    if (bme.begin(adr, &Wire)) {
      // Forced Mode: misst nur auf Anfrage -> weniger Eigenerwärmung
      bme.setSampling(Adafruit_BME280::MODE_FORCED,
                      Adafruit_BME280::SAMPLING_X1, Adafruit_BME280::SAMPLING_X1,
                      Adafruit_BME280::SAMPLING_X1, Adafruit_BME280::FILTER_OFF);
      Serial.printf("BME280 gefunden (0x%02X)\n", adr);
      return true;
    }
  }
  return false;
}

bool messen() {
  if (!sensorOk || !bme.takeForcedMeasurement()) return false;
  float t = bme.readTemperature();
  float h = bme.readHumidity();
  float p = bme.readPressure() / 100.0F;
  if (isnan(t) || isnan(h) || isnan(p) || p < 300) return false;

  temp = t; hum = h; pres = p;
  alt = bme.readAltitude(SEALEVELPRESSURE_HPA);
  presNN = STANDORT_HOEHE_M > 0 ? bme.seaLevelForAltitude(STANDORT_HOEHE_M, pres) : NAN;
  letzteMessungMs = millis();
  return true;
}

// Wert, der "vor" Speicherschritte alt ist (0 = neuester). NAN, wenn es ihn nicht gibt.
float verlauf(const float* arr, int vor) {
  if (vor < 0 || vor >= dataCount) return NAN;
  return arr[(dataIndex - 1 - vor + DATA_SIZE) % DATA_SIZE];
}

void speichern() {
  tempHistory[dataIndex] = temp;
  presHistory[dataIndex] = pres;
  dataIndex = (dataIndex + 1) % DATA_SIZE;
  if (dataCount < DATA_SIZE) dataCount++;
}

// Druckänderung gegenüber "fenster" Schritten vorher (NAN, wenn noch zu wenig Daten)
float druckAenderung(int fenster) {
  if (dataCount < 2 || isnan(pres)) return NAN;
  int vor = min(fenster, dataCount - 1);
  return pres - verlauf(presHistory, vor);
}

void auswerten() {
  // Tendenz über 3 Stunden (wie beim Wetterdienst); erst ab ~30 min Daten aussagekräftig
  float d3h = druckAenderung(TREND_FENSTER);
  if (dataCount < ALARM_FENSTER || isnan(d3h)) trend = "sammelt Daten";
  else if (d3h >= 1.0)  trend = "steigend";
  else if (d3h <= -1.0) trend = "fallend";
  else trend = "stabil";

  // Alarme
  alarme = "";
  if (!isnan(temp) && (temp < TEMP_MIN_ALARM || temp > TEMP_MAX_ALARM)) {
    alarme += "Temperatur ausserhalb der Grenzen;";
  }
  float d30 = druckAenderung(ALARM_FENSTER);
  if (dataCount > ALARM_FENSTER && !isnan(d30) && d30 <= DRUCKABFALL_ALARM) {
    alarme += "Starker Luftdruckabfall (Sturmgefahr);";
  }

  static uint32_t letzteAlarmMeldung = 0;
  if (alarme.length() && (letzteAlarmMeldung == 0 || millis() - letzteAlarmMeldung > 600000)) {
    Serial.println("ALARM: " + alarme);   // höchstens alle 10 Minuten
    letzteAlarmMeldung = millis();
  }
}

// Min/Max der letzten 24 h (Verlauf + aktueller Wert)
void minMax24h(float& mn, float& mx) {
  mn = temp; mx = temp;
  for (int i = 0; i < dataCount; i++) {
    float v = verlauf(tempHistory, i);
    if (isnan(v)) continue;
    if (isnan(mn) || v < mn) mn = v;
    if (isnan(mx) || v > mx) mx = v;
  }
}

int wetterSymbol() {
  float p = STANDORT_HOEHE_M > 0 ? presNN : pres;   // ohne Höhe nur in Meeresnähe richtig
  if (p > 1015) return 0;   // Sonne
  if (p > 1005) return 1;   // Wolken
  return 2;                 // Regen
}

// ================================================================ LCD
void zeile(int row, const char* text) {
  char buf[17];
  snprintf(buf, sizeof(buf), "%-16s", text);   // mit Leerzeichen auffüllen -> keine Reste alter Zeichen
  lcd.setCursor(0, row);
  lcd.print(buf);
}

void anzeigeAktualisieren() {
  static int page = 0;
  static uint32_t lastSwitch = 0;
  if (millis() - lastSwitch > SEITEN_INTERVALL_MS) {
    page = (page + 1) % 4;
    lastSwitch = millis();
  }

  char a[17], b[17];
  if (!sensorOk) {
    zeile(0, "BME280 Fehler");
    zeile(1, "Kabel pruefen");
    return;
  }

  switch (page) {
    case 0:   // Temperatur / Feuchte + Wetter-Symbol
      snprintf(a, sizeof(a), "Temp: %5.1f%cC", temp, (char)223);   // 223 = Grad-Zeichen
      snprintf(b, sizeof(b), "Feuchte: %3.0f%%", hum);
      zeile(0, a); zeile(1, b);
      lcd.setCursor(15, 0);
      lcd.write((uint8_t)wetterSymbol());
      break;
    case 1:   // Luftdruck / Höhe bzw. Meereshöhe
      snprintf(a, sizeof(a), "Druck:%6.1fhPa", pres);
      if (STANDORT_HOEHE_M > 0) snprintf(b, sizeof(b), "NN:   %6.1fhPa", presNN);
      else                      snprintf(b, sizeof(b), "Hoehe: %5.0fm", alt);
      zeile(0, a); zeile(1, b);
      break;
    case 2: { // Uhrzeit / Datum
      struct tm t;
      if (getLocalTime(&t, 10)) {
        snprintf(a, sizeof(a), "%02d:%02d:%02d", t.tm_hour, t.tm_min, t.tm_sec);
        snprintf(b, sizeof(b), "%02d.%02d.%04d", t.tm_mday, t.tm_mon + 1, t.tm_year + 1900);
      } else {
        snprintf(a, sizeof(a), "Zeit wird");
        snprintf(b, sizeof(b), "synchronisiert");
      }
      zeile(0, a); zeile(1, b);
      break;
    }
    case 3:   // WLAN
      snprintf(a, sizeof(a), "WiFi: %d dBm", (int)WiFi.RSSI());
      zeile(0, a);
      zeile(1, WiFi.localIP().toString().c_str());
      break;
  }
}

void anzeigeSchalten(bool an) {
  anzeigeAn = an;
  if (an) { lcd.display(); lcd.backlight(); anzeigeAktualisieren(); }
  else    { lcd.noDisplay(); lcd.noBacklight(); }
}

// ================================================================ JSON
String zahl(float v, int stellen = 1) {
  return isnan(v) ? String("null") : String(v, stellen);
}

String messwertJson() {
  if (letzteMessungMs == 0) return "null";
  float mn, mx;
  minMax24h(mn, mx);
  String s = "{";
  s += "\"temperatur_c\":" + zahl(temp);
  s += ",\"luftfeuchte_prozent\":" + zahl(hum);
  s += ",\"luftdruck_hpa\":" + zahl(pres);
  s += ",\"luftdruck_meereshoehe_hpa\":" + zahl(presNN);
  s += ",\"luftdruck_trend_3h\":\"" + trend + "\"";
  s += ",\"temperatur_min_24h_c\":" + zahl(mn);
  s += ",\"temperatur_max_24h_c\":" + zahl(mx);
  s += ",\"alter_sekunden\":" + String((millis() - letzteMessungMs) / 1000);
  s += "}";
  return s;
}

String alarmeJson() {
  String s = "[";
  int start = 0;
  while (start < (int)alarme.length()) {
    int ende = alarme.indexOf(';', start);
    if (ende < 0) ende = alarme.length();
    if (s.length() > 1) s += ",";
    s += "\"" + alarme.substring(start, ende) + "\"";
    start = ende + 1;
  }
  return s + "]";
}

void sendeJson(int code, const String& json) {
  server.sendHeader("Cache-Control", "no-store");
  server.send(code, "application/json; charset=utf-8", json);
}

void sendeFehler(int code, const String& text) {
  sendeJson(code, "{\"ok\":false,\"fehler\":\"" + text + "\"}");
}

bool tokenOk() {
  const String erwartet = API_TOKEN;
  if (erwartet.length() == 0) return true;
  if (server.header("X-Token") == erwartet || server.arg("token") == erwartet) return true;
  sendeFehler(401, "Falsches oder fehlendes Token");
  return false;
}

// ================================================================ ASTRA-Schnittstelle
void routeMessen() {
  if (!tokenOk()) return;
  if (!sensorOk) return sendeFehler(503, "BME280 nicht gefunden - Verkabelung pruefen");
  if (!messen()) return sendeFehler(500, "Messung fehlgeschlagen");
  sendeJson(200, "{\"ok\":true,\"messung\":" + messwertJson() + "}");
}

void routeStart() {
  if (!tokenOk()) return;
  anzeigeSchalten(true);
  sendeJson(200, "{\"ok\":true,\"aktiv\":true,\"hinweis\":\"Anzeige eingeschaltet\",\"messung\":" + messwertJson() + "}");
}

void routeStop() {
  if (!tokenOk()) return;
  anzeigeSchalten(false);
  sendeJson(200, "{\"ok\":true,\"aktiv\":false,\"hinweis\":\"Anzeige ausgeschaltet, Messung laeuft weiter\"}");
}

void routeStatus() {
  if (!tokenOk()) return;
  String s = "{\"ok\":true";
  s += ",\"aktiv\":" + String(anzeigeAn ? "true" : "false");
  s += ",\"sensor_gefunden\":" + String(sensorOk ? "true" : "false");
  s += ",\"laufzeit_sekunden\":" + String(millis() / 1000);
  s += ",\"wlan_signal_dbm\":" + String(WiFi.RSSI());
  s += ",\"gespeicherte_werte\":" + String(dataCount);
  s += ",\"alarme\":" + alarmeJson();
  s += ",\"letzte_messung\":" + messwertJson();
  s += "}";
  sendeJson(200, s);
}

// ================================================================ Webseite
// Werte + Verlauf (älteste zuerst) für die Diagramme
void routeDaten() {
  String s;
  s.reserve(DATA_SIZE * 16 + 600);
  s = "{\"intervall_minuten\":" + String(SPEICHER_INTERVALL_MS / 60000);
  s += ",\"aktuell\":" + messwertJson();
  s += ",\"alarme\":" + alarmeJson();
  s += ",\"temp\":[";
  for (int i = dataCount - 1; i >= 0; i--) {
    s += zahl(verlauf(tempHistory, i));
    if (i) s += ",";
  }
  s += "],\"druck\":[";
  for (int i = dataCount - 1; i >= 0; i--) {
    s += zahl(verlauf(presHistory, i));
    if (i) s += ",";
  }
  s += "]}";
  sendeJson(200, s);
}

const char SEITE[] PROGMEM = R"HTML(<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Schreibtisch-Wetterstation</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<style>
 body{font-family:system-ui,Arial,sans-serif;background:#07040C;color:#EBDDFF;margin:0;padding:20px;text-align:center}
 h1{color:#B47CFF;letter-spacing:3px;font-size:22px}
 .werte{display:flex;flex-wrap:wrap;gap:12px;justify-content:center;margin:16px 0}
 .w{border:1px solid #6A35E8;border-radius:8px;padding:10px 16px;min-width:120px;background:#1A0F2E}
 .w b{display:block;font-size:26px;color:#fff}
 .w span{font-size:12px;color:#B9A5E0;text-transform:uppercase;letter-spacing:1px}
 .alarm{color:#FF4D6A;font-weight:bold;min-height:20px}
 .chart{max-width:900px;margin:10px auto;background:#1A0F2E;border:1px solid #6A35E8;border-radius:8px;padding:10px}
 small{color:#8C7BB0}
</style></head><body>
<h1>SCHREIBTISCH-WETTERSTATION</h1>
<div class="werte">
 <div class="w"><span>Temperatur</span><b id="t">–</b></div>
 <div class="w"><span>Luftfeuchte</span><b id="h">–</b></div>
 <div class="w"><span>Luftdruck</span><b id="p">–</b></div>
 <div class="w"><span>Tendenz 3 h</span><b id="tr">–</b></div>
 <div class="w"><span>Min / Max 24 h</span><b id="mm">–</b></div>
</div>
<div class="alarm" id="alarm"></div>
<div class="chart"><canvas id="tempChart"></canvas></div>
<div class="chart"><canvas id="presChart"></canvas></div>
<small>Aktualisiert sich jede Minute. Ein Messpunkt alle 4 Minuten, bis zu 24 Stunden.</small>
<script>
const f=(v,d=1)=>v==null?'–':v.toLocaleString('de-DE',{minimumFractionDigits:d,maximumFractionDigits:d});
const opts={responsive:true,animation:false,elements:{point:{radius:0}},spanGaps:true,
  plugins:{legend:{labels:{color:'#EBDDFF'}}},
  scales:{x:{ticks:{color:'#8C7BB0',maxTicksLimit:12},grid:{color:'#2a1d44'}},
          y:{ticks:{color:'#8C7BB0'},grid:{color:'#2a1d44'}}}};
let tc,pc;
async function laden(){
  const d=await (await fetch('/daten')).json();
  const a=d.aktuell||{};
  document.getElementById('t').textContent=f(a.temperatur_c)+' °C';
  document.getElementById('h').textContent=f(a.luftfeuchte_prozent,0)+' %';
  document.getElementById('p').textContent=f(a.luftdruck_hpa)+' hPa';
  document.getElementById('tr').textContent=a.luftdruck_trend_3h||'–';
  document.getElementById('mm').textContent=f(a.temperatur_min_24h_c)+' / '+f(a.temperatur_max_24h_c)+' °C';
  document.getElementById('alarm').textContent=(d.alarme||[]).map(x=>'⚠ '+x).join('  ');
  const n=d.temp.length, iv=d.intervall_minuten;
  const labels=d.temp.map((_,i)=>{const m=(n-1-i)*iv;return m?'-'+Math.floor(m/60)+':'+String(m%60).padStart(2,'0')+' h':'jetzt';});
  if(!tc){
    tc=new Chart(document.getElementById('tempChart'),{type:'line',options:opts,
      data:{labels,datasets:[{label:'Temperatur °C',data:d.temp,borderColor:'#FF6B8A',tension:.3}]}});
    pc=new Chart(document.getElementById('presChart'),{type:'line',options:opts,
      data:{labels,datasets:[{label:'Luftdruck hPa',data:d.druck,borderColor:'#B47CFF',tension:.3}]}});
  }else{
    tc.data.labels=labels;tc.data.datasets[0].data=d.temp;tc.update();
    pc.data.labels=labels;pc.data.datasets[0].data=d.druck;pc.update();
  }
}
laden();setInterval(laden,60000);
</script></body></html>)HTML";

void routeSeite() {
  server.send(200, "text/html; charset=utf-8", SEITE);
}

// ================================================================ WLAN
void wlanVerbinden() {
  zeile(0, "Verbinde WLAN...");
  zeile(1, WLAN_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(MDNS_NAME);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WLAN_SSID, WLAN_PASSWORT);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED) {
    if (millis() - start > 20000) {
      zeile(0, "WLAN Fehler");
      zeile(1, "Neustart...");
      delay(2000);
      ESP.restart();
    }
    delay(500);
    Serial.print(".");
  }
  Serial.printf("\nWLAN OK, IP: %s\n", WiFi.localIP().toString().c_str());
  zeile(0, "WLAN OK");
  zeile(1, WiFi.localIP().toString().c_str());
}

// ================================================================ Setup / Loop
void setup() {
  Serial.begin(115200);
  Wire.begin();   // SDA 21, SCL 22 – LCD und BME280 hängen am selben Bus

  lcd.init();
  lcd.backlight();
  lcd.createChar(0, sun);
  lcd.createChar(1, cloud);
  lcd.createChar(2, rain);

  for (int i = 0; i < DATA_SIZE; i++) { tempHistory[i] = NAN; presHistory[i] = NAN; }

  zeile(0, "Starte Sensor...");
  zeile(1, "");
  sensorOk = sensorStarten();
  if (!sensorOk) {
    zeile(0, "BME280 Fehler");
    zeile(1, "Kabel pruefen");
    Serial.println("BME280 nicht gefunden (SDA 21, SCL 22, 3.3V, GND pruefen)");
    delay(2000);
  }

  wlanVerbinden();
  configTzTime(ZEITZONE, NTP_SERVER);   // Zeitzone + Sommerzeit automatisch

  if (MDNS.begin(MDNS_NAME)) {
    MDNS.addService("http", "tcp", 80);
    Serial.printf("Erreichbar unter http://%s.local\n", MDNS_NAME);
  }

  const char* kopfzeilen[] = {"X-Token"};
  server.collectHeaders(kopfzeilen, 1);
  server.on("/",       HTTP_GET, routeSeite);
  server.on("/daten",  HTTP_GET, routeDaten);
  server.on("/messen", HTTP_GET, routeMessen);
  server.on("/start",  HTTP_GET, routeStart);
  server.on("/stop",   HTTP_GET, routeStop);
  server.on("/status", HTTP_GET, routeStatus);
  server.onNotFound([]() { sendeFehler(404, "Unbekannte Adresse"); });
  server.begin();

  if (messen()) speichern();   // erster Punkt im Verlauf
  auswerten();
  delay(1500);
}

void loop() {
  server.handleClient();
  uint32_t jetzt = millis();

  // Sensor fehlt? Alle 10 s neu versuchen.
  static uint32_t letzterVersuch = 0;
  if (!sensorOk && jetzt - letzterVersuch > 10000) {
    letzterVersuch = jetzt;
    sensorOk = sensorStarten();
  }

  static uint32_t letzteMessung = 0;
  if (jetzt - letzteMessung >= MESS_INTERVALL_MS) {
    letzteMessung = jetzt;
    if (messen()) auswerten();
  }

  static uint32_t letzteSpeicherung = 0;
  if (jetzt - letzteSpeicherung >= SPEICHER_INTERVALL_MS) {
    letzteSpeicherung = jetzt;
    if (sensorOk && !isnan(temp)) { speichern(); auswerten(); }
  }

  static uint32_t letzteAnzeige = 0;
  if (anzeigeAn && jetzt - letzteAnzeige >= LCD_INTERVALL_MS) {
    letzteAnzeige = jetzt;
    anzeigeAktualisieren();
  }

  // WLAN länger als 60 s weg? Neu starten (Verlauf geht dabei verloren).
  static uint32_t offlineSeit = 0;
  if (WiFi.status() != WL_CONNECTED) {
    if (offlineSeit == 0) offlineSeit = jetzt;
    if (jetzt - offlineSeit > 60000) ESP.restart();
  } else {
    offlineSeit = 0;
  }

  delay(2);
}
