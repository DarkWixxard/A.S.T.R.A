"""Sehen (2.7): Bildschirm nur mit Bestätigung, Bilder/PDFs, Uploads aus dem HUD."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from astra import vision
from astra.brain_local import LocalBrain
from astra.config import load_config
from astra.interfaces.web import Hub, create_app
from astra.memory import Memory
from astra.tools import build_registry
from astra.vision import Uploads, Vision, VisionError, engine_for, shrink
from tests.test_local import FakeOllama, text, tool_call

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["vision"]["upload_path"] = str(tmp_path / "uploads")
    cfg.data["ollama"]["web_search"] = False
    return cfg


def test_engine_choice(config):
    assert engine_for(config) == "gemini"
    config.data["provider"] = "ollama"
    assert engine_for(config) == "ollama"
    config.data["provider"] = "gemini"
    config.data["vision"]["engine"] = "ollama"
    assert engine_for(config) == "ollama"
    config.data["vision"]["engine"] = "gemini"
    config.data["privacy"]["local_only"] = True
    assert engine_for(config) == "ollama"  # local_only gewinnt immer


def test_uploads_roundtrip_and_traversal(tmp_path):
    up = Uploads(tmp_path / "u")
    ref = up.save(PNG_1PX, "Foto vom Handy.PNG")
    assert ref.startswith("upload:") and ref.endswith(".png")
    assert up.resolve(ref).read_bytes() == PNG_1PX
    for bad in ("upload:../memory.json", "upload:..\\x.png", "upload:", "upload:.hidden"):
        with pytest.raises(VisionError):
            up.resolve(bad)
    with pytest.raises(VisionError, match="nicht unterstützt"):
        up.save(b"MZ", "virus.exe")


class FakeGemini:
    def __init__(self):
        self.calls = []
        outer = self

        class Models:
            def generate_content(self, model, contents):
                outer.calls.append((model, contents))
                return type("R", (), {"text": "Ein rotes Fenster mit Fehlermeldung."})()

        self.models = Models()


def test_gemini_gets_image_bytes(config):
    fake = FakeGemini()
    out = Vision(config, gemini_client=fake).describe(PNG_1PX, "image/png", "Was steht da?")
    assert out == "Ein rotes Fenster mit Fehlermeldung."
    model, contents = fake.calls[0]
    assert model == config.section("gemini")["model"]
    assert contents[0].inline_data.data == PNG_1PX and contents[0].inline_data.mime_type == "image/png"
    assert contents[1] == "Was steht da?"


def test_ollama_vision_model(config):
    config.data["provider"] = "ollama"
    with pytest.raises(VisionError, match="vision_model"):
        Vision(config).describe(PNG_1PX, "image/png")
    config.data["ollama"]["vision_model"] = "qwen2.5vl:7b"
    sent = []

    def transport(url, payload, timeout):
        sent.append(json.loads(json.dumps(payload)))
        return iter([{"message": {"content": "Eine "}}, {"message": {"content": "Katze."}, "done": True}])

    assert Vision(config, ollama_transport=transport).describe(PNG_1PX, "image/png") == "Eine Katze."
    msg = sent[0]["messages"][0]
    assert sent[0]["model"] == "qwen2.5vl:7b" and base64.b64decode(msg["images"][0]) == PNG_1PX


def test_local_pdf_becomes_text(config, monkeypatch):
    config.data["provider"] = "ollama"
    monkeypatch.setattr(vision, "pdf_text", lambda data: "Rechnung Nr. 42")
    assert Vision(config).describe(b"%PDF-1.4", "application/pdf") == "Rechnung Nr. 42"


def test_large_image_is_shrunk():
    Image = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    Image.new("RGB", (4000, 2000), "white").save(buf, "PNG")
    data, mime = shrink(buf.getvalue(), "image/png")
    assert mime == "image/jpeg" and max(Image.open(io.BytesIO(data)).size) == vision.MAX_SIDE


def _brain(config, turns, monkeypatch, shots):
    config.data["provider"] = "ollama"
    config.data["ollama"]["vision_model"] = "qwen2.5vl:7b"
    monkeypatch.setattr(vision, "capture_screen", lambda monitor=1: shots.append(monitor) or (PNG_1PX, "image/png"))
    monkeypatch.setattr(vision.Vision, "_ask_ollama", lambda self, data, q: "Ein Code-Editor.")
    memory = Memory(Path(config.memory["path"]))
    registry = build_registry(config, memory, notify=lambda _t: None)
    return LocalBrain(config, registry, memory, transport=FakeOllama(turns))


def test_screenshot_only_after_confirmation(config, monkeypatch):
    shots: list[int] = []
    brain = _brain(config, [tool_call("look_at_screen", {}), text("Ok.")], monkeypatch, shots)
    asked = []
    brain.ask("Was ist auf meinem Bildschirm?", confirm=lambda n, d: asked.append(n) or False)
    assert asked == ["look_at_screen"] and shots == []

    brain = _brain(config, [tool_call("look_at_screen", {"monitor": 2}), text("Du hast einen Editor offen.")],
                   monkeypatch, shots)
    reply = brain.ask("Was ist auf meinem Bildschirm?", confirm=lambda n, d: True)
    assert shots == [2] and reply == "Du hast einen Editor offen."
    assert "Ein Code-Editor." in brain.messages[2]["content"]


def test_look_at_upload_and_file_root(config, monkeypatch, tmp_path):
    shots: list[int] = []
    ref = Uploads.from_config(config).save(PNG_1PX, "a.png")
    brain = _brain(config, [tool_call("look_at_image", {"path": ref}), text("Ein Bild."),
                            tool_call("look_at_image", {"path": "../ausserhalb.png"}), text("Geht nicht.")],
                   monkeypatch, shots)
    brain.ask("Was ist das?")
    assert "Ein Code-Editor." in brain.messages[2]["content"]
    brain.ask("Und das?")
    assert "nicht erlaubt" in brain.messages[-2]["content"]


def test_upload_endpoint(config):
    app = create_app(config, lambda: None, Hub())
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    assert client.post("/api/upload", content=PNG_1PX, headers={"X-Filename": "a.png"}).status_code == 403
    token = app.state.ws_token
    res = client.post("/api/upload", content=PNG_1PX,
                      headers={"X-Astra-Token": token, "X-Filename": "Bildschirmfoto%20%C3%BC.png"})
    assert res.status_code == 200
    ref = res.json()["ref"]
    assert Uploads.from_config(config).resolve(ref).read_bytes() == PNG_1PX
    bad = client.post("/api/upload", content=b"x", headers={"X-Astra-Token": token, "X-Filename": "a.exe"})
    assert bad.status_code == 400


def test_image_content_counts_as_untrusted(config, monkeypatch):
    shots: list[int] = []
    brain = _brain(config, [tool_call("look_at_screen", {}), text("Ok.")], monkeypatch, shots)
    brain.ask("Was ist auf meinem Bildschirm?", confirm=lambda n, d: True)
    assert brain.registry.tainted and brain.registry.needs_confirm("open_url")
