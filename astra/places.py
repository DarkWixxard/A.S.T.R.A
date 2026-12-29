"""Orte-Suche mit Karte: Restaurants (und mehr) finden und im HUD auf einem 3D-Globus zeigen.

Alles läuft über freie Dienste ohne Schlüssel und ohne Zahlungsmethode:
  - Ort → Koordinaten:  Nominatim (OpenStreetMap)
  - Orte suchen:        Overpass API (OpenStreetMap-Daten: Name, Küche, Öffnungszeiten …)
  - Route + Dauer:      OSRM (routing.openstreetmap.de für Auto, Rad, zu Fuß)
  - Satellitenbild:     Esri World Imagery (lädt das HUD selbst, siehe app.js)

Ablauf:
  „Such mir Restaurants in Erlangen“  -> find_places  -> Globus zoomt auf Erlangen, Marker erscheinen
  „Zeig mir Nummer 3“                 -> show_place   -> Kamera fliegt schräg auf das Lokal
  „Zeig mir eine Route dorthin“       -> place_route  -> Route auf der Karte + Dauer
  „Such mir Wanderwege in Kemnath“    -> find_trails  -> dieselbe Karte mit Wegverläufen (astra/trails.py)
  „Schließ die Karte“                 -> close_map    -> Kern wieder allein in der Mitte

Ereignisse an das HUD (JSON-fähige dicts, gesendet über emit):
  {"type": "orte_start",      "id", "titel", "ort", "zentrum": {lat, lon}, "radius_m", "art"}
  {"type": "orte_ergebnisse", "id", "titel", "ort", "zentrum", "radius_m", "heimat", "orte": [...]}
  {"type": "orte_fokus",      "id", "nr"}
  {"type": "orte_route",      "id", "nr", "modus", "dauer_s", "distanz_m", "linie": [[lon, lat], ...], "start"}
  {"type": "orte_google",     "id", "nr", "google": {bewertung, anzahl, preis, maps_url} | None}  (optional)
  {"type": "orte_schliessen"}
  {"type": "orte_fehler",     "id", "text"}
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Callable

from . import sights
from . import trails as wege
from .config import Config

log = logging.getLogger("astra.places")

Emit = Callable[[dict[str, Any]], None]

USER_AGENT = "ASTRA-Assistent/1.0 (privater Sprachassistent; github.com/darkwixxard/a.s.t.r.a)"

# Kategorie -> OSM-Filter (Schlüssel, Werte-Regex)
KATEGORIEN: dict[str, tuple[str, str, str]] = {
    # name: (osm-Schlüssel, Regex, Anzeigename Mehrzahl)
    "restaurant": ("amenity", "restaurant|fast_food|food_court", "RESTAURANTS"),
    "schnellimbiss": ("amenity", "fast_food", "IMBISSE"),
    "cafe": ("amenity", "cafe", "CAFÉS"),
    "bar": ("amenity", "bar|pub", "BARS"),
    "biergarten": ("amenity", "biergarten", "BIERGÄRTEN"),
    "eisdiele": ("amenity", "ice_cream", "EISDIELEN"),
    "baeckerei": ("shop", "bakery", "BÄCKEREIEN"),
    "supermarkt": ("shop", "supermarket", "SUPERMÄRKTE"),
    "apotheke": ("amenity", "pharmacy", "APOTHEKEN"),
    "tankstelle": ("amenity", "fuel", "TANKSTELLEN"),
    # eigene Abfrage über mehrere OSM-Schlüssel, siehe sights.py
    sights.KATEGORIE: ("tourism", "", "SEHENSWÜRDIGKEITEN"),
}

# Deutsche Begriffe -> OSM-cuisine-Werte
KUECHEN: dict[str, str] = {
    "italienisch": "italian|pizza", "italiener": "italian|pizza", "pizza": "pizza|italian",
    "pizzeria": "pizza|italian", "pasta": "italian|pasta",
    "sushi": "sushi|japanese", "japanisch": "japanese|sushi|ramen", "japaner": "japanese|sushi|ramen",
    "ramen": "ramen|japanese",
    "chinesisch": "chinese", "chinese": "chinese", "asiatisch": "asian|chinese|thai|vietnamese|japanese|korean",
    "asiate": "asian|chinese|thai|vietnamese|japanese|korean",
    "thai": "thai", "thailändisch": "thai", "vietnamesisch": "vietnamese", "koreanisch": "korean",
    "indisch": "indian", "inder": "indian",
    "griechisch": "greek", "grieche": "greek",
    "türkisch": "turkish|kebab", "türke": "turkish|kebab", "döner": "kebab|turkish", "kebab": "kebab|turkish",
    "burger": "burger", "amerikanisch": "american|burger",
    "mexikanisch": "mexican|tex-mex", "mexikaner": "mexican|tex-mex",
    "spanisch": "spanish|tapas", "tapas": "tapas|spanish",
    "französisch": "french", "deutsch": "german|regional|bavarian|franconian",
    "fränkisch": "franconian|regional|german|bavarian", "bayerisch": "bavarian|regional|german",
    "regional": "regional|german|franconian|bavarian",
    "steak": "steak_house", "steakhaus": "steak_house", "fisch": "fish|seafood",
    "libanesisch": "lebanese", "orientalisch": "lebanese|arab|middle_eastern|turkish|syrian|persian",
    "falafel": "falafel|lebanese|arab", "vietnamese": "vietnamese",
}
DIAETEN = {"vegan": "diet:vegan", "vegetarisch": "diet:vegetarian", "glutenfrei": "diet:gluten_free"}

MODI = {
    "auto": ("routed-car", "driving"),
    "rad": ("routed-bike", "driving"),
    "fuss": ("routed-foot", "driving"),
}
MODUS_TEXT = {"auto": "mit dem Auto", "rad": "mit dem Rad", "fuss": "zu Fuß"}

_DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
_DAY_DE = {"Mo": "Mo", "Tu": "Di", "We": "Mi", "Th": "Do", "Fr": "Fr", "Sa": "Sa", "Su": "So"}
_COORD_RE = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")
_NAEHE_RE = re.compile(r"^(?:|hier|in der nähe|in meiner nähe|nähe|um mich herum|bei mir|zuhause|zu hause|daheim)$",
                       re.IGNORECASE)
# „in der Umgebung“: rund um den Ort, der gerade auf der Karte zu sehen ist
_UMGEBUNG_RE = re.compile(r"^(?:in der |in dieser |die |der )?(?:umgebung|gegend)(?: davon)?$|^(?:dort|da|rundherum|drumherum)$",
                          re.IGNORECASE)


class PlacesError(RuntimeError):
    """Fehler, der dem Benutzer gezeigt werden kann."""


# ---------------------------------------------------------------- Hilfsfunktionen
_MAP_HOSTS = ("maps.google.", "maps.app.goo.gl", "openstreetmap.org", "osm.org", "maps.apple.com",
              "wego.here.com", "waze.com", "earth.google.com", "routing.openstreetmap.de")


def is_map_url(url: str) -> bool:
    """True für Links auf Karten- und Routendienste (Google Maps, OSM, Apple Karten …).

    Solche Seiten öffnet ASTRA nicht im Browser, wenn die Karte im HUD läuft."""
    raw = url.strip().lower()
    if "://" not in raw:
        raw = "https://" + raw
    parts = urllib.parse.urlsplit(raw)
    host = (parts.hostname or "").removeprefix("www.")
    path = parts.path
    if any(host == h.rstrip(".") or host.startswith(h) or host.endswith("." + h.rstrip("."))
           for h in _MAP_HOSTS):
        return True
    if re.match(r"(.+\.)?google\.[a-z.]+$", host) and (path.startswith("/maps") or "/maps/" in path):
        return True
    if host == "goo.gl" and path.startswith("/maps"):
        return True
    if host.endswith("bing.com") and path.startswith("/maps"):
        return True
    return False


ART_NAMEN = {
    "administrative": "Gemeinde", "city": "Stadt", "town": "Stadt", "village": "Dorf", "hamlet": "Weiler",
    "suburb": "Stadtteil", "county": "Landkreis", "state": "Bundesland", "country": "Land",
    "house": "Adresse", "building": "Gebäude", "attraction": "Sehenswürdigkeit", "museum": "Museum",
    "castle": "Burg", "church": "Kirche", "cathedral": "Dom", "park": "Park", "peak": "Berg",
    "lake": "See", "station": "Bahnhof", "school": "Schule", "university": "Universität",
    "hospital": "Krankenhaus", "stadium": "Stadion", "zoo": "Zoo", "viewpoint": "Aussichtspunkt",
    "place_of_worship": "Kirche", "volcano": "Berg", "ruins": "Ruine", "monument": "Denkmal",
    "memorial": "Gedenkstätte", "theatre": "Theater", "townhall": "Rathaus", "square": "Platz",
    "residential": "Straße", "primary": "Straße", "secondary": "Straße", "tertiary": "Straße",
    "water": "Gewässer", "river": "Fluss", "forest": "Wald", "wood": "Wald", "airport": "Flughafen",
    "aerodrome": "Flugplatz", "swimming_pool": "Schwimmbad", "playground": "Spielplatz",
}


def town_center(hits: list[dict[str, Any]]) -> dict[str, Any]:
    """Bester Nominatim-Treffer. Ist das ein Gemeindegebiet, nehmen wir den gleichnamigen Ort darin:
    Die Mitte des Gebiets liegt oft Kilometer neben der Stadt (z. B. bei Kemnath)."""
    first = hits[0]
    if first.get("category") != "boundary" or len(first.get("boundingbox") or []) != 4:
        return first
    south, north, west, east = (float(x) for x in first["boundingbox"])
    for hit in hits[1:]:
        if (hit.get("category") == "place" and hit.get("type") in ("city", "town", "village", "hamlet")
                and hit.get("name") == first.get("name")
                and south <= float(hit["lat"]) <= north and west <= float(hit["lon"]) <= east):
            return hit
    return first


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Luftlinie in Metern (Haversine)."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def cuisine_regex(kueche: str) -> str:
    """„Italiener“, „sushi“, „italian“ -> Regex für das OSM-Feld cuisine."""
    words = [w for w in re.split(r"[\s,/]+|\bund\b|\boder\b", kueche.lower().strip()) if w]
    parts: list[str] = []
    for word in words:
        word = re.sub(r"(?:e|en|es|er|s)$", "", word) if word not in KUECHEN else word
        hit = KUECHEN.get(word) or next((v for k, v in KUECHEN.items() if k.startswith(word) and len(word) >= 4), "")
        parts.append(hit or re.sub(r"[^a-z0-9_-]", "", word))
    return "|".join(dict.fromkeys(p for p in "|".join(parts).split("|") if p))


# ---------------------------------------------------------------- Öffnungszeiten
def _parse_days(spec: str) -> set[int] | None:
    days: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            if a[:2] not in _DAYS or b[:2] not in _DAYS:
                return None
            i, j = _DAYS.index(a[:2]), _DAYS.index(b[:2])
            k = i
            while True:
                days.add(k)
                if k == j:
                    break
                k = (k + 1) % 7
        elif part[:2] in _DAYS and len(part) == 2:
            days.add(_DAYS.index(part))
        elif part == "PH":
            continue
        else:
            return None
    return days


def _minutes(text: str) -> int:
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def parse_opening_hours(value: str) -> list[tuple[int, int, int]] | None:
    """Einfacher Parser für das OSM-Feld opening_hours.

    Liefert Zeitfenster (Wochentag 0=Mo, Start-Minute, Ende-Minute); Ende > 1440 heißt „bis
    nach Mitternacht“. Unbekannte Schreibweisen -> None (dann zeigt das HUD die Rohdaten).
    Unterstützt: „24/7“, „Mo-Fr 11:00-22:00; Sa,Su 12:00-14:30,17:30-23:00“, „Mo off“, „PH off“.
    """
    value = (value or "").strip()
    if not value:
        return None
    if value == "24/7":
        return [(d, 0, 1440) for d in range(7)]
    slots: dict[int, list[tuple[int, int]]] = {}
    for rule in value.split(";"):
        rule = rule.strip()
        if not rule:
            continue
        if rule.startswith("PH"):
            continue  # Feiertage ignorieren wir
        m = re.match(r"^([A-Za-z,\- ]*?)\s*((?:\d{1,2}:\d{2}-\d{1,2}:\d{2}\+?\s*,?\s*)+|off|closed)$", rule)
        if not m:
            return None
        day_spec, times = m.group(1).replace(" ", ""), m.group(2).strip()
        days = _parse_days(day_spec) if day_spec else set(range(7))
        if days is None:
            return None
        if times in ("off", "closed"):
            for d in days:
                slots[d] = []
            continue
        ranges = []
        for t in re.findall(r"(\d{1,2}:\d{2})-(\d{1,2}:\d{2})", times):
            start, end = _minutes(t[0]), _minutes(t[1])
            if end <= start:
                end += 1440
            ranges.append((start, end))
        for d in days:
            slots[d] = ranges  # spätere Regeln überschreiben frühere (wie in OSM üblich)
    return [(d, s, e) for d, ranges in sorted(slots.items()) for s, e in ranges]


def open_state(value: str, now: datetime | None = None) -> dict[str, Any]:
    """{"offen": True/False/None, "text": "offen bis 22:00" | "öffnet morgen 11:00" | ""}"""
    slots = parse_opening_hours(value)
    if slots is None:
        return {"offen": None, "text": ""}
    if len(slots) == 7 and all(s == 0 and e == 1440 for _, s, e in slots):
        return {"offen": True, "text": "rund um die Uhr offen"}
    now = now or datetime.now()
    wd, minute = now.weekday(), now.hour * 60 + now.minute
    # gerade offen? (auch Fenster vom Vortag, die über Mitternacht gehen)
    for d, s, e in slots:
        if d == wd and s <= minute < e:
            return {"offen": True, "text": f"offen bis {_hhmm(e)}"}
        if d == (wd - 1) % 7 and e > 1440 and minute < e - 1440:
            return {"offen": True, "text": f"offen bis {_hhmm(e)}"}
    # nächste Öffnung innerhalb einer Woche
    for add in range(0, 8):
        day = (wd + add) % 7
        starts = sorted(s for d, s, _ in slots if d == day and (add > 0 or s > minute))
        if starts:
            when = "heute" if add == 0 else "morgen" if add == 1 else _DAY_DE[_DAYS[day]]
            return {"offen": False, "text": f"öffnet {when} {_hhmm(starts[0])}"}
    return {"offen": False, "text": "geschlossen"}


def _hhmm(minutes: int) -> str:
    minutes %= 1440
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


# ---------------------------------------------------------------- Ergebnisse aufbereiten
def normalize_element(el: dict[str, Any], center: tuple[float, float], now: datetime | None = None) -> dict[str, Any] | None:
    """Ein Overpass-Element -> Eintrag für Liste und Karte (ohne Namen: None)."""
    tags = el.get("tags") or {}
    name = (tags.get("name") or "").strip()
    if not name:
        return None
    lat = el.get("lat", (el.get("center") or {}).get("lat"))
    lon = el.get("lon", (el.get("center") or {}).get("lon"))
    if lat is None or lon is None:
        return None
    lat, lon = float(lat), float(lon)
    street = " ".join(x for x in (tags.get("addr:street", ""), tags.get("addr:housenumber", "")) if x)
    city = " ".join(x for x in (tags.get("addr:postcode", ""), tags.get("addr:city", "")) if x)
    hours = (tags.get("opening_hours") or "").strip()
    state = open_state(hours, now)
    kueche = [c.strip().replace("_", " ") for c in (tags.get("cuisine") or "").replace(",", ";").split(";") if c.strip()]
    merkmale = []
    if tags.get("diet:vegan") in ("yes", "only"):
        merkmale.append("vegan" if tags["diet:vegan"] == "only" else "vegane Gerichte")
    if tags.get("diet:vegetarian") in ("yes", "only"):
        merkmale.append("vegetarisch")
    if tags.get("outdoor_seating") == "yes":
        merkmale.append("draußen sitzen")
    if tags.get("takeaway") in ("yes", "only"):
        merkmale.append("zum Mitnehmen")
    if tags.get("delivery") == "yes":
        merkmale.append("Lieferung")
    if tags.get("wheelchair") == "yes":
        merkmale.append("barrierefrei")
    website = tags.get("website") or tags.get("contact:website") or ""
    if website and not re.match(r"^https?://", website):
        website = "https://" + website
    art = tags.get("amenity") or tags.get("shop") or ""
    return {
        "osm": f"{el.get('type', 'node')}/{el.get('id', '')}",
        "name": name[:80],
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "art": {"restaurant": "Restaurant", "fast_food": "Imbiss", "cafe": "Café", "bar": "Bar", "pub": "Kneipe",
                "biergarten": "Biergarten", "ice_cream": "Eisdiele", "bakery": "Bäckerei",
                "supermarket": "Supermarkt", "pharmacy": "Apotheke", "fuel": "Tankstelle",
                "food_court": "Food Court"}.get(art, art.replace("_", " ").title()),
        "kueche": kueche[:4],
        "adresse": ", ".join(x for x in (street, city) if x),
        "oeffnungszeiten": hours[:160],
        "offen": state["offen"],
        "status": state["text"],
        "website": website[:200] if re.match(r"^https?://[^\s]+$", website) else "",
        "merkmale": merkmale,
        "entfernung_m": round(distance_m(center[0], center[1], lat, lon)),
    }


def rank_places(places: list[dict[str, Any]], limit: int, nur_offen: bool = False) -> list[dict[str, Any]]:
    """Ohne Bewertungen sortieren wir nach Entfernung, gut beschriebene Orte (Öffnungszeiten,
    Küche, Website) leicht bevorzugt. Doppelte Namen am gleichen Ort fallen weg."""
    unique: list[dict[str, Any]] = []
    for p in places:
        if any(q["name"].lower() == p["name"].lower() and distance_m(q["lat"], q["lon"], p["lat"], p["lon"]) < 80
               for q in unique):
            continue
        if nur_offen and p["offen"] is False:
            continue
        unique.append(p)

    def score(p: dict[str, Any]) -> float:
        bonus = (0.15 if p["oeffnungszeiten"] else 0) + (0.1 if p["kueche"] else 0) + (0.05 if p["website"] else 0)
        if nur_offen and p["offen"] is None:
            bonus -= 0.3  # unbekannt, ob offen -> nach hinten
        return p["entfernung_m"] * (1 - bonus)

    result = sorted(unique, key=score)[:limit]
    for i, p in enumerate(result, 1):
        p["nr"] = i
    return result


def overpass_query(lat: float, lon: float, radius_m: int, kategorie: str, kueche: str = "",
                   diaet: str = "", name: str = "") -> str:
    if kategorie == sights.KATEGORIE:
        return sights.sights_query(lat, lon, radius_m, _ql(re.escape(name)))
    key, values, _ = KATEGORIEN.get(kategorie, KATEGORIEN["restaurant"])
    filters = f'["{key}"~"^({values})$"]'
    if kueche:
        filters += f'["cuisine"~"{_ql(cuisine_regex(kueche))}",i]'
    if diaet in DIAETEN:
        filters += f'["{DIAETEN[diaet]}"~"^(yes|only)$"]'
    if name:
        filters += f'["name"~"{_ql(re.escape(name))}",i]'
    return (f"[out:json][timeout:25];nwr{filters}(around:{int(radius_m)},{lat:.6f},{lon:.6f});"
            "out center tags 300;")


def _ql(text: str) -> str:
    """Text sicher in eine Overpass-Zeichenkette setzen."""
    return text.replace("\\", "\\\\").replace('"', '\\"')[:200]


# ---------------------------------------------------------------- Manager
class PlacesManager:
    """Gemeinsam für alle HUD-Fenster: merkt sich die letzte Suche (für „Nummer 3“ und Route)."""

    def __init__(self, config: Config, emit: Emit | None = None,
                 http: Callable[..., Any] | None = None, google: Any | None = None,
                 tiles: Callable[[str], bytes] | None = None) -> None:
        from .google_places import GoogleRatings

        self.config = config
        # optional: Google-Bewertungen (nur mit GOOGLE_MAPS_API_KEY, mit Tageslimit)
        self.google = google if google is not None else GoogleRatings(config)
        self.emit = emit or (lambda payload: None)
        self._http = http or _http_json
        self._elevation = wege.Elevation(str(self.settings.get("hoehen_url") or ""), tiles)
        self._lock = threading.Lock()
        self._geo_cache: dict[str, dict[str, Any]] = {}
        self._last_nominatim = 0.0
        self.current: dict[str, Any] | None = None
        self.open = False

    # ---------------------------------------------------------- Einstellungen
    @property
    def settings(self) -> dict[str, Any]:
        return self.config.section("orte")

    def _url(self, key: str) -> str:
        return str(self.settings.get(key) or "").rstrip("/")

    # ---------------------------------------------------------- Geokodierung
    def geocode(self, text: str) -> dict[str, Any]:
        """Ort, Adresse oder „lat, lon“ -> {"lat", "lon", "name"}."""
        text = text.strip()
        m = _COORD_RE.match(text)
        if m:
            return {"lat": float(m.group(1)), "lon": float(m.group(2)), "name": text}
        key = text.lower()
        if key in self._geo_cache:
            return self._geo_cache[key]
        # Nominatim erlaubt höchstens eine Anfrage pro Sekunde
        wait = 1.1 - (time.monotonic() - self._last_nominatim)
        if wait > 0:
            time.sleep(wait)
        self._last_nominatim = time.monotonic()
        url = self._url("nominatim_url") + "/search?" + urllib.parse.urlencode(
            {"q": text, "format": "jsonv2", "limit": 8, "accept-language": "de"})
        data = self._http(url)
        if not data:
            raise PlacesError(f"Ich habe den Ort „{text}“ nicht gefunden.")
        hit = town_center(data)
        name = hit.get("name") or str(hit.get("display_name", text)).split(",")[0]
        result = {"lat": float(hit["lat"]), "lon": float(hit["lon"]), "name": name}
        self._geo_cache[key] = result
        return result

    def home(self) -> dict[str, Any]:
        """Startpunkt für „in der Nähe“ und Routen: orte.heimat, sonst der Wetter-Standort."""
        text = str(self.settings.get("heimat") or "").strip() or str(
            self.config.tools.get("default_location") or "").strip()
        if not text:
            raise PlacesError("Ich kenne deinen Standort nicht. Trag ihn in config.yaml unter orte.heimat ein.")
        place = self.geocode(text)
        return {**place, "name": "Zuhause" if self.settings.get("heimat") else place["name"]}

    # ---------------------------------------------------------- Suche
    def search(self, kategorie: str = "restaurant", ort: str = "", kueche: str = "", diaet: str = "",
               name: str = "", jetzt_offen: bool = False, radius_km: float | None = None,
               now: datetime | None = None) -> dict[str, Any]:
        kategorie = kategorie if kategorie in KATEGORIEN else "restaurant"
        sehenswert = kategorie == sights.KATEGORIE
        art = "sehenswert" if sehenswert else "orte"
        standard = self.settings.get("sehenswert_radius_km", 10) if sehenswert else self.settings.get("radius_km", 3)
        radius_km = float(radius_km or standard or 3)
        radius_m = int(min(max(radius_km, 0.3), 25) * 1000)
        rid = datetime.now().strftime("%Y%m%d-%H%M%S")
        titel = KATEGORIEN[kategorie][2]
        if kueche and not sehenswert:
            titel = f"{kueche.upper()} // {titel}"
        where, heimat, ort_name = self._locate(ort)
        self.emit({"type": "orte_start", "id": rid, "titel": titel, "ort": ort_name, "art": art,
                   "radius_m": radius_m, "zentrum": {"lat": where["lat"], "lon": where["lon"]}})
        try:
            query = overpass_query(where["lat"], where["lon"], radius_m, kategorie, kueche, diaet, name)
            data = self._overpass(query)
            center = (where["lat"], where["lon"])
            limit = int(self.settings.get("max_treffer", 20) or 20)
            pairs = [(p, el["tags"]) for el in data.get("elements", []) if (p := normalize_element(el, center, now))]
            if sehenswert:
                places = sights.rank_sights([s for p, tags in pairs if (s := sights.extend(p, tags))],
                                            limit, radius_m, jetzt_offen)
            else:
                places = rank_places([p for p, _ in pairs], limit, jetzt_offen)
        except PlacesError as exc:
            self.emit({"type": "orte_fehler", "id": rid, "text": str(exc)})
            raise
        result = {
            "id": rid, "titel": titel, "ort": ort_name, "art": art,
            "zentrum": {"lat": where["lat"], "lon": where["lon"]},
            "radius_m": radius_m,
            "heimat": {"lat": heimat["lat"], "lon": heimat["lon"]} if heimat else None,
            "orte": places, "fokus": None, "route": None,
            "filter": {"kategorie": kategorie, "kueche": kueche, "diaet": diaet, "jetzt_offen": jetzt_offen},
        }
        return self._publish(result)

    def _locate(self, ort: str) -> tuple[dict[str, Any], dict[str, Any] | None, str]:
        """(Suchmittelpunkt, Startpunkt für Routen oder None, Anzeigename)"""
        ort = ort.strip()
        gezeigt = self.current if self.open and _UMGEBUNG_RE.match(ort) else None
        naehe = not gezeigt and bool(_NAEHE_RE.match(ort) or _UMGEBUNG_RE.match(ort))
        try:
            heimat = self.home() if naehe or self.settings.get("route_von_zuhause", True) else None
        except PlacesError:
            if naehe:
                raise
            heimat = None
        if gezeigt:
            return {**gezeigt["zentrum"], "name": gezeigt["ort"]}, heimat, gezeigt["ort"]
        where = heimat if naehe and heimat else self.geocode(ort)
        return where, heimat, "IN DER NÄHE" if naehe else where["name"].upper()

    def _publish(self, result: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.current = result
            self.open = True
        self.emit({"type": "orte_ergebnisse", **result})
        self._save()
        return result

    def search_trails(self, ort: str = "", radius_km: float | None = None, min_km: float | None = None,
                      max_km: float | None = None, max_stunden: float | None = None,
                      nur_rundwege: bool = False, name: str = "") -> dict[str, Any]:
        """Wanderwege suchen. Das Ergebnis hat dieselbe Form wie bei search(), jeder Eintrag
        zusätzlich Verlauf, Länge, Höhenmeter und Gehzeit (siehe trails.py)."""
        radius_km = float(radius_km or self.settings.get("wander_radius_km", 5) or 5)
        radius_m = int(min(max(radius_km, 1), 25) * 1000)
        max_m = min(float(max_km or self.settings.get("wander_max_km", 30) or 30), 100) * 1000
        min_m = float(min_km or 0) * 1000
        limit = int(self.settings.get("wander_max_treffer", 12) or 12)
        rid = datetime.now().strftime("%Y%m%d-%H%M%S")
        titel = "RUNDWEGE" if nur_rundwege else "WANDERWEGE"
        where, heimat, ort_name = self._locate(ort)
        center = (where["lat"], where["lon"])
        self.emit({"type": "orte_start", "id": rid, "titel": titel, "ort": ort_name, "art": "wandern",
                   "radius_m": radius_m, "zentrum": {"lat": where["lat"], "lon": where["lon"]}})
        try:
            query = wege.trail_query(*center, radius_m, max_m, _ql(re.escape(name.strip())))
            found = [t for t in (wege.normalize_trail(el, center)
                                 for el in self._overpass(query).get("elements", [])) if t]
        except PlacesError as exc:
            self.emit({"type": "orte_fehler", "id": rid, "text": str(exc)})
            raise
        found = [t for t in found if min_m <= t["laenge_m"] <= max_m and (t["rundweg"] or not nur_rundwege)]
        found = wege.rank_trails(found, "" if ort_name == "IN DER NÄHE" else where["name"])
        # Mit Zeitlimit zuerst mehr Wege berechnen, weil danach noch welche wegfallen
        found = found[:limit * 3 if max_stunden else limit]
        self._elevation.add_to(found)
        tempo = float(self.settings.get("wander_tempo_kmh", 4) or 4)
        for t in found:
            t["dauer_s"] = wege.walking_time(t["laenge_m"], t["auf_m"], t["ab_m"], tempo)
        if max_stunden:
            found = [t for t in found if t["dauer_s"] <= float(max_stunden) * 3600]
        return self._publish({
            "id": rid, "titel": titel, "ort": ort_name, "art": "wandern",
            "zentrum": {"lat": where["lat"], "lon": where["lon"]},
            "radius_m": radius_m,
            "heimat": {"lat": heimat["lat"], "lon": heimat["lon"]} if heimat else None,
            "orte": wege.finish_trails(found[:limit]), "fokus": None, "route": None,
            "filter": {"min_km": min_km, "max_km": max_km, "max_stunden": max_stunden,
                       "nur_rundwege": nur_rundwege, "name": name},
        })

    def _overpass(self, query: str) -> dict[str, Any]:
        urls = self.settings.get("overpass_urls") or []
        last: Exception | None = None
        for url in urls:
            try:
                data = self._http(url, data=urllib.parse.urlencode({"data": query}).encode(), timeout=30)
            except Exception as exc:  # noqa: BLE001 - nächsten Server probieren (auch HTML-Fehlerseiten)
                log.warning("Overpass %s: %s", url, exc)
                last = exc
                continue
            remark = str(data.get("remark") or "") if isinstance(data, dict) else "keine JSON-Antwort"
            if not isinstance(data, dict) or ("error" in remark.lower() and not data.get("elements")):
                log.warning("Overpass %s: %s", url, remark)  # Zeitüberschreitung/Überlast -> nächster Server
                last = PlacesError(remark)
                continue
            return data
        raise PlacesError("Die Kartendaten (OpenStreetMap) sind gerade nicht erreichbar. "
                          "Versuch es gleich noch einmal.") from last

    # ---------------------------------------------------------- Auswahl
    def show_location(self, ort: str) -> dict[str, Any]:
        """Einen beliebigen Ort, eine Adresse oder Sehenswürdigkeit auf der Karte zeigen
        („öffne mir den Kölner Dom auf der Karte“). Ergebnis ist eine Liste mit einem Eintrag,
        damit Route, Detailkarte und „Karte schließen“ wie bei der Ortssuche funktionieren."""
        ort = ort.strip()
        if not ort:
            raise PlacesError("Welchen Ort soll ich dir auf der Karte zeigen?")
        rid = datetime.now().strftime("%Y%m%d-%H%M%S")
        m = _COORD_RE.match(ort)
        if m:
            hits = [{"lat": m.group(1), "lon": m.group(2), "name": ort, "display_name": ort}]
        else:
            wait = 1.1 - (time.monotonic() - self._last_nominatim)   # Nominatim: max. 1 Anfrage/s
            if wait > 0:
                time.sleep(wait)
            self._last_nominatim = time.monotonic()
            url = self._url("nominatim_url") + "/search?" + urllib.parse.urlencode(
                {"q": ort, "format": "jsonv2", "limit": 8, "accept-language": "de", "addressdetails": 1})
            hits = self._http(url) or []
        if not hits:
            raise PlacesError(f"Ich habe „{ort}“ nicht gefunden.")
        hit = town_center(hits)
        lat, lon = float(hit["lat"]), float(hit["lon"])
        display = str(hit.get("display_name") or ort)
        name = (hit.get("name") or display.split(",")[0]).strip()[:80] or ort
        kind = str(hit.get("type") or "")
        area = hit.get("category") in ("boundary", "place") and kind in (
            "administrative", "city", "town", "village", "hamlet", "suburb", "county", "state", "country")
        art = ART_NAMEN.get(kind, kind.replace("_", " ").title() if kind and kind != "yes" else "Ort")
        try:
            heimat = self.home() if self.settings.get("route_von_zuhause", True) else None
        except PlacesError:
            heimat = None
        adresse = ", ".join(x.strip() for x in display.split(",")[1:4] if x.strip())
        place = {
            "nr": 1, "typ": "ort", "osm": f"{hit.get('osm_type', 'node')}/{hit.get('osm_id', '')}", "name": name,
            "lat": round(lat, 6), "lon": round(lon, 6), "art": art, "kueche": [], "adresse": adresse,
            "oeffnungszeiten": "", "offen": None, "status": "", "website": "", "merkmale": [],
            "entfernung_m": round(distance_m(heimat["lat"], heimat["lon"], lat, lon)) if heimat else 0,
        }
        radius_m = 4000 if area else 600
        self.emit({"type": "orte_start", "id": rid, "titel": "ORT", "ort": name.upper(), "art": "orte",
                   "radius_m": radius_m, "zentrum": {"lat": lat, "lon": lon}})
        result = {
            "id": rid, "titel": "ORT", "ort": name.upper(), "art": "orte",
            "zentrum": {"lat": lat, "lon": lon}, "radius_m": radius_m,
            "heimat": {"lat": heimat["lat"], "lon": heimat["lon"]} if heimat else None,
            "orte": [place], "fokus": None if area else 1, "route": None,
            "filter": {"kategorie": "ort"},
        }
        self._publish(result)
        if not area:                                      # Gebäude/Adresse: Kamera schräg heran
            self.emit({"type": "orte_fokus", "id": rid, "nr": 1})
        return {**place, "ganzer_name": display, "gebiet": area}

    def pick(self, nr: int | None = None, name: str = "") -> dict[str, Any]:
        cur = self.current
        if not cur or not cur["orte"]:
            raise PlacesError("Es gibt noch keine Suchergebnisse. Sag zuerst, wonach ich suchen soll.")
        if name:
            low = name.lower().strip()
            hit = next((p for p in cur["orte"] if low in p["name"].lower()), None) or next(
                (p for p in cur["orte"] if any(low in k or k in low for k in p["kueche"])), None)
            if hit:
                return hit
            if nr is None:
                raise PlacesError(f"„{name}“ ist nicht in der Liste.")
        if nr is None:
            nr = cur.get("fokus") or 1
        for p in cur["orte"]:
            if p["nr"] == nr:
                return p
        raise PlacesError(f"Nummer {nr} gibt es nicht – die Liste hat {len(cur['orte'])} Einträge.")

    def focus(self, nr: int | None = None, name: str = "") -> dict[str, Any]:
        place = self.pick(nr, name)
        with self._lock:
            self.current["fokus"] = place["nr"]
            self.open = True
        self.emit({"type": "orte_fokus", "id": self.current["id"], "nr": place["nr"]})
        self._save()
        self.enrich(place)
        return place

    def enrich(self, place: dict[str, Any]) -> None:
        """Google-Bewertung für genau diesen Ort holen (falls eingerichtet) und ans HUD schicken."""
        if place.get("typ") == "wanderung":
            return   # Wanderwege haben keine Google-Bewertung: keinen bezahlten Abruf verbrauchen
        if "google" in place or not getattr(self.google, "enabled", False):
            return
        info = self.google.lookup(place)
        if info is None:
            place["google"] = None
        elif info.get("limit"):
            return   # Tageslimit: morgen wieder, nichts merken
        else:
            place["google"] = info
        if self.current:
            self.emit({"type": "orte_google", "id": self.current["id"], "nr": place["nr"],
                       "google": place["google"]})

    # ---------------------------------------------------------- Route
    def route(self, nr: int | None = None, name: str = "", modus: str = "auto") -> dict[str, Any]:
        modus = modus if modus in MODI else "auto"
        place = self.pick(nr, name)
        start = (self.current or {}).get("heimat")
        if not start:
            home = self.home()
            start = {"lat": home["lat"], "lon": home["lon"]}
        profile, osrm_profile = MODI[modus]
        coords = f"{start['lon']:.6f},{start['lat']:.6f};{place['lon']:.6f},{place['lat']:.6f}"
        params = "?overview=full&geometries=geojson&alternatives=false&steps=false"
        data = None
        last: Exception | None = None
        for base in (self._url("routing_url") + f"/{profile}", self._url("routing_fallback_url")):
            if not base or (base == self._url("routing_fallback_url") and modus != "auto"):
                continue
            try:
                data = self._http(f"{base}/route/v1/{osrm_profile}/{coords}{params}", timeout=20)
                if data.get("code") == "Ok" and data.get("routes"):
                    break
                data = None
            except Exception as exc:  # noqa: BLE001
                log.warning("Routing %s: %s", base, exc)
                last = exc
        if not data:
            raise PlacesError("Ich konnte gerade keine Route berechnen.") from last
        r = data["routes"][0]
        line = [[round(x, 6), round(y, 6)] for x, y in (r.get("geometry") or {}).get("coordinates", [])]
        route = {"nr": place["nr"], "modus": modus, "dauer_s": round(float(r["duration"])),
                 "distanz_m": round(float(r["distance"])), "linie": line, "start": start}
        with self._lock:
            self.current["route"] = route
            self.current["fokus"] = place["nr"]
            self.open = True
        self.emit({"type": "orte_route", "id": self.current["id"], **route})
        self._save()
        self.enrich(place)
        return {**route, "ort": place}

    # ---------------------------------------------------------- Ansicht
    def close(self) -> bool:
        was = self.open
        self.open = False
        self.emit({"type": "orte_schliessen"})
        return was

    def reopen(self) -> bool:
        if not self.current:
            return False
        self.open = True
        self.emit({"type": "orte_ergebnisse", **self.current})
        if self.current.get("route"):
            self.emit({"type": "orte_route", "id": self.current["id"], **self.current["route"]})
        elif self.current.get("fokus"):
            self.emit({"type": "orte_fokus", "id": self.current["id"], "nr": self.current["fokus"]})
        return True

    def _save(self) -> None:
        try:
            folder = self.config.resolve_path(str(self.settings.get("path", "data/orte")))
            folder.mkdir(parents=True, exist_ok=True)
            # Google-Daten nicht dauerhaft speichern (Nutzungsbedingungen)
            data = {**self.current, "orte": [{k: v for k, v in p.items() if k != "google"}
                                              for p in (self.current or {}).get("orte", [])]}
            (folder / "letzte_suche.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            log.info("Suche nicht gespeichert: %s", exc)

    def restore(self) -> None:
        """Letzte Suche nach einem Neustart wieder laden (Karte bleibt zu)."""
        try:
            folder = self.config.resolve_path(str(self.settings.get("path", "data/orte")))
            data = json.loads((folder / "letzte_suche.json").read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("orte"), list):
                self.current = data
        except (OSError, ValueError):
            pass


def _http_json(url: str, data: bytes | None = None, timeout: float = 15) -> Any:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - feste https-Adressen aus config
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------- Texte für das Modell
def summary_for_model(result: dict[str, Any], top: int = 5) -> dict[str, Any]:
    orte = result["orte"]
    if result.get("art") == "sehenswert" and orte:
        return {
            "anzahl": len(orte), "ort": result["ort"],
            "treffer": [{"nr": p["nr"], "name": p["name"], "art": p["art"],
                         "entfernung": _dist_text(p["entfernung_m"])} for p in orte[:top + 3]],
            "hinweis": ("Die Karte mit allen Sehenswürdigkeiten ist im HUD zu sehen. Sag in 1–2 Sätzen, wie viele "
                        "du gefunden hast, und nenne 2–3 davon mit Nummer. Der Benutzer kann „zeig mir Nummer 3“ "
                        "oder „Route dorthin“ sagen."),
        }
    return {
        "anzahl": len(orte),
        "ort": result["ort"],
        "treffer": [
            {"nr": p["nr"], "name": p["name"], "art": p["art"], "kueche": ", ".join(p["kueche"]),
             "entfernung": _dist_text(p["entfernung_m"]), "status": p["status"] or "Öffnungszeiten unbekannt"}
            for p in orte[:top]
        ],
        "hinweis": ("Die Karte mit allen Treffern ist im HUD zu sehen. Sag in 1–2 Sätzen, wie viele du "
                    "gefunden hast, und nenne 2–3 davon mit Nummer. Keine Bewertungen erfinden – die gibt "
                    "es erst in der Detailansicht. Der Benutzer kann „zeig mir Nummer 3“ oder „Route "
                    "dorthin“ sagen.")
        if orte else "Nichts gefunden. Schlag vor, den Umkreis zu vergrößern oder den Filter zu lockern.",
    }


def _dist_text(m: float) -> str:
    return f"{round(m)} m" if m < 1000 else f"{m / 1000:.1f} km".replace(".", ",")


def duration_text(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"{minutes} Minute" + ("" if minutes == 1 else "n")
    h, m = divmod(minutes, 60)
    rest = f" {m} Minute" + ("" if m == 1 else "n") if m else ""
    return f"{h} Stunde" + ("" if h == 1 else "n") + rest


def text_emitter(notify: Callable[[str], None]) -> Emit:
    """Für Terminal/Sprachmodus: keine Karte, nur Fehler melden."""
    def emit(payload: dict[str, Any]) -> None:
        if payload.get("type") == "orte_fehler":
            notify(payload.get("text", "Fehler bei der Ortssuche."))
    return emit
