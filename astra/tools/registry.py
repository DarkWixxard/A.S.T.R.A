"""Werkzeug-Registry: Funktionen, die Claude aufrufen darf.

Ein Werkzeug besteht aus Name, Beschreibung, JSON-Schema und einer Python-
Funktion. Neue Werkzeuge registrierst du mit dem Dekorator ``@registry.tool``.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger("astra.tools")

# Werkzeuge, die etwas verändern oder Daten nach außen geben. Sind nicht vertrauenswürdige
# Inhalte (z. B. E-Mails) im Gespräch, fragen sie immer nach – auch wenn sie sonst ohne
# Rückfrage laufen. Schutz gegen eingeschleuste Anweisungen ("Prompt Injection").
SENSITIVE_WHEN_TAINTED = frozenset({
    "run_shell_command", "write_text_file", "open_url", "open_application", "fetch_url",
    "web_search", "remember", "forget", "remind_at", "cancel_reminder", "set_timer",
    "start_research",
})

_JSON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "array": (list,),
    "object": (dict,),
}


@dataclass
class Tool:
    name: str
    description: str
    properties: dict[str, Any]
    required: list[str]
    func: Callable[..., Any]
    # True = vor jeder Ausführung nachfragen
    confirm: bool = False
    # Kurzer Text, der während der Ausführung angezeigt wird
    status: str = ""
    # True = liefert nicht vertrauenswürdige Inhalte (E-Mails); danach gilt das Gespräch als "belastet"
    taints: bool = False
    # True = verändert etwas; im belasteten Gespräch nur mit Bestätigung
    sensitive: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": self.properties,
            "required": self.required,
            "additionalProperties": False,
        }

    def definition(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            # Eingaben werden beim Streamen sofort übertragen; wir prüfen sie
            # deshalb selbst (siehe validate()).
            "eager_input_streaming": True,
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        # Wurden im Gespräch nicht vertrauenswürdige Inhalte gelesen? (siehe SENSITIVE_WHEN_TAINTED)
        self.tainted = False

    # ------------------------------------------------------------ Registrierung
    def tool(
        self,
        name: str,
        description: str,
        properties: dict[str, Any] | None = None,
        required: list[str] | None = None,
        confirm: bool = False,
        status: str = "",
        taints: bool = False,
        sensitive: bool = False,
        preview: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self._tools[name] = Tool(
                name=name,
                description=description,
                properties=properties or {},
                required=required or [],
                func=func,
                confirm=confirm,
                status=status,
                taints=taints,
                sensitive=sensitive,
                extra={"preview": preview} if preview else {},
            )
            return func

        return decorator

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def needs_confirm(self, name: str) -> bool:
        """Bestätigung nötig? Immer bei confirm=True, im belasteten Gespräch auch bei
        verändernden Werkzeugen."""
        tool = self._tools.get(name)
        if tool is None:
            return False
        if tool.confirm:
            return True
        return self.tainted and (tool.sensitive or name in SENSITIVE_WHEN_TAINTED)

    def preview(self, name: str, data: dict[str, Any]) -> dict[str, Any]:
        """Eingabe für die Rückfrage, ergänzt um eine Vorschau (z. B. vorher/nachher)."""
        tool = self._tools.get(name)
        func = tool.extra.get("preview") if tool else None
        if func is None:
            return data
        try:
            return {**data, **func(dict(data))}
        except Exception as exc:  # noqa: BLE001 - die Vorschau darf die Rückfrage nie verhindern
            log.info("Vorschau für %s nicht möglich: %s", name, exc)
            return {**data, "vorschau": f"(Vorschau nicht möglich: {exc})"}

    def clear_taint(self) -> None:
        """Neues Gespräch: keine fremden Inhalte mehr im Kontext."""
        self.tainted = False

    def names(self) -> list[str]:
        return sorted(self._tools)

    def definitions(self) -> list[dict[str, Any]]:
        # Feste, sortierte Reihenfolge -> Prompt-Caching bleibt stabil
        return [self._tools[n].definition() for n in self.names()]

    def gemini_declarations(self) -> list[dict[str, Any]]:
        """Werkzeug-Beschreibungen im Format für Google Gemini."""
        out = []
        for name in self.names():
            tool = self._tools[name]
            decl: dict[str, Any] = {"name": tool.name, "description": tool.description}
            if tool.properties:
                decl["parameters_json_schema"] = tool.input_schema
            out.append(decl)
        return out

    def coerce(self, name: str, data: dict[str, Any]) -> dict[str, Any]:
        """Gemini liefert Zahlen immer als Kommazahl (3 -> 3.0). Für Felder vom Typ
        "integer" werden ganze Kommazahlen hier wieder zu int."""
        tool = self._tools.get(name)
        if tool is None or not isinstance(data, dict):
            return data
        fixed = dict(data)
        for key, value in data.items():
            spec = tool.properties.get(key, {})
            if spec.get("type") == "integer" and isinstance(value, float) and value.is_integer():
                fixed[key] = int(value)
        return fixed

    # ------------------------------------------------------------- Validierung
    def validate(self, name: str, data: Any) -> str | None:
        """Prüft die Eingabe gegen das Schema. Gibt einen Fehlertext oder None zurück."""
        tool = self._tools.get(name)
        if tool is None:
            return f"Unbekanntes Werkzeug: {name}"
        if not isinstance(data, dict):
            return "Eingabe muss ein JSON-Objekt sein."
        for key in tool.required:
            if key not in data:
                return f"Pflichtfeld fehlt: {key}"
        for key, value in data.items():
            spec = tool.properties.get(key)
            if spec is None:
                return f"Unbekanntes Feld: {key}"
            expected = spec.get("type")
            if expected in _JSON_TYPES:
                if isinstance(value, bool) and expected in ("integer", "number"):
                    return f"Feld {key} muss vom Typ {expected} sein."
                if not isinstance(value, _JSON_TYPES[expected]):
                    return f"Feld {key} muss vom Typ {expected} sein."
            if "enum" in spec and value not in spec["enum"]:
                return f"Feld {key} muss einer von {spec['enum']} sein."
        return None

    # -------------------------------------------------------------- Ausführung
    def execute(self, name: str, data: dict[str, Any]) -> tuple[str, bool]:
        """Führt ein Werkzeug aus. Rückgabe: (Ergebnistext, ist_fehler)."""
        error = self.validate(name, data)
        if error:
            return error, True
        tool = self._tools[name]
        try:
            result = tool.func(**data)
        except Exception as exc:  # Fehler gehen als Ergebnis zurück an Claude
            log.exception("Werkzeug %s fehlgeschlagen", name)
            return f"Fehler bei {name}: {exc}", True
        if tool.taints:
            self.tainted = True
        if isinstance(result, str):
            return result, False
        return json.dumps(result, ensure_ascii=False, indent=2, default=str), False
