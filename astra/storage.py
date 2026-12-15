"""SQLite-Datenschicht (data/astra.db): gemeinsame Grundlage für Verlauf, Fakten,
Erinnerungen, Tasks und Benachrichtigungen.

Ein Prozess, eine Datei, keine zusätzlichen Pakete (``sqlite3`` ist Teil von Python).
Jeder Zugriff öffnet eine kurze Verbindung; das ist bei einer Person schnell genug und
funktioniert problemlos aus mehreren Threads (Web-HUD, Timer, Recherche).

Tabellen
  sessions       Gespräche (Kanal "web"/"cli"/"voice", Zusammenfassung älterer Runden)
  messages       Nachrichten eines Gesprächs in Reihenfolge (Inhalt als JSON)
  facts          Langzeitgedächtnis (früher data/memory.json)
  reminders      Erinnerungen (für den Scheduler, Phase 2.2)
  tasks          Hintergrund-Aufgaben (Phase 3.1)
  notifications  Benachrichtigungs-Ausgang (Phase 2.3)
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    channel    TEXT NOT NULL DEFAULT 'cli',
    title      TEXT NOT NULL DEFAULT '',
    summary    TEXT NOT NULL DEFAULT '',
    created    TEXT NOT NULL,
    updated    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_channel ON sessions(channel, updated);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, seq);
CREATE TABLE IF NOT EXISTS facts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    fact       TEXT NOT NULL,
    category   TEXT NOT NULL DEFAULT 'allgemein',
    created    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message    TEXT NOT NULL,
    due        TEXT NOT NULL,
    recurrence TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'offen',
    created    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    goal       TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'queued',
    state      TEXT NOT NULL DEFAULT '{}',
    result     TEXT NOT NULL DEFAULT '',
    created    TEXT NOT NULL,
    updated    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT '',
    created    TEXT NOT NULL,
    delivered  TEXT
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Storage:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                       (str(SCHEMA_VERSION),))

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Kurze Verbindung mit Transaktion (Commit bei Erfolg, Rollback bei Fehler)."""
        with self._lock:
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            try:
                with db:
                    yield db
            finally:
                db.close()

    # ------------------------------------------------------------------ Fakten
    def add_fact(self, fact: str, category: str, created: str | None = None) -> dict:
        created = created or _now()
        with self.connect() as db:
            cur = db.execute("INSERT INTO facts(fact, category, created) VALUES (?, ?, ?)",
                             (fact, category, created))
            return {"id": cur.lastrowid, "fact": fact, "category": category, "created": created}

    def delete_fact(self, fact_id: int) -> bool:
        with self.connect() as db:
            return db.execute("DELETE FROM facts WHERE id = ?", (fact_id,)).rowcount > 0

    def facts(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT id, fact, category, created FROM facts ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def import_facts(self, facts: list[dict]) -> int:
        """Übernimmt Fakten aus memory.json (IDs bleiben erhalten). Gibt die Anzahl zurück."""
        with self.connect() as db:
            for f in facts:
                db.execute(
                    "INSERT OR IGNORE INTO facts(id, fact, category, created) VALUES (?, ?, ?, ?)",
                    (f.get("id"), str(f.get("fact", "")).strip(), str(f.get("category") or "allgemein"),
                     str(f.get("created") or _now())),
                )
            return len(facts)

    # ---------------------------------------------------------------- Gespräche
    def new_session(self, channel: str) -> int:
        now = _now()
        with self.connect() as db:
            cur = db.execute("INSERT INTO sessions(channel, created, updated) VALUES (?, ?, ?)",
                             (channel, now, now))
            return int(cur.lastrowid)

    def latest_session(self, channel: str, max_age_hours: float | None = None) -> dict | None:
        """Das zuletzt benutzte Gespräch eines Kanals (optional nur, wenn es jung genug ist)."""
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM sessions WHERE channel = ? ORDER BY updated DESC, id DESC LIMIT 1",
                (channel,),
            ).fetchone()
        if row is None:
            return None
        if max_age_hours is not None:
            age = datetime.now() - datetime.fromisoformat(row["updated"])
            if age > timedelta(hours=max_age_hours):
                return None
        return dict(row)

    def session(self, session_id: int) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row else None

    def save_messages(self, session_id: int, messages: list[dict[str, Any]], summary: str = "") -> None:
        """Ersetzt den gespeicherten Verlauf eines Gesprächs (eine Transaktion)."""
        now = _now()
        with self.connect() as db:
            db.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            db.executemany(
                "INSERT INTO messages(session_id, seq, role, content, created) VALUES (?, ?, ?, ?, ?)",
                [(session_id, i, m.get("role", ""), json.dumps(m, ensure_ascii=False), now)
                 for i, m in enumerate(messages)],
            )
            db.execute("UPDATE sessions SET summary = ?, updated = ? WHERE id = ?",
                       (summary, now, session_id))

    def load_messages(self, session_id: int) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT content FROM messages WHERE session_id = ? ORDER BY seq",
                              (session_id,)).fetchall()
        return [json.loads(r["content"]) for r in rows]

    def message_count(self) -> int:
        with self.connect() as db:
            return int(db.execute("SELECT COUNT(*) FROM messages").fetchone()[0])


def open_storage(config: Any) -> Storage:
    """Öffnet die Datenbank laut config.yaml (storage.path, Standard data/astra.db)."""
    return Storage(config.resolve_path(config.section("storage").get("path", "data/astra.db")))
