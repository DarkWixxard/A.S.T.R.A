"""Sehenswürdigkeiten aus OpenStreetMap: Abfrage, Aufbereitung und Reihenfolge.

Gesucht wird über ``places.PlacesManager.search(kategorie="sehenswuerdigkeit")``. Anders als bei
Restaurants zählt nicht nur die Entfernung: Bekanntes (mit Wikipedia-Artikel) steht weiter vorn.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

KATEGORIE = "sehenswuerdigkeit"

_TOURISM = {"museum": "Museum", "viewpoint": "Aussichtspunkt", "gallery": "Galerie", "zoo": "Tierpark",
            "theme_park": "Freizeitpark", "aquarium": "Aquarium"}
_HISTORIC = {"ruins": "Ruine", "monument": "Denkmal", "memorial": "Gedenkstätte", "city_gate": "Stadttor",
             "citywalls": "Stadtmauer", "tower": "Historischer Turm", "archaeological_site": "Archäologische Stätte",
             "monastery": "Kloster", "church": "Kirche", "fort": "Festung", "palace": "Schloss", "manor": "Herrenhaus",
             "wayside_shrine": "Bildstock"}
_NATURAL = {"cave_entrance": "Höhle", "rock": "Felsen", "stone": "Felsen", "peak": "Berg", "tree": "Naturdenkmal"}


def sights_query(lat: float, lon: float, radius_m: int, name_regex: str = "") -> str:
    """name_regex muss schon maskiert sein. Kleindenkmäler nur mit Wikipedia-Artikel, sonst
    besteht die Liste aus Wegkreuzen und Gedenktafeln."""
    around = f"(around:{int(radius_m)},{lat:.6f},{lon:.6f})"
    name = f'["name"~"{name_regex}",i]' if name_regex else '["name"]'
    parts = (
        '["tourism"~"^(attraction|museum|viewpoint|gallery|zoo|theme_park|aquarium)$"]',
        '["historic"~"^(castle|ruins|monument|city_gate|tower|archaeological_site|monastery|fort|palace|manor)$"]',
        '["historic"]["wikipedia"]',
        '["natural"~"^(cave_entrance|rock)$"]["wikipedia"]',
    )
    return ("[out:json][timeout:25];(" + "".join(f"nwr{p}{name}{around};" for p in parts)
            + ");out center tags 1000;")


def kind(tags: dict[str, str]) -> str:
    """Deutsche Bezeichnung: „Museum“, „Burg“, „Schloss“ …"""
    historic = tags.get("historic", "")
    if tags.get("tourism") in _TOURISM:
        return _TOURISM[tags["tourism"]]
    if historic == "castle":
        if tags.get("ruins") not in (None, "no") or "ruine" in tags.get("name", "").lower():
            return "Burgruine"
        return "Burg" if tags.get("castle_type") in ("defensive", "fortress") else "Schloss"
    return _HISTORIC.get(historic) or _NATURAL.get(tags.get("natural", "")) or "Sehenswürdigkeit"


def wikipedia_url(value: str) -> str:
    """OSM-Feld „de:Burgruine Waldeck“ -> Adresse des Artikels."""
    m = re.match(r"^([a-z]{2,3}(?:-[a-z]+)?):(.+)$", value.strip())
    if not m:
        return ""
    return f"https://{m.group(1)}.wikipedia.org/wiki/" + urllib.parse.quote(m.group(2).strip().replace(" ", "_"))[:300]


def _weight(tags: dict[str, str]) -> float:
    """Wie lohnend ist das Ziel vermutlich? (grobe Punkte aus den OSM-Angaben)"""
    tourism, historic = tags.get("tourism"), tags.get("historic")
    points = 3.0 if tags.get("wikipedia") else 1.5 if tags.get("wikidata") else 0.0
    points += {"attraction": 2, "museum": 2, "zoo": 2, "theme_park": 2, "aquarium": 2, "viewpoint": 1.5}.get(tourism, 0)
    points += {"castle": 1, "ruins": 1, "city_gate": 0.5, "monastery": 1, "fort": 1, "memorial": -1.5}.get(historic, 0)
    points += 0.5 if tags.get("website") or tags.get("contact:website") else 0
    points += 0.5 if tags.get("opening_hours") else 0
    return points


def extend(place: dict[str, Any], tags: dict[str, str]) -> dict[str, Any] | None:
    """Den Eintrag aus places.normalize_element um das ergänzen, was Sehenswürdigkeiten ausmacht."""
    if tags.get("access") in ("private", "no"):
        return None
    wiki = wikipedia_url(tags.get("wikipedia") or "")
    if tags.get("fee") == "no":
        place["merkmale"].append("Eintritt frei")
    elif tags.get("fee") == "yes":
        place["merkmale"].append("Eintritt kostet etwas")
    place.update(typ=KATEGORIE, art=kind(tags), kueche=[], wikipedia=wiki, website=place["website"] or wiki,
                 beschreibung=(tags.get("description:de") or tags.get("description") or "")[:240],
                 _punkte=_weight(tags))
    return place


def rank_sights(places: list[dict[str, Any]], limit: int, radius_m: float,
                nur_offen: bool = False) -> list[dict[str, Any]]:
    """Bekanntes und Nahes zuerst. Derselbe Name in der Nähe (Burg als Fläche und als Punkt) nur einmal."""
    from .places import distance_m

    def score(p: dict[str, Any]) -> float:
        return p["_punkte"] - 3 * p["entfernung_m"] / max(radius_m, 1)

    result: list[dict[str, Any]] = []
    for p in sorted(places, key=score, reverse=True):
        if nur_offen and p["offen"] is False:
            continue
        if any(q["name"].lower() == p["name"].lower()
               and distance_m(q["lat"], q["lon"], p["lat"], p["lon"]) < 400 for q in result):
            continue
        result.append(p)
        if len(result) >= limit:
            break
    for nr, p in enumerate(result, 1):
        p["nr"] = nr
        del p["_punkte"]
    return result
