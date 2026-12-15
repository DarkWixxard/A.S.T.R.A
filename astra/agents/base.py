"""Agenten-Basis (Plan 3.2): Ein Agent hat einen eigenen Auftrag, eigene Prompts und nur die
Werkzeuge, die er braucht. Er läuft als Hintergrund-Aufgabe im TaskManager (astra/tasks.py)
und speichert nach jedem Schritt einen Zwischenstand, damit er nach einem Neustart weitermacht.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol


class Cancelled(Exception):
    """Die Aufgabe wurde abgebrochen."""


class AgentContext(Protocol):
    task_id: int
    goal: str
    state: dict[str, Any]

    def checkpoint(self, text: str, progress: float) -> None:
        """Zwischenstand speichern und Fortschritt melden; wirft Cancelled bei Abbruch."""

    def cancelled(self) -> bool: ...

    def notify(self, text: str) -> None: ...


class Agent:
    kind = ""
    label = ""
    # Werkzeuge, die der Agent benutzen darf (Teilmenge, geprüft über policy.BackgroundGate)
    tools: frozenset[str] = frozenset()

    def run(self, ctx: AgentContext) -> str:
        """Erledigt die Aufgabe und gibt eine kurze Zusammenfassung zurück."""
        raise NotImplementedError


AgentFactory = Callable[[], Agent]
