"""Schnellbefehle: einfache Befehle direkt ausführen, ganz ohne KI-Modell.

"Nächstes Lied", "Pause", "Lauter" … brauchen kein Sprachmodell. Bisher ging aber
jeder Satz erst an Gemini – war dort das Tageslimit aufgebraucht, passierte gar
nichts. Jetzt erkennt ASTRA solche kurzen Befehle selbst und führt das passende
Werkzeug sofort aus: schneller, ohne Kosten und auch ohne Internet zu Gemini.

Erkannt wird nur, wenn der GANZE Satz ein solcher Befehl ist (z. B. "Spiel nächstes
Lied"). Längere oder unklare Sätze gehen wie bisher an das Modell.

Abschalten in config.yaml:   quick_commands: false
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from .config import Config
from .log import audit
from .tools import ToolRegistry
from .tools.wled import COLORS
from .translate import Outcome, Translator
from .whatsapp import WhatsApp

# Füllwörter am Anfang/Ende, die am Befehl nichts ändern
_LEAD = (r"(?:(?:hey|hei|hej|hi|he|hallo|ok|okay)[\s,]+)?(?:(?:astra|astrah|aster|astro|estra|austra)[\s,]*)?"
         r"(?:(?:bitte|mal|kannst du|könntest du|kannst du bitte|mach|mache)\s+)*")
_TAIL = r"(?:\s+(?:bitte|mal|danke))*(?:\s+(?:bei|in|auf|über)\s+spotify)?(?:\s+bitte)?"

_SONG = r"(?:lied|song|titel|track|stück)"

# (Muster, Werkzeug, Argumente) – Reihenfolge ist wichtig: Spezielles zuerst
_COMMANDS: list[tuple[str, str, dict[str, Any]]] = [
    # nächstes Lied
    (rf"(?:spiel(?:e)?\s+)?(?:das\s+)?(?:nächste[sn]?|nächstes)\s+{_SONG}(?:\s+(?:ab|spielen|abspielen))?", "music_skip",
     {"direction": "next"}),
    (rf"(?:(?:den|das|dieses?n?)\s+{_SONG}\s+)?überspring(?:e|en)?(?:\s+(?:den|das|dieses?n?)\s+{_SONG})?",
     "music_skip", {"direction": "next"}),
    (rf"(?:skip(?:pen)?|weiter\s+zum\s+nächsten\s+{_SONG}|{_SONG}\s+weiter|nächster|nächstes)", "music_skip",
     {"direction": "next"}),
    # vorheriges Lied
    (rf"(?:spiel(?:e)?\s+)?(?:das\s+)?(?:vorherige[sn]?|letzte[sn]?|vorige[sn]?)\s+{_SONG}(?:\s+(?:nochmal|noch\s+mal))?",
     "music_skip", {"direction": "previous"}),
    (rf"(?:ein\s+)?{_SONG}\s+zurück|zurück\s+zum\s+(?:vorherigen|letzten)\s+{_SONG}", "music_skip",
     {"direction": "previous"}),
    # Pause
    (r"(?:pause|pausier(?:e|en)?(?:\s+(?:die\s+)?(?:musik|spotify|wiedergabe))?|"
     r"(?:die\s+)?(?:musik|spotify|wiedergabe)\s+(?:pausieren|anhalten|stoppen|aus)|"
     r"(?:stopp?(?:e)?|halt(?:e)?)\s+(?:die\s+)?(?:musik|wiedergabe|spotify)(?:\s+an)?|"
     r"(?:mach|mache)\s+(?:die\s+)?musik\s+aus|musik\s+stopp?)", "music_pause", {}),
    # Weiterspielen (ohne Suche)
    (r"(?:spiel(?:e)?\s+weiter|weiter\s*spielen|weiterspielen|(?:musik|wiedergabe)\s+fortsetzen|fortsetzen|"
     r"(?:mach|mache)\s+(?:die\s+)?musik\s+(?:wieder\s+)?an|(?:die\s+)?musik\s+(?:wieder\s+)?an|play|"
     r"spiel(?:e)?\s+(?:die\s+)?musik(?:\s+weiter)?)", "music_play", {}),
    # Was läuft?
    (rf"(?:was\s+(?:läuft|spielt)(?:\s+(?:da|gerade|grad|jetzt|hier))*|"
     rf"(?:welches|was\s+für\s+ein)\s+{_SONG}\s+(?:ist\s+das|läuft(?:\s+(?:da|gerade|grad|jetzt))*)|"
     rf"wie\s+heißt\s+(?:das|dieses?)\s+{_SONG})", "music_now_playing", {}),
]

_VOLUME_SET = re.compile(
    r"(?:(?:stell(?:e)?|setz(?:e)?|mach(?:e)?)\s+)?(?:die\s+)?(?:lautstärke|musik)\s+(?:auf\s+)?(\d{1,3})\s*(?:%|prozent)?"
    r"(?:\s+(?:stellen|setzen))?|lautstärke\s+(\d{1,3})\s*(?:%|prozent)?", re.IGNORECASE)
_VOLUME_STEP = re.compile(
    r"(?:(?:mach(?:e)?|stell(?:e)?|dreh(?:e)?)\s+)?(?:die\s+)?(?:musik\s+|es\s+|spotify\s+)?(?:(?:etwas|ein\s+bisschen|"
    r"bisschen|viel|deutlich|noch)\s+)*(lauter|leiser)(?:\s+(?:machen|stellen|drehen))?|(?:dreh(?:e)?\s+)?(?:die\s+)?"
    r"musik\s+(auf|runter|herunter)", re.IGNORECASE)

# "Spiel Lo-Fi Beats auf Spotify" – nur mit ausdrücklichem "Spotify", sonst entscheidet das Modell
_PLAY_SPOTIFY = re.compile(rf"^{_LEAD}spiel(?:e)?\s+(.{{2,60}}?)\s+(?:auf|bei|über|mit|in|von)\s+spotify(?:\s+ab)?"
                           r"(?:\s+bitte)?$", re.IGNORECASE)

_COMPILED = [(re.compile(rf"^{_LEAD}(?:{pat}){_TAIL}$", re.IGNORECASE), tool, args) for pat, tool, args in _COMMANDS]


# Lichtleiste (WLED): "Licht an", "Mach das Licht blau", "Dimm die Lichtleiste auf 30 Prozent".
# Effekte und Stimmungen ("Licht wie am Meer") entscheidet das Modell.
_LIGHT = (r"(?:(?:schalte?|mache?|stelle?|drehe?|dimme?|setze?)\s+)?(?:(?:das|die|den|mein|meine|meinen)\s+)?"
          r"(?:licht(?:er)?|(?:licht|leds?)[\s-]?(?:leiste|streifen|band|strip)|leds?|wled)")
_LIGHT_COLOR = "|".join(sorted(COLORS, key=len, reverse=True))
_LIGHT_CMD = re.compile(
    rf"^{_LEAD}{_LIGHT}(?:\s+(?:"
    r"(?P<on>an|ein)(?:schalten|machen)?|(?P<off>aus)(?:schalten|machen)?|"
    r"auf\s+(?P<level>\d{1,3})\s*(?:%|prozent)?|(?P<level2>\d{1,3})\s*(?:%|prozent)|"
    r"(?:(?:etwas|ein\s+bisschen|bisschen|noch)\s+)*(?P<strong>viel\s+|deutlich\s+)?(?P<step>heller|dunkler)|"
    rf"(?:auf\s+|in\s+)?(?P<color>{_LIGHT_COLOR})"
    r")(?:\s+(?:machen|stellen|dimmen|schalten))?)(?:\s+(?:bitte|mal|danke))*$", re.IGNORECASE)


def _match_light(cleaned: str) -> tuple[str, dict[str, Any]] | None:
    m = _LIGHT_CMD.match(cleaned)
    if not m:
        return None
    if m["on"] or m["off"]:
        return "wled_control", {"on": bool(m["on"])}
    if m["color"]:
        return "wled_control", {"color": m["color"]}
    if m["step"]:
        step = 40 if m["strong"] else 20
        return "wled_control", {"brightness_change": step if m["step"] == "heller" else -step}
    level = int(m["level"] or m["level2"])
    return ("wled_control", {"brightness": level}) if level <= 100 else None


def _clean(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"[.!?…]+$", "", text).strip()
    return re.sub(r"\s+", " ", text)


def match(text: str) -> tuple[str, dict[str, Any]] | None:
    """Erkennt einen Schnellbefehl. Rückgabe: (Werkzeug, Argumente) oder None."""
    cleaned = _clean(text)
    if not cleaned or len(cleaned) > 80:
        return None
    for pattern, tool, args in _COMPILED:
        if pattern.match(cleaned):
            return tool, dict(args)
    light = _match_light(cleaned)
    if light:
        return light
    m = _PLAY_SPOTIFY.match(cleaned)
    if m and not re.fullmatch(r"(?:die\s+)?musik|weiter", m.group(1)):
        return "music_play", {"query": m.group(1).strip(" „“\"'")}
    m = re.match(rf"^{_LEAD}(?:{_VOLUME_SET.pattern}){_TAIL}$", cleaned, re.IGNORECASE)
    if m:
        level = int(m.group(1) or m.group(2))
        if 0 <= level <= 100:
            return "music_volume", {"level": level}
        return None
    m = re.match(rf"^{_LEAD}(?:{_VOLUME_STEP.pattern}){_TAIL}$", cleaned, re.IGNORECASE)
    if m:
        word = m.group(1) or m.group(2)
        strong = bool(re.search(r"\b(viel|deutlich)\b", cleaned))
        step = 25 if strong else 15
        up = word in ("lauter", "auf")
        return "music_volume", {"change": step if up else -step}
    return None


def _reply(tool: str, output: str) -> str:
    """Macht aus dem Werkzeug-Ergebnis einen kurzen Satz."""
    try:
        data = json.loads(output)
    except (json.JSONDecodeError, TypeError):
        return output
    if isinstance(data, dict):
        if "fehler" in data:
            return str(data["fehler"])
        if tool == "music_now_playing":
            if not data.get("titel"):
                return str(data.get("info") or "Gerade läuft nichts.")
            text = f"Gerade läuft „{data['titel']}“"
            if data.get("kuenstler"):
                text += f" von {data['kuenstler']}"
            return text + ("." if data.get("laeuft") else " (pausiert).")
    return str(data)


class QuickBrain:
    """Hülle um ein Gehirn: Schnellbefehle selbst erledigen, alles andere weiterreichen."""

    def __init__(self, brain: Any, registry: ToolRegistry, config: Config) -> None:
        self._brain = brain
        self._registry = registry
        self._config = config
        self._whatsapp = WhatsApp(config)
        self.translator = Translator(config)

    @property
    def inner(self) -> Any:
        return self._brain

    def __getattr__(self, name: str) -> Any:
        return getattr(self._brain, name)

    def is_private(self, text: str) -> bool:
        """True = bleibt auf diesem Rechner: nicht ans Modell, nicht ins Log (WhatsApp)."""
        return self._whatsapp.handles(text)

    def reset(self) -> None:
        self._whatsapp.reset()
        self.translator.reset()
        self._brain.reset()

    def cancel(self) -> None:
        self.translator.cancel()
        if hasattr(self._brain, "cancel"):
            self._brain.cancel()

    def wants_translation(self, text: str) -> bool:
        """True = Übersetzer-Befehl oder ein Satz für den laufenden Dolmetscher."""
        return not self.is_private(text) and self.translator.wants(text)

    def translate(self, text: str, on_status: Callable[[str], None] | None = None) -> Outcome | None:
        """Übersetzer/Dolmetscher (astra/translate.py). None = kein Fall dafür. Oberflächen rufen
        das vor ``ask`` auf, um die Übersetzung mit passender Stimme vorzulesen."""
        if not self.wants_translation(text):
            return None
        if on_status:
            on_status("übersetzt")
        outcome = self.translator.handle(text)
        # Einzelne Übersetzungen ins Gespräch übernehmen („und jetzt höflicher“) – die Sätze
        # eines laufenden Dolmetschers nicht, sie würden den Verlauf nur füllen
        if (outcome and outcome.kind == "translation" and not outcome.active
                and hasattr(self._brain, "note_exchange")):
            self._brain.note_exchange(text, outcome.text)
        return outcome

    def try_quick(
        self,
        text: str,
        on_status: Callable[[str], None] | None = None,
        confirm: Callable[[str, dict], bool] | None = None,
    ) -> str | None:
        """Führt einen Schnellbefehl aus. None = kein Schnellbefehl (oder nicht verfügbar)."""
        if not self._config.data.get("quick_commands", True):
            return None
        found = match(text)
        if not found:
            return None
        tool_name, data = found
        tool = self._registry.get(tool_name)
        if tool is None:
            return None  # z. B. Spotify nicht eingerichtet -> das Modell soll antworten
        needs_confirm = self._registry.needs_confirm(tool_name)
        if needs_confirm and not (confirm and confirm(tool_name, self._registry.preview(tool_name, data))):
            audit(tool_name, data, "abgelehnt", confirmed=False, needs_confirm=True)
            return "Okay, dann nicht."
        if on_status:
            on_status(tool.status if tool.status else f"nutzt {tool_name}")
        output, is_error = self._registry.execute(tool_name, data)
        audit(tool_name, data, "fehler" if is_error else "ok", confirmed=True if needs_confirm else None,
              needs_confirm=needs_confirm, detail=output if is_error else "")
        return _reply(tool_name, output)

    def ask(
        self,
        text: str,
        on_text: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        confirm: Callable[[str, dict], bool] | None = None,
    ) -> str:
        if self.is_private(text):   # zuerst und unabhängig von quick_commands
            if on_status:
                on_status("bereitet WhatsApp vor")
            reply: str | None = self._whatsapp.handle(text)
        elif (outcome := self.translate(text, on_status)) is not None:
            reply = outcome.text or "(abgebrochen)"
        else:
            reply = self.try_quick(text, on_status, confirm)
        if reply is None:
            return self._brain.ask(text, on_text, on_status, confirm)
        if on_text:
            on_text(reply)
        return reply
