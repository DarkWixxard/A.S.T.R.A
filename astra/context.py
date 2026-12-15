"""Kontextmanagement: lange Gespräche bleiben bezahlbar und das Modell behält den Überblick.

Wird der Verlauf größer als ``context.max_chars``, fasst ASTRA die ältesten Runden zu
einer kurzen Zusammenfassung zusammen. Die letzten ``context.keep_turns`` Runden bleiben
wörtlich erhalten. Geschnitten wird nur vor einer Benutzernachricht – ein Werkzeug-
Aufruf und sein Ergebnis werden also nie auseinandergerissen.

Gemessen wird in Zeichen (grob 4 Zeichen pro Token). Das braucht keine zusätzliche
Anfrage an das Modell und reicht als Schwellwert völlig aus.
"""

from __future__ import annotations

import json
from typing import Any

SUMMARY_PROMPT = """Du pflegst das Kurzzeitgedächtnis eines persönlichen Assistenten.
Fasse den bisherigen Gesprächsverlauf auf Deutsch knapp zusammen (höchstens 250 Wörter,
Stichpunkte erlaubt). Behalte unbedingt: Fakten über den Benutzer, Namen, Zahlen, Termine,
getroffene Entscheidungen, Ergebnisse von Werkzeugen, offene Aufgaben und Wünsche.
Lass Höflichkeiten und Wiederholungen weg. Antworte nur mit der Zusammenfassung.

Bisherige Zusammenfassung:
{previous}

Neue, ältere Gesprächsrunden, die zusammengefasst werden sollen:
{transcript}
"""

MAX_PART_CHARS = 1500


def _part_text(part: Any) -> str:
    """Ein Teil einer Nachricht als lesbarer Text (für Längenmessung und Zusammenfassung)."""
    if getattr(part, "thought", None):
        return ""
    if getattr(part, "text", None):
        return part.text
    call = getattr(part, "function_call", None)
    if call is not None:
        return f"[Werkzeug {call.name}({json.dumps(dict(call.args or {}), ensure_ascii=False, default=str)})]"
    resp = getattr(part, "function_response", None)
    if resp is not None:
        return f"[Ergebnis {resp.name}: {json.dumps(resp.response, ensure_ascii=False, default=str)}]"
    return ""


def is_user_turn(content: Any) -> bool:
    """Echte Benutzernachricht (nicht nur ein Werkzeug-Ergebnis)?"""
    if content.role != "user":
        return False
    parts = content.parts or []
    return any(getattr(p, "text", None) for p in parts) and not any(
        getattr(p, "function_response", None) is not None for p in parts)


def estimate_chars(messages: list[Any]) -> int:
    return sum(len(_part_text(p)) for c in messages for p in (c.parts or []))


def find_cut(messages: list[Any], keep_turns: int) -> int:
    """Index, ab dem die letzten keep_turns Runden beginnen (0 = nichts abschneidbar)."""
    starts = [i for i, c in enumerate(messages) if is_user_turn(c)]
    if len(starts) <= keep_turns:
        return 0
    return starts[-keep_turns] if keep_turns > 0 else len(messages)


def transcript(messages: list[Any]) -> str:
    lines = []
    for content in messages:
        who = "Benutzer" if content.role == "user" else "Assistent"
        for part in content.parts or []:
            text = _part_text(part).strip()
            if not text:
                continue
            if len(text) > MAX_PART_CHARS:
                text = text[:MAX_PART_CHARS] + " …"
            if text.startswith("[Ergebnis"):
                who_here = "Werkzeug"
            else:
                who_here = who
            lines.append(f"{who_here}: {text}")
    return "\n".join(lines)


def summary_prompt(previous: str, messages: list[Any]) -> str:
    return SUMMARY_PROMPT.format(previous=previous.strip() or "(keine)", transcript=transcript(messages))


def summary_section(summary: str) -> str:
    """Abschnitt für den System-Prompt."""
    if not summary.strip():
        return ""
    return ("\n## Bisheriger Gesprächsverlauf (Zusammenfassung älterer Runden)\n"
            + summary.strip() + "\n")


def visible_history(messages: list[Any]) -> list[dict[str, str]]:
    """Nur die sichtbaren Texte (für das HUD nach einem Neustart)."""
    items: list[dict[str, str]] = []
    for content in messages:
        if content.role == "user" and not is_user_turn(content):
            continue
        text = "".join(p.text for p in (content.parts or [])
                       if getattr(p, "text", None) and not getattr(p, "thought", None)).strip()
        if text:
            items.append({"role": "user" if content.role == "user" else "astra", "text": text})
    return items
