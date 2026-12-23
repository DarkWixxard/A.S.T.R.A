"""Brain-Treffer im Recherche-Dashboard – ohne Sprachmodell."""

import re

import pytest
from fastapi.testclient import TestClient

from astra.brain_view import BrainView, match_query
from astra.config import Config
from astra.integrations.brain import BrainClient, register_brain_tools
from astra.interfaces.web import Hub, create_app
from astra.research import ResearchManager
from astra.tools.registry import ToolRegistry
from tests.test_brain_link import KEY, brain  # noqa: F401 – Fixture (Fake-Brain-Server)


@pytest.mark.parametrize("text, query", [
    ("Was weiß ich über das Projekt Fabrik?", "Projekt Fabrik"),
    ("Hey Astra, was weiss ich über Solaranlagen", "Solaranlagen"),
    ("Such im Brain nach Garage", "Garage"),
    ("Durchsuch mal mein Brain nach Kosten der Fabrik", "Kosten der Fabrik"),
    ("Was steht im Brain über Python?", "Python"),
    ("Zeig mir aus dem Brain alles über Urlaub", "Urlaub"),
    ("Hol mir die Fabrik aus dem Brain raus", "Fabrik"),
    ("Brain: Kündigung", "Kündigung"),
    ("Kannst du mir im Brain nach Rezepten suchen", None),   # Satzbau zu frei -> Gemini
    ("Was weißt du über Napoleon?", None),                   # Wissensfrage an ASTRA
    ("Wie wird das Wetter morgen?", None),
    ("Merk dir im Brain: Idee Solar", None),                 # Schreiben bleibt beim Modell
])
def test_match_query(text, query):
    assert match_query(text) == query


def _view(url, tmp_path):
    cfg = Config()
    cfg.data["brain"].update({"enabled": True, "url": url})
    cfg.data["research"]["path"] = str(tmp_path / "research")
    events = []
    research = ResearchManager(cfg, emit=events.append)
    return BrainView(cfg, research, BrainClient(url, KEY)), research, events


def test_show_builds_dashboard_without_llm(brain, tmp_path):  # noqa: F811
    view, research, events = _view(brain, tmp_path)
    result = view.show("Fabrik")
    kinds = [e["type"] for e in events]
    assert kinds[0] == "research_start" and kinds[-1] == "research_done"
    assert events[0]["art"] == "brain"
    blocks = [e["block"] for e in events if e["type"] == "research_block"]
    assert blocks[0]["art"] == "zahl" and blocks[0]["wert"] == "1"
    card = blocks[-1]
    assert card["titel"] == "Projekt Fabrik" and card["label"].startswith("PROJEKT")
    assert "Verknüpft mit: Kosten" in card["text"]
    assert result["treffer"] == 1 and "Projekt Fabrik" in result["fazit"]
    assert events[-1]["fazit"] == result["fazit"]
    # landet im Verlauf des Dashboards
    assert research.history()[0]["thema"] == "Fabrik"


def test_show_silent_and_deduplicated(brain, tmp_path):  # noqa: F811
    view, _research, events = _view(brain, tmp_path)
    view.show("Fabrik", speak=False)
    assert events[-1]["type"] == "research_done" and events[-1]["fazit"] == ""
    count = len(events)
    view.show("Fabrik", speak=False)       # Modell sucht dasselbe gleich nochmal
    assert len(events) == count


def test_brain_search_tool_opens_dashboard(brain):  # noqa: F811
    cfg = Config()
    cfg.data["brain"].update({"enabled": True, "url": brain})
    seen = []
    reg = ToolRegistry()
    register_brain_tools(reg, cfg, BrainClient(brain, KEY), on_search=seen.append)
    reg.execute("brain_search", {"query": "Fabrik"})
    assert seen == ["Fabrik"]


