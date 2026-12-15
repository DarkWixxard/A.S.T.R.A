"""Persistenter Scheduler: Erinnerungen, Timer und Heartbeat.

Erinnerungen stehen in der Tabelle ``reminders`` (data/astra.db) und überleben damit
einen Neustart. Ein Hintergrund-Thread prüft jede Sekunde, was fällig ist, und meldet
es über den Benachrichtigungs-Ausgang (astra/notify.py). Was fällig wurde, während ASTRA
aus war, wird beim nächsten Start nachgeholt (mit Hinweis „verpasst“).

Statt APScheduler reicht hier eine kleine eigene Schleife: keine zusätzlichen Pakete,
dieselbe Datenbank wie alles andere, und jede Erinnerung wird garantiert nur einmal
ausgelöst (``Storage.claim_reminder``), auch wenn mehrere Fenster offen sind.

Der Heartbeat ruft alle ``scheduler.heartbeat_minutes`` die registrierten Prüfungen auf –
Einstieg für spätere Aufgaben wie „Termin in 15 Minuten“ (2.9) oder neue Mails (2.10).
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Callable

from .storage import Storage

log = logging.getLogger("astra.scheduler")

RECURRENCES = {
    "": "einmalig",
    "stuendlich": "jede Stunde",
    "taeglich": "jeden Tag",
    "werktags": "Montag bis Freitag",
    "woechentlich": "jede Woche",
}
# Ab so viel Verspätung gilt eine Erinnerung als verpasst (ASTRA war aus)
MISSED_AFTER = timedelta(minutes=2)

Notify = Callable[[str, str], object]


def next_occurrence(due: datetime, recurrence: str, after: datetime) -> datetime | None:
    """Nächster Termin einer wiederkehrenden Erinnerung nach 'after' (None = einmalig)."""
    if not recurrence:
        return None
    step = {"stuendlich": timedelta(hours=1), "taeglich": timedelta(days=1),
            "woechentlich": timedelta(weeks=1), "werktags": timedelta(days=1)}.get(recurrence)
    if step is None:
        return None
    nxt = due
    while nxt <= after or (recurrence == "werktags" and nxt.weekday() >= 5):
        nxt += step
    return nxt


def parse_when(when: str, now: datetime | None = None) -> datetime:
    """'2026-12-24T18:00', '2026-12-24 18:00' oder nur '18:00' (heute bzw. morgen)."""
    now = now or datetime.now()
    text = when.strip().replace(" ", "T", 1) if "T" not in when else when.strip()
    try:
        if len(text) <= 5 and ":" in text:  # nur Uhrzeit
            hour, minute = (int(x) for x in text.split(":"))
            due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            return due if due > now else due + timedelta(days=1)
        due = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"Zeitpunkt '{when}' nicht verstanden – bitte als JJJJ-MM-TTTHH:MM angeben.") from exc
    if due.tzinfo is not None:  # in Ortszeit umrechnen, gespeichert wird ohne Zeitzone
        due = due.astimezone().replace(tzinfo=None)
    return due


class Scheduler:
    def __init__(self, storage: Storage, notify: Notify, tick: float = 1.0, heartbeat_minutes: float = 5):
        self.storage = storage
        self.notify = notify
        self.tick = tick
        self.heartbeat_seconds = max(0.0, float(heartbeat_minutes) * 60)
        self.heartbeats: list[Callable[[], None]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_heartbeat = time.monotonic()

    # ------------------------------------------------------------------ API
    def add(self, message: str, due: datetime, recurrence: str = "") -> dict:
        if recurrence not in RECURRENCES:
            raise ValueError(f"Wiederholung muss eine von {list(RECURRENCES)} sein.")
        due = due.replace(microsecond=0)
        if recurrence:
            now = datetime.now()
            if due <= now:
                due = next_occurrence(due, recurrence, now) or due
            while recurrence == "werktags" and due.weekday() >= 5:
                due += timedelta(days=1)
        entry = self.storage.add_reminder(message.strip(), due, recurrence)
        log.info("Erinnerung %s geplant für %s (%s)", entry["id"], entry["due"], recurrence or "einmalig")
        return entry

    def cancel(self, reminder_id: int) -> bool:
        return self.storage.cancel_reminder(int(reminder_id))

    def pending(self) -> list[dict]:
        return self.storage.reminders("offen")

    def add_heartbeat(self, check: Callable[[], None]) -> None:
        self.heartbeats.append(check)

    # --------------------------------------------------------------- Schleife
    def start(self) -> "Scheduler":
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="astra-scheduler", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_due()
                self._maybe_heartbeat()
            except Exception:
                log.exception("Fehler im Scheduler")
            self._stop.wait(self.tick)

    def run_due(self, now: datetime | None = None) -> int:
        """Löst alle fälligen Erinnerungen aus. Gibt die Anzahl zurück."""
        now = now or datetime.now()
        fired = 0
        for rem in self.storage.due_reminders(now):
            due = datetime.fromisoformat(rem["due"])
            nxt = next_occurrence(due, rem["recurrence"], now)
            if not self.storage.claim_reminder(rem["id"], rem["due"], nxt):
                continue  # schon von einem anderen Thread ausgelöst oder abgebrochen
            text = f"Erinnerung: {rem['message']}"
            if now - due > MISSED_AFTER:
                text += f" (verpasst, war fällig am {due.strftime('%d.%m. um %H:%M')})"
            self.notify(text, "erinnerung")
            fired += 1
        return fired

    def _maybe_heartbeat(self) -> None:
        if not self.heartbeat_seconds or time.monotonic() - self._last_heartbeat < self.heartbeat_seconds:
            return
        self._last_heartbeat = time.monotonic()
        log.debug("Heartbeat (%d Prüfungen)", len(self.heartbeats))
        for check in list(self.heartbeats):
            try:
                check()
            except Exception:
                log.exception("Heartbeat-Prüfung fehlgeschlagen")


def describe(rem: dict) -> dict:
    """Erinnerung in lesbarer Form für das Modell."""
    due = datetime.fromisoformat(rem["due"])
    return {
        "id": rem["id"],
        "nachricht": rem["message"],
        "faellig": due.strftime("%d.%m.%Y %H:%M"),
        "wochentag": ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][due.weekday()],
        "wiederholung": RECURRENCES.get(rem.get("recurrence", ""), rem.get("recurrence", "")),
    }
