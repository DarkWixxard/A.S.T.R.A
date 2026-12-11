"""Tests ohne echte API-Aufrufe:  python -m pytest -q"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from astra.brain import AstraBrain, _sanitize_after_fallback
from astra.config import Config, load_config
from astra.memory import Memory
from astra.tools import build_registry


# ------------------------------------------------------------------ Fixtures
@pytest.fixture
def config(tmp_path) -> Config:
    cfg = load_config()
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    return cfg


@pytest.fixture
def memory(config) -> Memory:
    return Memory(config.resolve_path(config.memory["path"]))


@pytest.fixture
def registry(config, memory):
    return build_registry(config, memory, notify=lambda _t: None)


# ------------------------------------------------------------------ Konfiguration
def test_config_defaults(config):
    assert config.claude["model"] == "claude-opus-5-5"
    assert config.web["host"] == "127.0.0.1"


# ------------------------------------------------------------------ Gedächtnis
def test_memory_roundtrip(memory, config):
    entry = memory.remember("Lieblingsfarbe ist Cyan", "vorliebe")
    assert memory.search("cyan")[0]["id"] == entry["id"]
    # neu laden -> bleibt gespeichert
    again = Memory(config.resolve_path(config.memory["path"]))
    assert again.search("lieblingsfarbe")
    assert again.forget(entry["id"])
    assert not again.search("cyan")


# ------------------------------------------------------------------ Werkzeuge
def test_tool_definitions_sorted_and_valid(registry):
    defs = registry.definitions()
    names = [d["name"] for d in defs]
    assert names == sorted(names)
    for d in defs:
        assert d["input_schema"]["type"] == "object"
        assert d["eager_input_streaming"] is True


def test_validation(registry):
    assert registry.validate("set_timer", {"minutes": 1}) == "Pflichtfeld fehlt: message"
    assert registry.validate("set_timer", {"minutes": "x", "message": "a"})
    assert registry.validate("set_timer", {"minutes": 2, "message": "Tee"}) is None
    assert registry.validate("gibt_es_nicht", {})


def test_file_tools_stay_in_root(registry, tmp_path):
    out, err = registry.execute("write_text_file", {"path": "notiz.txt", "content": "Hallo"})
    assert not err and (tmp_path / "notiz.txt").read_text() == "Hallo"
    out, err = registry.execute("read_text_file", {"path": "notiz.txt"})
    assert out == "Hallo"
    out, err = registry.execute("read_text_file", {"path": "../../etc/passwd"})
    assert err and "außerhalb" in out


def test_datetime_tool(registry):
    out, err = registry.execute("get_datetime", {})
    assert not err and "uhrzeit" in out


# ------------------------------------------------------------------ Fallback-Bereinigung
def test_sanitize_after_fallback():
    blocks = [
        SimpleNamespace(type="thinking"),
        SimpleNamespace(type="text", text="Teil 1"),
        SimpleNamespace(type="tool_use", id="t1"),
        SimpleNamespace(type="fallback"),
        SimpleNamespace(type="thinking"),
        SimpleNamespace(type="text", text="Teil 2"),
    ]
    cleaned = [b.type for b in _sanitize_after_fallback(blocks)]
    assert cleaned == ["text", "fallback", "thinking", "text"]


# ------------------------------------------------------------------ Gehirn mit Fake-Client
class FakeStream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        for block in self.message.content:
            if block.type == "text":
                yield SimpleNamespace(type="text", text=block.text)

    def get_final_message(self):
        return self.message


class FakeMessages:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        return FakeStream(self.replies.pop(0))


class FakeClient:
    def __init__(self, replies):
        self.messages = FakeMessages(replies)
        self.beta = SimpleNamespace(messages=self.messages)


def _msg(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks))


def test_brain_runs_tool_loop(config, registry, memory):
    client = FakeClient([
        _msg("tool_use",
             SimpleNamespace(type="text", text="Ich merke es mir. "),
             SimpleNamespace(type="tool_use", id="tu_1", name="remember",
                             input={"fact": "Mag Tee", "category": "vorliebe"})),
        _msg("end_turn", SimpleNamespace(type="text", text="Erledigt.")),
    ])
    brain = AstraBrain(config, registry, memory, client=client)
    chunks: list[str] = []
    reply = brain.ask("Merk dir, dass ich Tee mag", on_text=chunks.append)

    assert reply == "Ich merke es mir. Erledigt."
    assert memory.search("tee")
    # Anfrage enthält Fallbacks, Websuche und adaptives Denken
    first = client.messages.calls[0]
    assert first["fallbacks"] == "default"
    assert first["thinking"] == {"type": "adaptive"}
    assert any(t.get("type") == "web_search_20260318" for t in first["tools"])
    # Verlauf: user, assistant(tool_use), user(tool_result), assistant
    roles = [m["role"] for m in brain.messages]
    assert roles == ["user", "assistant", "user", "assistant"]
    assert brain.messages[2]["content"][0]["tool_use_id"] == "tu_1"


def test_brain_respects_declined_confirmation(config, registry, memory):
    client = FakeClient([
        _msg("tool_use", SimpleNamespace(type="tool_use", id="tu_9", name="run_shell_command",
                                         input={"command": "rm -rf /", "reason": "test"})),
        _msg("end_turn", SimpleNamespace(type="text", text="Verstanden, abgebrochen.")),
    ])
    brain = AstraBrain(config, registry, memory, client=client)
    asked = []
    brain.ask("Lösch alles", confirm=lambda name, data: asked.append(name) or False)
    assert asked == ["run_shell_command"]
    result = brain.messages[2]["content"][0]
    assert result["is_error"] and "abgelehnt" in result["content"]


def test_brain_refusal_rolls_back(config, registry, memory):
    client = FakeClient([_msg("refusal")])
    brain = AstraBrain(config, registry, memory, client=client)
    reply = brain.ask("...")
    assert "nicht helfen" in reply
    assert brain.messages == []
