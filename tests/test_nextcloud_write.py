"""Nextcloud schreiben (3.7) gegen einen nachgebauten Server mit Speicher und ETags."""

from __future__ import annotations

import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("icalendar")

import icalendar  # noqa: E402

from astra.brain_local import LocalBrain  # noqa: E402
from astra.config import load_config  # noqa: E402
from astra.integrations.nextcloud import DavClient, NextcloudService, NextcloudWriter  # noqa: E402
from astra.integrations.nextcloud.dav import NextcloudConflict, NextcloudError  # noqa: E402
from astra.integrations.nextcloud.tools import register_nextcloud_tools, register_nextcloud_write_tools  # noqa: E402
from astra.memory import Memory  # noqa: E402
from astra.tools import build_registry  # noqa: E402
from tests.test_local import FakeOllama, text, tool_call  # noqa: E402

PASSWORD = "app-pw-123"
TZ = ZoneInfo("Europe/Berlin")
BASE = "/remote.php/dav/calendars/astra/"
WRITES = ("PUT", "DELETE", "POST", "MOVE")

EXISTING = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:test
BEGIN:VEVENT
UID:zahnarzt-1
DTSTAMP:20261201T100000Z
DTSTART;TZID=Europe/Berlin:20270112T150000
DTEND;TZID=Europe/Berlin:20270112T160000
SUMMARY:Zahnarzt
END:VEVENT
END:VCALENDAR
"""
TODO = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:test
BEGIN:VTODO
UID:steuer-1
DTSTAMP:20261201T100000Z
SUMMARY:Steuer machen
STATUS:NEEDS-ACTION
END:VTODO
END:VCALENDAR
"""


class Store:
    def __init__(self):
        self.objects = {BASE + "privat/zahnarzt-1.ics": [EXISTING, '"e1"'],
                        BASE + "aufgaben/steuer-1.ics": [TODO, '"t1"']}
        self.notes = {7: {"id": 7, "title": "Einkauf", "content": "Milch", "category": "", "etag": '"n1"'}}
        self.cards = {"Offen": [{"id": 3, "title": "ASTRA bauen"}], "Erledigt": []}
        self.files = {"/ASTRA/alt.md": b"alt"}
        self.log: list[tuple[str, str]] = []
        self.counter = 1


STORE = Store()


def ms(*parts):
    return ('<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav" '
            'xmlns:cs="http://calendarserver.org/ns/">' + "".join(parts) + "</d:multistatus>").encode()


def resp(href, props):
    return (f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>{props}</d:prop>"
            "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>")


