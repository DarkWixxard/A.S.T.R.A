"""Tests für die 3D-Hologramme: Satzerkennung, Werkzeug, Schnellweg ohne Modell."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.hologram import CATALOG, HologramManager, match
from astra.interfaces.web import Hub, create_app
from astra.memory import Memory
from astra.storage import open_storage
from astra.tools import build_registry


@pytest.fixture
def cfg(tmp_path):
    config = load_config()
    config.data["memory"]["path"] = str(tmp_path / "memory.json")
    config.data["logging"]["path"] = str(tmp_path / "logs")
    return config


@pytest.mark.parametrize("text, expected", [
    ("Zeig mir das Sonnensystem", "sonnensystem"),
    ("Hey Astra, zeig mir bitte mal das Sonnensystem!", "sonnensystem"),
    ("Astra, kannst du mir das Sonnensystem zeigen?", "sonnensystem"),
    ("Zeige mir ein Hologramm vom Saturn", "saturn"),
    ("Zeig mir den Mars als 3D-Hologramm", "mars"),
    ("Hologramm der Erde", "erde"),
    ("Öffne ein 3D-Modell von einem Atom", "atom"),
    ("zeig mir die DNA in 3D", "dna"),
    ("Zeig mir ein Hologramm", "sonnensystem"),
    # so kam es wirklich von der Spracherkennung
    ("zeig mir das Sonnensystem drüber im Hat.", "sonnensystem"),
    ("zeigt mir das Sonnensystem drüber im Hub.", "sonnensystem"),
    ("zeigt mit der Sonnensystem im Hat.", "sonnensystem"),
    ("zeigt mir, dass Sonnsystem drüber im Hat hat.", "sonnensystem"),
    ("Zeig mir den Saturn da drüben im HUD", "saturn"),
])
def test_match(text, expected):
    assert match(text) == expected


@pytest.mark.parametrize("text", [
    "", "Zeig mir Kemnath auf der Karte", "Zeig mir den Mars auf der Karte", "Zeig mir alles über Saturn",
    "Wie groß ist der Jupiter?", "Zeig mir das Sonnensystem und erklär es", "Sonne", "Zeig mir ein Modell",
    "Zeig mir das Hologramm von meinem Auto", "Schließ das Hologramm", "Scheint morgen die Sonne?",
])
def test_no_match(text):
    assert match(text) is None


def test_catalog_is_complete():
    words = [w for item in CATALOG.values() for w in item["worte"]]
    assert len(words) == len(set(words))
    for item in CATALOG.values():
        assert item["name"] and item["art"] and item["text"]
        assert all(len(row) == 2 for row in item["fakten"])


def test_tool_only_with_hud(cfg):
    memory = Memory.from_config(cfg, open_storage(cfg))
    assert build_registry(cfg, memory).get("show_hologram") is None

    events = []
    registry = build_registry(cfg, memory, holograms=HologramManager(events.append))
    output, is_error = registry.execute("show_hologram", {"objekt": "saturn"})
    assert not is_error and "Saturn" in output
    registry.execute("close_hologram", {})
    # ohne Text: Beim Werkzeug spricht das Modell
    assert events == [{"type": "holo_show", "objekt": "saturn", "text": ""}, {"type": "holo_close"}]
    assert registry.execute("show_hologram", {"objekt": "auto"})[1]


def test_hud_shows_hologram_without_model(cfg):
    noted = []

    class Brain:
        def ask(self, *args):
            raise AssertionError("Das Modell darf nicht gefragt werden")

        def note_exchange(self, user, reply):
            noted.append((user, reply))

    app = create_app(cfg, Brain, Hub())
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    with client.websocket_connect(f"/ws?token={app.state.ws_token}", headers={"host": "127.0.0.1:8765"}) as ws:
        ws.send_json({"type": "message", "text": "Zeig mir das Sonnensystem"})
        events = {}
        while not {"holo_show", "done"} <= events.keys():
            msg = ws.receive_json()
            events[msg["type"]] = msg
    text = CATALOG["sonnensystem"]["text"]
    assert events["holo_show"] == {"type": "holo_show", "objekt": "sonnensystem", "text": text}
    assert "error" not in events
    assert noted == [("Zeig mir das Sonnensystem", text)]
