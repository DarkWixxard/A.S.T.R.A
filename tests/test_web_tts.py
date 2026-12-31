"""Tests für die Piper-Stimme im HUD (POST /api/tts, voice.web_tts)."""

from __future__ import annotations

import io
import re
import sys
import types
import wave

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.interfaces.web import Hub, create_app, web_tts_mode


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    model = tmp_path / "de.onnx"
    model.write_bytes(b"")
    spanish = tmp_path / "es.onnx"
    spanish.write_bytes(b"")
    cfg.data["voice"].update(web_tts="server", piper_model=str(model), piper_speed=1.0,
                             piper_stimmen={"es": str(spanish)})
    return cfg


@pytest.fixture
def piper(monkeypatch):
    calls = []

    class FakeVoice:
        def __init__(self, path):
            self.path = path

        @staticmethod
        def load(path):
            return FakeVoice(path)

        def synthesize_wav(self, text, wav, syn_config=None):
            calls.append((self.path[-7:], text, syn_config and syn_config.length_scale))
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(22050)
            wav.writeframes(b"\x00\x00" * 100)

    module = types.SimpleNamespace(
        PiperVoice=FakeVoice, SynthesisConfig=lambda length_scale: types.SimpleNamespace(length_scale=length_scale))
    monkeypatch.setitem(sys.modules, "piper_tts", module)
    return calls


def _client(config):
    client = TestClient(create_app(config, lambda: None, Hub()), base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    return client, {"X-Astra-Token": token}


def test_tts_returns_wav(config, piper):
    client, head = _client(config)
    res = client.post("/api/tts", json={"text": "**Hallo** Welt."}, headers=head)
    assert res.status_code == 200 and res.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(res.content)) as wav:
        assert wav.getnframes() == 100
    assert piper == [("de.onnx", "Hallo Welt.", None)]
    cfg = client.get("/api/config").json()
    assert cfg["web_tts"] == "server" and cfg["tts_langs"] == ["es"]


def test_tts_language_and_tempo(config, piper):
    client, head = _client(config)
    assert client.post("/api/tts", json={"text": "Hola", "lang": "es-ES", "tempo": 0.8}, headers=head).status_code == 200
    assert piper[0][:2] == ("es.onnx", "Hola") and piper[0][2] == pytest.approx(1.25)
    # Sprache ohne Piper-Stimme: Hinweis statt deutscher Aussprache
    res = client.post("/api/tts", json={"text": "Bonjour", "lang": "fr-FR"}, headers=head)
    assert res.status_code == 503 and "piper_stimmen" in res.json()["detail"]
    assert len(piper) == 1


def test_tts_rejects_bad_requests(config, piper):
    client, head = _client(config)
    assert client.post("/api/tts", json={"text": "x"}).status_code == 403
    assert client.post("/api/tts", content=b"quatsch", headers=head).status_code == 400
    assert client.post("/api/tts", json=["x"], headers=head).status_code == 400
    assert client.post("/api/tts", json={"text": "x" * 3001}, headers=head).status_code == 413
    assert client.post("/api/tts", json={"text": " … "}, headers=head).status_code == 204
    assert piper == []


def test_tts_missing_voice_or_package(config, piper, monkeypatch):
    config.data["voice"]["piper_model"] = "data/piper/fehlt.onnx"
    client, head = _client(config)
    res = client.post("/api/tts", json={"text": "Hallo"}, headers=head)
    assert res.status_code == 503 and "fehlt.onnx" in res.json()["detail"]

    config.data["voice"]["piper_model"] = config.data["voice"]["piper_stimmen"]["es"]
    monkeypatch.setitem(sys.modules, "piper_tts", None)
    monkeypatch.setitem(sys.modules, "piper", None)
    client, head = _client(config)
    res = client.post("/api/tts", json={"text": "Hallo"}, headers=head)
    assert res.status_code == 503 and "pip install piper-tts" in res.json()["detail"]


def test_old_package_name_still_works(config, piper, monkeypatch):
    monkeypatch.setitem(sys.modules, "piper", sys.modules["piper_tts"])
    monkeypatch.setitem(sys.modules, "piper_tts", None)          # piper-tts vor 1.9
    client, head = _client(config)
    assert client.post("/api/tts", json={"text": "Hallo"}, headers=head).status_code == 200


def test_tts_off_in_browser_mode(config, piper):
    config.data["voice"]["web_tts"] = "browser"
    client, head = _client(config)
    assert client.post("/api/tts", json={"text": "x"}, headers=head).status_code == 404
    cfg = client.get("/api/config").json()
    assert cfg["web_tts"] == "browser" and cfg["tts_langs"] == []


def test_local_only_uses_piper_only_when_ready(config, monkeypatch):
    config.data["voice"]["web_tts"] = "browser"
    config.data["privacy"]["local_only"] = True
    monkeypatch.setattr("astra.voice.tts._piper_installed", lambda: True)
    assert web_tts_mode(config) == "server"
    config.data["voice"]["piper_model"] = "data/piper/fehlt.onnx"
    assert web_tts_mode(config) == "browser"