def cal_entry(name, display, comp, subscribed=False):
    rtype = "<cs:subscribed/>" if subscribed else "<c:calendar/>"
    return resp(BASE + name + "/", f"<d:displayname>{display}</d:displayname><d:resourcetype><d:collection/>"
                f"{rtype}</d:resourcetype><c:supported-calendar-component-set><c:comp name=\"{comp}\"/>"
                "</c:supported-calendar-component-set>")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _body(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))

    def _send(self, status, body=b"", ctype="application/xml", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self):
        ok = self.headers.get("Authorization") == "Basic " + base64.b64encode(f"astra:{PASSWORD}".encode()).decode()
        if not ok:
            self._send(401)
        return ok

    def handle_any(self, method):
        body = self._body()
        if not self._auth():
            return
        STORE.log.append((method, self.path))
        path = self.path.split("?")[0]
        if path.startswith(BASE):
            return self.dav(method, path, body)
        if path.startswith("/index.php/apps/notes"):
            return self.notes(method, path, body)
        if path.startswith("/index.php/apps/deck"):
            return self.deck(method, path, body)
        if path.startswith("/remote.php/dav/files/astra"):
            return self.files(method, path[len("/remote.php/dav/files/astra"):])
        self._send(404)

    do_GET = lambda self: self.handle_any("GET")  # noqa: E731
    do_PUT = lambda self: self.handle_any("PUT")  # noqa: E731
    do_POST = lambda self: self.handle_any("POST")  # noqa: E731
    do_DELETE = lambda self: self.handle_any("DELETE")  # noqa: E731
    do_PROPFIND = lambda self: self.handle_any("PROPFIND")  # noqa: E731
    do_REPORT = lambda self: self.handle_any("REPORT")  # noqa: E731
    do_MOVE = lambda self: self.handle_any("MOVE")  # noqa: E731

    def dav(self, method, path, body):
        if method == "PROPFIND":
            return self._send(207, ms(resp(BASE, "<d:resourcetype><d:collection/></d:resourcetype>"),
                                      cal_entry("privat", "Privat", "VEVENT"),
                                      cal_entry("google", "Google", "VEVENT", subscribed=True),
                                      cal_entry("aufgaben", "Aufgaben", "VTODO")))
        if method == "REPORT":
            uid = re.search(rb'<c:text-match[^>]*>([^<]+)</c:text-match>', body)
            items = [(h, o) for h, o in STORE.objects.items() if h.startswith(path)
                     and (not uid or f"UID:{uid.group(1).decode()}" in o[0])]
            return self._send(207, ms(*[resp(h, f"<d:getetag>{o[1]}</d:getetag><c:calendar-data><![CDATA[{o[0]}]]>"
                                                  "</c:calendar-data>") for h, o in items]))
        if path.startswith(BASE + "google/"):
            return self._send(403)
        current = STORE.objects.get(path)
        if method == "PUT":
            if self.headers.get("If-None-Match") == "*" and current:
                return self._send(412)
            if current and self.headers.get("If-Match") != current[1]:
                return self._send(412)
            STORE.counter += 1
            STORE.objects[path] = [body.decode(), f'"e{STORE.counter}"']
            return self._send(201 if not current else 204)
        if method == "DELETE":
            if not current:
                return self._send(404)
            if self.headers.get("If-Match") != current[1]:
                return self._send(412)
            del STORE.objects[path]
            return self._send(204)
        self._send(405)

    def notes(self, method, path, body):
        m = re.search(r"/notes/(\d+)$", path)
        if method == "POST":
            data = json.loads(body)
            new_id = max(STORE.notes) + 1
            STORE.notes[new_id] = {"id": new_id, **data, "etag": '"n9"'}
            return self._send(200, json.dumps(STORE.notes[new_id]).encode(), "application/json")
        note = STORE.notes.get(int(m.group(1))) if m else None
        if not note:
            return self._send(404)
        if method == "GET":
            return self._send(200, json.dumps(note).encode(), "application/json", {"ETag": note["etag"]})
        if method == "PUT":
            if self.headers.get("If-Match") != note["etag"]:
                return self._send(412)
            note.update(json.loads(body))
            note["etag"] = '"n2"'
            return self._send(200, json.dumps(note).encode(), "application/json")
        if method == "DELETE":
            del STORE.notes[note["id"]]
            return self._send(200, b"{}", "application/json")

    def deck(self, method, path, body):
        stacks = [{"id": i + 1, "title": t, "cards": c} for i, (t, c) in enumerate(STORE.cards.items())]
        if path.endswith("/boards") and method == "GET":
            return self._send(200, json.dumps([{"id": 1, "title": "Projekte"}]).encode(), "application/json")
        if path.endswith("/boards/1/stacks"):
            return self._send(200, json.dumps(stacks).encode(), "application/json")
        m = re.search(r"/stacks/(\d+)/cards$", path)
        if m and method == "POST":
            card = {"id": 50, **json.loads(body)}
            list(STORE.cards.values())[int(m.group(1)) - 1].append(card)
            return self._send(200, json.dumps(card).encode(), "application/json")
        m = re.search(r"/stacks/(\d+)/cards/(\d+)/reorder$", path)
        if m and method == "PUT":
            target = json.loads(body)["stackId"]
            for cards in STORE.cards.values():
                for c in list(cards):
                    if c["id"] == int(m.group(2)):
                        cards.remove(c)
                        list(STORE.cards.values())[target - 1].append(c)
            return self._send(200, b"[]", "application/json")
        self._send(404)

    def files(self, method, path):
        from urllib.parse import unquote

        path = unquote(path)
        if method == "PUT":
            if self.headers.get("If-None-Match") == "*" and path in STORE.files:
                return self._send(412)
            STORE.files[path] = b"neu"
            return self._send(201)
        if method == "MOVE":
            dest = unquote(self.headers["Destination"].split("/remote.php/dav/files/astra", 1)[1])
            STORE.files[dest] = STORE.files.pop(path)
            return self._send(201)
        if method == "DELETE":
            STORE.files.pop(path, None)
            return self._send(204)
        self._send(404)


