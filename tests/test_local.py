"""Tests für den lokalen Modus (2.5): Ollama-Gehirn, lokale Suche, Nur-lokal-Schutz, Piper."""

from __future__ import annotations

import json
import wave
from pathlib import Path

import pytest

from astra import context as ctx
from astra.brain import create_brain, friendly_error
from astra.brain_local import LocalBrain, LocalBrainError, _wrap
from astra.config import load_config
from astra.memory import Memory
from astra.privacy import enforce_local_only, is_private_url
from astra.tools import build_registry
from astra.tools.local_search import parse_duckduckgo, search


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["provider"] = "ollama"
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["memory"]["auto_extract"] = False  # keine Hintergrund-Anfragen in Tests
    cfg.data["ollama"]["web_search"] = False
    return cfg


@pytest.fixture
def memory(config):
    return Memory(Path(config.memory["path"]))


@pytest.fixture
def registry(config, memory):
    return build_registry(config, memory, notify=lambda _t: None)


class FakeOllama:
    """Simuliert /api/chat: jede Runde ist eine Liste von NDJSON-Zeilen."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.payloads = []

    def __call__(self, url, payload, timeout):
        assert url.endswith("/api/chat")
        self.payloads.append(json.loads(json.dumps(payload)))
        return iter(self.turns.pop(0))


def text(*pieces, done_reason="stop"):
    lines = [{"message": {"role": "assistant", "content": p}, "done": False} for p in pieces]
    lines.append({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": done_reason})
    return lines


def tool_call(name, args):
    return [{"message": {"role": "assistant", "content": "",
                         "tool_calls": [{"function": {"name": name, "arguments": args}}]}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"}]


# ------------------------------------------------------------------ Gehirn
def test_create_brain_ollama(config, registry, memory):
    assert isinstance(create_brain(config, registry, memory), LocalBrain)


def test_local_tool_loop(config, registry, memory):
    fake = FakeOllama([tool_call("remember", {"fact": "Mag Tee", "category": "vorliebe"}),
                       text("Ich habe es ", "mir gemerkt.")])
    brain = LocalBrain(config, registry, memory, transport=fake)
    chunks = []
    reply = brain.ask("Merk dir, dass ich Tee mag", on_text=chunks.append)
    assert reply == "Ich habe es mir gemerkt."
    assert memory.search("tee")
    assert [m["role"] for m in brain.messages] == ["user", "assistant", "tool", "assistant"]
    first = fake.payloads[0]
    assert first["messages"][0]["role"] == "system" and "Langzeitgedächtnis" in first["messages"][0]["content"]
    assert first["stream"] is True and first["think"] is False
    assert first["options"]["num_ctx"] == 16384
    names = {t["function"]["name"] for t in first["tools"]}
    assert "remember" in names and "run_shell_command" in names
    # Werkzeug-Ergebnis geht in der zweiten Runde mit
    assert fake.payloads[1]["messages"][-1]["role"] == "tool"


def test_local_confirmation_declined(config, registry, memory, tmp_path):
    fake = FakeOllama([tool_call("write_text_file", {"path": "a.txt", "content": "x"}), text("Ok.")])
    brain = LocalBrain(config, registry, memory, transport=fake)
    asked = []
    brain.ask("Schreib", confirm=lambda n, d: asked.append(n) or False)
    assert asked == ["write_text_file"] and not (tmp_path / "a.txt").exists()
    assert "abgelehnt" in brain.messages[2]["content"]


def test_think_tags_are_hidden(config, registry, memory):
    fake = FakeOllama([text("<think>hm, ", "überlegen</think>", "Antwort!")])
    brain = LocalBrain(config, registry, memory, transport=fake)
    out = []
    assert brain.ask("?", on_text=out.append) == "Antwort!"
    assert "überlegen" not in "".join(out)


def test_string_arguments_are_parsed(config, registry, memory):
    fake = FakeOllama([tool_call("remember", json.dumps({"fact": "Hat Katze"})), text("Gut.")])
    LocalBrain(config, registry, memory, transport=fake).ask("Katze")
    assert memory.search("katze")


def test_local_cancel_keeps_history_valid(config, registry, memory):
    brain = None

    def gen():
        yield {"message": {"content": "Es war "}, "done": False}
        brain.cancel()
        yield {"message": {"content": "einmal"}, "done": False}
        yield {"done": True}

    brain = LocalBrain(config, registry, memory, transport=lambda *a: gen())
    assert brain.ask("Märchen") == "Es war"
    assert [m["role"] for m in brain.messages] == ["user", "assistant"]


def test_local_history_persists(config, registry, memory):
    LocalBrain(config, registry, memory, channel="cli", transport=FakeOllama([text("Hallo!")])).ask("Hi")
    again = LocalBrain(config, registry, Memory(Path(config.memory["path"])), channel="cli",
                       transport=FakeOllama([]))
    assert again.history() == [{"role": "user", "text": "Hi"}, {"role": "astra", "text": "Hallo!"}]


def test_local_compaction(config, registry, memory):
    config.data["context"].update({"max_chars": 600, "keep_turns": 2})
    turns = []
    for i in range(12):
        turns.append(text("x" * 120))
        if i >= 3:
            turns.append(text("Zusammenfassung: Benutzer heißt Emil."))
    fake = FakeOllama(turns)
    brain = LocalBrain(config, registry, memory, transport=fake)
    for i in range(8):
        brain.ask("Ich heiße Emil" if i == 0 else f"Frage {i}")
    assert brain.summary.startswith("Zusammenfassung")
    assert brain.messages[0]["role"] == "user"
    assert ctx.estimate_chars(_wrap(brain.messages)) <= 1200


def test_gemini_history_is_not_loaded_into_local(config, registry, memory):
    sid = memory.storage.new_session("web")
    memory.storage.save_messages(sid, [{"role": "user", "parts": [{"text": "hi"}]}])
    assert LocalBrain(config, registry, memory, channel="web", transport=FakeOllama([])).messages == []


def test_friendly_errors(config, registry, memory):
    def offline(*a):
        raise LocalBrainError("Ollama ist unter http://127.0.0.1:11434 nicht erreichbar. Läuft Ollama?")

    brain = LocalBrain(config, registry, memory, transport=offline)
    with pytest.raises(LocalBrainError) as exc:
        brain.ask("hallo")
    assert "Läuft Ollama" in friendly_error(exc.value)
    assert brain.messages == []


# ------------------------------------------------------------------ Suche
DDG = """
<div class="result results_links results_links_deep web-result ">
 <a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.raspberrypi.com%2Fproducts%2Fai%2Dhat%2F&amp;rut=abc">Raspberry Pi <b>AI HAT</b>+</a>
 <a class="result__snippet" href="#">Der AI HAT+ bringt <b>26 TOPS</b> auf den Pi 5.</a>
