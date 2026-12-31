"""Tests für die lokale Spracherkennung im HUD (POST /api/stt)."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.interfaces.web import Hub, create_app, web_stt_mode
from astra.voice.transcriber import Transcriber, TranscriberUnavailable


class FakeTranscriber:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio):
        self.calls.append(audio)
        return "hey astra wie spät ist es"


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["voice"]["web_stt"] = "server"
    return cfg


def _client(config, transcriber):
    client = TestClient(create_app(config, lambda: None, Hub(), transcriber=transcriber),
                        base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    return client, token


def test_stt_with_token(config):
    fake = FakeTranscriber()
    client, token = _client(config, fake)
    res = client.post("/api/stt", content=b"\x1aE\xdf\xa3audio", headers={"X-Astra-Token": token})
    assert res.status_code == 200 and res.json()["text"] == "hey astra wie spät ist es"
    assert fake.calls == [b"\x1aE\xdf\xa3audio"]
    assert client.get("/api/config").json()["web_stt"] == "server"


def test_stt_requires_token(config):
    fake = FakeTranscriber()
    client, _ = _client(config, fake)
    assert client.post("/api/stt", content=b"x").status_code == 403
    assert client.post("/api/stt", content=b"x", headers={"X-Astra-Token": "falsch"}).status_code == 403
    assert fake.calls == []


def test_stt_off_in_browser_mode(config):
    config.data["voice"]["web_stt"] = "browser"
    client, token = _client(config, FakeTranscriber())
    assert client.post("/api/stt", content=b"x", headers={"X-Astra-Token": token}).status_code == 404


def test_local_only_forces_server_stt(config):
    config.data["voice"]["web_stt"] = "browser"
    config.data["privacy"]["local_only"] = True
    assert web_stt_mode(config) == "server"


def test_missing_whisper_gives_hint(config, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_whisper(name, *a, **k):
        if name == "faster_whisper":
            raise ImportError
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_whisper)
    client, token = _client(config, Transcriber(config))
    res = client.post("/api/stt", content=b"x", headers={"X-Astra-Token": token})
    assert res.status_code == 503 and "faster-whisper" in res.json()["detail"]
    with pytest.raises(TranscriberUnavailable):
        Transcriber(config).transcribe(b"x")


def test_transcriber_uses_model(config):
    seg = SimpleNamespace(text=" Hallo Welt ")
    model = SimpleNamespace(transcribe=lambda audio, language, vad_filter, **kw: ([seg], SimpleNamespace(duration=1.0)))
    assert Transcriber(config, model=model).transcribe(b"abc") == "Hallo Welt"
    with pytest.raises(ValueError):
        Transcriber(config, model=model).transcribe(b"0" * 10_000_001)


def test_transcriber_fast_settings_and_preload(config):
    seen = {}

    def transcribe(audio, **kw):
        seen.update(kw)
        return [], SimpleNamespace(duration=0.5)
    t = Transcriber(config, model=SimpleNamespace(transcribe=transcribe))
    t.preload()                                   # Modell da -> nichts zu tun, kein Fehler
    assert t.transcribe(b"abc") == ""
    assert seen["beam_size"] == 5 and seen["condition_on_previous_text"] is False


def test_whisper_phantoms_are_filtered():
    from astra.voice.transcriber import clean_segments

    def seg(text, no_speech=0.1, logprob=-0.3, ratio=1.5):
        return SimpleNamespace(text=text, no_speech_prob=no_speech, avg_logprob=logprob, compression_ratio=ratio)
    assert clean_segments([seg(" Sorry for that.")]) == ""                         # typischer Phantomsatz
    assert clean_segments([seg("Musik", no_speech=0.9, logprob=-1.0)]) == ""       # keine Sprache
    loop = " ".join(["Es ist cool."] * 9)
    assert clean_segments([seg("Such mir Wanderwege."), seg(loop, ratio=3.1)]) == "Such mir Wanderwege."
    assert clean_segments([seg("Ich denke, AI ist cool. Es ist cool. Es ist cool. Es ist cool.")]) \
        == "Ich denke, AI ist cool. Es ist cool."
    assert clean_segments([seg("Astra, zeig mir Nummer 3.")]) == "Astra, zeig mir Nummer 3."


def test_preload_warms_up_model(config):
    calls = []

    def transcribe(audio, **kw):
        calls.append((len(audio) if hasattr(audio, "__len__") else "aufnahme", kw["vad_filter"]))
        return iter([]), SimpleNamespace(duration=1.0)
    t = Transcriber(config, model=SimpleNamespace(transcribe=transcribe))
    t.preload()
    assert calls == [(16000, False), (16000, True)]
    t.preload()                                   # nur einmal pro Start, nie mittendrin
    t.transcribe(b"abc")
    assert len(calls) == 3 and calls[-1][0] == "aufnahme"


def test_whisper_preload_only_on_real_start(config, monkeypatch):
    from astra.voice import transcriber as tr
    started = []
    monkeypatch.setattr(tr.Transcriber, "preload", lambda self: started.append(self))
    config.data["voice"]["web_stt"] = "server"
    create_app(config, lambda: None, Hub())                       # z. B. in Tests: nicht vorladen
    assert started == []
    create_app(config, lambda: None, Hub(), preload_stt=True)     # echter Start (run_web)
    import time
    for _ in range(50):
        if started:
            break
        time.sleep(0.01)
    assert len(started) == 1


def test_vocabulary_includes_own_words_once(config):
    from astra.voice.transcriber import vocabulary

    words = vocabulary({"wake_word": "hey astra", "whisper_woerter": ["Kubernetes", "kernel", ""]})
    assert words[0] == "Astra" and words[-1] == "Kubernetes"
    assert [w.lower() for w in words].count("kernel") == 1
    seen = {}
    config.data["voice"]["whisper_woerter"] = ["Kemnath"]

    def transcribe(audio, **kw):
        seen.update(kw)
        return [], SimpleNamespace(duration=0.5)
    Transcriber(config, model=SimpleNamespace(transcribe=transcribe)).transcribe(b"abc")
    assert "recherchiere" in seen["hotwords"] and "Kemnath" in seen["hotwords"]
    assert "initial_prompt" not in seen


def test_parroted_word_list_is_recognized_again(config):
    calls = []

    def transcribe(audio, **kw):
        calls.append("hotwords" in kw)
        text = "Astra, recherchiere, Kernel, Betriebssystem," if "hotwords" in kw else "Astra, wie spät ist es?"
        return [SimpleNamespace(text=text)], SimpleNamespace(duration=0.5)
    t = Transcriber(config, model=SimpleNamespace(transcribe=transcribe))
    assert t.transcribe(b"abc") == "Astra, wie spät ist es?" and calls == [True, False]


def test_real_command_is_not_taken_for_the_word_list():
    from astra.voice.transcriber import DEFAULT_WORDS, is_parroted

    words = ["Astra", *DEFAULT_WORDS]
    assert not is_parroted("Astra, recherchiere über den Kernel, den man bei einem Betriebssystem verwendet", words)
    assert not is_parroted("Astra, Kalender.", words)