@pytest.fixture()
def writer(tmp_path):
    global STORE
    STORE = Store()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    client = DavClient(f"http://127.0.0.1:{httpd.server_address[1]}", "astra", PASSWORD, allow_http=True)
    service = NextcloudService(client, {"folders": ["/ASTRA"], "refresh_minutes": 0, "write_calendar": "Privat"},
                               tmp_path / "cache")
    yield NextcloudWriter(service)
    httpd.shutdown()


def writes():
    return [entry for entry in STORE.log if entry[0] in WRITES]


def vevent(href):
    return icalendar.Calendar.from_ical(STORE.objects[href][0]).walk("VEVENT")[0]


def test_add_event_with_timezone_and_overlap(writer):
    out = writer.add_event("Kontrolle", "2027-01-12T15:30", duration_minutes=30, location="Praxis")
    href = [h for h in STORE.objects if out["id"].split("@")[0] in h][0]
    ev = vevent(href)
    assert ev.get("DTSTART").dt.isoformat() == "2027-01-12T15:30:00+01:00"
    assert str(ev.get("DTSTART").params.get("TZID")) == "Europe/Berlin"
    assert ev.get("ATTENDEE") is None  # keine Einladungen
    assert "Zahnarzt" in out["hinweis"]  # Überschneidung erkannt
    assert "VTIMEZONE" in STORE.objects[href][0]


def test_all_day_event(writer):
    out = writer.add_event("Urlaub", "2027-07-01", end="2027-07-03")
    ev = vevent([h for h in STORE.objects if out["id"].split("@")[0] in h][0])
    assert str(ev.get("DTSTART").dt) == "2027-07-01" and str(ev.get("DTEND").dt) == "2027-07-04"
    assert "ganztägig" in out["ok"]


def test_subscription_is_read_only(writer):
    with pytest.raises(NextcloudError, match="Abonnement"):
        writer.add_event("X", "2027-01-01T10:00", calendar="Google")
    assert not writes()


def test_update_uses_etag_and_detects_conflict(writer):
    preview = writer.preview_update_event({"id": "zahnarzt-1", "start": "2027-01-13T09:00"})
    assert "12.01.2027 15:00" in preview["vorher"] and "13.01.2027 09:00" in preview["nachher"]
    writer.update_event("zahnarzt-1", start="2027-01-13T09:00")
    ev = vevent(BASE + "privat/zahnarzt-1.ics")
    assert ev.get("DTEND").dt.hour == 10 and int(ev.get("SEQUENCE")) == 1  # Dauer bleibt
    # Jemand ändert den Termin am Handy, während ASTRA noch die alte Version hat
    original_find = writer.find

    def stale_find(uid, comp):
        cal, href, etag, ics = original_find(uid, comp)
        STORE.objects[href][1] = '"vom-handy"'
        return cal, href, etag, ics

    writer.find = stale_find
    with pytest.raises(NextcloudConflict):
        writer.update_event("zahnarzt-1", title="Überschrieben?")
    assert "Überschrieben" not in STORE.objects[BASE + "privat/zahnarzt-1.ics"][0]


def test_delete_event_with_etag(writer):
    assert "Zahnarzt" in writer.preview_delete_event({"id": "zahnarzt-1"})["vorschau"]
    out = writer.delete_event("zahnarzt-1")
    assert BASE + "privat/zahnarzt-1.ics" not in STORE.objects and "Papierkorb" in out["hinweis"]
    assert ("DELETE", BASE + "privat/zahnarzt-1.ics") in [(m, p) for m, p in STORE.log]


def test_tasks(writer):
    out = writer.add_task("Reifen wechseln", due="2027-03-01")
    assert out["id"] and any("Reifen" in o[0] for o in STORE.objects.values())
    writer.complete_task("steuer-1")
    todo = icalendar.Calendar.from_ical(STORE.objects[BASE + "aufgaben/steuer-1.ics"][0]).walk("VTODO")[0]
    assert str(todo.get("STATUS")) == "COMPLETED" and todo.get("COMPLETED") is not None
    writer.delete_task("steuer-1")
    assert BASE + "aufgaben/steuer-1.ics" not in STORE.objects


