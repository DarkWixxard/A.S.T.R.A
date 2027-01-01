"""ToDo-Liste: was du noch machen musst („soll“) oder machen möchtest („moechte“).

„Erstelle mir eine ToDo-Liste von den Sachen, die ich noch machen soll oder möchte“ – das
Sprachmodell sammelt die Punkte (Gespräch, Gedächtnis, Erinnerungen …) und legt sie mit dem
Werkzeug ``todo_add`` ab. Die Liste liegt in data/astra.db, funktioniert ohne Nextcloud und
erscheint im HUD als Fenster zum Abhaken.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Callable

from .storage import Storage

KINDS = {"soll": "Muss ich", "moechte": "Möchte ich"}
OPEN, DONE, DELETED = "offen", "erledigt", "geloescht"
MAX_TEXT = 300
MAX_ITEMS = 50          # so viele Punkte auf einmal


class TodoError(ValueError):
    """Eingabe passt nicht (leerer Text, falsches Datum, unbekannte Nummer)."""


def _key(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def clean(item: Any) -> dict[str, str]:
    """Prüft einen Punkt: {"text", "art"?, "faellig"?} (oder nur der Text)."""
    if isinstance(item, str):
        item = {"text": item}
    if not isinstance(item, dict):
        raise TodoError("Jeder Punkt braucht einen Text.")
    text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
    if not _key(text):
        raise TodoError("Der Text fehlt.")
    if len(text) > MAX_TEXT:
        raise TodoError(f"Der Text ist zu lang (höchstens {MAX_TEXT} Zeichen).")
    kind = str(item.get("art") or "soll")
    if kind not in KINDS:
        raise TodoError(f"art muss eine von {list(KINDS)} sein.")
    due = str(item.get("faellig") or "").strip()
    if due:
        try:
            due = date.fromisoformat(due[:10]).isoformat()
        except ValueError as exc:
            raise TodoError(f"Datum '{due}' nicht verstanden – bitte als JJJJ-MM-TT.") from exc
    return {"text": text, "art": kind, "faellig": due}


class TodoList:
    """Eine Liste für alle Fenster. emit schickt Änderungen ans HUD."""

    def __init__(self, storage: Storage, emit: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.storage = storage
        self.emit = emit or (lambda _payload: None)

    def items(self) -> list[dict[str, Any]]:
        """Alles Offene, danach die zuletzt erledigten Punkte."""
        return self.storage.todos(OPEN) + self.storage.todos(DONE, limit=20)

    def open(self) -> list[dict[str, Any]]:
        return self.storage.todos(OPEN)

    def publish(self, show: bool = False) -> None:
        self.emit({"type": "todos", "items": self.items(), "show": show})

    def add(self, items: list[Any], show: bool = False) -> dict[str, list]:
        """Legt Punkte an. Was schon offen auf der Liste steht, kommt nicht doppelt drauf."""
        if not items:
            raise TodoError("Keine Punkte angegeben.")
        if len(items) > MAX_ITEMS:
            raise TodoError(f"Höchstens {MAX_ITEMS} Punkte auf einmal.")
        fresh = [clean(i) for i in items]                # erst alles prüfen, dann speichern
        known = {_key(t["text"]) for t in self.open()}
        added, skipped = [], []
        for item in fresh:
            if _key(item["text"]) in known:
                skipped.append(item["text"])
                continue
            known.add(_key(item["text"]))
            added.append(self.storage.add_todo(item["text"], item["art"], item["faellig"]))
        self.publish(show)
        return {"neu": added, "schon_vorhanden": skipped}

    def update(self, todo_id: int, **changes: Any) -> dict[str, Any]:
        """Ändert text, art, faellig ("" = ohne Datum) oder status."""
        current = self.storage.todo(todo_id)
        if current is None:
            raise TodoError(f"Kein Punkt mit ID {todo_id}.")
        status = changes.pop("status", None) or current["status"]
        if status not in (OPEN, DONE, DELETED):
            raise TodoError(f"Unbekannter Status: {status}")
        new = clean({**current, **{k: v for k, v in changes.items() if v is not None}})
        self.storage.update_todo(todo_id, new["text"], new["art"], new["faellig"], status)
        self.publish()
        return self.storage.todo(todo_id)  # type: ignore[return-value]

    def set_status(self, ids: list[int], status: str) -> dict[str, list]:
        """Mehrere Punkte abhaken, wieder öffnen oder löschen."""
        changed, missing = [], []
        for todo_id in dict.fromkeys(ids):
            current = self.storage.todo(todo_id)
            if current is None or current["status"] == DELETED and status == DELETED:
                missing.append(todo_id)
                continue
            self.storage.update_todo(todo_id, current["text"], current["art"], current["faellig"], status)
            changed.append(current["text"])
        self.publish()
        return {"geaendert": changed, "nicht_gefunden": missing}

    def clear_done(self) -> int:
        count = self.storage.clear_done_todos()
        self.publish()
        return count


def register(registry: Any, todos: TodoList) -> None:
    """Werkzeuge für das Sprachmodell."""
    ids = {"type": "array", "items": {"type": "integer"}, "description": "IDs aus todo_list"}

    def numbers(values: list) -> list[int]:
        # Gemini liefert Zahlen in Listen als Kommazahl (3.0)
        out = []
        for v in values:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
                raise TodoError("IDs müssen ganze Zahlen sein.")
            out.append(int(v))
        return out

    def names(values: list) -> str:
        found = (todos.storage.todo(i) for i in numbers(values))
        return ", ".join(f"„{t['text']}“" for t in found if t) or "nichts"

    @registry.tool(
        "todo_add",
        "Setzt einen oder mehrere Punkte auf die persönliche ToDo-Liste des Benutzers (im HUD sichtbar). "
        "Alle Punkte in EINEM Aufruf. Doppelte werden übersprungen.",
        properties={"items": {
            "type": "array", "description": "Die Punkte",
            "items": {"type": "object", "properties": {
                "text": {"type": "string", "description": "Kurz und konkret, z. B. 'Zahnarzt anrufen'"},
                "art": {"type": "string", "enum": list(KINDS),
                        "description": "soll = muss erledigt werden, moechte = Wunsch oder Vorhaben"},
                "faellig": {"type": "string", "description": "Nur wenn genannt: Datum JJJJ-MM-TT"},
            }, "required": ["text", "art"]}}},
        required=["items"], status="Schreibe ToDo-Liste",
        preview=lambda data: {"vorschau": "Auf die ToDo-Liste setzen: "
                              + ", ".join(f"„{clean(i)['text']}“" for i in data["items"])},
    )
    def todo_add(items: list) -> dict:
        return {**todos.add(items, show=True), "offen_gesamt": len(todos.open())}

    @registry.tool(
        "todo_list", "Liest die ToDo-Liste des Benutzers mit IDs und zeigt sie im HUD.",
        status="Lese ToDo-Liste",
    )
    def todo_list() -> dict:
        todos.publish(show=True)
        return {"offen": todos.open() or "(nichts offen)",
                "zuletzt_erledigt": [{"id": t["id"], "text": t["text"]} for t in todos.storage.todos(DONE, limit=10)]}

    @registry.tool(
        "todo_done", "Hakt Punkte der ToDo-Liste ab oder öffnet sie wieder.",
        properties={"ids": ids, "erledigt": {"type": "boolean", "description": "false = wieder offen (Standard: true)"}},
        required=["ids"], status="Hake ab",
        preview=lambda data: {"vorschau": ("Abhaken: " if data.get("erledigt", True) else "Wieder öffnen: ")
                              + names(data["ids"])},
    )
    def todo_done(ids: list, erledigt: bool = True) -> dict:
        return todos.set_status(numbers(ids), DONE if erledigt else OPEN)

    @registry.tool(
        "todo_update", "Ändert Text, Art oder Datum eines Punktes der ToDo-Liste.",
        properties={"id": {"type": "integer", "description": "ID aus todo_list"},
                    "text": {"type": "string"}, "art": {"type": "string", "enum": list(KINDS)},
                    "faellig": {"type": "string", "description": "JJJJ-MM-TT, leer = ohne Datum"}},
        required=["id"], status="Ändere ToDo-Liste",
        preview=lambda data: {"vorschau": "ToDo ändern: " + names([data["id"]])},
    )
    def todo_update(id: int, text: str | None = None, art: str | None = None,  # noqa: A002
                    faellig: str | None = None) -> dict:
        return todos.update(id, text=text, art=art, faellig=faellig)

    @registry.tool(
        "todo_delete", "Streicht Punkte von der ToDo-Liste (nicht erledigt, sondern nicht mehr gewollt). "
        "Ist etwas erledigt, 'todo_done' benutzen.",
        properties={"ids": ids}, required=["ids"], status="Streiche von der ToDo-Liste",
        preview=lambda data: {"vorschau": "Von der ToDo-Liste streichen: " + names(data["ids"])},
    )
    def todo_delete(ids: list) -> dict:
        return todos.set_status(numbers(ids), DELETED)