</div>
<div class="result results_links results_links_deep result--ad ">
 <a class="result__a" href="https://duckduckgo.com/y.js?ad_domain=x">Werbung</a>
</div>
<div class="result results_links web-result ">
 <a class="result__a" href="https://example.org/test">Zweiter &amp; Treffer</a>
</div>
"""


def test_parse_duckduckgo():
    results = parse_duckduckgo(DDG)
    assert results[0] == {"titel": "Raspberry Pi AI HAT+", "url": "https://www.raspberrypi.com/products/ai-hat/",
                          "auszug": "Der AI HAT+ bringt 26 TOPS auf den Pi 5."}
    assert [r["titel"] for r in results] == ["Raspberry Pi AI HAT+", "Zweiter & Treffer"]


def test_search_sends_only_query():
    seen = []

    def fetch(url):
        seen.append(url)
        return json.dumps({"results": [{"title": "T", "url": "https://x", "content": "c"}]})

    out = search("Wetter Erlangen", "http://pi.lan:8888", fetch=fetch)
    assert out["quelle"] == "SearXNG" and out["ergebnisse"][0]["titel"] == "T"
    assert seen == ["http://pi.lan:8888/search?q=Wetter+Erlangen&format=json&language=de"]


def test_local_search_tool_registered(config, memory):
    config.data["ollama"]["web_search"] = True
    reg = build_registry(config, memory, notify=lambda _t: None)
    LocalBrain(config, reg, memory, transport=FakeOllama([]))
    assert reg.get("web_search") is not None
    assert reg.get("start_research") is None  # Recherche-Agent braucht Gemini


# ------------------------------------------------------------------ Nur lokal
def test_local_only_requires_ollama(config):
    config.data["privacy"]["local_only"] = True
    config.data["provider"] = "gemini"
    with pytest.raises(SystemExit, match="ollama"):
        enforce_local_only(config)


def test_local_only_switches_voice_and_ntfy(config):
    config.data["privacy"]["local_only"] = True
    config.data["voice"].update({"stt_engine": "google", "tts_engine": "edge", "piper_model": ""})
    config.data["notifications"]["ntfy_url"] = "https://ntfy.sh/geheim"
    notes = enforce_local_only(config)
    assert config.voice["stt_engine"] == "whisper"
    assert config.voice["tts_engine"] == "pyttsx3"
    assert config.section("notifications")["ntfy_url"] == ""
    assert len(notes) == 3


def test_local_only_rejects_remote_ollama(config):
    config.data["privacy"]["local_only"] = True
    config.data["ollama"]["url"] = "https://ollama.example.com"
    with pytest.raises(SystemExit, match="Heimnetz"):
        enforce_local_only(config)


def test_is_private_url():
    assert is_private_url("http://127.0.0.1:11434")
    assert is_private_url("http://localhost:11434")
    assert is_private_url("http://192.168.178.20:11434")
    assert is_private_url("http://pi.lan:8888")
    assert not is_private_url("https://93.184.216.34")


def test_off_by_default(config):
    assert enforce_local_only(config) == []


def test_api_config_reports_local_only(config):
    import re

    from fastapi.testclient import TestClient

    from astra.interfaces.web import Hub, create_app

    config.data["privacy"]["local_only"] = True
    client = TestClient(create_app(config, lambda: None, Hub()), base_url="http://127.0.0.1:8765")
    cfg = client.get("/api/config").json()
    assert cfg["local_only"] is True and cfg["provider"] == "Lokal"
    assert re.search(cfg["wake_pattern"], "hey astra", re.I)


# ------------------------------------------------------------------ Piper
def test_piper_writes_wav(config, tmp_path, monkeypatch):
    import sys
    import types

    calls = {}

    class FakeVoice:
        @staticmethod
        def load(path):
            calls["model"] = path
            return FakeVoice()

        def synthesize_wav(self, text, wav, syn_config=None):
            calls["text"], calls["cfg"] = text, syn_config
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(22050)
            wav.writeframes(b"\x00\x00" * 100)

    class FakeSynthesisConfig:
        def __init__(self, length_scale):
            self.length_scale = length_scale

    monkeypatch.setitem(sys.modules, "piper_tts", types.SimpleNamespace(PiperVoice=FakeVoice,
                                                                     SynthesisConfig=FakeSynthesisConfig))
    model = tmp_path / "de.onnx"
    model.write_bytes(b"")
    config.data["voice"].update({"tts_engine": "piper", "piper_model": str(model), "piper_speed": 1.25})
    from astra.voice.tts import Speaker

    out = tmp_path / "out.wav"
    Speaker(config).synthesize_piper("Hallo", str(out))
    with wave.open(str(out)) as wav:
        assert wav.getnframes() == 100
    assert calls["text"] == "Hallo" and calls["model"] == str(model)
    assert abs(calls["cfg"].length_scale - 0.8) < 1e-9


def test_piper_missing_model_is_reported(config, tmp_path, monkeypatch):
    config.data["voice"].update({"tts_engine": "piper", "piper_model": str(tmp_path / "fehlt.onnx")})
    import sys
    import types

    from astra.voice.tts import Speaker

    monkeypatch.setitem(sys.modules, "piper_tts", types.SimpleNamespace(PiperVoice=None))
    with pytest.raises(FileNotFoundError):
        Speaker(config).synthesize_piper("x", str(tmp_path / "o.wav"))
