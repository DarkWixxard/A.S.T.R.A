"""Langzeitgedächtnis: Fakten, die ASTRA sich merkt – gespeichert in SQLite (data/astra.db).

Eine vorhandene ``data/memory.json`` (frühere Version) wird beim ersten Start
automatisch übernommen und danach in ``memory.json.migriert`` umbenannt.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from .storage import Storage

log = logging.getLogger("astra.memory")


class Memory:
    def __init__(self, path: Path, storage: Storage | None = None):
        """path: alte JSON-Datei (Quelle für die Übernahme).
        storage: gemeinsame Datenbank; fehlt sie, liegt astra.db neben der JSON-Datei."""
        self.path = Path(path)
        self.storage = storage or Storage(self.path.parent / "astra.db")
        self._lock = threading.Lock()
        self._migrate_json()

    def _migrate_json(self) -> None:
        if not self.path.exists() or self.path.suffix != ".json":
            return
        try:
            facts = json.loads(self.path.read_text(encoding="utf-8")).get("facts", [])
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("memory.json konnte nicht gelesen werden: %s", exc)
            return
        if self.storage.facts():
            return  # Datenbank hat schon Fakten – nichts doppelt übernehmen
        count = self.storage.import_facts(facts)
        backup = self.path.with_name(self.path.name + ".migriert")
        self.path.replace(backup)
        log.info("%d Fakten aus %s übernommen (Sicherung: %s)", count, self.path.name, backup.name)

    def remember(self, fact: str, category: str = "allgemein") -> dict:
        with self._lock:
            return self.storage.add_fact(fact.strip(), category.strip() or "allgemein")

    def forget(self, fact_id: int) -> bool:
        with self._lock:
            return self.storage.delete_fact(int(fact_id))

    def search(self, query: str = "") -> list[dict]:
        query = query.lower().strip()
        facts = self.storage.facts()
        if not query:
            return facts
        return [f for f in facts if query in f["fact"].lower() or query in f["category"].lower()]

    def as_prompt(self) -> str:
        """Gedächtnis als Text für den System-Prompt."""
        facts = self.search()
        if not facts:
            return "(noch keine gespeicherten Fakten)"
        return "\n".join(f"- [#{f['id']} · {f['category']}] {f['fact']}" for f in facts)
