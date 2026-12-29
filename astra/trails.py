"""Wanderwege aus OpenStreetMap aufbereiten: Verlauf, Länge, Höhenmeter und Gehzeit.

Die Suche selbst (Ort finden, Overpass fragen, HUD benachrichtigen) steckt in
``places.PlacesManager.search_trails``; hier liegt nur, was speziell für Wanderwege ist.

  - Verlauf + Länge:  OSM-Relationen route=hiking/foot, Länge aus der Geometrie berechnet
  - Höhenmeter:       freie Höhenkacheln „Terrain Tiles“ (AWS Open Data, ohne Schlüssel)
  - Gehzeit:          nach DIN 33466 (4 km/h, 300 Hm/h bergauf, 500 Hm/h bergab), ohne Pausen
"""

from __future__ import annotations

import io
import logging
import math
import re
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Callable

log = logging.getLogger("astra.trails")

Point = tuple[float, float]          # (lat, lon)
Line = list[Point]

# Zuwege, Varianten und Abstecher gehören nicht zur eigentlichen Tour
_NEBENWEGE = {"approach", "alternative", "alternate", "excursion", "connection", "link", "access"}
_RUND_RE = re.compile(r"rund(?:wander)?weg|rundtour|rundgang|runde\b", re.IGNORECASE)
_NETZ = {"lwn": "örtlicher Wanderweg", "rwn": "regionaler Wanderweg", "nwn": "Fernwanderweg",
         "iwn": "internationaler Fernwanderweg"}
_SAC = {"hiking": "leicht", "mountain_hiking": "mittelschwer", "demanding_mountain_hiking": "anspruchsvoll",
        "alpine_hiking": "alpin", "demanding_alpine_hiking": "schwer alpin",
        "difficult_alpine_hiking": "sehr schwer alpin"}

TILE_ZOOM = 12               # ≈ 25 m je Bildpunkt in Mitteleuropa
MAX_TILES = 60               # je Suche
MIN_CLIMB = 6.0              # kleinere Schwankungen sind Rauschen der Höhendaten


def trail_query(lat: float, lon: float, radius_m: int, max_m: float, name_regex: str = "") -> str:
    """Overpass-Abfrage. Der Längenfilter hält riesige Fernwege aus der Antwort heraus
    (mit Reserve, weil Zuwege dort mitzählen). name_regex muss schon maskiert sein."""
    name = f'["name"~"{name_regex}",i]' if name_regex else '["name"]'
    return (f'[out:json][timeout:25];relation["route"~"^(hiking|foot)$"]{name}'
            f"(around:{int(radius_m)},{lat:.6f},{lon:.6f})(if:length()<{int(max_m * 1.5)});out geom 100;")


# ---------------------------------------------------------------- Geometrie
def dist(a: Point, b: Point) -> float:
    from .places import distance_m

    return distance_m(a[0], a[1], b[0], b[1])


def line_length(line: Line) -> float:
    return sum(dist(a, b) for a, b in zip(line, line[1:]))


def _join(a: Line, b: Line) -> Line | None:
    """Zwei Teilstücke mit gemeinsamem Endpunkt verbinden (b darf gedreht werden)."""
    if a[-1] == b[0]:
        return a + b[1:]
    if a[-1] == b[-1]:
        return a + b[-2::-1]
    return None


def chain_ways(ways: list[Line]) -> list[Line]:
    """Einzelne OSM-Wege zu möglichst wenigen durchgehenden Linien zusammensetzen."""
    lines: list[Line] = []
    for way in ways:
        if lines:
            joined = _join(lines[-1], way) or _join(lines[-1][::-1], way)
            if joined:
                lines[-1] = joined
                continue
        lines.append(list(way))
    # zweiter Durchgang: Wege, die in der Relation durcheinander stehen
    i = 0
    while i < len(lines) and len(lines) <= 200:
        for j in range(len(lines)):
            joined = None if i == j else (_join(lines[i], lines[j]) or _join(lines[i][::-1], lines[j]))
            if joined:
                lines[i] = joined
                del lines[j]
                i = 0
                break
        else:
            i += 1
    return lines


