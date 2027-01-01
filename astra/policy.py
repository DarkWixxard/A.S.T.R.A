"""Policy-Schicht (Plan 3.5): Wer darf welches Werkzeug wann benutzen?

Jedes Werkzeug hat eine Risikostufe:

- ``lesen``     – liest nur (Uhrzeit, Kalender lesen, Dateien lesen …)
- ``aussen``    – schickt etwas nach außen (Websuche, Seiten abrufen, Links öffnen)
- ``schreiben`` – verändert etwas (Shell, Dateien, Gedächtnis, Erinnerungen, Nextcloud, Mails)

Regeln:

1. Im Gespräch: ``confirm=True`` fragt immer. Wurden nicht vertrauenswürdige Inhalte gelesen
   (E-Mails, Bilder, Nextcloud-Dateien), fragen auch alle ``aussen``- und ``schreiben``-Werkzeuge.
2. Hintergrund-Aufgaben dürfen **nie** ``schreiben`` und nichts mit ``confirm=True`` – es gibt
   niemanden, der bestätigen könnte. Stattdessen: Benachrichtigung „Freigabe ausstehend“.
   ``aussen`` ist erlaubt, solange die Aufgabe keine privaten Daten lesen kann (der Recherche-Agent
   bekommt nur Websuche und Seitenabruf).
"""

from __future__ import annotations

from typing import Any, Callable

READ, OUTBOUND, WRITE = "lesen", "aussen", "schreiben"
ALLOW, CONFIRM, DENY = "erlaubt", "bestaetigen", "gesperrt"

OUTBOUND_TOOLS = frozenset({"open_url", "fetch_url", "web_search", "start_research",
                            "music_play", "find_places", "find_trails", "place_route", "show_on_map"})
WRITE_TOOLS = frozenset({
    "run_shell_command", "write_text_file", "open_application", "remember", "forget",
    "todo_add", "todo_done", "todo_update", "todo_delete",
    "remind_at", "cancel_reminder", "set_timer", "cancel_timer",
    "start_background_task", "cancel_background_task",
    # Nextcloud schreiben / E-Mail (Phase 3.7/3.8)
    "add_event", "update_event", "delete_event", "add_task", "complete_task", "update_task",
    "delete_task", "create_note", "update_note", "delete_note", "create_deck_card",
    "move_deck_card", "nc_upload_file", "nc_move_file", "nc_delete_file",
    "save_mail_draft", "send_mail",
    # ASTRA BRAIN (Wissensnetz)
    "brain_remember", "brain_link", "brain_run_function",
})


class PolicyDenied(PermissionError):
    """Werkzeug in diesem Zusammenhang nicht erlaubt."""


def risk_of(name: str, tool: Any | None = None) -> str:
    if tool is not None and getattr(tool, "sensitive", False):
        return WRITE
    if name in WRITE_TOOLS:
        return WRITE
    if name in OUTBOUND_TOOLS:
        return OUTBOUND
    return READ


def decide(name: str, tool: Any | None = None, *, tainted: bool = False, background: bool = False) -> str:
    risk = risk_of(name, tool)
    needs_confirm = bool(tool is not None and getattr(tool, "confirm", False))
    if background:
        return DENY if (risk == WRITE or needs_confirm) else ALLOW
    if needs_confirm or (tainted and risk != READ):
        return CONFIRM
    return ALLOW


class BackgroundGate:
    """Werkzeug-Zugang für einen Hintergrund-Agenten: nur die erlaubte Teilmenge, nur was die
    Policy für den Hintergrund zulässt. Gesperrtes wird gemeldet („Freigabe ausstehend“)."""

    def __init__(self, registry: Any, allowed: set[str] | frozenset[str],
                 notify: Callable[[str, str], Any] | None = None, label: str = "Hintergrund-Aufgabe") -> None:
        self.registry = registry
        self.allowed = frozenset(allowed)
        self.notify = notify
        self.label = label

    def names(self) -> list[str]:
        return [n for n in self.registry.names() if n in self.allowed]

    def call(self, name: str, **args: Any) -> str:
        from .log import audit

        tool = self.registry.get(name)
        verdict = DENY if name not in self.allowed or tool is None else decide(name, tool, background=True)
        if verdict != ALLOW:
            audit(name, args, "gesperrt", needs_confirm=True, confirmed=False, detail=self.label)
            if self.notify:
                self.notify(f"Freigabe ausstehend: {self.label} wollte „{name}“ ausführen. "
                            "Im Hintergrund ist das gesperrt – bei Bedarf im Gespräch selbst anstoßen.",
                            "policy")
            raise PolicyDenied(f"{name} ist für {self.label} nicht erlaubt.")
        output, is_error = self.registry.execute(name, args)
        audit(name, args, "fehler" if is_error else "ok", detail=self.label)
        if is_error:
            raise RuntimeError(output)
        return output
