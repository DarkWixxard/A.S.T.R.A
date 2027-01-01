"""Werkzeuge für eine WLED-Lichtleiste (https://kno.wled.ge) im eigenen WLAN.

WLED bringt eine JSON-Schnittstelle mit, es braucht weder Konto noch Cloud:
    GET  /json/state    -> Zustand          GET /json/effects  -> Namen der Effekte
    POST /json/state    -> Zustand ändern   GET /presets.json  -> gespeicherte Presets

Einstellungen:
    config.yaml  -> wled.url, wled.aktiv, wled.timeout
    .env         -> WLED_URL  (gilt vor config.yaml)
"""

from __future__ import annotations

import difflib
import http.client
import json
import re
import urllib.error
import urllib.request
from typing import Any

from ..config import Config
from .registry import ToolRegistry

# Gerät im eigenen WLAN -> nie über einen (Firmen-)Proxy gehen
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

COLORS: dict[str, tuple[int, int, int]] = {
    "rot": (255, 0, 0), "grün": (0, 255, 0), "blau": (0, 0, 255), "gelb": (255, 200, 0),
    "orange": (255, 100, 0), "lila": (150, 0, 255), "violett": (130, 0, 255), "pink": (255, 0, 130),
    "rosa": (255, 90, 150), "magenta": (255, 0, 255), "türkis": (0, 255, 170), "cyan": (0, 255, 255),
    "hellblau": (60, 160, 255), "dunkelblau": (0, 0, 120), "gold": (255, 150, 20),
    "weiß": (255, 255, 255), "kaltweiß": (200, 225, 255), "warmweiß": (255, 170, 90),
}

# Die Effekte heißen in WLED englisch – gängige deutsche Namen dafür
EFFECT_ALIASES = {
    "einfarbig": "Solid", "kein": "Solid", "keiner": "Solid", "aus": "Solid",
    "regenbogen": "Rainbow", "farbwechsel": "Colorloop", "feuer": "Fire 2012", "kamin": "Fire 2012",
    "kerze": "Candle", "atmen": "Breathe", "pulsieren": "Breathe", "blinken": "Blink",
    "funkeln": "Twinkle", "glitzern": "Sparkle", "lauflicht": "Chase", "blitz": "Lightning",
    "gewitter": "Lightning", "feuerwerk": "Fireworks", "polarlicht": "Aurora", "meer": "Pacifica",
    "ozean": "Pacifica", "sonnenaufgang": "Sunrise", "stroboskop": "Strobe", "sternschnuppe": "Meteor",
}


class WledError(RuntimeError):
    """Fehler mit einer Meldung, die ASTRA so vorlesen kann."""


def parse_color(text: str) -> tuple[int, int, int]:
    """„blau“, „warm weiß“ oder „#00ff88“ -> (r, g, b)."""
    value = text.strip().lower()
    m = re.fullmatch(r"#?([0-9a-f]{6})", value)
    if m:
        return tuple(bytes.fromhex(m.group(1)))  # type: ignore[return-value]
    key = re.sub(r"[\s-]+", "", value).replace("weiss", "weiß").replace("gruen", "grün").replace("tuerkis", "türkis")
    # „blaues“, „rote“ -> Grundform
    for name in (key, re.sub(r"(?:e|es|er|en|em)$", "", key)):
        if name in COLORS:
            return COLORS[name]
    raise WledError(f"Die Farbe „{text}“ kenne ich nicht. Möglich sind Namen wie Rot, Türkis oder Warmweiß "
                    "und Werte wie #FF8800.")


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", str(text).lower())


def find_name(wanted: str, names: dict[int, str], what: str) -> int:
    """Nummer zum Namen: erst genau, dann als Anfang oder Teil, sonst ein Fehler mit Vorschlägen."""
    key = _norm(wanted)
    norm = {i: _norm(n) for i, n in names.items()}
    if key:
        for test in (lambda n: n == key, lambda n: n.startswith(key), lambda n: key in n):
            hit = next((i for i, n in norm.items() if test(n)), None)
            if hit is not None:
                return hit
    close = set(difflib.get_close_matches(key, list(norm.values()), n=5, cutoff=0.5))
    options = [names[i] for i, n in norm.items() if n in close] or list(names.values())[:10]
    hint = f" Vorhanden sind zum Beispiel: {', '.join(options)}." if options else " Auf dem Gerät gibt es keine."
    raise WledError(f"{what} „{wanted}“ gibt es nicht.{hint}")


