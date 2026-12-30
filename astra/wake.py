"""Aktivierungswort ("hey astra"): ein gemeinsames Muster für Sprachmodus und HUD.

Die Spracherkennung verhört sich gern ("hey aster", "hei astra"). Statt fester
Ersatzwörter im Code werden die Varianten aus der Konfiguration abgeleitet:

    voice:
      wake_word: "astra"   (oder "hey astra")
      wake_word_variants: ["aster", "astro", "estra", "austra"]

Das letzte Wort ist der Name, alles davor der Anruf ("hey"). Die Varianten gelten
nur für den Namen – "aster" allein löst also nichts aus, "hey aster" schon.
Das Muster wird auch an das HUD geschickt und dort als JavaScript-RegExp genutzt;
es verwendet deshalb nur Bausteine, die beide Sprachen gleich verstehen.
"""

from __future__ import annotations

import re

DEFAULT_WAKE_WORD = "astra"
DEFAULT_VARIANTS = ["aster", "astro", "estra", "austra"]

# Typische Verhörer für den Anruf vor dem Namen
GREETING_VARIANTS = {
    "hey": ["hey", "hei", "hay", "hej", "he", "hi"],
}


def _alternatives(words: list[str]) -> str:
    unique = sorted({w.lower() for w in words if w}, key=lambda w: (-len(w), w))
    return "(?:" + "|".join(re.escape(w) for w in unique) + ")"


def wake_pattern(wake_word: str = DEFAULT_WAKE_WORD, variants: list[str] | None = None) -> str:
    """Regex-Quelltext (ohne Flags), der das Aktivierungswort samt Verhörern findet."""
    words = (wake_word or DEFAULT_WAKE_WORD).lower().split()
    *prefix, name = words
    names = [name, name + "h", *(DEFAULT_VARIANTS if variants is None else variants)]
    parts = [_alternatives(GREETING_VARIANTS.get(p, [p])) for p in prefix]
    parts.append(_alternatives(names))
    return r"\b" + r"[\s,]+".join(parts) + r"\b[,.!?]?"


def pattern_from_config(voice_cfg: dict) -> str:
    return wake_pattern(
        str(voice_cfg.get("wake_word", DEFAULT_WAKE_WORD)),
        voice_cfg.get("wake_word_variants"),
    )


def strip_wake_word(text: str, pattern: str) -> str | None:
    """Gibt den Befehl ohne Aktivierungswort zurück, oder None wenn es fehlt."""
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return None
    return (text[: match.start()] + text[match.end():]).strip(" ,.!?")
