"""Tests für „Sehenswürdigkeiten in der Umgebung“ (astra/sights.py) – ohne echte Netzwerkanfragen."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra.config import load_config
from astra.memory import Memory
from astra.places import PlacesManager
from astra.sights import kind, sights_query, wikipedia_url
from astra.tools.builtin import build_registry

LAT, LON = 49.8707, 11.8889


def _el(i, name, north_km, **tags):
    return {"type": "node", "id": i, "lat": LAT + north_km / 111.2, "lon": LON, "tags": {"name": name, **tags}}


SIGHTS = {"elements": [
    _el(1, "Fischbrunnen", 0.2, tourism="attraction"),
    _el(2, "Burgruine Waldeck", 4, tourism="attraction", historic="castle", castle_type="defensive",
        wikipedia="de:Burg Waldeck (Oberpfalz)", description="Ruine auf dem Schlossberg", fee="no"),
    _el(3, "Burgruine Waldeck", 4.1, historic="castle"),
    _el(4, "Schloss Privat", 1, historic="castle", access="private"),
    _el(5, "Heimatmuseum", 0.3, tourism="museum", opening_hours="24/7", wikipedia="de:Heimatmuseum"),
    _el(6, "Schloss Fern", 9, historic="castle"),
]}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    cfg = load_config()
    cfg.data["orte"].update(path=str(tmp_path / "orte"), heimat="49.5000, 11.0000")
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    events, queries = [], []

    def http(url, data=None, timeout=15):
        if "nominatim" in url:
            return [{"lat": str(LAT), "lon": str(LON), "name": "Kemnath", "category": "place", "type": "town",
                     "display_name": "Kemnath, Bayern"}]
        queries.append(data.decode())
        return SIGHTS

    mgr = PlacesManager(cfg, emit=events.append, http=http)
    registry = build_registry(cfg, Memory(Path(cfg.memory["path"])), notify=lambda *a: None, places=mgr)
    return mgr, registry, events, queries


def test_kind_and_wikipedia():
    assert kind({"historic": "castle", "castle_type": "stately"}) == "Schloss"
    assert kind({"historic": "castle", "castle_type": "defensive", "name": "Burg X"}) == "Burg"
    assert kind({"historic": "castle", "name": "Burgruine X"}) == "Burgruine"
    assert kind({"tourism": "museum", "historic": "castle"}) == "Museum"
    assert kind({"tourism": "attraction"}) == "Sehenswürdigkeit"
    assert wikipedia_url("de:Burg Waldeck") == "https://de.wikipedia.org/wiki/Burg_Waldeck"
    assert wikipedia_url("https://böse.example") == "" and wikipedia_url("") == ""
    assert '["name"~"x",i]' in sights_query(1, 2, 3000, "x")


def test_around_place_shown_on_map(setup):
    """„Zeig mir Kemnath auf der Karte“ -> „Zeige mir Sehenswürdigkeiten in der Umgebung“."""
    mgr, registry, events, queries = setup
    registry.get("show_on_map").func(ort="Kemnath")
    out = registry.get("find_places").func(kategorie="sehenswuerdigkeit", ort="umgebung")
    assert out["ort"] == "KEMNATH" and out["anzahl"] == 4
    assert "49.870700%2C11.888900" in queries[-1] and "10000" in queries[-1]
    result = mgr.current
    assert result["art"] == "sehenswert" and result["titel"] == "SEHENSWÜRDIGKEITEN"
    names = [p["name"] for p in result["orte"]]
    assert names[:2] == ["Heimatmuseum", "Burgruine Waldeck"] and names[-1] == "Schloss Fern"
    assert names.count("Burgruine Waldeck") == 1 and "Schloss Privat" not in names
    assert not [k for p in result["orte"] for k in p if k.startswith("_")]
    detail = registry.get("show_place").func(nr=2)
    assert detail["art"] == "Burgruine" and detail["beschreibung"] and "Eintritt frei" in detail["merkmale"]
    assert detail["wikipedia"].startswith("https://de.wikipedia.org/")
    # und noch einmal „in der Umgebung“: derselbe Mittelpunkt
    assert registry.get("find_places").func(ort="in der Umgebung")["ort"] == "KEMNATH"


def test_umgebung_without_map_means_home(setup):
    mgr, _, _, queries = setup
    assert mgr.search("sehenswuerdigkeit", "in der Umgebung")["ort"] == "IN DER NÄHE"
    assert "49.500000%2C11.000000" in queries[-1]
    mgr.show_location("Kemnath")
    mgr.close()
    assert mgr.search("sehenswuerdigkeit", "umgebung")["ort"] == "IN DER NÄHE"