def simplify(line: Line, tolerance_m: float = 6.0) -> Line:
    """Douglas-Peucker: weniger Punkte fürs HUD, sichtbar derselbe Verlauf."""
    if len(line) < 3:
        return line
    kx = 111320 * math.cos(math.radians(line[0][0]))
    pts = [(lon * kx, lat * 110540) for lat, lon in line]
    keep = {0, len(line) - 1}
    stack = [(0, len(line) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        norm = dx * dx + dy * dy
        best, index = tolerance_m, 0
        for i in range(a + 1, b):
            px, py = pts[i]
            t = min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / norm)) if norm else 0.0
            d = math.hypot(px - ax - t * dx, py - ay - t * dy)
            if d > best:
                best, index = d, i
        if index:
            keep.add(index)
            stack += [(a, index), (index, b)]
    return [line[i] for i in sorted(keep)]


def resample(line: Line, step_m: float = 50.0) -> Line:
    """Punkte in gleichmäßigem Abstand (für das Höhenprofil)."""
    if len(line) < 2:
        return list(line)
    out, rest = [line[0]], step_m
    for a, b in zip(line, line[1:]):
        length = dist(a, b)
        pos = rest
        while pos <= length and length > 0:
            t = pos / length
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            pos += step_m
        rest = pos - length
    if out[-1] != line[-1]:
        out.append(line[-1])
    return out


# ---------------------------------------------------------------- Aufbereiten
def normalize_trail(el: dict[str, Any], center: Point) -> dict[str, Any] | None:
    """Eine Overpass-Relation -> Eintrag wie bei places.normalize_element, plus Tourdaten."""
    tags = el.get("tags") or {}
    name = (tags.get("name") or "").strip()
    main: list[Line] = []
    side: list[Line] = []
    split = {"forward": 0.0, "backward": 0.0}
    for m in el.get("members") or []:
        if m.get("type") != "way":
            continue
        way = [(float(p["lat"]), float(p["lon"])) for p in m.get("geometry") or [] if p]
        if len(way) < 2:
            continue
        role = (m.get("role") or "").lower()
        if role in _NEBENWEGE:
            side.append(way)
            continue
        main.append(way)
        if role in split:
            split[role] += line_length(way)
    if not name or not (main or side):
        return None
    lines = chain_ways(main or side)
    length = sum(line_length(ln) for ln in lines)
    if split["forward"] and split["backward"]:
        length -= sum(split.values()) / 2     # getrennte Hin- und Rückrichtung nur einmal gehen
    if length < 300:
        return None
    roundtrip = tags.get("roundtrip")
    longest = max(lines, key=line_length)          # Stichwege zu Zielen am Rand stören nicht
    closed = dist(longest[0], longest[-1]) < 150 and line_length(longest) > 0.6 * length
    rund = roundtrip != "no" and (roundtrip == "yes" or closed or bool(_RUND_RE.search(name)))
    # Einstieg: bei Rundwegen überall möglich, sonst am näheren Ende
    entry = [p for ln in lines for p in ln] if rund else [lines[0][0], lines[-1][-1]]
    start = min(entry, key=lambda p: dist(center, p))
    website = tags.get("website") or tags.get("url") or ""
    if website and not re.match(r"^https?://", website):
        website = "https://" + website
    merkmale = [x for x in (_NETZ.get(tags.get("network", "")), _SAC.get(tags.get("sac_scale", ""))) if x]
    return {
        "typ": "wanderung",
        "osm": f"{el.get('type', 'relation')}/{el.get('id', '')}",
        "name": name[:80],
        "lat": round(start[0], 6),
        "lon": round(start[1], 6),
        # Bei lückenhaft eingetragenen Wegen wissen wir nicht, ob es ein Rundweg ist
        "art": "Rundweg" if rund else
               "Streckenweg" if len(lines) == 1 or roundtrip == "no" or tags.get("to") else "Wanderweg",
        "rundweg": rund,
        "laenge_m": round(length),
        "auf_m": None,
        "ab_m": None,
        "dauer_s": 0,
        "von": (tags.get("from") or "")[:60],
        "nach": (tags.get("to") or "")[:60],
        "markierung": (tags.get("symbol") or "")[:100],
        "beschreibung": (tags.get("description") or "")[:240],
        "website": website[:200] if re.match(r"^https?://[^\s]+$", website) else "",
        "merkmale": merkmale,
        "entfernung_m": round(dist(center, start)),
        # Felder der Ortssuche, damit Liste, Auswahl und Route gleich funktionieren
        "kueche": [], "adresse": "", "oeffnungszeiten": "", "offen": None, "status": "",
        "_lines": lines,
    }


