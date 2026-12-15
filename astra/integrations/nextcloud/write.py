"""Nextcloud schreiben, ändern, löschen (Plan 3.7) – nur nach Bestätigung.

- Alle Werkzeuge haben ``confirm=True``; die Rückfrage zeigt eine Vorschau (bei Änderungen
  vorher/nachher, bei neuen Terminen Überschneidungen).
- **Nichts überschreiben:** Änderungen und Löschungen nur mit der Versionskennung (ETag,
  ``If-Match``). Wurde der Eintrag inzwischen woanders geändert, bricht ASTRA ab und lädt neu.
- Abonnierte Kalender (z. B. Google per iCal-Link) sind schreibgeschützt und werden abgelehnt.
- Es werden **keine Einladungen** verschickt (keine Teilnehmer in Terminen).
- Gelöschte Dateien landen im Nextcloud-Papierkorb, gelöschte Termine im Kalender-Papierkorb.
- Nach jeder Änderung wird der Zwischenspeicher geleert.
"""

from __future__ import annotations

import json
import shutil
import urllib.parse
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .apps import TEXT_TYPES, check_folder
from .dav import NextcloudError
from .service import NextcloudService

NOTES = "/index.php/apps/notes/api/v1/notes"
DECK = "/index.php/apps/deck/api/v1.0"


