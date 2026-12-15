"""Hintergrund-Aufgaben (Plan 3.1).

Ein Worker-Thread arbeitet die Tabelle ``tasks`` ab: ``queued`` → ``running`` → ``done`` /
``failed`` / ``cancelled``. Agenten speichern nach jedem Schritt ihren Zwischenstand (``state``);
nach einem Neustart werden laufende Aufgaben dort fortgesetzt. Der Chat bleibt währenddessen
benutzbar. Fortschritt geht als Ereignis ``{"type": "task", …}`` an das HUD, das Ergebnis als
Benachrichtigung.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from .agents.base import Agent, Cancelled
from .storage import Storage

log = logging.getLogger("astra.tasks")

Notify = Callable[[str, str], Any]
Emit = Callable[[dict[str, Any]], Any]
OPEN = ("queued", "running")
STATUS_DE = {"queued": "wartet", "running": "läuft", "done": "fertig", "failed": "fehlgeschlagen",
             "cancelled": "abgebrochen"}


class _Context:
    def __init__(self, manager: "TaskManager", task: dict[str, Any]) -> None:
        self.manager = manager
        self.task_id = int(task["id"])
        self.goal = task["goal"]
        self.kind = task["kind"]
        self.state: dict[str, Any] = dict(task.get("state") or {})

    def cancelled(self) -> bool:
        if self.task_id in self.manager._cancel:
            return True
        task = self.manager.storage.task(self.task_id)
        return task is None or task["status"] == "cancelled"

    def checkpoint(self, text: str, progress: float) -> None:
        self.state["_text"] = text
        self.state["_progress"] = round(max(0.0, min(1.0, progress)), 3)
        if not self.manager.storage.update_task(self.task_id, state=self.state, only_if=("running",)):
            raise Cancelled()  # in der Datenbank abgebrochen (auch über einen Neustart hinweg)
        self.manager._emit_status(self.task_id, self.kind, self.goal, "running", self.state["_progress"], text)
        if self.task_id in self.manager._cancel:
            raise Cancelled()

    def notify(self, text: str) -> None:
        self.manager.notify(text, "aufgabe")


class TaskManager:
    def __init__(self, storage: Storage, notify: Notify, emit: Emit | None = None, poll: float = 1.0) -> None:
        self.storage = storage
        self.notify = notify
        self.emit = emit
        self.poll = poll
        self._agents: dict[str, Callable[[], Agent]] = {}
        self._cancel: set[int] = set()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ----------------------------------------------------------- Verwaltung
    def register(self, kind: str, factory: Callable[[], Agent]) -> None:
        self._agents[kind] = factory

    def kinds(self) -> list[str]:
        return sorted(self._agents)

    def create(self, kind: str, goal: str) -> dict[str, Any]:
        if kind not in self._agents:
            raise ValueError(f"Unbekannte Aufgabenart '{kind}' (möglich: {', '.join(self.kinds())}).")
        goal = goal.strip()
        if not goal:
            raise ValueError("Ziel der Aufgabe fehlt.")
        task = self.storage.add_task(kind, goal)
        self._emit_status(task["id"], kind, goal, "queued", 0.0, "wartet")
        self._wake.set()
        return describe(task)

    def cancel(self, task_id: int) -> bool:
        task = self.storage.task(task_id)
        if not task or task["status"] not in OPEN:
            return False
        self._cancel.add(task_id)
        if self.storage.update_task(task_id, status="cancelled", only_if=OPEN):
            self._emit_status(task_id, task["kind"], task["goal"], "cancelled",
                              float(task["state"].get("_progress", 0.0)), "abgebrochen")
        return True

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        return [describe(t) for t in self.storage.tasks(limit=limit)]

    # ------------------------------------------------------------- Worker
    def start(self) -> "TaskManager":
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="astra-tasks", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if not self.run_next():
                    self._wake.wait(self.poll)
                    self._wake.clear()
            except Exception:  # noqa: BLE001 - der Worker darf nie sterben
                log.exception("Fehler im Aufgaben-Worker")
                self._stop.wait(self.poll)

    def run_next(self) -> bool:
        """Führt die nächste Aufgabe aus (zuerst unterbrochene, dann wartende). False = nichts zu tun."""
        pending = self.storage.tasks(("running",), limit=1) or self.storage.tasks(("queued",), limit=1)
        if not pending:
            return False
        task = pending[0]
        if task["status"] == "queued" and not self.storage.update_task(task["id"], status="running",
                                                                        only_if=("queued",)):
            return True
        self._run(task)
        return True

    def _run(self, task: dict[str, Any]) -> None:
        ctx = _Context(self, task)
        factory = self._agents.get(task["kind"])
        resumed = bool(ctx.state)
        self._emit_status(ctx.task_id, ctx.kind, ctx.goal, "running", ctx.state.get("_progress", 0.0),
                          "wird fortgesetzt" if resumed else "startet")
        try:
            if factory is None:
                raise RuntimeError(f"Keine Agenten für '{task['kind']}' vorhanden.")
            result = factory().run(ctx)
        except Cancelled:
            self.storage.update_task(ctx.task_id, status="cancelled", state=ctx.state)
            self._cancel.discard(ctx.task_id)
            return
        except Exception as exc:  # noqa: BLE001 - Fehler landen im Ergebnis
            log.exception("Aufgabe %s fehlgeschlagen", ctx.task_id)
            message = str(exc) or exc.__class__.__name__
            self.storage.update_task(ctx.task_id, status="failed", state=ctx.state, result=message,
                                     only_if=("running",))
            self._emit_status(ctx.task_id, ctx.kind, ctx.goal, "failed", ctx.state.get("_progress", 0.0), message)
            self.notify(f"Aufgabe „{ctx.goal}“ ist fehlgeschlagen: {message}", "aufgabe")
            return
        self._cancel.discard(ctx.task_id)
        if not self.storage.update_task(ctx.task_id, status="done", state=ctx.state, result=result,
                                        only_if=("running",)):
            return  # kurz vor Schluss abgebrochen
        self._emit_status(ctx.task_id, ctx.kind, ctx.goal, "done", 1.0, "fertig")
        self.notify(result, "aufgabe")

    def _emit_status(self, task_id: int, kind: str, goal: str, status: str, progress: float, text: str) -> None:
        if self.emit is None:
            return
        try:
            self.emit({"type": "task", "id": task_id, "kind": kind, "goal": goal, "status": status,
                       "progress": progress, "text": text})
        except Exception:  # noqa: BLE001
            log.debug("Task-Ereignis konnte nicht gesendet werden", exc_info=True)


def describe(task: dict[str, Any]) -> dict[str, Any]:
    state = task.get("state") or {}
    out = {"id": task["id"], "art": task["kind"], "ziel": task["goal"],
           "status": STATUS_DE.get(task["status"], task["status"]),
           "fortschritt": f"{round(float(state.get('_progress', 0)) * 100)} %",
           "erstellt": task["created"]}
    if state.get("_text") and task["status"] == "running":
        out["schritt"] = state["_text"]
    if task.get("result"):
        out["ergebnis"] = task["result"][:500]
    return out


def create_task_manager(config: Any, storage: Storage, notify: Notify, emit: Emit | None = None) -> TaskManager:
    """TaskManager mit allen Agenten."""
    manager = TaskManager(storage, notify, emit)

    def research() -> Agent:
        from .agents.research import ResearchAgent

        return ResearchAgent(config, notify=notify)

    manager.register("research", research)
    return manager
