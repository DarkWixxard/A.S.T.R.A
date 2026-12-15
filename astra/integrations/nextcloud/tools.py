"""Werkzeuge für das Modell: Nextcloud lesen."""

from __future__ import annotations

import functools
from typing import Any, Callable

from ...tools.registry import ToolRegistry
from .dav import NextcloudError
from .service import NextcloudService


def _safe(func: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except NextcloudError as exc:
            return {"fehler": str(exc)}
    return wrapper


def register_nextcloud_tools(registry: ToolRegistry, service: NextcloudService) -> None:
    @registry.tool(
        "list_events",
        "Termine aus dem Nextcloud-Kalender (inkl. Serien und Feiertagen) für einen Zeitraum. "
        "Für 'heute' days=1, 'morgen' offset_days=1 und days=1, 'diese Woche' days=7.",
        properties={
            "days": {"type": "integer", "description": "Anzahl Tage ab Start (1–62, Standard 7)"},
            "offset_days": {"type": "integer", "description": "Start in Tagen ab heute (0 = heute)"},
        },
        status="schaut in den Kalender",
    )
    @_safe
    def list_events(days: int = 7, offset_days: int = 0) -> dict:
        return service.events(days, offset_days)

    @registry.tool("next_event", "Der nächste anstehende Termin aus dem Nextcloud-Kalender.",
                   status="schaut in den Kalender")
    @_safe
    def next_event() -> dict:
        return service.next_event()

    @registry.tool(
        "list_tasks",
        "Aufgaben (To-dos) aus Nextcloud mit Fälligkeit, offene zuerst.",
        properties={"include_done": {"type": "boolean", "description": "Auch erledigte zeigen"}},
        status="liest Aufgaben",
    )
    @_safe
    def list_tasks(include_done: bool = False) -> dict:
        return service.tasks(include_done)

    @registry.tool("list_notes", "Listet die Notizen aus der Nextcloud-Notes-App (Titel, Kategorie, ID).",
                   status="liest Notizen")
    @_safe
    def list_notes() -> dict:
        return service.notes()

    @registry.tool(
        "read_note",
        "Liest eine Nextcloud-Notiz anhand ihrer ID (vorher list_notes benutzen).",
        properties={"note_id": {"type": "integer", "description": "ID der Notiz"}},
        required=["note_id"],
        status="liest eine Notiz",
        taints=True,
    )
    @_safe
    def read_note(note_id: int) -> dict:
        return service.note(note_id)

    @registry.tool(
        "list_deck_cards",
        "Karten aus Nextcloud Deck (Kanban), optional gefiltert nach Board und Stapel.",
        properties={
            "board": {"type": "string", "description": "Teil des Board-Namens (leer = alle)"},
            "stack": {"type": "string", "description": "Teil des Stapel-Namens, z. B. 'In Arbeit'"},
        },
        status="liest Deck",
    )
    @_safe
    def list_deck_cards(board: str = "", stack: str = "") -> dict:
        return service.deck(board, stack)

    @registry.tool(
        "nc_list_files",
        "Listet Dateien und Ordner in der Nextcloud (nur freigegebene Ordner).",
        properties={"folder": {"type": "string", "description": "Ordnerpfad, z. B. '/Dokumente'"}},
        status="schaut in die Nextcloud",
    )
    @_safe
    def nc_list_files(folder: str = "/") -> dict:
        return service.files(folder)

    @registry.tool(
        "nc_read_file",
        "Liest eine Textdatei (txt, md, csv, …) aus der Nextcloud.",
        properties={"path": {"type": "string", "description": "Pfad, z. B. '/Dokumente/liste.md'"}},
        required=["path"],
        status="liest eine Datei",
        taints=True,
    )
    @_safe
    def nc_read_file(path: str) -> dict:
        return service.read_file(path)