class NextcloudWriter:
    def __init__(self, service: NextcloudService) -> None:
        self.s = service
        self.client = service.client
        self.tz = service.tz

    # ================================================================= Helfer
    def invalidate(self) -> None:
        self.s._calendars = None
        shutil.rmtree(self.s.cache_dir, ignore_errors=True)

    def _url(self, href: str) -> str:
        parts = urllib.parse.urlsplit(self.client.base)
        return f"{parts.scheme}://{parts.netloc}{urllib.parse.quote(href)}"

    def parse_time(self, value: str) -> tuple[datetime | date, bool]:
        """'2026-12-16T15:00' -> Ortszeit; '2026-12-16' -> ganztägig."""
        value = (value or "").strip().replace(" ", "T")
        if not value:
            raise NextcloudError("Zeitpunkt fehlt.")
        try:
            if "T" not in value:
                return date.fromisoformat(value), True
            dt = datetime.fromisoformat(value)
        except ValueError:
            raise NextcloudError(f"Zeitpunkt '{value}' nicht verstanden (Format JJJJ-MM-TTTHH:MM).") from None
        return (dt.replace(tzinfo=self.tz) if dt.tzinfo is None else dt.astimezone(self.tz)), False

    def calendar_for(self, name: str, component: str) -> dict[str, Any]:
        key = "events" if component == "VEVENT" else "tasks"
        cals = [c for c in self.s.calendars() if c[key]]
        wanted = (name or str(self.s.settings.get("write_calendar" if key == "events" else "write_tasklist")
                              or "")).strip().lower()
        if wanted:
            match = [c for c in cals if c["name"].lower() == wanted]
            if not match:
                raise NextcloudError(f"Kalender/Liste '{name or wanted}' nicht gefunden.")
            cal = match[0]
        else:
            writable = [c for c in cals if not c.get("read_only")]
            if not writable:
                raise NextcloudError("Kein beschreibbarer Kalender freigegeben.")
            cal = writable[0]
        if cal.get("read_only"):
            raise NextcloudError(f"'{cal['name']}' ist ein Abonnement und schreibgeschützt.")
        return cal

    def find(self, uid: str, component: str) -> tuple[dict, str, str, Any]:
        """Sucht einen Eintrag per UID -> (Kalender, href, etag, icalendar.Calendar)."""
        import icalendar

        uid = uid.strip()
        body = ('<?xml version="1.0"?><c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
                '<d:prop><d:getetag/><c:calendar-data/></d:prop><c:filter><c:comp-filter name="VCALENDAR">'
                f'<c:comp-filter name="{component}"><c:prop-filter name="UID">'
                f'<c:text-match collation="i;octet">{_xml(uid)}</c:text-match></c:prop-filter>'
                '</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>')
        key = "events" if component == "VEVENT" else "tasks"
        for cal in self.s.calendars():
            if not cal[key]:
                continue
            for r in self.client.report(cal["href"], body):
                data = r.props.get("calendar-data")
                if data:
                    ics = icalendar.Calendar.from_ical(data)
                    if any(str(c.get("UID")) == uid for c in ics.walk(component)):
                        return cal, r.href, str(r.props.get("getetag") or ""), ics
        raise NextcloudError(f"Kein Eintrag mit ID '{uid}' gefunden.")

    def _put_ics(self, href: str, ics: Any, etag: str = "", new: bool = False) -> None:
        headers = {"Content-Type": "text/calendar; charset=utf-8"}
        if new:
            headers["If-None-Match"] = "*"
        elif etag:
            headers["If-Match"] = etag
        else:
            raise NextcloudError("Ohne Versionskennung (ETag) wird nichts überschrieben.")
        self.client.request("PUT", self._url(href), ics.to_ical(), headers)
        self.invalidate()

    def _delete(self, href: str, etag: str) -> None:
        if not etag:
            raise NextcloudError("Ohne Versionskennung (ETag) wird nichts gelöscht.")
        self.client.request("DELETE", self._url(href), None, {"If-Match": etag})
        self.invalidate()

    def _new_calendar(self) -> Any:
        import icalendar

        cal = icalendar.Calendar()
        cal.add("prodid", "-//ASTRA//Nextcloud//DE")
        cal.add("version", "2.0")
        return cal

    def _finish(self, cal: Any) -> Any:
        if hasattr(cal, "add_missing_timezones"):
            cal.add_missing_timezones()
        return cal

    def _describe_when(self, start: Any, end: Any, all_day: bool) -> str:
        if all_day:
            last = end - timedelta(days=1)
            return start.strftime("%d.%m.%Y") + ("" if last == start else f" bis {last:%d.%m.%Y}") + " (ganztägig)"
        same = start.date() == end.date()
        return f"{start:%a %d.%m.%Y %H:%M}–{end:%H:%M}" if same else f"{start:%d.%m.%Y %H:%M} bis {end:%d.%m.%Y %H:%M}"

    # ================================================================ Termine
    def _event_times(self, start: str, end: str = "", duration_minutes: int = 60) -> tuple[Any, Any, bool]:
        begin, all_day = self.parse_time(start)
        if end:
            finish, _ = self.parse_time(end)
            if all_day and isinstance(finish, date) and not isinstance(finish, datetime):
                finish = finish + timedelta(days=1)  # Ende inklusive -> DTEND exklusiv
        else:
            finish = begin + (timedelta(days=1) if all_day else timedelta(minutes=int(duration_minutes or 60)))
        if finish <= begin:
            raise NextcloudError("Das Ende liegt vor dem Beginn.")
        return begin, finish, all_day

    def overlaps(self, begin: Any, finish: Any, all_day: bool, skip_uid: str = "") -> list[str]:
        if all_day:
            return []
        try:
            events = self.s.events_between(begin, finish)
        except NextcloudError:
            return []
        return [f"{e['titel']} ({e['beginn']}–{e['ende']})" for e in events
                if not e["ganztaegig"] and e["_uid"] != skip_uid]

    def preview_add_event(self, data: dict) -> dict:
        begin, finish, all_day = self._event_times(data.get("start", ""), data.get("end", ""),
                                                   data.get("duration_minutes", 60))
        cal = self.calendar_for(data.get("calendar", ""), "VEVENT")
        out = {"vorschau": f"Neuer Termin „{data.get('title')}“: {self._describe_when(begin, finish, all_day)} "
                           f"im Kalender {cal['name']}"}
        clash = self.overlaps(begin, finish, all_day)
        if clash:
            out["achtung_ueberschneidung"] = clash
        return out

    def add_event(self, title: str, start: str, end: str = "", duration_minutes: int = 60, location: str = "",
                  description: str = "", calendar: str = "") -> dict:
        import icalendar

        begin, finish, all_day = self._event_times(start, end, duration_minutes)
        cal = self.calendar_for(calendar, "VEVENT")
        clash = self.overlaps(begin, finish, all_day)
        ev = icalendar.Event()
        uid = f"{uuid.uuid4()}@astra"
        ev.add("uid", uid)
        ev.add("dtstamp", datetime.now(timezone.utc))
        ev.add("summary", title)
        ev.add("dtstart", begin)
        ev.add("dtend", finish)
        if location:
            ev.add("location", location)
        if description:
            ev.add("description", description)
        ics = self._new_calendar()
        ics.add_component(ev)
        self._put_ics(cal["href"].rstrip("/") + f"/{uid.split('@')[0]}.ics", self._finish(ics), new=True)
        out = {"ok": f"Termin „{title}“ eingetragen: {self._describe_when(begin, finish, all_day)} ({cal['name']}).",
               "id": uid}
        if clash:
            out["hinweis"] = "Überschneidet sich mit: " + "; ".join(clash)
        return out

    def _master(self, ics: Any, component: str, uid: str) -> Any:
        items = [c for c in ics.walk(component) if str(c.get("UID")) == uid and c.get("RECURRENCE-ID") is None]
        if not items:
            raise NextcloudError("Eintrag nicht lesbar.")
        return items[0]

    def _event_summary(self, ev: Any) -> str:
        start = ev.get("DTSTART").dt
        end = ev.get("DTEND").dt if ev.get("DTEND") is not None else start
        all_day = not isinstance(start, datetime)
        if not all_day:
            start = start.astimezone(self.tz) if start.tzinfo else start.replace(tzinfo=self.tz)
            end = end.astimezone(self.tz) if end.tzinfo else end.replace(tzinfo=self.tz)
        text = f"„{ev.get('SUMMARY', '')}“ {self._describe_when(start, end, all_day)}"
        if ev.get("LOCATION"):
            text += f", Ort: {ev.get('LOCATION')}"
        if ev.get("RRULE") is not None:
            text += " (Serie – Änderung gilt für alle Termine)"
        return text

    def _apply_event(self, ev: Any, title: str, start: str, end: str, location: str, description: str) -> None:
        if start or end:
            old_start = ev.get("DTSTART").dt
            old_end = ev.get("DTEND").dt if ev.get("DTEND") is not None else old_start
            length = old_end - old_start
            if start:
                begin, all_day = self.parse_time(start)
                finish = self.parse_time(end)[0] if end else begin + length
            else:
                begin = old_start
                finish, _ = self.parse_time(end)
            if finish <= begin:
                raise NextcloudError("Das Ende liegt vor dem Beginn.")
            for key, value in (("DTSTART", begin), ("DTEND", finish)):
                ev.pop(key, None)
                ev.add(key.lower(), value)
            ev.pop("DURATION", None)
        for key, value in (("SUMMARY", title), ("LOCATION", location), ("DESCRIPTION", description)):
            if value:
                ev.pop(key, None)
                ev.add(key.lower(), value)
        ev.pop("DTSTAMP", None)
        ev.add("dtstamp", datetime.now(timezone.utc))
        seq = int(ev.get("SEQUENCE", 0)) + 1
        ev.pop("SEQUENCE", None)
        ev.add("sequence", seq)

    def preview_update_event(self, data: dict) -> dict:
        _cal, _href, _etag, ics = self.find(data.get("id", ""), "VEVENT")
        ev = self._master(ics, "VEVENT", data["id"])
        before = self._event_summary(ev)
        self._apply_event(ev, data.get("title", ""), data.get("start", ""), data.get("end", ""),
                          data.get("location", ""), data.get("description", ""))
        return {"vorher": before, "nachher": self._event_summary(ev)}

    def update_event(self, id: str, title: str = "", start: str = "", end: str = "", location: str = "",
                     description: str = "") -> dict:
        _cal, href, etag, ics = self.find(id, "VEVENT")
        ev = self._master(ics, "VEVENT", id)
        self._apply_event(ev, title, start, end, location, description)
        self._put_ics(href, self._finish(ics), etag)
        return {"ok": f"Geändert: {self._event_summary(ev)}"}

    def preview_delete_event(self, data: dict) -> dict:
        _cal, _href, _etag, ics = self.find(data.get("id", ""), "VEVENT")
        return {"vorschau": "Löschen: " + self._event_summary(self._master(ics, "VEVENT", data["id"]))}

    def delete_event(self, id: str) -> dict:
        _cal, href, etag, ics = self.find(id, "VEVENT")
        text = self._event_summary(self._master(ics, "VEVENT", id))
        self._delete(href, etag)
        return {"ok": f"Gelöscht: {text}", "hinweis": "Liegt im Papierkorb des Nextcloud-Kalenders."}

    # =============================================================== Aufgaben
    def add_task(self, title: str, due: str = "", list: str = "", priority: int = 0) -> dict:
        import icalendar

        cal = self.calendar_for(list, "VTODO")
        todo = icalendar.Todo()
        uid = f"{uuid.uuid4()}@astra"
        todo.add("uid", uid)
        todo.add("dtstamp", datetime.now(timezone.utc))
        todo.add("summary", title)
        todo.add("status", "NEEDS-ACTION")
        if due:
            todo.add("due", self.parse_time(due)[0])
        if priority:
            todo.add("priority", max(1, min(9, int(priority))))
        ics = self._new_calendar()
        ics.add_component(todo)
        self._put_ics(cal["href"].rstrip("/") + f"/{uid.split('@')[0]}.ics", self._finish(ics), new=True)
        return {"ok": f"Aufgabe „{title}“ angelegt ({cal['name']}).", "id": uid}

    def preview_add_task(self, data: dict) -> dict:
        cal = self.calendar_for(data.get("list", ""), "VTODO")
        due = f", fällig {data['due']}" if data.get("due") else ""
        return {"vorschau": f"Neue Aufgabe „{data.get('title')}“ in {cal['name']}{due}"}

    def complete_task(self, id: str) -> dict:
        _cal, href, etag, ics = self.find(id, "VTODO")
        todo = self._master(ics, "VTODO", id)
        for key in ("STATUS", "COMPLETED", "PERCENT-COMPLETE"):
            todo.pop(key, None)
        todo.add("status", "COMPLETED")
        todo.add("completed", datetime.now(timezone.utc))
        todo.add("percent-complete", 100)
        self._put_ics(href, ics, etag)
        return {"ok": f"Erledigt: {todo.get('SUMMARY')}"}

    def preview_task(self, data: dict) -> dict:
        _cal, _href, _etag, ics = self.find(data.get("id", ""), "VTODO")
        return {"aufgabe": str(self._master(ics, "VTODO", data["id"]).get("SUMMARY", ""))}

    def delete_task(self, id: str) -> dict:
        _cal, href, etag, ics = self.find(id, "VTODO")
        title = str(self._master(ics, "VTODO", id).get("SUMMARY", ""))
        self._delete(href, etag)
        return {"ok": f"Aufgabe „{title}“ gelöscht."}

    # ================================================================ Notizen
    def _json(self, method: str, path: str, payload: Any = None, headers: dict | None = None) -> tuple[Any, dict]:
        body = json.dumps(payload).encode() if payload is not None else None
        _s, data, hdrs = self.client.request(method, path, body, {"Content-Type": "application/json",
                                                                 **(headers or {})})
        self.invalidate()
        return (json.loads(data) if data else None), {k.lower(): v for k, v in hdrs.items()}

    def create_note(self, title: str, content: str, category: str = "") -> dict:
        note, _ = self._json("POST", NOTES, {"title": title, "content": content, "category": category})
        return {"ok": f"Notiz „{title}“ angelegt.", "id": (note or {}).get("id")}

    def _note(self, note_id: int) -> tuple[dict, str]:
        _s, data, hdrs = self.client.request("GET", f"{NOTES}/{int(note_id)}")
        etag = {k.lower(): v for k, v in hdrs.items()}.get("etag", "")
        return json.loads(data), etag

    def preview_update_note(self, data: dict) -> dict:
        note, _ = self._note(data.get("note_id", 0))
        after = data.get("content") if data.get("content") is not None else note.get("content", "")
        if data.get("append"):
            after = note.get("content", "").rstrip("\n") + "\n" + str(data.get("content", ""))
        return {"titel": data.get("title") or note.get("title"), "vorher": _clip(note.get("content", "")),
                "nachher": _clip(after)}

    def update_note(self, note_id: int, content: str = "", title: str = "", append: bool = False) -> dict:
        note, etag = self._note(note_id)
        if not etag:
            raise NextcloudError("Ohne Versionskennung (ETag) wird nichts überschrieben.")
        new = dict(note)
        if content:
            new["content"] = (note.get("content", "").rstrip("\n") + "\n" + content) if append else content
        if title:
            new["title"] = title
        self._json("PUT", f"{NOTES}/{int(note_id)}", {k: new[k] for k in ("title", "content", "category") if k in new},
                   {"If-Match": etag})
        return {"ok": f"Notiz „{new.get('title')}“ geändert."}

    def preview_note(self, data: dict) -> dict:
        note, _ = self._note(data.get("note_id", 0))
        return {"notiz": note.get("title"), "inhalt": _clip(note.get("content", ""))}

    def delete_note(self, note_id: int) -> dict:
        note, _etag = self._note(note_id)
        self._json("DELETE", f"{NOTES}/{int(note_id)}")
        return {"ok": f"Notiz „{note.get('title')}“ gelöscht."}

    # =================================================================== Deck
    def _board_stack(self, board: str, stack: str) -> tuple[dict, dict]:
        boards = [b for b in self.client.get_json(f"{DECK}/boards") or []
                  if not b.get("archived") and not b.get("deletedAt")]
        b = _pick(boards, board, "Board")
        stacks = self.client.get_json(f"{DECK}/boards/{b['id']}/stacks") or []
        return b, _pick(stacks, stack, "Stapel")

    def create_deck_card(self, board: str, stack: str, title: str, description: str = "", due: str = "") -> dict:
        b, st = self._board_stack(board, stack)
        payload: dict[str, Any] = {"title": title, "type": "plain", "order": 999, "description": description}
        if due:
            when, _ = self.parse_time(due)
            payload["duedate"] = (when if isinstance(when, datetime) else
                                  datetime.combine(when, datetime.min.time(), self.tz)).isoformat()
        card, _ = self._json("POST", f"{DECK}/boards/{b['id']}/stacks/{st['id']}/cards", payload)
        return {"ok": f"Karte „{title}“ in {b['title']} / {st['title']} angelegt.", "id": (card or {}).get("id")}

    def _find_card(self, card_id: int, board: str = "") -> tuple[dict, dict, dict]:
        for b in self.client.get_json(f"{DECK}/boards") or []:
            if board and board.lower() not in str(b.get("title", "")).lower():
                continue
            for st in self.client.get_json(f"{DECK}/boards/{b['id']}/stacks") or []:
                for c in st.get("cards") or []:
                    if int(c.get("id", -1)) == int(card_id):
                        return b, st, c
        raise NextcloudError(f"Keine Karte mit ID {card_id}.")

    def preview_move_card(self, data: dict) -> dict:
        b, st, c = self._find_card(data.get("card_id", 0), data.get("board", ""))
        target = _pick(self.client.get_json(f"{DECK}/boards/{b['id']}/stacks") or [], data.get("to_stack", ""),
                       "Stapel")
        return {"karte": c.get("title"), "vorher": st.get("title"), "nachher": target.get("title")}

    def move_deck_card(self, card_id: int, to_stack: str, board: str = "") -> dict:
        b, st, c = self._find_card(card_id, board)
        target = _pick(self.client.get_json(f"{DECK}/boards/{b['id']}/stacks") or [], to_stack, "Stapel")
        self._json("PUT", f"{DECK}/boards/{b['id']}/stacks/{st['id']}/cards/{c['id']}/reorder",
                   {"order": 0, "stackId": target["id"]})
        return {"ok": f"Karte „{c.get('title')}“: {st.get('title')} → {target.get('title')}."}

    # ================================================================ Dateien
    def _file_url(self, path: str) -> tuple[str, str]:
        clean = check_folder(path, self.s.folders())
        if clean == "/":
            raise NextcloudError("Bitte einen Dateipfad angeben.")
        return clean, f"{self.client.base}/remote.php/dav/files/{self.client.user}{urllib.parse.quote(clean)}"

    def upload_file(self, path: str, content: str, overwrite: bool = False) -> dict:
        clean, url = self._file_url(path)
        if not clean.lower().endswith(TEXT_TYPES):
            raise NextcloudError("Nur Textdateien (txt, md, csv …) können angelegt werden.")
        headers = {"Content-Type": "text/plain; charset=utf-8"}
        if not overwrite:
            headers["If-None-Match"] = "*"
        self.client.request("PUT", url, content.encode("utf-8"), headers)
        self.invalidate()
        return {"ok": f"Datei {clean} gespeichert."}

    def move_file(self, path: str, target: str) -> dict:
        clean, url = self._file_url(path)
        dest, dest_url = self._file_url(target)
        self.client.request("MOVE", url, None, {"Destination": dest_url, "Overwrite": "F"})
        self.invalidate()
        return {"ok": f"Verschoben: {clean} → {dest}"}

    def delete_file(self, path: str) -> dict:
        clean, url = self._file_url(path)
        self.client.request("DELETE", url)
        self.invalidate()
        return {"ok": f"Gelöscht: {clean}", "hinweis": "Liegt im Nextcloud-Papierkorb und ist wiederherstellbar."}


def _xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _clip(text: str, limit: int = 600) -> str:
    return text if len(text) <= limit else text[:limit] + " …"


def _pick(items: list[dict], name: str, what: str) -> dict:
    name = (name or "").strip().lower()
    exact = [i for i in items if str(i.get("title", "")).lower() == name]
    partial = [i for i in items if name and name in str(i.get("title", "")).lower()]
    found = exact or partial
    if len(found) != 1:
        names = ", ".join(str(i.get("title")) for i in items)
        raise NextcloudError(f"{what} '{name}' nicht eindeutig gefunden (vorhanden: {names}).")
    return found[0]