def _percent(value: Any) -> int:
    """0–255 -> Prozent; solange etwas leuchtet, mindestens 1."""
    raw = int(value or 0)
    return max(1, round(raw * 100 / 255)) if raw > 0 else 0


def _byte(percent: float) -> int:
    return round(max(0, min(100, percent)) * 255 / 100)


class Wled:
    def __init__(self, url: str, timeout: float = 5.0) -> None:
        url = url.strip().rstrip("/")
        self.url = url if re.match(r"https?://", url, re.IGNORECASE) else f"http://{url}"
        self.timeout = timeout

    # ------------------------------------------------------------ Verbindung
    def _request(self, path: str, body: dict[str, Any] | None = None) -> Any:
        req = urllib.request.Request(
            self.url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "astra-assistant/0.1"},
        )
        try:
            with _OPENER.open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise WledError(f"Die Lichtleiste meldet Fehler {exc.code}.") from None
        except (OSError, http.client.HTTPException) as exc:
            raise WledError(
                f"Die Lichtleiste unter {self.url} antwortet nicht ({getattr(exc, 'reason', exc)}). "
                "Hat sie Strom und WLAN, und stimmt die Adresse bei WLED_URL?") from None
        except ValueError:
            raise WledError(f"Unter {self.url} antwortet etwas anderes als WLED. Stimmt die Adresse?") from None

    def state(self) -> dict[str, Any]:
        data = self._request("/json/state")
        if not isinstance(data, dict) or "bri" not in data:
            raise WledError(f"Unter {self.url} antwortet etwas anderes als WLED. Stimmt die Adresse?")
        return data

    def effects(self) -> dict[int, str]:
        names = self._request("/json/effects")
        # „RSVD“ und „-“ sind Platzhalter für entfernte Effekte
        return {i: str(n).split("@")[0] for i, n in enumerate(names) if str(n).split("@")[0] not in ("RSVD", "-", "")}

    def presets(self) -> dict[int, str]:
        data = self._request("/presets.json")
        return {int(i): str(p.get("n") or f"Preset {i}") for i, p in data.items() if p and int(i) > 0}

    # --------------------------------------------------------------- Steuern
    def control(self, on: bool | None = None, brightness: int | None = None, brightness_change: int | None = None,
                color: str | None = None, effect: str | None = None, speed: int | None = None,
                preset: str | None = None) -> str:
        looks = [v for v in (brightness, brightness_change, color, effect, speed) if v not in (None, "")]
        if on is False or brightness == 0:
            self._request("/json/state", {"on": False})
            return "Die Lichtleiste ist aus."
        if preset:
            if looks:   # WLED lädt Presets verzögert und würde die anderen Werte wieder überschreiben
                raise WledError("Ein Preset bitte einzeln starten, ohne Farbe, Effekt oder Helligkeit.")
            presets = self.presets()
            number = find_name(preset, presets, "Das Preset")
            self._request("/json/state", {"ps": number})
            return f"Das Preset „{presets[number]}“ läuft."
        if on is None and not looks:
            raise WledError("Es fehlt, was die Lichtleiste tun soll.")

        rgb = parse_color(color) if color else None
        number, effect_name = None, ""
        if effect:
            effects = self.effects()
            number = find_name(EFFECT_ALIASES.get(_norm(effect), effect), effects, "Den Effekt")
            effect_name = effects[number]
        elif rgb:
            number = 0   # Solid: sonst überdeckt z. B. ein laufender Regenbogen die Farbe

        change: dict[str, Any] = {"on": True}
        said = []
        state = self.state() if (rgb or number is not None or speed is not None or brightness_change is not None) else {}
        if brightness is not None:
            change["bri"] = max(1, _byte(brightness))
        elif brightness_change is not None:
            if brightness_change < 0 and not state.get("on") and len(looks) == 1 and on is None:
                return "Die Lichtleiste ist schon aus."
            change["bri"] = max(3, _byte(_percent(state["bri"]) + brightness_change))   # dunkler heißt nie ganz aus

        segment: dict[str, Any] = {}
        if rgb:
            segment["col"] = [list(rgb)]
            said.append(f"Farbe {color}")
        if number is not None:
            segment["fx"] = number
            if effect_name:
                said.append(f"Effekt {effect_name}")
        if speed is not None:
            segment["sx"] = _byte(speed)
            said.append(f"Tempo {max(0, min(100, speed))} Prozent")
        if segment:
            # Alle benutzten Abschnitte ansprechen, nicht nur die in der WLED-App ausgewählten
            ids = [s["id"] for s in state.get("seg") or [] if "id" in s and s.get("stop", 1) > 0]
            change["seg"] = [{"id": i, **segment} for i in ids] or segment

        self._request("/json/state", change)
        if "bri" in change:
            said.append(f"Helligkeit {_percent(change['bri'])} Prozent")
        return f"Die Lichtleiste ist an{': ' + ', '.join(said) if said else ''}."

    def status(self, list_effects: bool = False) -> dict[str, Any]:
        state, effects, presets = self.state(), self.effects(), self.presets()
        out: dict[str, Any] = {"an": bool(state.get("on")), "helligkeit_prozent": _percent(state["bri"])}
        segments = state.get("seg") or []
        seg = next((s for s in segments if s.get("id") == state.get("mainseg")), segments[0] if segments else None)
        if seg:
            out["effekt"] = effects.get(seg.get("fx"), "unbekannt")
            if seg.get("col"):
                out["farbe"] = "#" + "".join(f"{int(v):02X}" for v in seg["col"][0][:3])
        if state.get("ps") in presets:
            out["preset"] = presets[state["ps"]]
        out["presets"] = list(presets.values())
        if list_effects:
            out["effekte"] = list(effects.values())
        return out


