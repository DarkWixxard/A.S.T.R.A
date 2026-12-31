"""Nextcloud-Suche: findet Dateien, Ordner und Notizen und zeigt sie im Recherche-Dashboard."""

from __future__ import annotations

import base64
import json
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from astra.config import Config
from astra.integrations.nextcloud import DavClient, NextcloudService, register_nextcloud_tools
from astra.integrations.nextcloud.search import search_words
from astra.research import ResearchManager
from astra.tools.registry import ToolRegistry

ROOT = "/remote.php/dav/files/astra"
FILES = {  # Pfad -> Datei-ID; "/" am Ende = Ordner
    "/ASTRA/": 1, "/ASTRA/Python Cheatsheet.pdf": 2, "/ASTRA/Einkauf.txt": 3,
    "/ASTRA/Cheat_Sheets/": 4, "/ASTRA/Cheat_Sheets/git.png": 5, "/ASTRA/Cheat_Sheets/alt/": 6,
    "/ASTRA/Cheat_Sheets/alt/vim & co.md": 7, "/Privat/": 8, "/Privat/Cheat Sheet geheim.pdf": 9,
}
NOTES = [{"id": 7, "title": "Einkauf", "category": "", "content": "Milch"},
         {"id": 8, "title": "Lernen", "category": "Schule", "content": "Neues Cheat Sheet für SQL schreiben"},
         {"id": 9, "title": "Cheat-Sheet Docker", "category": "IT", "content": "docker ps"}]


