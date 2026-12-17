"""Google-Bewertungen (astra/google_places.py) – ohne echte Abrufe, ohne Kosten."""

from __future__ import annotations

import json
from datetime import date

import pytest

from astra.config import load_config
from astra.google_places import GoogleRatings
from astra.places import PlacesManager

from tests.test_places import NOW, FakeHttp


def _cfg(tmp_path, **orte):
    cfg = load_config()
    cfg.data["orte"]["path"] = str(tmp_path / "orte")
    cfg.data["orte"]["heimat"] = "49.5800, 11.0000"
    cfg.data["orte"].update(orte)
    return cfg


def _google_answer(lat=49.5900, lon=11.0045, rating=4.6, count=278):
    return {"places": [{"id": "x", "displayName": {"text": "Trattoria Roma"}, "rating": rating,
                        "userRatingCount": count, "priceLevel": "PRICE_LEVEL_MODERATE",
                        "googleMapsUri": "https://maps.google.com/?cid=1",
                        "location": {"latitude": lat, "longitude": lon}}]}


class FakeGoogle:
    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer if answer is not None else _google_answer()

    def __call__(self, url, body, headers):
        self.calls.append((url, body, headers))
        return self.answer


PLACE = {"osm": "node/1", "name": "Trattoria Roma", "lat": 49.5900, "lon": 11.0045, "adresse": "Hauptstraße 5"}


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-key-123")


def test_disabled_without_key(tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    http = FakeGoogle()
    g = GoogleRatings(_cfg(tmp_path), http=http)
    assert g.enabled is False and g.lookup(PLACE) is None and not http.calls


def test_lookup_parses_and_sends_only_needed_fields(tmp_path, key):
    http = FakeGoogle()
    g = GoogleRatings(_cfg(tmp_path), http=http)
    info = g.lookup(PLACE)
    assert info == {"bewertung": 4.6, "anzahl": 278, "preis": "€€", "maps_url": "https://maps.google.com/?cid=1",
                    "name": "Trattoria Roma"}
    url, body, headers = http.calls[0]
    assert url.endswith("places:searchText") and headers["X-Goog-Api-Key"] == "test-key-123"
    assert "places.rating" in headers["X-Goog-FieldMask"] and "reviews" not in headers["X-Goog-FieldMask"]
    assert body["maxResultCount"] == 1 and body["locationBias"]["circle"]["radius"] == 150.0


def test_cache_and_daily_limit(tmp_path, key):
    http = FakeGoogle()
    day = [date(2025, 12, 17)]
    g = GoogleRatings(_cfg(tmp_path, google_tageslimit=2), http=http, today=lambda: day[0])
    g.lookup(PLACE)
    g.lookup(PLACE)                                    # aus dem Zwischenspeicher
    assert len(http.calls) == 1 and g.used_today() == 1
    g.lookup({**PLACE, "osm": "node/2"})
    assert g.lookup({**PLACE, "osm": "node/3"}) == {"limit": True}
    assert len(http.calls) == 2                        # Limit erreicht: kein weiterer Abruf
    counter = json.loads((tmp_path / "orte" / "google_zaehler.json").read_text())
    assert counter == {"datum": "2025-12-17", "anzahl": 2}
    day[0] = date(2025, 12, 18)                        # neuer Tag -> wieder erlaubt
    assert g.lookup({**PLACE, "osm": "node/3"})["bewertung"] == 4.6


def test_limit_zero_means_never(tmp_path, key):
    http = FakeGoogle()
    g = GoogleRatings(_cfg(tmp_path, google_tageslimit=0), http=http)
    assert g.lookup(PLACE) == {"limit": True} and not http.calls


def test_wrong_place_far_away_is_ignored(tmp_path, key):
    g = GoogleRatings(_cfg(tmp_path), http=FakeGoogle(_google_answer(lat=49.62)))
    assert g.lookup(PLACE) is None


def test_error_does_not_leak_key(tmp_path, key, caplog):
    def boom(url, body, headers):
        raise OSError("bad request for key test-key-123")

    g = GoogleRatings(_cfg(tmp_path), http=boom)
    assert g.lookup(PLACE) is None
    assert "test-key-123" not in caplog.text


def test_manager_enriches_focus_and_does_not_persist(tmp_path, key):
    events = []
    google = GoogleRatings(_cfg(tmp_path), http=FakeGoogle())
    mgr = PlacesManager(_cfg(tmp_path), emit=events.append, http=FakeHttp(), google=google)
    mgr.search(ort="Erlangen", now=NOW)
    p = mgr.focus(name="Trattoria")
    assert p["google"]["bewertung"] == 4.6
    assert [e["type"] for e in events[-2:]] == ["orte_fokus", "orte_google"]
    assert events[-1]["google"]["anzahl"] == 278
    saved = (tmp_path / "orte" / "letzte_suche.json").read_text(encoding="utf-8")
    assert "4.6" not in saved and "google" not in saved
    mgr.route()                                         # schon bekannt -> kein zweiter Abruf
    assert len(google._http.calls) == 1


def test_show_place_tool_mentions_google(tmp_path, key):
    from pathlib import Path

    from astra.memory import Memory
    from astra.tools.builtin import build_registry

    cfg = _cfg(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    mgr = PlacesManager(cfg, http=FakeHttp(), google=GoogleRatings(cfg, http=FakeGoogle()))
    reg = build_registry(cfg, Memory(Path(cfg.memory["path"])), notify=lambda *a: None, places=mgr)
    reg.get("find_places").func(ort="Erlangen")
    out = reg.get("show_place").func(name="Trattoria")
    assert out["google_bewertung"] == "4.6 von 5 Sternen (278 Bewertungen)" and out["preisniveau"] == "€€"