def register_wled_tools(registry: ToolRegistry, config: Config) -> None:
    settings = config.section("wled")
    url = str(settings.get("url") or "").strip()
    if not settings.get("aktiv", True) or not url:
        return
    strip = Wled(url, float(settings.get("timeout", 5)))

    @registry.tool(
        "wled_control",
        "Steuert die Lichtleiste (LED-Streifen mit WLED) des Benutzers, auch wenn er nur 'Licht' sagt: an, aus, "
        "Helligkeit, Farbe, Effekt, Preset. Nur die gewünschten Felder angeben; alles außer on=false schaltet das "
        "Licht ein. Für Stimmungen ('gemütlich', 'wie am Meer') selbst Farbe, Helligkeit oder Effekt wählen.",
        properties={
            "on": {"type": "boolean", "description": "true = einschalten, false = ausschalten"},
            "brightness": {"type": "integer", "description": "Helligkeit in Prozent, 0–100"},
            "brightness_change": {"type": "integer",
                                  "description": "Heller (+) oder dunkler (−) in Prozentpunkten, z. B. 20 oder -20"},
            "color": {"type": "string", "description": "Deutscher Farbname oder #RRGGBB. Ohne effect leuchtet die "
                                                       "ganze Leiste einfarbig"},
            "effect": {"type": "string", "description": "Name eines WLED-Effekts, z. B. Rainbow, Fire 2012, Breathe, "
                                                        "Candle, Pacifica. 'Solid' beendet den laufenden Effekt"},
            "speed": {"type": "integer", "description": "Tempo des Effekts in Prozent, 0–100"},
            "preset": {"type": "string", "description": "Name eines in WLED gespeicherten Presets; nicht mit "
                                                        "anderen Feldern kombinieren"},
        },
        status="steuert die Lichtleiste",
    )
    def wled_control(**wanted: Any) -> Any:
        try:
            return strip.control(**wanted)
        except WledError as exc:
            return {"fehler": str(exc)}

    @registry.tool(
        "wled_status",
        "Zeigt, ob die Lichtleiste an ist, dazu Helligkeit, Farbe, Effekt und die gespeicherten Presets.",
        properties={"list_effects": {"type": "boolean", "description": "true = auch alle verfügbaren Effekte nennen"}},
        status="fragt die Lichtleiste ab",
    )
    def wled_status(list_effects: bool = False) -> dict:
        try:
            return strip.status(list_effects)
        except WledError as exc:
            return {"fehler": str(exc)}
