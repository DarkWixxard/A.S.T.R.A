"""Suche in der Nextcloud nach Datei-, Ordner- und Notiznamen (Notizen auch im Text) – nur lesen.

Dateien: zuerst eine einzige WebDAV-SEARCH-Anfrage über alles; kann der Server das nicht,
werden die Ordner der Reihe nach durchgesehen. Passt ein Ordnername, zählt auch sein Inhalt
als Treffer. Es gelten dieselben Ordner-Grenzen wie beim Auflisten (``nextcloud.folders``).
"""

from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections import deque
from typing import Any

from .apps import _files_root
from .dav import DavClient, DavResponse, NextcloudAuthError, NextcloudError, _xmlns

MAX_RESULTS = 500     # so viele Treffer liefert der Server höchstens
MAX_REQUESTS = 150    # so viele Ordner werden höchstens einzeln durchgesehen
_PROPS = "<oc:fileid/><d:resourcetype/><d:getcontentlength/><d:getlastmodified/><oc:size/>"


def search_words(query: str) -> list[str]:
    """Suchwörter ohne Mehrzahl-Endung: „Cheat Sheets“ findet auch „cheatsheet.pdf“ und „Cheat-Sheet“."""
    out = []
    for word in re.findall(r"[^\W_]+", query.lower()):
        for ending, rest in (("en", 5), ("s", 4), ("n", 5), ("e", 5)):
            if word.endswith(ending) and len(word) - len(ending) >= rest:
                word = word[: -len(ending)]
                break
        if word not in out:
            out.append(word)
    return out


def matches(text: str, words: list[str]) -> bool:
    text = text.lower()
    return all(w in text for w in words)


def _entry(client: DavClient, r: DavResponse) -> dict[str, Any] | None:
    root = _files_root(client)
    if root not in r.href:
        return None
    path = "/" + r.href.split(root, 1)[-1].strip("/")
    if path == "/":
        return None
    fileid = str(r.props.get("fileid") or "")
    return {"name": path.rsplit("/", 1)[-1], "pfad": path,
            "ordner": "collection" in (r.props.get("resourcetype") or []),
            "groesse_kb": round(int(r.props.get("size") or r.props.get("getcontentlength") or 0) / 1024, 1),
            "geaendert": r.props.get("getlastmodified", ""),
            "url": f"{client.base}/index.php/f/{fileid}" if fileid.isdigit() else ""}


def _allowed(path: str, allowed: list[str]) -> bool:
    return not allowed or any(path == "/" + a.strip("/") or path.startswith("/" + a.strip("/") + "/")
                              or not a.strip("/") for a in allowed)


def _walk(client: DavClient, folders: list[str], budget: list[int]) -> list[dict[str, Any]]:
    """Inhalt der Ordner samt Unterordnern. ``budget[0]`` = noch erlaubte Anfragen (0 = abgebrochen)."""
    out: list[dict[str, Any]] = []
    queue, seen = deque(folders), set()
    first_error: NextcloudError | None = None
    while queue and budget[0] > 0:
        folder = "/" + queue.popleft().strip("/")
        if folder in seen:
            continue
        seen.add(folder)
        budget[0] -= 1
        try:
            items = client.propfind(_files_root(client) + urllib.parse.quote(folder.rstrip("/") + "/"), _PROPS)
        except NextcloudAuthError:
            raise
        except NextcloudError as exc:      # ein gesperrter Unterordner stoppt nicht die ganze Suche
            first_error = first_error or exc
            continue
        for item in items:
            entry = _entry(client, item)
            if entry is None or entry["pfad"] == folder:
                continue
            out.append(entry)
            if entry["ordner"]:
                queue.append(entry["pfad"])
    if queue:
        budget[0] = 0
    if first_error and not out:
        raise first_error
    return out


def _server_search(client: DavClient, words: list[str]) -> list[dict[str, Any]]:
    likes = "".join(f"<d:like><d:prop><d:displayname/></d:prop><d:literal>%{w}%</d:literal></d:like>"
                    for w in words)
    where = f"<d:and>{likes}</d:and>" if len(words) > 1 else likes
    body = (f'<?xml version="1.0" encoding="UTF-8"?><d:searchrequest {_xmlns()}><d:basicsearch>'
            f"<d:select><d:prop>{_PROPS}</d:prop></d:select>"
            f"<d:from><d:scope><d:href>/files/{urllib.parse.quote(client.user, safe='@')}</d:href>"
            "<d:depth>infinity</d:depth></d:scope></d:from>"
            f"<d:where>{where}</d:where><d:orderby/>"
            f"<d:limit><d:nresults>{MAX_RESULTS}</d:nresults></d:limit></d:basicsearch></d:searchrequest>")
    entries = [_entry(client, r) for r in client.search("/remote.php/dav/", body)]
    return [e for e in entries if e]


def search_files(client: DavClient, words: list[str], allowed: list[str]) -> tuple[list[dict[str, Any]], bool]:
    """Treffer in Dateien und Ordnern. Zweiter Wert: True = Suche war nicht vollständig."""
    budget = [MAX_REQUESTS]
    try:
        found = _server_search(client, words)
        incomplete = len(found) >= MAX_RESULTS
        # Dem Ergebnis des Servers nicht blind trauen (Namen und erlaubte Ordner selbst prüfen)
        found = [e for e in found if matches(e["name"], words) and _allowed(e["pfad"], allowed)]
        folders = [e["pfad"] for e in found if e["ordner"]]
        if folders:
            found += _walk(client, folders, budget)
    except NextcloudAuthError:
        raise
    except (NextcloudError, ET.ParseError):
        budget = [MAX_REQUESTS]
        incomplete = False
        everything = _walk(client, allowed or ["/"], budget)
        folders = [e["pfad"] for e in everything if e["ordner"] and matches(e["name"], words)]
        folders += [f for f in allowed if matches(f.rstrip("/").rsplit("/", 1)[-1], words)]
        found = [e for e in everything if matches(e["name"], words)
                 or (folders and _allowed(e["pfad"], folders))]
    unique = {e["pfad"]: e for e in found}
    return list(unique.values()), incomplete or budget[0] <= 0


def search_notes(client: DavClient, words: list[str]) -> list[dict[str, Any]]:
    out = []
    for n in client.get_json("/index.php/apps/notes/api/v1/notes") or []:
        title, category = str(n.get("title") or ""), str(n.get("category") or "")
        content = str(n.get("content") or "")
        if matches(f"{title}\n{category}\n{content}", words):
            out.append({"id": n.get("id"), "titel": title, "kategorie": category, "inhalt": content,
                        "url": f"{client.base}/index.php/apps/notes/note/{int(n.get('id') or 0)}"})
    # Treffer im Titel zuerst
    out.sort(key=lambda n: not matches(n["titel"], words))
    return out
