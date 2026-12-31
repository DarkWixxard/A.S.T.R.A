"""Tests für „Ins Wort fallen“ (astra/web/static/barge.js, voice.ins_wort_fallen)."""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.interfaces.web import Hub, barge_mode, create_app


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    return cfg


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js fehlt")
def test_barge_logic_in_node():
    res = subprocess.run(["node", str(Path(__file__).with_name("barge_check.js"))],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.parametrize("value, mode", [(True, "an"), ("astra", "astra"), (False, "aus"), ("aus", "aus"), ("an", "an")])
def test_mode_from_config(config, value, mode):
    config.data["voice"]["ins_wort_fallen"] = value
    assert barge_mode(config) == mode
    client = TestClient(create_app(config, lambda: None, Hub()), base_url="http://127.0.0.1:8765")
    assert client.get("/api/config").json()["barge"] == mode
    assert "/static/barge.js?v=" in client.get("/").text


def _connect(config, brain):
    client = TestClient(create_app(config, lambda: brain, Hub()), base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    return client.websocket_connect(f"/ws?token={token}", headers={
        "host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"})


class SlowBrain:
    """Wie die echten: ask() löscht am Anfang das Abbruch-Signal."""

    def __init__(self, before_clear=0.0):
        self.started, self.event, self.asked, self.before_clear = threading.Event(), threading.Event(), [], before_clear

    def ask(self, text, on_text=None, on_status=None, confirm=None):
        self.asked.append(text)
        self.started.set()
        time.sleep(self.before_clear)
        self.event.clear()
        if text == "neu":
            on_text("Neue Antwort")
            return "Neue Antwort"
        for _ in range(100):
            on_status("denkt nach")
            if self.event.is_set():
                return "abgebrochen"
            time.sleep(0.01)
        return "komplett"

    def cancel(self):
        self.event.set()

    def reset(self):
        pass


def _until_done(ws, turn):
    seen = []
    while not (seen and seen[-1]["type"] == "done" and seen[-1]["turn"] == turn):
        seen.append(ws.receive_json())
    return seen


@pytest.mark.parametrize("before_clear", [0.0, 0.2])   # 0.2: Stopp kommt, bevor ask() das Signal löscht
def test_interrupt_and_new_question(config, before_clear):
    brain = SlowBrain(before_clear)
    with _connect(config, brain) as ws:
        ws.send_json({"type": "message", "text": "lang", "turn": 1})
        assert brain.started.wait(2)
        ws.send_json({"type": "message", "text": "wartet noch", "turn": 2})
        ws.send_json({"type": "stop"})
        ws.send_json({"type": "message", "text": "neu", "turn": 3})
        seen = _until_done(ws, 3)
    assert [m["text"] for m in seen if m["type"] == "done"] == ["abgebrochen", "", "Neue Antwort"]
    assert [m["turn"] for m in seen if m["type"] == "delta"] == [3]
    assert brain.asked == ["lang", "neu"]               # die wartende Frage kostet nichts mehr