class Fake(BaseHTTPRequestHandler):
    can_search = True
    notes_app = True
    password = "richtig"

    def log_message(self, *args):
        pass

    def _send(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _multi(self, paths):
        out = "".join(
            f"<d:response><d:href>{urllib.parse.quote(ROOT + p)}</d:href><d:propstat><d:prop>"
            f"<oc:fileid>{FILES[p]}</oc:fileid><oc:size>2048</oc:size>"
            "<d:getlastmodified>Mon, 05 Oct 2026 10:00:00 GMT</d:getlastmodified><d:resourcetype>"
            f"{'<d:collection/>' if p.endswith('/') else ''}</d:resourcetype></d:prop>"
            "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>" for p in paths)
        self._send(207, f'<d:multistatus xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">{out}'
                        "</d:multistatus>".encode())

    def _handle(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        expected = "Basic " + base64.b64encode(f"astra:{self.password}".encode()).decode()
        if self.headers.get("Authorization") != expected:
            return self._send(401)
        if self.command == "SEARCH":
            if not self.can_search:
                return self._send(501)
            ET.fromstring(body)      # muss gültiges XML sein
            words = re.findall(r"<d:literal>%(.*?)%</d:literal>", body.decode())
            return self._multi([p for p in FILES
                                if all(w in p.strip("/").rsplit("/", 1)[-1].lower() for w in words)])
        if self.command == "PROPFIND":
            folder = urllib.parse.unquote(self.path).removeprefix(ROOT)
            if folder != "/" and folder not in FILES:
                return self._send(404)
            children = [p for p in FILES if p.startswith(folder) and "/" not in p[len(folder):].strip("/")]
            return self._multi(children)
        if self.path == "/index.php/apps/notes/api/v1/notes" and self.notes_app:
            return self._send(200, json.dumps(NOTES).encode())
        return self._send(404)

    do_GET = do_PROPFIND = do_SEARCH = _handle


@pytest.fixture()
def url(monkeypatch):
    monkeypatch.setattr(Fake, "can_search", True)
    monkeypatch.setattr(Fake, "notes_app", True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _service(url, tmp_path, password="richtig", folders=("/ASTRA",)):
    return NextcloudService(DavClient(url, "astra", password, allow_http=True),
                            {"folders": list(folders)}, tmp_path / "cache")


def _tool(service, tmp_path):
    cfg = Config()
    cfg.data["research"]["path"] = str(tmp_path / "research")
    events: list[dict] = []
    research = ResearchManager(cfg, emit=events.append)
    registry = ToolRegistry()
    register_nextcloud_tools(registry, service, research)
    return registry, events, research


def test_search_words_ignores_plural():
    assert search_words("Cheat Sheets") == ["cheat", "sheet"]
    assert search_words("Rechnungen") == ["rechnung"]
    assert search_words("<&%_") == []


@pytest.mark.parametrize("server_search", [True, False])
def test_finds_files_folders_and_notes(url, tmp_path, monkeypatch, server_search):
    monkeypatch.setattr(Fake, "can_search", server_search)
    result = _service(url, tmp_path).search("Cheat Sheets")
    assert {f["pfad"] for f in result["dateien"]} == {
        "/ASTRA/Python Cheatsheet.pdf", "/ASTRA/Cheat_Sheets", "/ASTRA/Cheat_Sheets/git.png",
        "/ASTRA/Cheat_Sheets/alt", "/ASTRA/Cheat_Sheets/alt/vim & co.md"}    # nichts aus /Privat
    assert [n["id"] for n in result["notizen"]] == [9, 8]     # Titel vor Text
    assert result["hinweise"] == []


@pytest.mark.parametrize("server_search", [True, False])
def test_without_folder_limit_everything_is_searched(url, tmp_path, monkeypatch, server_search):
    monkeypatch.setattr(Fake, "can_search", server_search)
    result = _service(url, tmp_path, folders=()).search("cheat sheet")
    assert "/Privat/Cheat Sheet geheim.pdf" in {f["pfad"] for f in result["dateien"]}


def test_dashboard_shows_every_hit(url, tmp_path):
    registry, events, research = _tool(_service(url, tmp_path), tmp_path)
    text, is_error = registry.execute("nc_search", {"query": "Cheat Sheets"})
    assert not is_error and "git.png" in text and "docker ps" not in text   # Notiztext bleibt im HUD
    assert events[0]["type"] == "research_start" and events[0]["art"] == "nextcloud"
    assert events[-1]["type"] == "research_done" and events[-1]["fazit"] == ""   # nicht doppelt vorlesen
    blocks = [e["block"] for e in events if e["type"] == "research_block"]
    assert blocks[0]["wert"] == "7" and len(blocks) == 8
    pdf = next(b for b in blocks if b["titel"] == "Python Cheatsheet.pdf")
    assert pdf["label"] == "PDF" and "05.10.2026" in pdf["text"]
    assert pdf["quellen"] == [{"titel": "In Nextcloud öffnen", "url": f"{url}/index.php/f/2"}]
    assert research.history()[0]["thema"] == "Cheat Sheets"


def test_no_hits_and_missing_notes_app(url, tmp_path, monkeypatch):
    monkeypatch.setattr(Fake, "notes_app", False)
    registry, events, _ = _tool(_service(url, tmp_path), tmp_path)
    text, _err = registry.execute("nc_search", {"query": "Raumschiff"})
    assert json.loads(text)["anzahl"] == 0 and "Notizen konnte ich nicht" in text
    assert events[1]["block"]["titel"] == "Keine Treffer"


def test_wrong_password_names_user_and_restart(url, tmp_path):
    registry, events, _ = _tool(_service(url, tmp_path, password="alt-geheim"), tmp_path)
    text, _err = registry.execute("nc_search", {"query": "Cheat Sheets"})
    assert "„astra“" in text and "neu starten" in text and "alt-geheim" not in text
    assert events == []


def test_huge_tree_is_reported_as_incomplete(url, tmp_path, monkeypatch):
    monkeypatch.setattr(Fake, "can_search", False)
    monkeypatch.setattr("astra.integrations.nextcloud.search.MAX_REQUESTS", 1)
    assert "nicht vollständig" in _service(url, tmp_path).search("cheat")["hinweise"][0]
