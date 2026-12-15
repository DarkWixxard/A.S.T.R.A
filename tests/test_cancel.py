"""Tests für den Abbruch laufender Antworten (2.8)."""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.genai import types

from astra import context as ctx
from astra.brain_gemini import GeminiBrain
from astra.config import load_config
from astra.interfaces.web import Hub, create_app
from astra.memory import Memory
from astra.tools import build_registry


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["memory"]["auto_extract"] = False  # keine Hintergrund-Anfragen in Tests
    cfg.data["gemini"]["web_search"] = False
    return cfg


@pytest.fixture
def memory(config):
    return Memory(Path(config.memory["path"]))


@pytest.fixture
def registry(config, memory):
    return build_registry(config, memory, notify=lambda _t: None)


def _chunk(*parts, finish=None):
    return SimpleNamespace(prompt_feedback=None, candidates=[
        SimpleNamespace(content=types.Content(role="model", parts=list(parts)), finish_reason=finish)])


class ScriptedModels:
    """Liefert vorgegebene Runden; on_chunk wird vor jedem Chunk aufgerufen."""

    def __init__(self, turns, on_chunk=None):
        self.turns = list(turns)
        self.on_chunk = on_chunk or (lambda i: None)
        self.calls = []

    def generate_content_stream(self, *, model, contents, config):
        self.calls.append(list(contents))
        chunks = self.turns.pop(0)

        def gen():
            for i, c in enumerate(chunks):
                self.on_chunk(i)
                yield c
        return gen()


def _valid(messages):
    """Gemini-Regeln: beginnt mit Benutzerrunde, wechselt sich ab, jeder Aufruf hat ein Ergebnis."""
    assert ctx.is_user_turn(messages[0])
    roles = [m.role for m in messages]
    assert all(a != b for a, b in zip(roles, roles[1:])), roles
    for i, m in enumerate(messages):
        calls = [p.function_call.name for p in m.parts or [] if p.function_call]
        if calls:
            answers = [p.function_response.name for p in messages[i + 1].parts if p.function_response]
            assert answers == calls


def test_cancel_during_streaming_keeps_partial_text(config, registry, memory):
    brain = None
    models = ScriptedModels([[_chunk(types.Part(text="Es war einmal ")),
                              _chunk(types.Part(text="ein sehr langes Märchen")),
                              _chunk(types.Part(text=" ..."), finish="STOP")]],
                            on_chunk=lambda i: brain.cancel() if i == 1 else None)
    brain = GeminiBrain(config, registry, memory, client=SimpleNamespace(models=models))
    out: list[str] = []
    reply = brain.ask("Erzähl ein Märchen", on_text=out.append)
    assert reply == "Es war einmal"
    assert out[-1].strip() == "[abgebrochen]"
    _valid(brain.messages)


def test_cancel_before_tools_run_skips_them(config, registry, memory, tmp_path):
    brain = None
    models = ScriptedModels([[_chunk(types.Part(function_call=types.FunctionCall(
        name="write_text_file", args={"path": "a.txt", "content": "x"})), finish="STOP")]])
    brain = GeminiBrain(config, registry, memory, client=SimpleNamespace(models=models))
    asked = []

    def confirm(name, data):
        asked.append(name)
        brain.cancel()   # Benutzer drückt Stopp, während die Rückfrage offen ist
        return False

    brain.ask("Schreib eine Datei", confirm=confirm)
    assert not (tmp_path / "a.txt").exists()
    assert len(models.calls) == 1        # keine weitere Runde nach dem Abbruch
    _valid(brain.messages)


def test_cancel_between_tool_rounds(config, registry, memory):
    brain = None
    call = _chunk(types.Part(function_call=types.FunctionCall(name="get_datetime", args={})), finish="STOP")
    models = ScriptedModels([[call], [call], [call]])
    brain = GeminiBrain(config, registry, memory, client=SimpleNamespace(models=models))
    real_execute = registry.execute

    def execute(name, data):
        brain.cancel()   # Stopp, während das erste Werkzeug läuft
        return real_execute(name, data)

    registry.execute = execute
    brain.ask("Wie spät?")
    assert len(models.calls) == 1   # stoppt nach der laufenden Runde
    _valid(brain.messages)


def test_next_question_works_after_cancel(config, registry, memory):
    brain = None
    models = ScriptedModels([
        [_chunk(types.Part(text="A")), _chunk(types.Part(text="B"), finish="STOP")],
        [_chunk(types.Part(text="Neue Antwort"), finish="STOP")],
    ], on_chunk=lambda i: brain.cancel() if (i == 0 and len(models.calls) == 1) else None)
    brain = GeminiBrain(config, registry, memory, client=SimpleNamespace(models=models))
    brain.ask("erste")
    assert brain.ask("zweite") == "Neue Antwort"   # Abbruch-Flag wurde zurückgesetzt
    _valid(brain.messages)


def test_stop_over_websocket(config):
    started, stopped = threading.Event(), threading.Event()

    class SlowBrain:
        def ask(self, text, on_text=None, on_status=None, confirm=None):
            started.set()
            for _ in range(200):
                if stopped.is_set():
                    return "teilweise"
                time.sleep(0.01)
            return "komplett"

        def cancel(self):
            stopped.set()

        def reset(self):
            pass

    app = create_app(config, SlowBrain, Hub())
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    with client.websocket_connect(f"/ws?token={token}", headers={
            "host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}) as ws:
        ws.send_json({"type": "message", "text": "lang"})
        assert started.wait(2)
        ws.send_json({"type": "stop"})
        assert ws.receive_json() == {"type": "done", "text": "teilweise"}