def test_fast_path_over_websocket_skips_model(brain, tmp_path):  # noqa: F811
    asked = []

    class Brain:
        def __init__(self):
            self.notes = []

        def ask(self, text, on_text=None, on_status=None, confirm=None):
            asked.append(text)
            return "vom Modell"

        def note_exchange(self, user, reply):
            self.notes.append((user, reply))

        def reset(self):
            pass

    view, research, events = _view(brain, tmp_path)
    hub = Hub()
    research.emit = events.append
    instance = Brain()
    app = create_app(view.config, lambda: instance, hub, research, brain_view=view)
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    with client.websocket_connect(f"/ws?token={token}", headers={
            "host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}) as ws:
        ws.send_json({"type": "message", "text": "Was weiß ich über die Fabrik?"})
        assert ws.receive_json() == {"type": "status", "text": "durchsucht das Brain"}
        assert ws.receive_json() == {"type": "done", "text": "", "fast": True}
        ws.send_json({"type": "message", "text": "Wie spät ist es?"})
        assert ws.receive_json() == {"type": "done", "text": "vom Modell"}
    assert asked == ["Wie spät ist es?"]            # Brain-Frage ging nicht ans Modell
    assert any(e["type"] == "research_done" for e in events)
    assert instance.notes and "Projekt Fabrik" in instance.notes[0][1]


class _ManyNodes:
    """Brain mit vielen Einträgen; lehnt auf Wunsch große Suchlimits ab."""
    def __init__(self, total, max_limit=None):
        self.total, self.max_limit, self.limits = total, max_limit, []

    def search(self, query, limit):
        self.limits.append(limit)
        if self.max_limit and limit > self.max_limit:
            raise RuntimeError("limit too large")
        return {"items": [{"node": {"id": f"n{i}", "name": f"Eintrag {i}", "type": "knowledge"}}
                          for i in range(min(limit, self.total))]}

    def node(self, node_id):
        return {"id": node_id, "content": "Inhalt"}

    def subgraph(self, node_id, depth=1):
        return {"nodes": [], "edges": []}


def _many_view(tmp_path, client, treffer=None):
    cfg = Config()
    cfg.data["research"]["path"] = str(tmp_path / "research")
    if treffer is not None:
        cfg.data["brain"]["ansicht_treffer"] = treffer
    events = []
    return BrainView(cfg, ResearchManager(cfg, emit=events.append), client), events


def test_shows_more_than_ten_entries(tmp_path):
    client = _ManyNodes(25)
    view, events = _many_view(tmp_path, client)
    assert view.show("Python", speak=False)["treffer"] == 25
    cards = [e for e in events if e["type"] == "research_block" and e["block"]["art"] == "text"]
    assert len(cards) == 25 and client.limits == [30]


def test_large_limit_falls_back_to_20(tmp_path):
    client = _ManyNodes(50, max_limit=20)
    view, _ = _many_view(tmp_path, client, treffer=60)
    assert view.show("Python", speak=False)["treffer"] == 20
    assert client.limits == [60, 20]


def test_lookup_for_research_shows_nothing_itself(brain, tmp_path):  # noqa: F811
    view, research, events = _view(brain, tmp_path)
    found = view.lookup("Fabrik", 6)
    assert events == []                                   # zeigt selbst nichts an
    assert found["count"] == 1
    card = found["cards"][0]
    assert card["titel"] == "Projekt Fabrik" and card["label"].startswith("BRAIN · ")
    assert "Projekt Fabrik" in found["context"]


def test_lookup_survives_broken_brain(tmp_path):
    class Broken:
        def search(self, *_a):
            raise RuntimeError("offline")
    view, _ = _many_view(tmp_path, Broken())
    assert view.lookup("x") == {"cards": [], "context": "", "count": 0}


def test_research_uses_real_brain_first(brain, tmp_path):  # noqa: F811
    from types import SimpleNamespace
    cfg = Config()
    cfg.data["brain"].update({"enabled": True, "url": brain})
    cfg.data["research"].update({"path": str(tmp_path / "r"), "modus": "spar", "bilder": False})
    cfg.data["gemini"].update({"model": "m", "reserve_modelle": []})
    reply = ('{"titel": "fabrik", "bloecke": [{"art": "text", "titel": "Aus dem Web", "text": "Neu."}], '
             '"fazit": "Fertig."}')
    client = SimpleNamespace(models=SimpleNamespace(
        generate_content=lambda **kw: SimpleNamespace(text=reply, candidates=[])))
    events = []
    research = ResearchManager(cfg, emit=events.append, client=client)
    research._brain = BrainView(cfg, research, BrainClient(brain, KEY))
    research._brain_checked = True
    research.start("Fabrik", wait=True)
    titles = [e["block"]["titel"] for e in events if e["type"] == "research_block"]
    assert titles == ["Projekt Fabrik", "Aus dem Web"]


def test_brain_cards_carry_full_entry(tmp_path):
    class Long(_ManyNodes):
        def node(self, node_id):
            return {"id": node_id, "content": "## Titel\n" + "Langer Inhalt. " * 200}
    view, _ = _many_view(tmp_path, Long(1))
    card = view.lookup("x", 1)["cards"][0]
    assert len(card["text"]) < 800 and len(card["volltext"]) > 2500
