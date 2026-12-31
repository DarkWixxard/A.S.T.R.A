"""Werkzeuge für das Modell: Nextcloud lesen."""

from __future__ import annotations

import functools
import logging
from typing import Any, Callable

from ...tools.registry import ToolRegistry
from .dav import NextcloudError
from .search_view import show_search
from .service import NextcloudService
from .write import NextcloudWriter

log = logging.getLogger("astra.nextcloud")

MAX_FOR_MODEL = 40    # so viele Treffer bekommt das Modell; im HUD stehen alle


def _safe(func: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except NextcloudError as exc:
            return {"fehler": str(exc)}
    return wrapper


def register_nextcloud_tools(registry: ToolRegistry, service: NextcloudService,
                             research: Any | None = None) -> None:
    """research: ResearchManager des Web-HUD – dann öffnet die Suche dort das Dashboard."""
    @registry.tool(
        "nc_search",
        "Durchsucht die ganze Nextcloud nach einem Begriff: Namen von Dateien und Ordnern (auch PDFs und "
        "Bilder) sowie Notizen. Für 'Such mir alles über X in meiner Nextcloud'. Alle Treffer "
        "erscheinen im Dashboard des HUD, wenn eines offen ist.",
        properties={"query": {"type": "string", "description": "Nur der Suchbegriff, zusammengesetzte "
                              "Begriffe getrennt geschrieben, z. B. 'Cheat Sheet'"}},
        required=["query"],
        status="durchsucht die Nextcloud",
    )
    @_safe
    def nc_search(query: str) -> dict:
        query = query.strip()
        result = service.search(query)
        shown = False
        if research is not None:
            try:
                show_search(research, query, result)
                shown = True
            except Exception:  # noqa: BLE001 – die Antwort soll trotzdem kommen
                log.exception("Suchtreffer konnten nicht im Dashboard gezeigt werden")
        files, notes = result["dateien"], result["notizen"]
        hints = list(result["hinweise"])
        if shown:
            hints.append("Alle Treffer stehen schon im Dashboard – nur kurz zusammenfassen, nicht aufzählen.")
        if len(files) > MAX_FOR_MODEL or len(notes) > MAX_FOR_MODEL:
            hints.append(f"Hier stehen höchstens {MAX_FOR_MODEL} Dateien und {MAX_FOR_MODEL} Notizen.")
        return {"anzahl": len(files) + len(notes),
                "dateien": [f["pfad"] + ("/" if f["ordner"] else "") for f in files[:MAX_FOR_MODEL]],
                "notizen": [{"id": n["id"], "titel": n["titel"]} for n in notes[:MAX_FOR_MODEL]],
                "hinweise": hints}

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


def register_nextcloud_write_tools(registry: ToolRegistry, writer: NextcloudWriter) -> None:
    """Schreibende Werkzeuge – alle nur nach Bestätigung (mit Vorschau)."""
    when = {"type": "string", "description": "Ortszeit 'JJJJ-MM-TTTHH:MM'; nur Datum 'JJJJ-MM-TT' = ganztägig"}

    @registry.tool(
        "add_event",
        "Trägt einen Termin in den Nextcloud-Kalender ein (nach Bestätigung). Relative Angaben wie "
        "'morgen 15 Uhr' vorher selbst in ein Datum umrechnen. Verschickt keine Einladungen.",
        properties={
            "title": {"type": "string", "description": "Titel"},
            "start": when,
            "end": {**when, "description": "Ende (optional, sonst duration_minutes)"},
            "duration_minutes": {"type": "integer", "description": "Dauer, Standard 60"},
            "location": {"type": "string", "description": "Ort (optional)"},
            "description": {"type": "string", "description": "Beschreibung (optional)"},
            "calendar": {"type": "string", "description": "Kalendername (leer = Standard)"},
        },
        required=["title", "start"], confirm=True, status="trägt Termin ein", preview=writer.preview_add_event,
    )
    @_safe
    def add_event(title: str, start: str, end: str = "", duration_minutes: int = 60, location: str = "",
                  description: str = "", calendar: str = "") -> dict:
        return writer.add_event(title, start, end, duration_minutes, location, description, calendar)

    @registry.tool(
        "update_event",
        "Ändert einen Termin (ID aus list_events). Nur angegebene Felder ändern sich; bei Serien gilt "
        "die Änderung für alle Termine.",
        properties={"id": {"type": "string", "description": "ID aus list_events"}, "title": {"type": "string"},
                    "start": when, "end": when, "location": {"type": "string"}, "description": {"type": "string"}},
        required=["id"], confirm=True, status="ändert Termin", preview=writer.preview_update_event,
    )
    @_safe
    def update_event(id: str, title: str = "", start: str = "", end: str = "", location: str = "",
                     description: str = "") -> dict:
        return writer.update_event(id, title, start, end, location, description)

    @registry.tool("delete_event", "Löscht einen Termin (ID aus list_events).",
                   properties={"id": {"type": "string"}}, required=["id"], confirm=True,
                   status="löscht Termin", preview=writer.preview_delete_event)
    @_safe
    def delete_event(id: str) -> dict:
        return writer.delete_event(id)

    @registry.tool(
        "add_task", "Legt eine Aufgabe (To-do) in Nextcloud an.",
        properties={"title": {"type": "string"}, "due": {**when, "description": "Fälligkeit (optional)"},
                    "list": {"type": "string", "description": "Aufgabenliste (leer = Standard)"},
                    "priority": {"type": "integer", "description": "1 (hoch) bis 9 (niedrig), optional"}},
        required=["title"], confirm=True, status="legt Aufgabe an", preview=writer.preview_add_task,
    )
    @_safe
    def add_task(title: str, due: str = "", list: str = "", priority: int = 0) -> dict:
        return writer.add_task(title, due, list, priority)

    @registry.tool("complete_task", "Hakt eine Aufgabe ab (ID aus list_tasks).",
                   properties={"id": {"type": "string"}}, required=["id"], confirm=True,
                   status="hakt Aufgabe ab", preview=writer.preview_task)
    @_safe
    def complete_task(id: str) -> dict:
        return writer.complete_task(id)

    @registry.tool("delete_task", "Löscht eine Aufgabe (ID aus list_tasks).",
                   properties={"id": {"type": "string"}}, required=["id"], confirm=True,
                   status="löscht Aufgabe", preview=writer.preview_task)
    @_safe
    def delete_task(id: str) -> dict:
        return writer.delete_task(id)

    @registry.tool(
        "create_note", "Legt eine Notiz in der Nextcloud-Notes-App an.",
        properties={"title": {"type": "string"}, "content": {"type": "string"},
                    "category": {"type": "string", "description": "Kategorie/Ordner (optional)"}},
        required=["title", "content"], confirm=True, status="legt Notiz an",
    )
    @_safe
    def create_note(title: str, content: str, category: str = "") -> dict:
        return writer.create_note(title, content, category)

    @registry.tool(
        "update_note", "Ändert eine Notiz (ID aus list_notes): Inhalt ersetzen oder mit append=true anhängen.",
        properties={"note_id": {"type": "integer"}, "content": {"type": "string"}, "title": {"type": "string"},
                    "append": {"type": "boolean", "description": "Text anhängen statt ersetzen"}},
        required=["note_id"], confirm=True, status="ändert Notiz", preview=writer.preview_update_note,
    )
    @_safe
    def update_note(note_id: int, content: str = "", title: str = "", append: bool = False) -> dict:
        return writer.update_note(note_id, content, title, append)

    @registry.tool("delete_note", "Löscht eine Notiz (ID aus list_notes).",
                   properties={"note_id": {"type": "integer"}}, required=["note_id"], confirm=True,
                   status="löscht Notiz", preview=writer.preview_note)
    @_safe
    def delete_note(note_id: int) -> dict:
        return writer.delete_note(note_id)

    @registry.tool(
        "create_deck_card", "Legt eine Karte in Nextcloud Deck an.",
        properties={"board": {"type": "string"}, "stack": {"type": "string", "description": "Stapel, z. B. 'Offen'"},
                    "title": {"type": "string"}, "description": {"type": "string"},
                    "due": {**when, "description": "Fälligkeit (optional)"}},
        required=["board", "stack", "title"], confirm=True, status="legt Karte an",
    )
    @_safe
    def create_deck_card(board: str, stack: str, title: str, description: str = "", due: str = "") -> dict:
        return writer.create_deck_card(board, stack, title, description, due)

    @registry.tool(
        "move_deck_card", "Verschiebt eine Deck-Karte (ID aus list_deck_cards) in einen anderen Stapel.",
        properties={"card_id": {"type": "integer"}, "to_stack": {"type": "string"},
                    "board": {"type": "string", "description": "Board (optional, beschleunigt die Suche)"}},
        required=["card_id", "to_stack"], confirm=True, status="verschiebt Karte", preview=writer.preview_move_card,
    )
    @_safe
    def move_deck_card(card_id: int, to_stack: str, board: str = "") -> dict:
        return writer.move_deck_card(card_id, to_stack, board)

    @registry.tool(
        "nc_upload_file", "Speichert eine Textdatei in einem freigegebenen Nextcloud-Ordner.",
        properties={"path": {"type": "string", "description": "z. B. '/ASTRA/liste.md'"},
                    "content": {"type": "string"},
                    "overwrite": {"type": "boolean", "description": "Vorhandene Datei ersetzen"}},
        required=["path", "content"], confirm=True, status="speichert Datei",
    )
    @_safe
    def nc_upload_file(path: str, content: str, overwrite: bool = False) -> dict:
        return writer.upload_file(path, content, overwrite)

    @registry.tool("nc_move_file", "Verschiebt oder benennt eine Datei in der Nextcloud um.",
                   properties={"path": {"type": "string"}, "target": {"type": "string"}},
                   required=["path", "target"], confirm=True, status="verschiebt Datei")
    @_safe
    def nc_move_file(path: str, target: str) -> dict:
        return writer.move_file(path, target)

    @registry.tool("nc_delete_file", "Löscht eine Datei (landet im Nextcloud-Papierkorb).",
                   properties={"path": {"type": "string"}}, required=["path"], confirm=True,
                   status="löscht Datei")
    @_safe
    def nc_delete_file(path: str) -> dict:
        return writer.delete_file(path)
