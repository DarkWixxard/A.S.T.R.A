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
        assert ws.receive_json() == {"type": "done", "text": ""}
        ws.send_json({"type": "message", "text": "Wie spät ist es?"})
        assert ws.receive_json() == {"type": "done", "text": "vom Modell"}
    assert asked == ["Wie spät ist es?"]            # Brain-Frage ging nicht ans Modell
    assert any(e["type"] == "research_done" for e in events)
    assert instance.notes and "Projekt Fabrik" in instance.notes[0][1]
