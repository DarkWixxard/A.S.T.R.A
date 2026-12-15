"""Notizen (Notes-App), Deck-Karten und Dateien aus Nextcloud – nur lesen."""

from __future__ import annotations

import urllib.parse
from typing import Any

from .dav import DavClient, NextcloudError

MAX_TEXT = 15_000
TEXT_TYPES = (".txt", ".md", ".csv", ".json", ".log", ".ini", ".yaml", ".yml", ".xml", ".html", ".ics", ".vcf")


# ------------------------------------------------------------------ Notizen
def list_notes(client: DavClient) -> list[dict[str, Any]]:
    notes = client.get_json("/index.php/apps/notes/api/v1/notes?exclude=content") or []
    return [{"id": n.get("id"), "titel": n.get("title", ""), "kategorie": n.get("category", ""),
             "geaendert": n.get("modified")} for n in notes]


def read_note(client: DavClient, note_id: int) -> dict[str, Any]:
    n = client.get_json(f"/index.php/apps/notes/api/v1/notes/{int(note_id)}") or {}
    content = n.get("content", "")
    if len(content) > MAX_TEXT:
        content = content[:MAX_TEXT] + "\n[... gekürzt]"
    return {"id": n.get("id"), "titel": n.get("title", ""), "kategorie": n.get("category", ""), "inhalt": content}


# --------------------------------------------------------------------- Deck
def deck_cards(client: DavClient, board: str = "", stack: str = "") -> list[dict[str, Any]]:
    boards = client.get_json("/index.php/apps/deck/api/v1.0/boards") or []
    out = []
    for b in boards:
        if b.get("archived") or b.get("deletedAt"):
            continue
        if board and board.lower() not in str(b.get("title", "")).lower():
            continue
        for s in client.get_json(f"/index.php/apps/deck/api/v1.0/boards/{b['id']}/stacks") or []:
            if stack and stack.lower() not in str(s.get("title", "")).lower():
                continue
            for c in s.get("cards") or []:
                if c.get("archived") or c.get("deletedAt"):
                    continue
                card = {"board": b.get("title"), "stapel": s.get("title"), "titel": c.get("title"),
                        "id": c.get("id")}
                if c.get("duedate"):
                    card["faellig"] = c["duedate"]
                if c.get("description"):
                    card["beschreibung"] = str(c["description"])[:500]
                if c.get("labels"):
                    card["labels"] = [lbl.get("title") for lbl in c["labels"]]
                out.append(card)
    return out


# ------------------------------------------------------------------- Dateien
def _files_root(client: DavClient) -> str:
    return f"/remote.php/dav/files/{client.user}"


def check_folder(path: str, allowed: list[str]) -> str:
    """Normalisiert einen Pfad und prüft ihn gegen nextcloud.folders (leer = alles Freigegebene)."""
    clean = "/" + "/".join(p for p in path.replace("\\", "/").split("/") if p not in ("", "."))
    if "/../" in clean + "/" :
        raise NextcloudError("Pfade mit '..' sind nicht erlaubt.")
    if allowed and not any(clean == "/" + a.strip("/") or clean.startswith("/" + a.strip("/") + "/")
                           for a in allowed):
        if clean != "/":
            raise NextcloudError(f"Ordner nicht freigegeben (erlaubt: {', '.join(allowed)}).")
    return clean


def list_files(client: DavClient, folder: str, allowed: list[str]) -> list[dict[str, Any]]:
    clean = check_folder(folder, allowed)
    root = _files_root(client)
    items = client.propfind(root + urllib.parse.quote(clean.rstrip("/") + "/"),
                            "<d:resourcetype/><d:getcontentlength/><d:getlastmodified/><oc:size/>")
    out = []
    for r in items[1:]:  # erster Eintrag ist der Ordner selbst
        rel = r.href.split(root, 1)[-1].rstrip("/")
        is_dir = "collection" in (r.props.get("resourcetype") or [])
        if clean == "/" and allowed and not any(rel.strip("/").startswith(a.strip("/")) for a in allowed):
            continue
        out.append({"name": rel.rsplit("/", 1)[-1] + ("/" if is_dir else ""), "pfad": rel,
                    "groesse_kb": round(int(r.props.get("size") or r.props.get("getcontentlength") or 0) / 1024, 1),
                    "geaendert": r.props.get("getlastmodified", "")})
    return out


def read_file(client: DavClient, path: str, allowed: list[str]) -> dict[str, Any]:
    clean = check_folder(path, allowed)
    if not clean.lower().endswith(TEXT_TYPES):
        return {"fehler": "Nur Textdateien können gelesen werden.", "pfad": clean}
    data = client.get(_files_root(client) + urllib.parse.quote(clean))
    text = data.decode("utf-8", errors="replace")
    total = len(text)
    if total > MAX_TEXT:
        text = text[:MAX_TEXT] + f"\n[... gekürzt, {total} Zeichen]"
    return {"pfad": clean, "inhalt": text}
