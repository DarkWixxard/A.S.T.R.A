"""Werkzeug für den Schreibtischsensor (ESP32 + BME280, Firmware in firmware/schreibtisch_sensor).

Der ESP32 ist ein kleiner Webserver im lokalen WLAN:
    /messen  /start  /stop  /status   -> antworten mit JSON
Das Token wird als HTTP-Header "X-Token" mitgeschickt.

Einstellungen:
    config.yaml  -> schreibtisch.url, schreibtisch.aktiv, schreibtisch.timeout
    .env         -> ESP32_TOKEN  (dasselbe Token wie API_TOKEN in secrets.h)
"""

from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from typing import Any

from ..config import Config
from .registry import ToolRegistry

ACTIONS = {"messen": "/messen", "start": "/start", "stop": "/stop", "status": "/status"}

# Gerät im eigenen WLAN -> nie über einen (Firmen-)Proxy gehen
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def comfort_notes(messung: dict[str, Any] | None) -> list[str]:
    """Einfache Einordnung der Werte, damit ASTRA z. B. 'Ist die Luft zu trocken?' beantworten kann."""
    if not isinstance(messung, dict):
        return []
    notes = []
    temp = messung.get("temperatur_c")
    hum = messung.get("luftfeuchte_prozent")
    if isinstance(temp, (int, float)):
        if temp < 19:
            notes.append("Temperatur eher kühl für einen Arbeitsplatz (angenehm sind etwa 20–23 °C).")
        elif temp > 25:
            notes.append("Temperatur eher warm für einen Arbeitsplatz (angenehm sind etwa 20–23 °C).")
        else:
            notes.append("Temperatur im angenehmen Bereich.")
    if isinstance(hum, (int, float)):
        if hum < 30:
            notes.append("Luft ist sehr trocken (unter 30 %) – Lüften bringt bei Kälte wenig, eher Pflanzen oder Luftbefeuchter.")
        elif hum < 40:
            notes.append("Luft ist etwas trocken (ideal sind 40–60 %).")
        elif hum > 65:
            notes.append("Luftfeuchtigkeit hoch (über 65 %) – lüften, sonst droht Schimmel.")
        else:
            notes.append("Luftfeuchtigkeit im idealen Bereich (40–60 %).")
    return notes


class DeskSensor:
    def __init__(self, url: str, token: str = "", timeout: float = 5.0) -> None:
        self.url = url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def call(self, action: str) -> dict[str, Any]:
        path = ACTIONS.get(action)
        if path is None:
            raise ValueError(f"Unbekannte Aktion: {action}")
        req = urllib.request.Request(
            self.url + path,
            headers={"X-Token": self.token, "User-Agent": "astra-assistant/0.1"},
        )
        try:
            with _OPENER.open(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("fehler", "")
            except Exception:
                detail = ""
            if exc.code == 401:
                raise PermissionError(
                    "Der Sensor lehnt das Token ab. ESP32_TOKEN in der .env muss genau dem "
                    "API_TOKEN in secrets.h entsprechen.") from None
            raise RuntimeError(f"Sensor meldet Fehler {exc.code}: {detail or exc.reason}") from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            raise ConnectionError(
                f"Der Schreibtischsensor unter {self.url} antwortet nicht ({getattr(exc, 'reason', exc)}). "
                "Ist der ESP32 eingeschaltet und im WLAN? Klappt 'schreibtisch.local' nicht, "
                "trag in config.yaml bei schreibtisch.url die IP-Adresse ein.") from None

        messung = data.get("messung") if action != "status" else data.get("letzte_messung")
        notes = comfort_notes(messung)
        if notes:
            data["einordnung"] = notes
        return data


def register_desk_sensor(registry: ToolRegistry, config: Config) -> None:
    settings = config.section("schreibtisch")
    if not settings.get("aktiv", True):
        return
    sensor = DeskSensor(
        url=str(settings.get("url") or "http://schreibtisch.local"),
        token=os.environ.get("ESP32_TOKEN", ""),
        timeout=float(settings.get("timeout", 5)),
    )

    @registry.tool(
        "desk_sensor",
        "Steuert die Wetterstation auf dem Schreibtisch des Benutzers (ESP32 mit BME280 und "
        "LCD-Anzeige). Sie misst Raumtemperatur, Luftfeuchtigkeit und Luftdruck direkt am "
        "Arbeitsplatz und kennt Min/Max der letzten 24 Stunden sowie die Luftdruck-Tendenz. "
        "Aktionen: 'messen' = jetzt messen (für Fragen wie 'Wie warm ist es?', 'Ist die Luft "
        "zu trocken?', 'Wie ist das Raumklima?', 'Wird das Wetter schlechter?'); 'start' = "
        "Station bzw. Anzeige einschalten ('anmachen'); 'stop' = Anzeige ausschalten (gemessen "
        "wird weiter); 'status' = Zustand, Alarme, letzter Wert, WLAN-Signal. "
        "Für das Wetter draußen stattdessen get_weather benutzen.",
        properties={
            "action": {
                "type": "string",
                "description": "Was der Sensor tun soll",
                "enum": list(ACTIONS),
            },
        },
        required=["action"],
        status="fragt Schreibtischsensor",
    )
    def desk_sensor(action: str) -> dict:
        return sensor.call(action)
