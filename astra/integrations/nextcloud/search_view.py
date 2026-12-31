"""Zeigt die Treffer der Nextcloud-Suche im Recherche-Dashboard des HUD (ohne KI-Modell)."""

from __future__ import annotations

from email.utils import parsedate_to_datetime
from typing import Any

MAX_CARDS = 80        # darüber hinaus stehen die Treffer gesammelt in einer letzten Karte


def _size(kb: float) -> str:
    return f"{kb / 1024:.1f} MB".replace(".", ",") if kb >= 1024 else f"{max(kb, 0):.0f} KB"


def _date(value: str) -> str:
    try:
        return parsedate_to_datetime(value).strftime("%d.%m.%Y")
    except (TypeError, ValueError):
        return ""


def _file_card(f: dict[str, Any]) -> dict[str, Any]:
    suffix = f["name"].rsplit(".", 1)[-1] if "." in f["name"].strip(".") else "Datei"
    details = [] if f["ordner"] else [_size(f["groesse_kb"])]
    if _date(f["geaendert"]):
        details.append(f"geändert am {_date(f['geaendert'])}")
    return {"art": "text", "label": "Ordner" if f["ordner"] else suffix, "titel": f["name"],
            "text": "\n".join(filter(None, [f["pfad"], " · ".join(details)])), "url": f["url"]}


def _note_card(n: dict[str, Any]) -> dict[str, Any]:
    return {"art": "text", "label": "Notiz", "titel": n["titel"] or "Ohne Titel", "url": n["url"],
            "text": "\n".join(filter(None, [n["kategorie"], n["inhalt"][:600]])), "volltext": n["inhalt"]}


def show_search(research: Any, query: str, result: dict[str, Any]) -> None:
    """Öffnet das Dashboard mit einer Karte pro Treffer. Vorgelesen wird nichts –
    die Antwort spricht das Modell."""
    files, notes = result["dateien"], result["notizen"]
    job = research.open_view(query, titel=f"NEXTCLOUD: {query}", art="nextcloud")
    hints = "\n".join(result["hinweise"])
    counts = {"Dateien": sum(not f["ordner"] for f in files), "Ordner": sum(f["ordner"] for f in files),
              "Notizen": len(notes)}
    total = sum(counts.values())
    research.view_block(job, {"art": "zahl", "label": "Nextcloud", "wert": str(total),
                              "titel": "Treffer in deiner Nextcloud" if total else "Keine Treffer",
                              "text": "\n".join(filter(None, [
                                  ", ".join(f"{n}× {k}" for k, n in counts.items() if n)
                                  or f"Zu „{query}“ habe ich nichts gefunden.", hints]))})
    cards = [_note_card(n) for n in notes] + [_file_card(f) for f in files]
    for card in cards[:MAX_CARDS]:
        url = card.pop("url")
        links = [{"titel": "In Nextcloud öffnen", "url": url}] if url else []
        research.view_block(job, card, links)
    rest = cards[MAX_CARDS:]
    if rest:
        research.view_block(job, {"art": "text", "label": "Weitere", "titel": f"{len(rest)} weitere Treffer",
                                  "text": "\n".join(c["text"].split("\n", 1)[0] if c["label"] != "Notiz"
                                                    else f"Notiz: {c['titel']}" for c in rest)})
    research.view_done(job)
