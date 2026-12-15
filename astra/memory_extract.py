"""Neue Fakten aus einem Gespräch ins Gedächtnis übernehmen (am Ende einer Sitzung).

Läuft, wenn ein Gespräch endet („Neues Gespräch“, /neu) oder wenn ältere Runden
zusammengefasst werden. Das Modell bekommt die Runden und die schon bekannten,
ähnlichen Fakten und liefert nur dauerhafte, neue Informationen über den Benutzer –
widerspricht etwas einem alten Eintrag, wird der alte ersetzt statt ergänzt.
Abschaltbar mit ``memory.auto_extract: false``.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any, Callable

log = logging.getLogger("astra.memory")

MAX_NEW_FACTS = 8

EXTRACT_PROMPT = """Du pflegst das Langzeitgedächtnis eines persönlichen Assistenten.
Lies das Gespräch und finde DAUERHAFTE Informationen über den Benutzer, die später nützlich
sind: Namen, Beziehungen, Vorlieben, Abneigungen, Geburtstage, Wohnort, Beruf, laufende
Projekte, Gewohnheiten. KEINE einmaligen Fragen, Wetter, Uhrzeiten, Rechenergebnisse oder
Inhalte von Webseiten. Nur was der Benutzer selbst über sich gesagt hat.

Schon gespeichert (nicht noch einmal aufnehmen; bei Widerspruch die ID als "ersetzt" angeben):
{known}

Gespräch:
{transcript}

Antworte NUR mit JSON, einer Liste (leer, wenn nichts Neues):
[{{"fakt": "vollständiger Satz", "kategorie": "person|vorliebe|termin|projekt|allgemein", "ersetzt": null}}]
"""


def parse_list(text: str) -> list[Any]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("["), text.rfind("]")
        if start == -1 or end <= start:
            return []
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            return []
    return data if isinstance(data, list) else []


def extract_facts(complete: Callable[[str], str], memory: Any, transcript: str) -> list[dict]:
    """Fragt das Modell nach neuen Fakten und speichert sie. Gibt die Ergebnisse zurück."""
    if not transcript.strip():
        return []
    everything = memory.search()
    # Bei wenigen Fakten alle zeigen (Widersprüche haben oft keine gemeinsamen Wörter)
    related = everything if len(everything) <= 60 else memory.relevant(transcript[-2000:], k=20)
    known = "\n".join(f"- #{f['id']}: {f['fact']}" for f in related) or "(nichts Passendes)"
    answer = complete(EXTRACT_PROMPT.format(known=known, transcript=transcript[-12000:]))
    saved = []
    for item in parse_list(answer)[:MAX_NEW_FACTS]:
        if not isinstance(item, dict) or not str(item.get("fakt", "")).strip():
            continue
        replaces = item.get("ersetzt")
        replaces = int(replaces) if isinstance(replaces, (int, float)) or str(replaces).isdigit() else None
        result = memory.remember(str(item["fakt"]), str(item.get("kategorie") or "allgemein"), replaces)
        saved.append(result)
    if saved:
        log.info("%d Fakten aus dem Gespräch übernommen", len(saved))
    return saved


def extract_in_background(complete: Callable[[str], str], memory: Any, transcript: str) -> threading.Thread:
    def run() -> None:
        try:
            extract_facts(complete, memory, transcript)
        except Exception:
            log.exception("Fakten konnten nicht übernommen werden")

    thread = threading.Thread(target=run, name="astra-memory-extract", daemon=True)
    thread.start()
    return thread