def test_notes_deck_files(writer):
    writer.create_note("Urlaub", "Pass mitnehmen")
    assert any(n["title"] == "Urlaub" for n in STORE.notes.values())
    preview = writer.preview_update_note({"note_id": 7, "content": "Brot", "append": True})
    assert preview["vorher"] == "Milch" and preview["nachher"] == "Milch\nBrot"
    writer.update_note(7, "Brot", append=True)
    assert STORE.notes[7]["content"] == "Milch\nBrot"
    STORE.notes[7]["etag"] = '"geaendert"'
    writer.update_note(7, "Käse")  # holt das aktuelle ETag selbst
    writer.delete_note(7)
    assert 7 not in STORE.notes

    writer.create_deck_card("Projekte", "Offen", "Neue Karte")
    assert STORE.cards["Offen"][-1]["title"] == "Neue Karte"
    assert writer.preview_move_card({"card_id": 3, "to_stack": "erledigt"}) == \
        {"karte": "ASTRA bauen", "vorher": "Offen", "nachher": "Erledigt"}
    writer.move_deck_card(3, "Erledigt")
    assert STORE.cards["Erledigt"][0]["id"] == 3

    writer.upload_file("/ASTRA/neu.md", "# Hallo")
    with pytest.raises(NextcloudConflict):
        writer.upload_file("/ASTRA/neu.md", "nochmal")  # nichts überschreiben ohne overwrite
    writer.move_file("/ASTRA/neu.md", "/ASTRA/umbenannt.md")
    assert "/ASTRA/umbenannt.md" in STORE.files
    writer.delete_file("/ASTRA/umbenannt.md")
    with pytest.raises(NextcloudError, match="nicht freigegeben"):
        writer.delete_file("/Privat/geheim.txt")


def test_declined_confirmation_writes_nothing(writer, tmp_path):
    cfg = load_config()
    cfg.data["provider"] = "ollama"
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "m.json")
    cfg.data["memory"]["auto_extract"] = False
    cfg.data["ollama"]["web_search"] = False
    memory = Memory(Path(cfg.memory["path"]))
    registry = build_registry(cfg, memory, notify=lambda _t: None)
    register_nextcloud_tools(registry, writer.s)
    register_nextcloud_write_tools(registry, writer)
    brain = LocalBrain(cfg, registry, memory, transport=FakeOllama([
        tool_call("add_event", {"title": "Zahnarzt", "start": "2027-01-12T15:00"}), text("Ok, nicht eingetragen."),
        tool_call("delete_event", {"id": "zahnarzt-1"}), text("Ok.")]))
    asked = []
    brain.ask("Trag Zahnarzt ein", confirm=lambda n, d: asked.append((n, d)) or False)
    brain.ask("Lösch den Zahnarzt", confirm=lambda n, d: asked.append((n, d)) or False)
    assert [a[0] for a in asked] == ["add_event", "delete_event"]
    assert "achtung_ueberschneidung" in asked[0][1]  # Vorschau in der Rückfrage
    assert "Zahnarzt" in asked[1][1]["vorschau"]
    assert writes() == []
    assert all(registry.get(n).confirm for n in ("add_event", "update_event", "delete_event", "add_task",
                                                  "complete_task", "delete_task", "create_note", "update_note",
                                                  "delete_note", "create_deck_card", "move_deck_card",
                                                  "nc_upload_file", "nc_move_file", "nc_delete_file"))


def test_write_tools_only_when_enabled(monkeypatch, tmp_path):
    cfg = load_config()
    cfg.data["nextcloud"]["url"] = "https://cloud.example.de"
    cfg.data["memory"]["path"] = str(tmp_path / "m.json")
    monkeypatch.setenv("NEXTCLOUD_APP_PASSWORD", PASSWORD)
    memory = Memory(Path(cfg.memory["path"]))
    assert build_registry(cfg, memory, notify=lambda _t: None).get("add_event") is None
    cfg.data["nextcloud"]["write"] = True
    assert build_registry(cfg, memory, notify=lambda _t: None).get("add_event") is not None
