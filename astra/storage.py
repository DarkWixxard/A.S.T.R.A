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
  todos          persönliche ToDo-Liste (astra/todo.py)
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
CREATE TABLE IF NOT EXISTS fact_vectors (
    fact_id    INTEGER NOT NULL REFERENCES facts(id) ON DELETE CASCADE,
    model      TEXT NOT NULL,
    vector     BLOB NOT NULL,
    PRIMARY KEY (fact_id, model)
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
CREATE TABLE IF NOT EXISTS todos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    art        TEXT NOT NULL DEFAULT 'soll',
    faellig    TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'offen',
    created    TEXT NOT NULL,
    updated    TEXT NOT NULL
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

    def update_fact(self, fact_id: int, fact: str, category: str | None = None) -> bool:
        with self.connect() as db:
            if category:
                cur = db.execute("UPDATE facts SET fact = ?, category = ? WHERE id = ?", (fact, category, fact_id))
            else:
                cur = db.execute("UPDATE facts SET fact = ? WHERE id = ?", (fact, fact_id))
            db.execute("DELETE FROM fact_vectors WHERE fact_id = ?", (fact_id,))
            return cur.rowcount > 0

    def fact_vectors(self, model: str) -> dict[int, bytes]:
        with self.connect() as db:
            rows = db.execute("SELECT fact_id, vector FROM fact_vectors WHERE model = ?", (model,)).fetchall()
        return {int(r["fact_id"]): r["vector"] for r in rows}

    def save_fact_vectors(self, model: str, items: list[tuple[int, bytes]]) -> None:
        with self.connect() as db:
            db.executemany("INSERT OR REPLACE INTO fact_vectors(fact_id, model, vector) VALUES (?, ?, ?)",
                           [(fid, model, blob) for fid, blob in items])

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


    # ------------------------------------------------------------- Erinnerungen
    def add_reminder(self, message: str, due: datetime, recurrence: str = "") -> dict:
        created = _now()
        due_s = due.isoformat(timespec="seconds")
        with self.connect() as db:
            cur = db.execute(
                "INSERT INTO reminders(message, due, recurrence, status, created) VALUES (?, ?, ?, 'offen', ?)",
                (message, due_s, recurrence, created),
            )
            return {"id": cur.lastrowid, "message": message, "due": due_s, "recurrence": recurrence,
                    "status": "offen", "created": created}

    def reminders(self, status: str | None = "offen") -> list[dict]:
        with self.connect() as db:
            if status is None:
                rows = db.execute("SELECT * FROM reminders ORDER BY due").fetchall()
            else:
                rows = db.execute("SELECT * FROM reminders WHERE status = ? ORDER BY due", (status,)).fetchall()
        return [dict(r) for r in rows]

    def due_reminders(self, now: datetime) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM reminders WHERE status = 'offen' AND due <= ? ORDER BY due",
                              (now.isoformat(timespec="seconds"),)).fetchall()
        return [dict(r) for r in rows]

    def claim_reminder(self, reminder_id: int, due: str, next_due: datetime | None) -> bool:
        """Markiert eine fällige Erinnerung als ausgelöst – nur einmal, auch bei mehreren Prozessen/Threads.
        Mit next_due wird sie auf den nächsten Termin verschoben statt erledigt."""
        with self.connect() as db:
            if next_due is None:
                cur = db.execute("UPDATE reminders SET status = 'erledigt' WHERE id = ? AND due = ? AND status = 'offen'",
                                 (reminder_id, due))
            else:
                cur = db.execute("UPDATE reminders SET due = ? WHERE id = ? AND due = ? AND status = 'offen'",
                                 (next_due.isoformat(timespec="seconds"), reminder_id, due))
            return cur.rowcount > 0

    def cancel_reminder(self, reminder_id: int) -> bool:
        with self.connect() as db:
            cur = db.execute("UPDATE reminders SET status = 'abgebrochen' WHERE id = ? AND status = 'offen'",
                             (reminder_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------- Benachrichtigungen
    def add_notification(self, text: str, source: str = "") -> int:
        with self.connect() as db:
            cur = db.execute("INSERT INTO notifications(text, source, created) VALUES (?, ?, ?)",
                             (text, source, _now()))
            return int(cur.lastrowid)

    def undelivered_notifications(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM notifications WHERE delivered IS NULL ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def mark_delivered(self, notification_ids: list[int]) -> None:
        if not notification_ids:
            return
        with self.connect() as db:
            db.executemany("UPDATE notifications SET delivered = ? WHERE id = ? AND delivered IS NULL",
                           [(_now(), i) for i in notification_ids])

    def recent_notifications(self, limit: int = 20) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # --------------------------------------------------------------- ToDo-Liste
    _TODO = "SELECT id, text, art, faellig, status FROM todos"

    def add_todo(self, text: str, art: str, faellig: str = "") -> dict:
        now = _now()
        with self.connect() as db:
            cur = db.execute("INSERT INTO todos(text, art, faellig, created, updated) VALUES (?, ?, ?, ?, ?)",
                             (text, art, faellig, now, now))
            return {"id": cur.lastrowid, "text": text, "art": art, "faellig": faellig, "status": "offen"}

    def todo(self, todo_id: int) -> dict | None:
        with self.connect() as db:
            row = db.execute(f"{self._TODO} WHERE id = ?", (todo_id,)).fetchone()
        return dict(row) if row else None

    def todos(self, status: str = "offen", limit: int = -1) -> list[dict]:
        """Offene: Pflichten vor Wünschen, Dringendes zuerst. Andere: zuletzt geänderte zuerst."""
        order = "art = 'moechte', faellig = '', faellig, id" if status == "offen" else "updated DESC, id DESC"
        with self.connect() as db:
            rows = db.execute(f"{self._TODO} WHERE status = ? ORDER BY {order} LIMIT ?", (status, limit)).fetchall()
        return [dict(r) for r in rows]

    def update_todo(self, todo_id: int, text: str, art: str, faellig: str, status: str) -> bool:
        with self.connect() as db:
            cur = db.execute("UPDATE todos SET text = ?, art = ?, faellig = ?, status = ?, updated = ? WHERE id = ?",
                             (text, art, faellig, status, _now(), todo_id))
            return cur.rowcount > 0

    def clear_done_todos(self) -> int:
        with self.connect() as db:
            return db.execute("UPDATE todos SET status = 'geloescht', updated = ? WHERE status = 'erledigt'",
                              (_now(),)).rowcount

    # ------------------------------------------------------- Hintergrund-Aufgaben
    def add_task(self, kind: str, goal: str, state: dict | None = None) -> dict:
        now = _now()
        with self.connect() as db:
            cur = db.execute("INSERT INTO tasks(kind, goal, status, state, created, updated) "
                             "VALUES (?, ?, 'queued', ?, ?, ?)",
                             (kind, goal, json.dumps(state or {}, ensure_ascii=False), now, now))
            task_id = int(cur.lastrowid)
        return self.task(task_id)  # type: ignore[return-value]

    def task(self, task_id: int) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _task_row(row) if row else None

    def tasks(self, statuses: tuple[str, ...] | None = None, limit: int = 50) -> list[dict]:
        with self.connect() as db:
            if statuses:
                marks = ",".join("?" * len(statuses))
                rows = db.execute(f"SELECT * FROM tasks WHERE status IN ({marks}) ORDER BY id LIMIT ?",
                                  (*statuses, limit)).fetchall()
            else:
                rows = db.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [_task_row(r) for r in rows]

    def update_task(self, task_id: int, *, status: str | None = None, state: dict | None = None,
                    result: str | None = None, only_if: tuple[str, ...] | None = None) -> bool:
        """Ändert eine Aufgabe. only_if: nur, wenn der Status noch einer dieser Werte ist."""
        fields, values = ["updated = ?"], [_now()]
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if state is not None:
            fields.append("state = ?")
            values.append(json.dumps(state, ensure_ascii=False))
        if result is not None:
            fields.append("result = ?")
            values.append(result)
        sql = f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?"
        values.append(task_id)
        if only_if:
            sql += f" AND status IN ({','.join('?' * len(only_if))})"
            values.extend(only_if)
        with self.connect() as db:
            return db.execute(sql, values).rowcount > 0

    # -------------------------------------------------------------- Einmal-Marken
    def mark_once(self, key: str) -> bool:
        """True beim ersten Aufruf mit diesem Schlüssel, danach False (z. B. Termin-Hinweise)."""
        with self.connect() as db:
            cur = db.execute("INSERT OR IGNORE INTO meta(key, value) VALUES (?, ?)", ("once:" + key, _now()))
            return cur.rowcount > 0


def _task_row(row: Any) -> dict:
    item = dict(row)
    try:
        item["state"] = json.loads(item.get("state") or "{}")
    except json.JSONDecodeError:
        item["state"] = {}
    return item


def open_storage(config: Any) -> Storage:
    """Öffnet die Datenbank laut config.yaml (storage.path, Standard data/astra.db)."""
    return Storage(config.resolve_path(config.section("storage").get("path", "data/astra.db")))
