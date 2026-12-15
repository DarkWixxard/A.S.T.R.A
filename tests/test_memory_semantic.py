"""Tests für das semantische Gedächtnis (2.6)."""

from __future__ import annotations

import json
import random
from types import SimpleNamespace

import pytest

from astra.brain_common import build_system_prompt
from astra.config import load_config
from astra.embeddings import Embedder, lexical_scores, tokens
from astra.memory import Memory
from astra.memory_extract import extract_facts, parse_list
from astra.storage import Storage

TOPICS = ["Fahrrad", "Kaffee", "Python", "Urlaub", "Garten", "Steuer", "Auto", "Musik", "Kochen", "Sport",
          "Bücher", "Kino", "Arbeit", "Wohnung", "Computer", "Fotografie", "Wandern", "Schach", "Spiele", "Tee"]
FILLER = ["mag", "plant", "erwähnte", "benutzt", "denkt über", "kauft", "repariert", "liest über"]


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "memory.json", Storage(tmp_path / "astra.db"))


def _fill(mem: Memory, n: int = 500) -> None:
    rnd = random.Random(7)
    for i in range(n):
        mem.storage.add_fact(f"Der Benutzer {rnd.choice(FILLER)} {rnd.choice(TOPICS)} Nummer {i}", "allgemein")


def test_finds_matching_fact_among_500(memory):
    _fill(memory)
    target = memory.storage.add_fact("Lenas Geburtstag ist am 3. Mai, sie ist die Schwester des Benutzers", "person")
    hits = memory.relevant("Wann hat meine Schwester Geburtstag?", k=5)
    assert hits and hits[0]["id"] == target["id"]


def test_stemming_matches_word_forms():
    assert set(tokens("Geburtstage")) & set(tokens("Geburtstag"))
    scores = lexical_scores("Wohnungen in Erlangen", ["Wohnt in einer Wohnung in Erlangen", "Mag Kaffee"])
    assert scores[0] > scores[1]


def test_no_duplicates(memory):
    a = memory.remember("Der Benutzer trinkt gerne grünen Tee.", "vorliebe")
    b = memory.remember("Der Benutzer trinkt gerne grünen Tee", "vorliebe")
    c = memory.remember("der benutzer trinkt gerne grünen tee am morgen.", "vorliebe")
    assert a["id"] == b["id"] == c["id"]
    assert len(memory.search()) == 1
    assert memory.search()[0]["fact"].endswith("am morgen.")   # ausführlichere Fassung gewinnt


def test_replaces_contradiction(memory):
    old = memory.remember("Wohnt in Nürnberg", "person")
    new = memory.remember("Wohnt jetzt in Erlangen", "person", replaces=old["id"])
    assert new["id"] == old["id"] and [f["fact"] for f in memory.search()] == ["Wohnt jetzt in Erlangen"]


def test_prompt_contains_only_relevant_facts_when_many(memory):
    _fill(memory, 100)
    memory.storage.add_fact("Der Hund des Benutzers heißt Bello", "person")
    prompt = memory.as_prompt("Wie heißt mein Hund?")
    assert "Bello" in prompt and "Auszug" in prompt
    assert prompt.count("\n- [#") <= 12
    # wenige Fakten: alle
    small = Memory(memory.path.parent / "x.json", Storage(memory.path.parent / "small.db"))
    small.remember("Mag Tee")
    assert "Mag Tee" in small.as_prompt("Wetter?") and "Auszug" not in small.as_prompt("Wetter?")


def test_system_prompt_uses_query(memory):
    _fill(memory, 60)
    memory.storage.add_fact("Lieblingsfarbe des Benutzers ist Violett", "vorliebe")
    cfg = load_config()
    assert "Violett" in build_system_prompt(cfg, memory, query="Welche Farbe mag ich?")
    assert "Violett" not in build_system_prompt(cfg, memory, query="Erzähl was über Schach")


