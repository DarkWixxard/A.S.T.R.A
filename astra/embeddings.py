"""Bedeutungs-Suche für das Gedächtnis – lokal, ohne Cloud.

Zwei Stufen:
  1. **Embeddings über Ollama** (``/api/embed``, Standard-Modell ``bge-m3``, versteht
     Deutsch gut). Vektoren werden in der Tabelle ``fact_vectors`` gespeichert und nur
     einmal pro Fakt berechnet.
  2. **Fallback ohne Modell:** Wortvergleich mit einfacher deutscher Wortstamm-Kürzung und
     Gewichtung seltener Wörter. Reicht für „Wann hat meine Schwester Geburtstag?“ →
     „Lenas Geburtstag ist am 3. Mai, sie ist meine Schwester“.

Für ein paar tausend Fakten ist ein direkter Vergleich in Python schnell genug; eine
Vektor-Erweiterung für SQLite (sqlite-vec) wäre erst bei sehr vielen Einträgen nötig.
"""

from __future__ import annotations

import json
import logging
import math
import re
import struct
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from typing import Any, Callable, Sequence

log = logging.getLogger("astra.embeddings")

STOPWORDS = set("""
aber alle als also am an auch auf aus bei bin bis bist da damit dann das dass dem den der des
die dies diese dieser dir doch du ein eine einem einen einer es für hab habe hat hatte ich ihr
im in ist ja kann mal man mein meine meinem meinen meiner mich mir mit nach nicht noch nun nur
ob oder sein seine sich sie sind so über um und uns unser vom von vor war was weil welche wenn
wer wie wir wird wo zu zum zur sehr gerne gern immer the a of and is
""".split())


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = text.replace("ß", "ss")
    return "".join(c for c in text if not unicodedata.combining(c))


def stem(word: str) -> str:
    for suffix in ("ungen", "ung", "heit", "keit", "chen", "lich", "isch", "ern", "en", "er", "es", "em", "e", "n", "s"):
        if len(word) - len(suffix) >= 4 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def tokens(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z0-9]+", normalize(text)) if w not in STOPWORDS and len(w) > 1]


def lexical_scores(query: str, docs: Sequence[str]) -> list[float]:
    """Ähnlichkeit 0..1 je Dokument (Wortstämme, seltene Wörter zählen mehr)."""
    q = set(tokens(query))
    if not q or not docs:
        return [0.0] * len(docs)
    doc_tokens = [set(tokens(d)) for d in docs]
    df = Counter(t for dt in doc_tokens for t in dt)
    n = len(docs)
    idf = {t: math.log(1 + n / (1 + df.get(t, 0))) for t in q}
    total = sum(idf.values()) or 1.0
    scores = []
    for dt in doc_tokens:
        hit = sum(idf[t] for t in q if t in dt)
        # Teilwort-Treffer (z. B. „geburtstag“ in „geburtstagsfeier“) zählen halb
        # (deutsche Komposita: „farbe“ ↔ „lieblingsfarbe“, in beide Richtungen)
        partial = sum(0.6 * idf[t] for t in q if t not in dt and len(t) >= 4
                      and any((t in d or (len(d) >= 4 and d in t)) for d in dt))
        scores.append(min(1.0, (hit + partial) / total))
    return scores


def jaccard(a: str, b: str) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 1.0 if normalize(a).strip() == normalize(b).strip() else 0.0
    return len(ta & tb) / len(ta | tb)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1e-9
    nb = math.sqrt(sum(y * y for y in b)) or 1e-9
    return dot / (na * nb)


def pack(vector: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack(blob: bytes) -> list[float]:
    return list(struct.unpack(f"<{len(blob) // 4}f", blob))


Transport = Callable[[str, dict, float], dict]


def _post_json(url: str, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


class Embedder:
    """Embeddings über Ollama. Ist Ollama nicht da, meldet ``available`` eine Weile False."""

    RETRY_AFTER = 300  # Sekunden

    def __init__(self, url: str, model: str, transport: Transport | None = None, timeout: float = 30):
        self.url = url.rstrip("/")
        self.model = model
        self.transport = transport or _post_json
        self.timeout = timeout
        self._down_until = 0.0

    @classmethod
    def from_config(cls, config: Any, transport: Transport | None = None) -> "Embedder | None":
        mem = config.section("memory")
        mode = str(mem.get("embeddings", "auto")).lower()
        if mode in ("aus", "off", "false", "none", ""):
            return None
        url = str(config.section("ollama").get("url") or "http://127.0.0.1:11434")
        return cls(url, str(mem.get("embed_model") or "bge-m3"), transport)

    @property
    def available(self) -> bool:
        return time.monotonic() >= self._down_until

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        if not texts or not self.available:
            return None
        try:
            data = self.transport(self.url + "/api/embed", {"model": self.model, "input": texts}, self.timeout)
            vectors = data.get("embeddings") or []
            if len(vectors) != len(texts):
                raise ValueError("falsche Anzahl Vektoren")
            return vectors
        except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
            log.info("Embeddings nicht verfügbar (%s) – nutze Wortvergleich", exc)
            self._down_until = time.monotonic() + self.RETRY_AFTER
            return None
