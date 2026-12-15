"""Benachrichtigungs-Ausgang: keine Meldung geht verloren.

Jede Benachrichtigung (Erinnerung, Timer, fertige Recherche …) landet zuerst in der
Tabelle ``notifications``. Danach wird sie zugestellt:

- an alle offenen HUD-Fenster; ist keins offen, bleibt sie im Ausgang und wird beim
  nächsten Öffnen des HUD nachgeliefert,
- im Terminal-/Sprachmodus direkt (Ausgabe bzw. Vorlesen),
- als Desktop-Benachrichtigung (Windows/macOS/Linux, über ``plyer``), wenn kein HUD
  offen ist (``notifications.desktop_always: true`` = immer),
- optional aufs Handy über einen eigenen ntfy-Server (``notifications.ntfy_url``).

``Notifier`` ist aufrufbar wie die bisherige ``notify(text)``-Funktion.
"""

from __future__ import annotations

import logging
import os
import threading
import urllib.request
import warnings
from typing import Any, Callable

from .storage import Storage

log = logging.getLogger("astra.notify")

# Zustellweg: bekommt (text, source) und gibt True zurück, wenn jemand die Meldung gesehen hat
Channel = Callable[[str, str], bool]


class Notifier:
    def __init__(self, storage: Storage, config: Any | None = None, app_name: str = "ASTRA"):
        self.storage = storage
        self.settings: dict[str, Any] = config.section("notifications") if config is not None else {}
        self.app_name = app_name
        self.channels: list[Channel] = []
        # Eigener Weg für Desktop-Benachrichtigungen (z. B. Tray-Icon der Desktop-App), sonst plyer
        self.desktop_sender: Callable[[str], Any] | None = None
        self._lock = threading.Lock()

    def add_channel(self, channel: Channel) -> None:
        self.channels.append(channel)

    def __call__(self, text: str, source: str = "") -> int:
        return self.notify(text, source)

    def notify(self, text: str, source: str = "") -> int:
        """Speichert die Meldung und stellt sie zu. Gibt die ID im Ausgang zurück."""
        note_id = self.storage.add_notification(text, source)
        log.info("Benachrichtigung %s (%s): %s", note_id, source or "-", text)
        delivered = False
        for channel in list(self.channels):
            try:
                delivered = bool(channel(text, source)) or delivered
            except Exception:
                log.exception("Zustellung fehlgeschlagen")
        if delivered:
            self.storage.mark_delivered([note_id])
        if not delivered or self.settings.get("desktop_always", False):
            self._desktop(text)
        self._ntfy(text)
        return note_id

    def pending(self) -> list[dict]:
        return self.storage.undelivered_notifications()

    def deliver_pending(self, send: Callable[[list[dict]], bool]) -> int:
        """Liefert alles Unzugestellte nach (z. B. beim Öffnen des HUD)."""
        with self._lock:
            items = self.storage.undelivered_notifications()
            if not items:
                return 0
            if send(items):
                self.storage.mark_delivered([i["id"] for i in items])
                return len(items)
            return 0

    # ------------------------------------------------------------- Zusatzwege
    def _desktop(self, text: str) -> None:
        if not self.settings.get("desktop", True):
            return
        if self.desktop_sender is not None:
            try:
                self.desktop_sender(text[:250])
                return
            except Exception as exc:
                log.debug("Tray-Benachrichtigung nicht möglich: %s", exc)
        try:
            from plyer import notification  # optional

            with warnings.catch_warnings():  # plyer warnt laut, wenn kein Benachrichtigungsdienst da ist
                warnings.simplefilter("ignore")
                notification.notify(title=self.app_name, message=text[:250], app_name=self.app_name, timeout=10)
        except Exception as exc:  # plyer fehlt oder kein Benachrichtigungsdienst (z. B. Server ohne Desktop)
            log.debug("Desktop-Benachrichtigung nicht möglich: %s", exc)

    def _ntfy(self, text: str) -> None:
        url = str(self.settings.get("ntfy_url") or "").strip()
        if not url:
            return
        headers = {"Title": self.app_name}
        token = os.environ.get("NTFY_TOKEN", "")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            req = urllib.request.Request(url, data=text.encode("utf-8"), headers=headers, method="POST")
            urllib.request.urlopen(req, timeout=10).close()
        except Exception as exc:
            log.warning("ntfy-Zustellung fehlgeschlagen: %s", exc)


def console_channel(speak: Callable[[str], None] | None = None) -> Channel:
    """Zustellweg für Terminal und Sprachmodus."""

    def deliver(text: str, _source: str) -> bool:
        print(f"\n[ASTRA] {text}")
        if speak is not None:
            speak(text)
        return True

    return deliver
