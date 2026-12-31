"""3D-Hologramme im HUD: „Zeig mir das Sonnensystem“, „Zeig mir den Saturn als Hologramm“.

Gezeichnet wird im Browser (static/holo.js), ganz ohne Bibliothek und ohne Internet. Welche
Objekte es gibt, steht mit Namen und Fakten in static/holo.json – eine Quelle für beide Seiten.

Zwei Wege führen hierher:
  * Schnellweg: ``match`` erkennt den ganzen Satz, das HUD zeigt das Hologramm sofort (ohne KI).
  * Werkzeug ``show_hologram``: Das Modell zeigt es selbst (freiere Sätze); dann spricht das Modell.

Ereignisse an das HUD: {"type": "holo_show", "objekt", "text"} und {"type": "holo_close"}.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

CATALOG_FILE = Path(__file__).resolve().parent / "web" / "static" / "holo.json"
CATALOG: dict[str, dict[str, Any]] = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
_WORDS = {word: key for key, item in CATALOG.items() for word in item["worte"]}

# Nur ganze Sätze: „Zeig mir den Mars auf der Karte“ oder „Zeig mir alles über Saturn“ gehen ans Modell
_LEAD = (r"(?:(?:hey|hallo|hi|ok|okay)\s+)?(?:astra\s+)?"
         r"(?:(?:bitte|mal|jetzt|(?:kannst|könntest|würdest) du)\s+)*")
# Verhörer der Spracherkennung zählen mit: „zeigt mit der Sonnensystem im Hat“ (= zeig mir … im HUD)
_SHOW = r"(?:zeig|zeige|zeigt|öffne|öffnet|projizier|projiziere)"
_FILL = r"(?:(?:bitte|mal|jetzt|doch|noch|mir|mit|uns)\s+)*"
_ART = r"(?:(?:das|dass|den|die|der|dem|ein|eine|einen|einer|einem|unser|unsere|unseren)\s+)?"
_HOLO = r"(?:3d\s+)?(?:hologramm|modell)"
_NAME = "(?P<name>" + "|".join(sorted(map(re.escape, _WORDS), key=len, reverse=True)) + ")"
_TAIL = (r"(?:\s+(?:bitte|mal|an|als\s+(?:3d\s+)?(?:hologramm|modell)|in\s+3d|"
         r"(?:(?:da|dort|hier)\s+)?(?:(?:drüben|drüber|oben)\s+)?(?:im|auf\s+dem)\s+(?:hud|hut|hat|hub)(?:\s+hat)?))*")
_OBJECT = rf"{_ART}(?:{_HOLO}\s+(?:(?:von|vom|des|der)\s+)?{_ART})?{_NAME}"
_PATTERNS = [re.compile(rf"^{_LEAD}{pattern}$") for pattern in (
    rf"{_SHOW}\s+{_FILL}{_OBJECT}{_TAIL}",
    rf"{_FILL}{_OBJECT}{_TAIL}\s+(?:zeigen|anzeigen|öffnen|projizieren)",
    rf"{_ART}{_HOLO}\s+(?:(?:von|vom|des|der)\s+)?{_ART}{_NAME}{_TAIL}",
)]
_ANY = re.compile(rf"^{_LEAD}{_SHOW}\s+{_FILL}(?:ein|das|dein)\s+{_HOLO}{_TAIL}$")


def match(text: str) -> str | None:
    """Liefert das Objekt (Schlüssel aus holo.json), wenn der ganze Satz ein Hologramm verlangt."""
    clean = re.sub(r"[\s,.!?:;„“”\"'-]+", " ", (text or "").lower()).strip()
    if not clean or len(clean) > 100:
        return None
    for pattern in _PATTERNS:
        m = pattern.match(clean)
        if m:
            return _WORDS[m.group("name")]
    return "sonnensystem" if "hologramm" in clean and _ANY.match(clean) else None


class HologramManager:
    """Schickt Hologramme an alle offenen HUD-Fenster."""

    def __init__(self, emit: Callable[[dict[str, Any]], Any]) -> None:
        self.emit = emit

    def show(self, objekt: str, speak: bool = False) -> dict[str, Any]:
        """speak=True: Das HUD sagt den kurzen Satz selbst (Schnellweg ohne Modell)."""
        item = CATALOG[objekt]
        self.emit({"type": "holo_show", "objekt": objekt, "text": item["text"] if speak else ""})
        return item

    def close(self) -> None:
        self.emit({"type": "holo_close"})
