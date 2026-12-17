"""Google-Bewertungen für die Orte-Suche (optional, Google Places API „New“).

Nur wenn GOOGLE_MAPS_API_KEY in der .env steht. Abgefragt wird ausschließlich das Lokal, das du
dir gerade ansiehst („Zeig mir Nummer 3“, Route) – eine einzige Anfrage, nie die ganze Liste.

Kostenschutz (siehe docs/ORTE.md):
  - eigene Tagesgrenze in ASTRA: orte.google_tageslimit (Standard 25 Abrufe/Tag, ≈ 750/Monat –
    unter der kostenlosen Monatsmenge der Places-API für Bewertungen),
  - jedes Lokal wird pro Sitzung nur einmal abgefragt (Zwischenspeicher im Arbeitsspeicher),
  - zusätzlich bitte das Tageslimit in der Google Cloud Console setzen – das ist die harte Sperre.

Google-Daten werden nicht dauerhaft gespeichert (Nutzungsbedingungen) und immer mit
„Quelle: Google Maps“ und Link angezeigt.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.request
from datetime import date
from typing import Any, Callable

from .config import Config

log = logging.getLogger("astra.google_places")

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
# Nur diese Felder anfordern – weniger Felder = günstigere Abrechnungsstufe
FIELDS = ",".join([
    "places.id", "places.displayName", "places.location", "places.rating",
    "places.userRatingCount", "places.priceLevel", "places.googleMapsUri",
])
PRICE = {"PRICE_LEVEL_FREE": "gratis", "PRICE_LEVEL_INEXPENSIVE": "€", "PRICE_LEVEL_MODERATE": "€€",
         "PRICE_LEVEL_EXPENSIVE": "€€€", "PRICE_LEVEL_VERY_EXPENSIVE": "€€€€"}
MAX_ABSTAND_M = 200   # Google-Treffer muss so nah am OpenStreetMap-Ort liegen


def api_key() -> str:
    return os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()


class GoogleRatings:
    def __init__(self, config: Config, http: Callable[..., Any] | None = None,
                 today: Callable[[], date] | None = None) -> None:
        self.config = config
        self._http = http or _post_json
        self._today = today or date.today
        self._cache: dict[str, dict[str, Any] | None] = {}
        self._lock = threading.Lock()

    # ---------------------------------------------------------- Einstellungen
    @property
    def settings(self) -> dict[str, Any]:
        return self.config.section("orte")

    @property
    def enabled(self) -> bool:
        return bool(api_key()) and bool(self.settings.get("google_bewertungen", True))

    @property
    def limit(self) -> int:
        return max(0, int(self.settings.get("google_tageslimit", 25) or 0))

    def _counter_path(self):
        folder = self.config.resolve_path(str(self.settings.get("path", "data/orte")))
        return folder / "google_zaehler.json"

    def used_today(self) -> int:
        try:
            data = json.loads(self._counter_path().read_text(encoding="utf-8"))
            return int(data.get("anzahl", 0)) if data.get("datum") == self._today().isoformat() else 0
        except (OSError, ValueError):
            return 0

    def _count(self) -> None:
        path = self._counter_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"datum": self._today().isoformat(), "anzahl": self.used_today() + 1}),
                        encoding="utf-8")

    # ---------------------------------------------------------- Abfrage
    def lookup(self, place: dict[str, Any]) -> dict[str, Any] | None:
        """Bewertung für einen Ort aus der OSM-Liste; None = nicht verfügbar (kein Fehler)."""
        if not self.enabled:
            return None
        key = place.get("osm") or f"{place['name']}@{place['lat']},{place['lon']}"
        with self._lock:
            if key in self._cache:
                return self._cache[key]
            if self.used_today() >= self.limit:
                log.info("Google-Tageslimit (%s) erreicht – keine Bewertung für %s", self.limit, place["name"])
                return {"limit": True}
            self._count()   # vor dem Abruf zählen: auch fehlgeschlagene Abrufe zählen bei Google
        body = {
            "textQuery": place["name"] + (f", {place['adresse']}" if place.get("adresse") else ""),
            "languageCode": "de",
            "maxResultCount": 1,
            "locationBias": {"circle": {"center": {"latitude": place["lat"], "longitude": place["lon"]},
                                        "radius": 150.0}},
        }
        try:
            data = self._http(SEARCH_URL, body, {"X-Goog-Api-Key": api_key(), "X-Goog-FieldMask": FIELDS})
        except Exception as exc:  # noqa: BLE001 - ohne Bewertung weiter
            log.warning("Google Places: %s", _safe(exc))
            return None
        result = self._parse(data, place)
        with self._lock:
            self._cache[key] = result
        return result

    @staticmethod
    def _parse(data: Any, place: dict[str, Any]) -> dict[str, Any] | None:
        from .places import distance_m

        hits = (data or {}).get("places") or []
        if not hits:
            return None
        hit = hits[0]
        loc = hit.get("location") or {}
        if "latitude" not in loc or distance_m(place["lat"], place["lon"], loc["latitude"],
                                               loc.get("longitude", 0)) > MAX_ABSTAND_M:
            return None   # anderes Lokal erwischt – lieber keine Bewertung als eine falsche
        if hit.get("rating") is None:
            return None
        return {
            "bewertung": round(float(hit["rating"]), 1),
            "anzahl": int(hit.get("userRatingCount") or 0),
            "preis": PRICE.get(hit.get("priceLevel", ""), ""),
            "maps_url": str(hit.get("googleMapsUri") or "")[:300],
            "name": str((hit.get("displayName") or {}).get("text", ""))[:80],
        }


def _safe(exc: BaseException) -> str:
    """Fehlertext ohne Schlüssel (falls er in einer URL o. ä. auftaucht)."""
    text = str(exc)
    key = api_key()
    return text.replace(key, "***") if key else text


def _post_json(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float = 10) -> Any:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - feste https-Adresse
        return json.loads(resp.read().decode("utf-8"))
