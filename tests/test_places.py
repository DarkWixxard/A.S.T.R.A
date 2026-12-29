"""Tests für die Orte-Suche mit Karte (astra/places.py) – ohne echte Netzwerkanfragen."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.interfaces.web import Hub, create_app
from astra.memory import Memory
from astra.places import (PlacesError, is_map_url, PlacesManager, cuisine_regex, duration_text, normalize_element,
                          open_state, overpass_query, parse_opening_hours, rank_places)
from astra.tools.builtin import build_registry

@pytest.fixture(autouse=True)
def _no_google(monkeypatch):
    """Ein echter GOOGLE_MAPS_API_KEY aus der .env darf in Tests nie benutzt werden."""
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)


# Mittwoch, 17.12.2025, 19:30
NOW = datetime(2025, 12, 17, 19, 30)
ERLANGEN = (49.5897, 11.0039)


def _el(i, name, lat, lon, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": {"amenity": "restaurant", "name": name, **tags}}


OVERPASS = {"elements": [
    _el(1, "Trattoria Roma", 49.5900, 11.0045, cuisine="italian;pizza", opening_hours="Mo-Sa 11:00-22:00",
        **{"addr:street": "Hauptstraße", "addr:housenumber": "5", "addr:postcode": "91054", "addr:city": "Erlangen"},
        website="roma.example", outdoor_seating="yes"),
    _el(2, "Sushi Bar Kyoto", 49.5950, 11.0100, cuisine="sushi", opening_hours="Tu-Su 17:00-23:00"),
    _el(3, "Imbiss ohne Zeiten", 49.5898, 11.0040, amenity="fast_food", cuisine="kebab"),
    _el(4, "", 49.59, 11.0),                                            # ohne Namen -> fällt weg
    {"type": "way", "id": 5, "center": {"lat": 49.5800, "lon": 11.0200},
     "tags": {"amenity": "restaurant", "name": "Zum Ochsen", "opening_hours": "Mo-Fr 11:00-14:00"}},
    _el(6, "Trattoria Roma", 49.59001, 11.00451),                       # Dublette
]}

ROUTE = {"code": "Ok", "routes": [{"duration": 540.4, "distance": 3210.0,
                                    "geometry": {"coordinates": [[11.0, 49.58], [11.002, 49.585], [11.0045, 49.59]]}}]}


class FakeHttp:
    def __init__(self):
        self.calls = []

    def __call__(self, url, data=None, timeout=15):
        self.calls.append((url, data))
        if "nominatim" in url:
            if "Nirgendwo" in url:
                return []
            return [{"lat": str(ERLANGEN[0]), "lon": str(ERLANGEN[1]), "name": "Erlangen"}]
        if "interpreter" in url:
            return OVERPASS
        if "/route/v1/" in url:
            return ROUTE
        raise AssertionError(url)


def _manager(tmp_path, **orte):
    cfg = load_config()
    cfg.data["orte"]["path"] = str(tmp_path / "orte")
    cfg.data["orte"]["heimat"] = "49.5800, 11.0000"
    cfg.data["orte"].update(orte)
    events = []
    http = FakeHttp()
    return PlacesManager(cfg, emit=events.append, http=http), events, http


# ---------------------------------------------------------------- Öffnungszeiten
def test_parse_opening_hours_simple_and_overnight():
    slots = parse_opening_hours("Mo-Fr 11:00-14:00,17:30-23:00; Sa 18:00-02:00; Su off")
    assert (0, 660, 840) in slots and (4, 1050, 1380) in slots
    assert (5, 1080, 1560) in slots           # über Mitternacht
    assert not [s for s in slots if s[0] == 6]


@pytest.mark.parametrize("value, offen, text", [
    ("Mo-Sa 11:00-22:00", True, "offen bis 22:00"),
    ("Mo-Fr 11:00-14:00", False, "öffnet morgen 11:00"),
    ("We 20:00-23:00", False, "öffnet heute 20:00"),
    ("Tu 18:00-02:00", False, "öffnet Di 18:00"),
    ("24/7", True, "rund um die Uhr offen"),
    ("sunrise-sunset", None, ""),
    ("", None, ""),
])
def test_open_state(value, offen, text):
    state = open_state(value, NOW)
    assert state == {"offen": offen, "text": text}


def test_open_state_after_midnight_from_previous_day():
    # Donnerstag 01:00, Mittwoch bis 02:00 offen
    assert open_state("We 18:00-02:00", datetime(2025, 12, 18, 1, 0))["offen"] is True


# ---------------------------------------------------------------- Aufbereitung
def test_cuisine_regex_maps_german_words():
    assert "italian" in cuisine_regex("Italiener")
    assert "sushi" in cuisine_regex("sushi")
    assert "kebab" in cuisine_regex("Döner")
    assert cuisine_regex("vietnamese") == "vietnamese"


def test_overpass_query_escapes_and_filters():
    q = overpass_query(49.5, 11.0, 3000, "restaurant", kueche="sushi", diaet="vegan", name='a"b')
    assert '(around:3000,49.500000,11.000000)' in q
    assert '["cuisine"~"sushi|japanese",i]' in q
    assert '["diet:vegan"~"^(yes|only)$"]' in q
    assert '\\"' in q and 'a"b' not in q


def test_normalize_and_rank():
    places = [p for p in (normalize_element(e, ERLANGEN, NOW) for e in OVERPASS["elements"]) if p]
    ranked = rank_places(places, 20)
    names = [p["name"] for p in ranked]
    assert names.count("Trattoria Roma") == 1
    assert "" not in names
    roma = next(p for p in ranked if p["name"] == "Trattoria Roma")
    assert roma["adresse"] == "Hauptstraße 5, 91054 Erlangen"
    assert roma["website"] == "https://roma.example"
    assert roma["offen"] is True and "draußen sitzen" in roma["merkmale"]
    assert [p["nr"] for p in ranked] == list(range(1, len(ranked) + 1))
    only_open = rank_places(places, 20, nur_offen=True)
    assert "Zum Ochsen" not in [p["name"] for p in only_open]


def test_duration_text():
    assert duration_text(540) == "9 Minuten"
    assert duration_text(30) == "1 Minute"
    assert duration_text(3900) == "1 Stunde 5 Minuten"


# ---------------------------------------------------------------- Manager
def test_search_focus_route_close(tmp_path):
    mgr, events, http = _manager(tmp_path)
    result = mgr.search(ort="Erlangen", kueche="italienisch", now=NOW)
    assert [e["type"] for e in events] == ["orte_start", "orte_ergebnisse"]
    assert result["ort"] == "ERLANGEN"
    assert result["heimat"] == {"lat": 49.58, "lon": 11.0}
    assert "ITALIENISCH" in result["titel"]
    assert (tmp_path / "orte" / "letzte_suche.json").exists()

    p = mgr.focus(name="Sushi")
    assert events[-1] == {"type": "orte_fokus", "id": result["id"], "nr": p["nr"]}

    r = mgr.route(modus="fuss")
    assert r["nr"] == p["nr"] and r["dauer_s"] == 540 and r["modus"] == "fuss"
    assert events[-1]["type"] == "orte_route" and len(events[-1]["linie"]) == 3
    assert "/routed-foot/route/v1/driving/11.000000,49.580000;" in http.calls[-1][0]

    assert mgr.close() is True
    assert events[-1] == {"type": "orte_schliessen"}
    assert mgr.reopen() is True
    assert events[-1]["type"] == "orte_route"


def test_search_nearby_uses_home_without_geocoding(tmp_path):
    mgr, events, http = _manager(tmp_path)
    result = mgr.search(ort="in der Nähe", now=NOW)
    assert result["ort"] == "IN DER NÄHE"
    assert not [c for c in http.calls if "nominatim" in c[0]]


def test_unknown_place_and_empty_list(tmp_path):
    mgr, events, _ = _manager(tmp_path)
    with pytest.raises(PlacesError):
        mgr.search(ort="Nirgendwo")
    with pytest.raises(PlacesError):
        mgr.focus(3)


def test_restore_last_search(tmp_path):
    mgr, _, _ = _manager(tmp_path)
    mgr.search(ort="Erlangen", now=NOW)
    again, _, _ = _manager(tmp_path)
    again.restore()
    assert again.current and again.current["orte"]


def test_overpass_falls_back_to_second_server(tmp_path):
    mgr, events, http = _manager(tmp_path)
    first = mgr.settings["overpass_urls"][0]

    def flaky(url, data=None, timeout=15):
        if url == first:
            raise OSError("down")
        return http(url, data, timeout)

    mgr._http = flaky
    assert mgr.search(ort="Erlangen", now=NOW)["orte"]


# ---------------------------------------------------------------- Werkzeuge + Web
def test_tools_registered_and_answer(tmp_path):
    mgr, events, _ = _manager(tmp_path)
    cfg = mgr.config
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    registry = build_registry(cfg, Memory(Path(cfg.memory["path"])), notify=lambda *a: None, places=mgr)
    for name in ("find_places", "show_place", "place_route", "close_map"):
        assert registry.get(name) is not None
    out = registry.get("find_places").func(ort="Erlangen")
    assert out["anzahl"] >= 3 and out["treffer"][0]["nr"] == 1
    out = registry.get("place_route").func(nr=1)
    assert out["dauer"] == "9 Minuten" and out["modus"] == "mit dem Auto"
    assert "fehler" in registry.get("show_place").func(nr=99)
    assert registry.get("close_map").func() == "Karte geschlossen."


def test_is_map_url():
    for url in ("https://www.google.com/maps/search/restaurants+erlangen", "google.de/maps/dir/a/b",
                "https://maps.google.com/?q=Erlangen", "https://maps.app.goo.gl/abc", "https://goo.gl/maps/x",
                "https://www.openstreetmap.org/#map=14/49.59/11.0", "https://maps.apple.com/?q=x",
                "https://www.bing.com/maps?q=erlangen"):
        assert is_map_url(url), url
    for url in ("https://www.google.com/search?q=maps", "https://www.erlangen.de", "https://wikipedia.org/wiki/Erlangen",
                "https://example.com/maps-und-mehr"):
        assert not is_map_url(url), url


def test_open_url_refuses_maps_when_hud_map(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("astra.tools.builtin.webbrowser.open", opened.append)
    mgr, _, _ = _manager(tmp_path)
    cfg = mgr.config
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    mem = Memory(Path(cfg.memory["path"]))
    registry = build_registry(cfg, mem, notify=lambda *a: None, places=mgr)
    out = registry.get("open_url").func(url="https://www.google.com/maps/search/restaurants+erlangen")
    assert "Nicht geöffnet" in out and opened == []
    registry.get("open_url").func(url="https://www.erlangen.de")
    assert opened == ["https://www.erlangen.de"]
    # ohne HUD-Karte (Terminal) bleibt Google Maps im Browser möglich
    opened.clear()
    registry = build_registry(cfg, mem, notify=lambda *a: None)
    registry.get("open_url").func(url="https://www.google.com/maps")
    assert opened == ["https://www.google.com/maps"]


class _FakeBrain:
    def ask(self, text, on_text=None, on_status=None, confirm=None):
        return "ok"

    def reset(self):
        pass


def test_web_endpoints(tmp_path):
    mgr, _, _ = _manager(tmp_path)
    cfg = mgr.config
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["logging"]["path"] = str(tmp_path / "logs")
    app = create_app(cfg, _FakeBrain, Hub(), places=mgr)
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    assert client.get("/api/orte/current").json() is None
    assert client.get("/api/config").json()["orte"]["cesium_url"].startswith("https://")
    mgr.search(ort="Erlangen", now=NOW)
    data = client.get("/api/orte/current").json()
    assert data["offen"] is True and json.dumps(data)
    assert client.post("/api/orte/close").status_code == 403
    token = app.state.ws_token
    assert client.post("/api/orte/close", headers={"X-Astra-Token": token}).json() == {"ok": True}


def test_hud_page_has_map_view(tmp_path):
    mgr, _, _ = _manager(tmp_path)
    cfg = mgr.config
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["logging"]["path"] = str(tmp_path / "logs")
    html = TestClient(create_app(cfg, _FakeBrain, Hub(), places=mgr), base_url="http://127.0.0.1:8765").get("/").text
    assert 'id="geo"' in html and 'id="geo-list"' in html and 'id="geo-card"' in html
    assert html.index("/static/geo.js?v=") < html.index("/static/app.js?v=")


def test_focus_endpoint(tmp_path):
    mgr, events, _ = _manager(tmp_path)
    cfg = mgr.config
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["logging"]["path"] = str(tmp_path / "logs")
    app = create_app(cfg, _FakeBrain, Hub(), places=mgr)
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    headers = {"X-Astra-Token": app.state.ws_token}
    assert client.post("/api/orte/fokus/2", headers=headers).status_code == 404   # noch keine Suche
    mgr.search(ort="Erlangen", now=NOW)
    assert client.post("/api/orte/fokus/2", headers=headers).json() == {"ok": True}
    assert mgr.current["fokus"] == 2 and events[-1]["type"] == "orte_fokus"


def test_overpass_error_remark_tries_next_server(tmp_path):
    mgr, events, http = _manager(tmp_path)
    first = mgr.settings["overpass_urls"][0]

    def busy(url, data=None, timeout=15):
        if url == first:
            return {"elements": [], "remark": "runtime error: Query timed out"}
        return http(url, data, timeout)

    mgr._http = busy
    assert mgr.search(ort="Erlangen", now=NOW)["orte"]
    mgr._http = lambda *a, **k: {"elements": [], "remark": "runtime error: too busy"}
    with pytest.raises(PlacesError):
        mgr.search(ort="Erlangen", now=NOW)
    assert events[-1]["type"] == "orte_fehler"


# ---------------------------------------------------------------- einzelner Ort auf der Karte
def test_show_location_city_and_building(tmp_path):
    mgr, events, http = _manager(tmp_path)
    p = mgr.show_location("Erlangen")
    assert p["name"] == "Erlangen" and p["nr"] == 1 and p["entfernung_m"] > 0
    assert [e["type"] for e in events][:2] == ["orte_start", "orte_ergebnisse"]
    assert mgr.current["orte"][0]["name"] == "Erlangen" and mgr.open
    assert "addressdetails=1" in http.calls[-1][0]

    events.clear()

    def dom(url, data=None, timeout=15):
        return [{"lat": "50.9413", "lon": "6.9583", "name": "Kölner Dom", "category": "amenity",
                 "type": "cathedral", "display_name": "Kölner Dom, Domkloster, Altstadt-Nord, Köln, NRW"}]
    mgr._http = dom
    mgr._last_nominatim = 0
    p = mgr.show_location("Kölner Dom")
    assert p["art"] == "Dom" and p["adresse"].startswith("Domkloster") and not p["gebiet"]
    assert events[-1] == {"type": "orte_fokus", "id": mgr.current["id"], "nr": 1}   # Kamera fliegt hin


def test_show_location_unknown_and_empty(tmp_path):
    mgr, _, _ = _manager(tmp_path)
    with pytest.raises(PlacesError):
        mgr.show_location("Nirgendwo")
    with pytest.raises(PlacesError):
        mgr.show_location("  ")
