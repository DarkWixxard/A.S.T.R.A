"""Tests für die Wanderweg-Suche (astra/trails.py) – ohne echte Netzwerkanfragen."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from astra.config import load_config
from astra.memory import Memory
from astra.places import PlacesError, PlacesManager, town_center
from astra.policy import OUTBOUND, risk_of
from astra.tools.builtin import build_registry
from astra.trails import (chain_ways, climb, line_length, normalize_trail, resample, simplify, trail_query,
                          walking_time)

KEMNATH = (49.8707, 11.8889)
KM_LAT = 1 / 111.195              # 1 km nach Norden in Grad


def _way(*points, role=""):
    return {"type": "way", "ref": 1, "role": role, "geometry": [{"lat": a, "lon": b} for a, b in points]}


def _square(lat, lon, km):
    """Rundweg als Quadrat; die vier Seiten stehen teils verkehrt herum in der Relation."""
    d, e = km * KM_LAT, km * KM_LAT / 0.6446
    a, b, c, f = (lat, lon), (lat + d, lon), (lat + d, lon + e), (lat, lon + e)
    return [_way(b, a), _way(b, c), _way(f, c), _way(f, a)]


def _rel(i, name, members, **tags):
    return {"type": "relation", "id": i, "members": members, "tags": {"route": "hiking", "name": name, **tags}}


LAT, LON = KEMNATH
TRAILS = {"elements": [
    _rel(1, "Seenweg", [_way((LAT, LON + 0.01), (LAT + 6 * KM_LAT, LON + 0.01))], **{"from": "Kemnath", "to": "Kulmain"}),
    _rel(2, "Kemnather Rundwanderweg Nr. 1", _square(LAT, LON, 2), symbol="rote 1 im roten Kreis", network="lwn"),
    _rel(3, "Schlössertour", _square(LAT + 0.01, LON, 3) + [_way((LAT, LON), (LAT + 0.01, LON), role="approach")]),
    _rel(4, "Fernweg", [_way((LAT, LON), (LAT + 45 * KM_LAT, LON))]),
    _rel(5, "", _square(LAT, LON, 1)),
    _rel(6, "Kemnather Rundwanderweg Nr. 1", _square(LAT, LON, 2)),
    _rel(7, "Ohne Verlauf", [{"type": "relation", "ref": 9, "role": ""}]),
]}


def _tile(height: int = 500) -> bytes:
    value = height + 32768
    out = io.BytesIO()
    Image.new("RGB", (256, 256), (value // 256, value % 256, 0)).save(out, "PNG")
    return out.getvalue()


def _manager(tmp_path, tiles=lambda url: _tile(), trails=TRAILS, **orte):
    cfg = load_config()
    cfg.data["orte"].update(path=str(tmp_path / "orte"), heimat="49.8600, 11.9000", **orte)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    events, calls = [], []

    def http(url, data=None, timeout=15):
        calls.append((url, data))
        if "nominatim" in url:
            return [{"lat": str(LAT), "lon": str(LON), "name": "Kemnath"}]
        if "interpreter" in url:
            return trails
        if "/route/v1/" in url:
            return {"code": "Ok", "routes": [{"duration": 600, "distance": 5000,
                                              "geometry": {"coordinates": [[11.9, 49.86], [LON, LAT]]}}]}
        raise AssertionError(url)

    class NoGoogle:
        enabled = True

        def lookup(self, place):
            raise AssertionError("Wanderwege dürfen keinen Google-Abruf auslösen")

    return PlacesManager(cfg, emit=events.append, http=http, google=NoGoogle(), tiles=tiles), events, calls


# ---------------------------------------------------------------- Geometrie
def test_chain_ways_joins_reversed_and_shuffled():
    a, b, c, d = (0.0, 0.0), (0.0, 1.0), (0.0, 2.0), (0.0, 3.0)
    assert chain_ways([[b, a], [b, c], [d, c]]) == [[a, b, c, d]]
    shuffled = chain_ways([[a, b], [c, d], [b, c]])
    assert len(shuffled) == 1 and {shuffled[0][0], shuffled[0][-1]} == {a, d}
    assert len(chain_ways([[a, b], [c, d]])) == 2


def test_simplify_and_resample_keep_shape():
    line = [(49.0 + i * 1e-4, 11.0) for i in range(100)]
    assert simplify(line) == [line[0], line[-1]]
    corner = [(49.0, 11.0), (49.01, 11.0), (49.01, 11.02)]
    assert simplify(corner) == corner
    points = resample(corner, 50)
    assert points[0] == corner[0] and points[-1] == corner[-1]
    assert line_length(points) == pytest.approx(line_length(corner), rel=0.02)
    assert len(points) == pytest.approx(line_length(corner) / 50, abs=2)


def test_normalize_length_round_trip_and_side_paths():
    trail = normalize_trail(TRAILS["elements"][2], KEMNATH)
    assert trail["rundweg"] is True and trail["art"] == "Rundweg"
    assert trail["laenge_m"] == pytest.approx(12000, rel=0.01)      # ohne den Zuweg
    linear = normalize_trail(TRAILS["elements"][0], KEMNATH)
    assert linear["art"] == "Streckenweg" and linear["laenge_m"] == pytest.approx(6000, rel=0.01)
    assert (linear["lat"], linear["lon"]) == (LAT, round(LON + 0.01, 6))   # Einstieg am nahen Ende
    assert normalize_trail(TRAILS["elements"][4], KEMNATH) is None
    assert normalize_trail(TRAILS["elements"][6], KEMNATH) is None


def test_forward_and_backward_branch_count_once():
    a, b = (LAT, LON), (LAT + KM_LAT, LON)
    mid1, mid2 = (LAT + KM_LAT / 2, LON + 0.0001), (LAT + KM_LAT / 2, LON - 0.0001)
    trail = normalize_trail(_rel(1, "X", [_way(a, mid1, b, role="forward"), _way(a, mid2, b, role="backward")]), KEMNATH)
    assert trail["laenge_m"] == pytest.approx(1000, rel=0.02)


# ---------------------------------------------------------------- Gehzeit
def test_climb_ignores_noise():
    assert climb([500 + (i % 2) * 3 for i in range(50)]) == (0.0, 0.0)
    up, down = climb([400 + 5 * i for i in range(41)] + [600 - 5 * i for i in range(1, 21)])
    assert up == pytest.approx(200, abs=10) and down == pytest.approx(100, abs=10)


@pytest.mark.parametrize("length, up, down, minutes", [
    (8000, 0, 0, 120), (8000, None, None, 120),
    (12000, 300, 300, 230),       # 3 h eben, 1:36 h Steigung zur Hälfte
    (4000, 900, 0, 210),          # Steigung überwiegt
])
def test_walking_time(length, up, down, minutes):
    assert walking_time(length, up, down) == minutes * 60


# ---------------------------------------------------------------- Ortsmitte
def test_town_center_prefers_town_inside_municipality():
    area = {"category": "boundary", "name": "Kemnath", "lat": "49.858", "lon": "11.935",
            "boundingbox": ["49.8126", "49.8926", "11.8390", "12.0229"]}
    other = {"category": "place", "type": "village", "name": "Kemnath", "lat": "49.30", "lon": "11.33"}
    town = {"category": "place", "type": "town", "name": "Kemnath", "lat": "49.8707", "lon": "11.8889"}
    assert town_center([area, other, town]) is town
    assert town_center([area, other]) is area
    assert town_center([other, town]) is other


# ---------------------------------------------------------------- Manager + Werkzeuge
def test_search_trails_focus_and_route(tmp_path):
    mgr, events, calls = _manager(tmp_path)
    result = mgr.search_trails("Kemnath")
    assert [e["type"] for e in events] == ["orte_start", "orte_ergebnisse"]
    assert events[0]["art"] == result["art"] == "wandern" and events[0]["radius_m"] == 5000
    names = [t["name"] for t in result["orte"]]
    assert names[0] == "Kemnather Rundwanderweg Nr. 1" and names.count(names[0]) == 1
    assert "Fernweg" not in names and len(names) == 3
    first = result["orte"][0]
    assert first["nr"] == 1 and first["auf_m"] == 0 and first["dauer_s"] == 7200 and first["linien"]
    assert not [k for t in result["orte"] for k in t if k.startswith("_")]
    assert json.dumps(result)
    assert len({(t["marker"]["lat"], t["marker"]["lon"]) for t in result["orte"]}) == 3

    trail = mgr.focus(2)                       # löst keinen Google-Abruf aus (NoGoogle)
    assert events[-1] == {"type": "orte_fokus", "id": result["id"], "nr": 2}
    assert mgr.route()["nr"] == 2
    assert f"{trail['lon']:.6f},{trail['lat']:.6f}" in calls[-1][0]


def test_filters(tmp_path):
    mgr, _, calls = _manager(tmp_path)
    assert [t["name"] for t in mgr.search_trails("Kemnath", max_stunden=2)["orte"]] == [
        "Kemnather Rundwanderweg Nr. 1", "Seenweg"]
    assert all(t["rundweg"] for t in mgr.search_trails("Kemnath", nur_rundwege=True)["orte"])
    assert [t["name"] for t in mgr.search_trails("Kemnath", min_km=10)["orte"]] == ["Schlössertour"]
    assert "Fernweg" in [t["name"] for t in mgr.search_trails("Kemnath", max_km=60)["orte"]]
    assert '\\"' in trail_query(1, 2, 3000, 30000, 'a\\"b')


def test_missing_elevation_still_gives_time(tmp_path):
    def broken(url):
        raise OSError("offline")

    mgr, _, _ = _manager(tmp_path, tiles=broken)
    trail = mgr.search_trails("Kemnath")["orte"][0]
    assert trail["auf_m"] is None and trail["dauer_s"] == 7200


def test_elevation_from_tiles(tmp_path):
    """Westlich 400 m, östlich 600 m hoch: der Rundweg steigt und fällt einmal um 200 m."""
    border = 2183                              # Kachelgrenze x=2184 bei 11,953° Ost
    seen = []

    def tiles(url):
        x = int(re.search(r"/12/(\d+)/", url).group(1))
        seen.append(x)
        return _tile(400 if x <= border else 600)

    edge = 2184 / 4096 * 360 - 180
    trails = {"elements": [_rel(1, "Höhenrunde", _square(LAT, edge - 0.01, 2))]}
    mgr, _, _ = _manager(tmp_path, tiles=tiles, trails=trails)
    trail = mgr.search_trails("Kemnath")["orte"][0]
    assert set(seen) == {2183, 2184}
    assert (trail["auf_m"], trail["ab_m"]) == (200, 200)


def test_overpass_down_reports_error(tmp_path):
    mgr, events, _ = _manager(tmp_path, trails={"elements": [], "remark": "runtime error: Query timed out"})
    with pytest.raises(PlacesError):
        mgr.search_trails("Kemnath")
    assert events[-1]["type"] == "orte_fehler"


def test_tools(tmp_path):
    mgr, _, _ = _manager(tmp_path)
    registry = build_registry(mgr.config, Memory(Path(mgr.config.memory["path"])), notify=lambda *a: None, places=mgr)
    assert risk_of("find_trails", registry.get("find_trails")) == OUTBOUND
    out = registry.get("find_trails").func(ort="Kemnath")
    assert out["anzahl"] == 3
    assert out["treffer"][0]["gehzeit"] == "2 Stunden" and out["treffer"][0]["laenge"] == "8,0 km"
    detail = registry.get("show_place").func(nr=1)
    assert detail["gehzeit"] == "2 Stunden" and detail["markierung"] == "rote 1 im roten Kreis"
    assert detail["hoehenmeter"] == "0 m bergauf, 0 m bergab"
    assert "fehler" in registry.get("show_place").func(nr=9)
