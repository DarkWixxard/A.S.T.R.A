"""Langzeitgedächtnis: Fakten, die ASTRA sich merkt – gespeichert in SQLite (data/astra.db).

- Nur die zur Frage **passendsten** Fakten kommen in den Prompt, sobald es mehr als
  ``memory.prompt_all_below`` sind (sonst alle). Gesucht wird nach Bedeutung (Embeddings
  über Ollama) oder – ohne Modell – per Wortvergleich (astra/embeddings.py).
- **Keine Duplikate:** Ist ein neuer Fakt fast gleich einem vorhandenen, wird der
  vorhandene aktualisiert statt ein zweiter angelegt.
- Eine vorhandene ``data/memory.json`` (frühere Version) wird beim ersten Start
  automatisch übernommen und danach in ``memory.json.migriert`` umbenannt.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from .embeddings import Embedder, cosine, jaccard, lexical_scores, pack, unpack
from .storage import Storage

log = logging.getLogger("astra.memory")

DUPLICATE_COSINE = 0.93
DUPLICATE_JACCARD = 0.8
MIN_RELEVANCE = 0.12


class Memory:
    def __init__(self, path: Path, storage: Storage | None = None, embedder: Embedder | None = None,
                 settings: dict[str, Any] | None = None):
        """path: alte JSON-Datei (Quelle für die Übernahme).
        storage: gemeinsame Datenbank; fehlt sie, liegt astra.db neben der JSON-Datei.
        embedder: Bedeutungs-Suche (optional, sonst Wortvergleich)."""
        self.path = Path(path)
        self.storage = storage or Storage(self.path.parent / "astra.db")
        self.embedder = embedder
        self.settings = settings or {}
        self._lock = threading.Lock()
        self._migrate_json()

    @classmethod
    def from_config(cls, config: Any, storage: Storage) -> "Memory":
        return cls(config.resolve_path(config.memory.get("path", "data/memory.json")), storage,
                   Embedder.from_config(config), dict(config.section("memory")))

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

    # ------------------------------------------------------------------ Schreiben
    def remember(self, fact: str, category: str = "allgemein", replaces: int | None = None) -> dict:
        """Speichert einen Fakt. Fast gleiche Fakten werden aktualisiert statt verdoppelt;
        replaces=ID ersetzt einen veralteten oder widersprüchlichen Eintrag."""
        fact, category = fact.strip(), (category.strip() or "allgemein")
        with self._lock:
            if replaces is not None and self.storage.update_fact(int(replaces), fact, category):
                return {"id": int(replaces), "fact": fact, "category": category, "aktualisiert": True}
            dup = self._find_duplicate(fact)
            if dup is not None:
                if len(fact) >= len(dup["fact"]) and fact != dup["fact"]:
                    self.storage.update_fact(dup["id"], fact)
                    return {**dup, "fact": fact, "aktualisiert": True}
                return {**dup, "schon_bekannt": True}
            return self.storage.add_fact(fact, category)

    def forget(self, fact_id: int) -> bool:
        with self._lock:
            return self.storage.delete_fact(int(fact_id))

    def _find_duplicate(self, fact: str) -> dict | None:
        facts = self.storage.facts()
        if not facts:
            return None
        best = max(facts, key=lambda f: jaccard(fact, f["fact"]))
        if jaccard(fact, best["fact"]) >= DUPLICATE_JACCARD:
            return best
        sims = self._vector_scores(fact, facts)
        if sims:
            i = max(range(len(facts)), key=lambda k: sims[k])
            if sims[i] >= DUPLICATE_COSINE:
                return facts[i]
        return None

    # -------------------------------------------------------------------- Lesen
    def search(self, query: str = "") -> list[dict]:
        """Textsuche (für das Werkzeug recall und die Oberflächen)."""
        query = query.lower().strip()
        facts = self.storage.facts()
        if not query:
            return facts
        exact = [f for f in facts if query in f["fact"].lower() or query in f["category"].lower()]
        if exact:
            return exact
        return self.relevant(query, k=10)

    def relevant(self, query: str, k: int = 8) -> list[dict]:
        """Die k Fakten, die inhaltlich am besten zur Anfrage passen."""
        facts = self.storage.facts()
        if not facts or not query.strip():
            return []
        lexical = lexical_scores(query, [f"{f['fact']} ({f['category']})" for f in facts])
        vectors = self._vector_scores(query, facts)
        if vectors:
            scores = [max(v, 0.0) * 0.8 + l * 0.2 for v, l in zip(vectors, lexical)]
            threshold = 0.35
        else:
            scores, threshold = lexical, MIN_RELEVANCE
        ranked = sorted(range(len(facts)), key=lambda i: scores[i], reverse=True)
        return [facts[i] for i in ranked[:k] if scores[i] >= threshold]

    def _vector_scores(self, text: str, facts: list[dict]) -> list[float] | None:
        emb = self.embedder
        if emb is None or not emb.available:
            return None
        stored = self.storage.fact_vectors(emb.model)
        missing = [f for f in facts if f["id"] not in stored]
        if missing:
            vectors = emb.embed([f["fact"] for f in missing])
            if vectors is None:
                return None
            items = [(f["id"], pack(v)) for f, v in zip(missing, vectors)]
            self.storage.save_fact_vectors(emb.model, items)
            stored.update(dict(items))
        query_vec = emb.embed([text])
        if not query_vec:
            return None
        return [cosine(query_vec[0], unpack(stored[f["id"]])) for f in facts]

    def as_prompt(self, query: str = "") -> str:
        """Gedächtnis als Text für den System-Prompt: bei wenigen Fakten alle, sonst nur
        die zur aktuellen Anfrage passendsten."""
        facts = self.storage.facts()
        if not facts:
            return "(noch keine gespeicherten Fakten)"
        limit = int(self.settings.get("prompt_all_below", 40))
        if len(facts) > limit and query.strip():
            chosen = self.relevant(query, k=int(self.settings.get("prompt_top_k", 12)))
            lines = [f"- [#{f['id']} · {f['category']}] {f['fact']}" for f in chosen]
            note = (f"(Auszug: {len(chosen)} von {len(facts)} gespeicherten Fakten, passend zur aktuellen "
                    "Anfrage. Weitere findest du mit dem Werkzeug recall.)")
            return "\n".join([note, *lines]) if lines else note
        return "\n".join(f"- [#{f['id']} · {f['category']}] {f['fact']}" for f in facts)