def rank_trails(trails: list[dict[str, Any]], ort: str = "") -> list[dict[str, Any]]:
    """Nah zuerst; Rundwege und Wege, die nach dem Ort heißen, bevorzugt. Doppelte fallen weg."""
    unique: list[dict[str, Any]] = []
    for t in trails:
        if not any(u["name"].lower() == t["name"].lower()
                   and abs(u["laenge_m"] - t["laenge_m"]) < 0.05 * u["laenge_m"] for u in unique):
            unique.append(t)
    ort = ort.lower().strip()

    def score(t: dict[str, Any]) -> float:
        bonus = (1000 if t["rundweg"] else 0) + (1500 if ort and ort in t["name"].lower() else 0)
        return t["entfernung_m"] - bonus

    return sorted(unique, key=score)


def finish_trails(trails: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Nummerieren, Marker verteilen, Linien für das HUD vereinfachen."""
    placed: list[Point] = []
    for nr, t in enumerate(trails, 1):
        t["nr"] = nr
        lines = t.pop("_lines")
        points = [p for ln in lines for p in ln]
        candidates = points[::max(1, len(points) // 40)]
        # Viele Wege beginnen am selben Parkplatz: Marker dorthin, wo noch Platz ist
        spot = max(candidates, key=lambda p: min(dist(p, q) for q in placed)) if placed else (t["lat"], t["lon"])
        placed.append(spot)
        t["marker"] = {"lat": round(spot[0], 6), "lon": round(spot[1], 6)}
        t["linien"] = [[[round(lon, 5), round(lat, 5)] for lat, lon in simplify(ln)] for ln in lines]
    return trails


# ---------------------------------------------------------------- Gehzeit
def walking_time(length_m: float, up_m: float | None, down_m: float | None, kmh: float = 4.0) -> int:
    """Gehzeit in Sekunden nach DIN 33466, auf 5 Minuten gerundet (ohne Pausen)."""
    flat = length_m / 1000 / max(kmh, 1.0)
    climb = (up_m or 0) / 300 + (down_m or 0) / 500
    hours = max(flat, climb) + min(flat, climb) / 2
    return max(1, round(hours * 12)) * 300


def climb(heights: list[float]) -> tuple[float, float]:
    """Höhenprofil -> (bergauf, bergab) in Metern, geglättet und ohne Rauschen."""
    if len(heights) < 2:
        return 0.0, 0.0
    smooth = []
    for i in range(len(heights)):
        r = min(2, i, len(heights) - 1 - i)          # am Rand schmaler, Endpunkte bleiben exakt
        window = heights[i - r:i + r + 1]
        smooth.append(sum(window) / len(window))
    up = down = 0.0
    base = extreme = smooth[0]
    direction = 0
    for h in smooth[1:]:
        if direction == 0:
            if abs(h - base) >= MIN_CLIMB:
                direction, extreme = (1 if h > base else -1), h
        elif (h - extreme) * direction >= 0:
            extreme = h
        elif abs(h - extreme) >= MIN_CLIMB:           # Richtungswechsel
            up, down = (up + extreme - base, down) if direction > 0 else (up, down + base - extreme)
            base, extreme, direction = extreme, h, -direction
    if direction > 0:
        up += extreme - base
    elif direction < 0:
        down += base - extreme
    return up, down


def _tile_of(p: Point) -> tuple[int, int, int, int]:
    """(Kachel x, Kachel y, Bildpunkt x, Bildpunkt y) in der Web-Mercator-Projektion."""
    n = 2 ** TILE_ZOOM
    x = (p[1] + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(p[0]))) / math.pi) / 2 * n
    return int(x), int(y), int((x % 1) * 256), int((y % 1) * 256)


def _http_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ASTRA-Assistent/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310 - feste https-Adresse aus config
        return resp.read(2_000_000)


class Elevation:
    """Höhenkacheln im „Terrarium“-Format laden: Höhe = R·256 + G + B/256 − 32768."""

    def __init__(self, url: str, fetch: Callable[[str], bytes] | None = None) -> None:
        self.url = url
        self._fetch = fetch or _http_bytes
        self._tiles: dict[tuple[int, int], Any] = {}
        self._lock = threading.Lock()

    def _load(self, key: tuple[int, int]) -> None:
        from PIL import Image

        raw = self._fetch(self.url.format(z=TILE_ZOOM, x=key[0], y=key[1]))
        image = Image.open(io.BytesIO(raw)).convert("RGB")
        if image.size != (256, 256):
            raise ValueError(f"unerwartete Kachelgröße {image.size}")
        with self._lock:
            self._tiles[key] = image

    def add_to(self, trails: list[dict[str, Any]], seconds: float = 12) -> None:
        """auf_m/ab_m eintragen. Fehlt eine Kachel, bleibt es bei None (Gehzeit dann ohne Höhe)."""
        if not self.url or not trails:
            return
        profiles = [[resample(ln) for ln in t["_lines"]] for t in trails]
        needed = [list(dict.fromkeys(_tile_of(p)[:2] for ln in prof for p in ln)) for prof in profiles]
        with self._lock:
            if len(self._tiles) > 200:
                self._tiles.clear()
            missing = [k for k in dict.fromkeys(k for keys in needed for k in keys) if k not in self._tiles]
        if missing:
            pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="hoehe")
            futures = [pool.submit(self._load, k) for k in missing[:MAX_TILES]]
            done, _ = wait(futures, timeout=seconds)
            pool.shutdown(wait=False, cancel_futures=True)
            failed = [f.exception() for f in done if f.exception()]
            if failed or len(done) < len(missing):
                log.warning("Höhendaten unvollständig: %d von %d Kacheln (%s)",
                            len(done) - len(failed), len(missing), failed[0] if failed else "zu langsam")
        with self._lock:
            tiles = dict(self._tiles)
        for t, prof, keys in zip(trails, profiles, needed):
            if any(k not in tiles for k in keys):
                continue
            up = down = 0.0
            for ln in prof:
                heights = []
                for p in ln:
                    x, y, px, py = _tile_of(p)
                    r, g, b = tiles[(x, y)].getpixel((px, py))
                    heights.append(r * 256 + g + b / 256 - 32768)
                u, d = climb(heights)
                up, down = up + u, down + d
            if t["rundweg"]:
                up = down = (up + down) / 2       # wer im Kreis geht, steigt so viel wie er absteigt
            t["auf_m"], t["ab_m"] = round(up / 10) * 10, round(down / 10) * 10


# ---------------------------------------------------------------- Texte für das Modell
def km_text(m: float) -> str:
    return f"{m / 1000:.1f} km".replace(".", ",")


def trail_facts(t: dict[str, Any]) -> dict[str, Any]:
    from .places import duration_text

    facts = {"nr": t["nr"], "name": t["name"], "art": t["art"], "laenge": km_text(t["laenge_m"]),
             "gehzeit": duration_text(t["dauer_s"])}
    if t["auf_m"] is not None:
        facts["hoehenmeter"] = f"{t['auf_m']} m bergauf, {t['ab_m']} m bergab"
    return facts


def trails_for_model(result: dict[str, Any], top: int = 6) -> dict[str, Any]:
    trails = result["orte"]
    return {
        "anzahl": len(trails),
        "ort": result["ort"],
        "treffer": [trail_facts(t) for t in trails[:top]],
        "hinweis": ("Die Karte mit allen Wanderwegen ist im HUD zu sehen. Sag in 1–2 Sätzen, wie viele du "
                    "gefunden hast, und nenne 2–3 davon mit Nummer, Länge und Gehzeit. Der Benutzer kann "
                    "„zeig mir Nummer 2 genauer“ oder „Route dorthin“ sagen.")
        if trails else "Nichts gefunden. Schlag vor, den Umkreis zu vergrößern oder den Filter zu lockern.",
    }


def trail_detail(t: dict[str, Any]) -> dict[str, Any]:
    out = trail_facts(t)
    for key in ("von", "nach", "markierung", "beschreibung", "merkmale"):
        if t.get(key):
            out[key] = t[key]
    out["hinweis"] = ("Beschreib die Tour in 2–3 Sätzen und nenne immer Gehzeit (ohne Pausen) und Länge. "
                      + ("" if t["auf_m"] is not None else
                         "Höhendaten fehlen gerade: sag dazu, dass die Gehzeit Steigungen nicht berücksichtigt. ")
                      + "Erfinde nichts dazu, etwa zu Aussicht, Zustand oder Einkehr.")
    return out
