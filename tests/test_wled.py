"""WLED-Lichtleiste: Werkzeuge gegen ein nachgebautes Gerät und Schnellbefehle."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from astra.config import Config, apply_env_overrides
from astra.quick import QuickBrain, match
from astra.tools.registry import ToolRegistry
from astra.tools.wled import COLORS, Wled, WledError, parse_color, register_wled_tools

EFFECTS = ["Solid", "Blink", "Breathe", "RSVD", "Rainbow", "Rainbow Runner", "Fire 2012"]


class FakeWled:
    def __init__(self):
        self.state = {"on": True, "bri": 128, "ps": -1, "mainseg": 0, "seg": [
            {"id": 0, "start": 0, "stop": 30, "fx": 4, "col": [[255, 0, 0], [0, 0, 0]]},
            {"id": 2, "start": 30, "stop": 60, "fx": 0, "col": [[255, 0, 0], [0, 0, 0]]}]}
        self.posts: list[dict] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self._send({"/json/state": fake.state, "/json/effects": EFFECTS,
                            "/presets.json": {"0": {}, "1": {"n": "Filmabend"}, "4": {"n": "Party"}}}[self.path])

            def do_POST(self):  # noqa: N802
                assert self.path == "/json/state"
                fake.posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self._send({"success": True})

            def _send(self, data):
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def fake():
    device = FakeWled()
    yield device
    device.server.shutdown()
    device.server.server_close()


@pytest.fixture
def registry(fake):
    cfg = Config()
    cfg.data["wled"]["url"] = fake.address      # Adresse ohne http:// geht auch
    reg = ToolRegistry()
    register_wled_tools(reg, cfg)
    return reg


@pytest.mark.parametrize("wanted, sent", [
    ({"on": True}, {"on": True}),
    ({"on": False}, {"on": False}),
    ({"brightness": 50}, {"on": True, "bri": 128}),
    ({"brightness": 0}, {"on": False}),
    ({"brightness_change": 20}, {"on": True, "bri": 178}),
    ({"brightness_change": -90}, {"on": True, "bri": 3}),          # dunkler schaltet nie ganz aus
    ({"color": "blau"}, {"on": True, "seg": [{"id": 0, "col": [[0, 0, 255]], "fx": 0},
                                              {"id": 2, "col": [[0, 0, 255]], "fx": 0}]}),
    ({"effect": "Feuer", "speed": 100}, {"on": True, "seg": [{"id": 0, "fx": 6, "sx": 255},
                                                              {"id": 2, "fx": 6, "sx": 255}]}),
    ({"effect": "rainbow"}, {"on": True, "seg": [{"id": 0, "fx": 4}, {"id": 2, "fx": 4}]}),
    ({"preset": "party"}, {"ps": 4}),
    ({"preset": "party", "color": ""}, {"ps": 4}),                 # leere Felder zählen nicht
])
def test_control_sends(fake, registry, wanted, sent):
    out, is_error = registry.execute("wled_control", wanted)
    assert not is_error and "fehler" not in out
    assert fake.posts == [sent]


@pytest.mark.parametrize("wanted, text", [
    ({}, "fehlt"),
    ({"color": "kariert"}, "kariert"),
    ({"effect": "Rainbo Runer"}, "Rainbow Runner"),                # Vorschlag
    ({"preset": "gibtsnicht"}, "Filmabend"),
    ({"preset": "Party", "color": "rot"}, "einzeln"),
])
def test_control_errors_change_nothing(fake, registry, wanted, text):
    out, _ = registry.execute("wled_control", wanted)
    assert text in json.loads(out)["fehler"]
    assert fake.posts == []


def test_darker_keeps_light_off(fake, registry):
    fake.state["on"] = False
    assert "aus" in registry.execute("wled_control", {"brightness_change": -20})[0]
    assert fake.posts == []


def test_status(fake, registry):
    data = json.loads(registry.execute("wled_status", {"list_effects": True})[0])
    assert data == {"an": True, "helligkeit_prozent": 50, "effekt": "Rainbow", "farbe": "#FF0000",
                    "presets": ["Filmabend", "Party"],
                    "effekte": [e for e in EFFECTS if e != "RSVD"]}


def test_offline_is_friendly():
    with pytest.raises(WledError, match="antwortet nicht"):
        Wled("http://127.0.0.1:9").control(on=True)


def test_needs_address():
    reg = ToolRegistry()
    cfg = Config()
    register_wled_tools(reg, cfg)
    assert reg.names() == []
    apply_env_overrides(cfg.data, {"WLED_URL": "http://192.168.1.5"})
    register_wled_tools(reg, cfg)
    assert reg.names() == ["wled_control", "wled_status"]
    cfg.data["wled"]["aktiv"] = False
    reg = ToolRegistry()
    register_wled_tools(reg, cfg)
    assert reg.names() == []


def test_parse_color():
    assert parse_color("#00ff88") == (0, 255, 136)
    assert parse_color("Warm Weiss") == COLORS["warmweiß"]
    assert parse_color("blaues") == COLORS["blau"]
    assert parse_color("orange") == COLORS["orange"]


@pytest.mark.parametrize("text, args", [
    ("Hey Astra, mach das Licht an.", {"on": True}),
    ("Licht aus", {"on": False}),
    ("Schalte die Lichtleiste bitte aus", None),                   # Füllwort mittendrin: Modell
    ("Kannst du das Licht ausschalten?", {"on": False}),
    ("Mach die LED-Leiste rot", {"color": "rot"}),
    ("Licht auf Warmweiß bitte", {"color": "warmweiß"}),
    ("Dimm das Licht auf 30 Prozent", {"brightness": 30}),
    ("Licht 50 %", {"brightness": 50}),
    ("Licht auf 150 Prozent", None),
    ("Mach das Licht etwas heller", {"brightness_change": 20}),
    ("Licht viel dunkler", {"brightness_change": -40}),
    ("Mach das Licht wie am Meer", None),
    ("Mach das Licht in der Küche an", None),
    ("Licht", None),
    ("Mach es lauter", "musik"),
])
def test_quick_commands(text, args):
    found = match(text)
    if args == "musik":
        assert found == ("music_volume", {"change": 15})
    else:
        assert found == (("wled_control", args) if args else None)


def test_quick_command_without_model(fake, registry):
    brain = QuickBrain(object(), registry, Config())               # object() könnte gar nicht antworten
    assert brain.ask("Hey Astra, mach das Licht blau") == "Die Lichtleiste ist an: Farbe blau."
    assert len(fake.posts) == 1
