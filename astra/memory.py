"""Langzeitgedächtnis: einfache JSON-Datei mit Fakten, die ASTRA sich merkt."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path


class Memory:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._facts: list[dict] = []
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                self._facts = json.loads(self.path.read_text(encoding="utf-8")).get("facts", [])
            except (json.JSONDecodeError, OSError):
                self._facts = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"facts": self._facts}, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(self.path)

    def remember(self, fact: str, category: str = "allgemein") -> dict:
        with self._lock:
            next_id = max((f["id"] for f in self._facts), default=0) + 1
            entry = {
                "id": next_id,
                "fact": fact.strip(),
                "category": category.strip() or "allgemein",
                "created": datetime.now().isoformat(timespec="seconds"),
            }
            self._facts.append(entry)
            self._save()
            return entry

    def forget(self, fact_id: int) -> bool:
        with self._lock:
            before = len(self._facts)
            self._facts = [f for f in self._facts if f["id"] != fact_id]
            if len(self._facts) != before:
                self._save()
                return True
            return False

    def search(self, query: str = "") -> list[dict]:
        query = query.lower().strip()
        with self._lock:
            if not query:
                return list(self._facts)
            return [
                f for f in self._facts
                if query in f["fact"].lower() or query in f["category"].lower()
            ]

    def as_prompt(self) -> str:
        """Gedächtnis als Text für den System-Prompt."""
        facts = self.search()
        if not facts:
            return "(noch keine gespeicherten Fakten)"
        return "\n".join(f"- [#{f['id']} · {f['category']}] {f['fact']}" for f in facts)