class FakeEmbed:
    """Wörter -> fester Vektor; ähnliche Bedeutung über ein kleines Synonym-Wörterbuch."""

    GROUPS = {tokens(w)[0]: g for w, g in [("hund", 0), ("bello", 0), ("haustier", 0), ("katze", 0),
                                          ("auto", 1), ("fahrzeug", 1), ("golf", 1)]}

    def __init__(self):
        self.calls = 0

    def __call__(self, url, payload, timeout):
        self.calls += 1
        out = []
        for text in payload["input"]:
            v = [0.0, 0.0, 0.01]
            for w in tokens(text):
                if w in self.GROUPS:
                    v[self.GROUPS[w]] += 1
            out.append(v)
        return {"embeddings": out}


def test_embeddings_find_meaning_and_are_cached(memory):
    fake = FakeEmbed()
    memory.embedder = Embedder("http://127.0.0.1:11434", "test", transport=fake)
    memory.storage.add_fact("Bello ist sehr verspielt", "person")
    memory.storage.add_fact("Fährt einen alten Golf", "allgemein")
    hits = memory.relevant("Wie geht es meinem Haustier?", k=1)
    assert hits[0]["fact"].startswith("Bello")
    assert memory.relevant("Was für ein Fahrzeug habe ich?", k=1)[0]["fact"].startswith("Fährt")
    # Vektoren der Fakten werden nur einmal berechnet
    assert len(memory.storage.fact_vectors("test")) == 2


def test_embedder_offline_falls_back(memory):
    def offline(*a):
        raise OSError("weg")

    memory.embedder = Embedder("http://127.0.0.1:1", "x", transport=offline)
    memory.storage.add_fact("Mag Kaffee ohne Zucker", "vorliebe")
    assert memory.relevant("Wie trinke ich Kaffee?")[0]["fact"].startswith("Mag Kaffee")
    assert not memory.embedder.available


def test_extract_facts_from_conversation(memory):
    memory.remember("Wohnt in Nürnberg", "person")
    prompts = []

    def complete(prompt):
        prompts.append(prompt)
        return "```json\n" + json.dumps([
            {"fakt": "Der Benutzer wohnt jetzt in Erlangen", "kategorie": "person", "ersetzt": 1},
            {"fakt": "Der Benutzer spielt Schach im Verein", "kategorie": "vorliebe", "ersetzt": None},
            {"kategorie": "kaputt"},
        ]) + "\n```"

    saved = extract_facts(complete, memory, "Benutzer: Ich bin nach Erlangen gezogen und spiele im Schachverein.")
    assert len(saved) == 2
    facts = [f["fact"] for f in memory.search()]
    assert "Wohnt in Nürnberg" not in facts and "Der Benutzer wohnt jetzt in Erlangen" in facts
    assert "#1: Wohnt in Nürnberg" in prompts[0]


def test_parse_list_is_robust():
    assert parse_list("Hier: [] fertig") == []
    assert parse_list("kein json") == []
    assert parse_list('{"a": 1}') == []


def test_reset_extracts_in_background(tmp_path):
    from astra.brain_gemini import GeminiBrain
    from astra.tools import build_registry

    cfg = load_config()
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["gemini"]["web_search"] = False
    mem = Memory(tmp_path / "memory.json")
    answer = json.dumps([{"fakt": "Der Benutzer heißt Emil", "kategorie": "person", "ersetzt": None}])
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **k: SimpleNamespace(text=answer)))
    brain = GeminiBrain(cfg, build_registry(cfg, mem, notify=lambda _t: None), mem, client=client)
    from google.genai import types

    brain.messages = [types.Content(role="user", parts=[types.Part(text="Ich heiße Emil")]),
                      types.Content(role="model", parts=[types.Part(text="Hallo Emil")])]
    import threading

    before = set(threading.enumerate())
    brain.reset()
    for t in set(threading.enumerate()) - before:
        t.join(timeout=5)
    assert any("Emil" in f["fact"] for f in mem.search())
