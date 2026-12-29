"""Tests für Phase 1 des Entwicklungsplans (Sicherheit, Wake-Word, Audit-Log)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from astra import log as astra_log
from astra.config import load_config
from astra.interfaces.cli import _strip_wake_word, parse_yes_no
from astra.interfaces.web import Hub, create_app
from astra.memory import Memory
from astra.tools import build_registry
from astra.wake import pattern_from_config, strip_wake_word, wake_pattern


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["logging"]["path"] = str(tmp_path / "logs")
    return cfg


@pytest.fixture
def registry(config):
    return build_registry(config, Memory(Path(config.memory["path"])), notify=lambda _t: None)


# ------------------------------------------------------------------ 1.1 WebSocket
class _FakeBrain:
    def ask(self, text, on_text=None, on_status=None, confirm=None):
        return f"echo: {text}"

    def reset(self):
        pass


@pytest.fixture
def web(config):
    app = create_app(config, _FakeBrain, Hub())
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    return app, client


# Der Test-Client setzt beim WebSocket sonst "testserver" als Host
OWN = {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}


def _token_from_page(client) -> str:
    html = client.get("/").text
    return re.search(r'<meta name="astra-token" content="([^"]+)">', html).group(1)


def test_index_contains_token(web):
    app, client = web
    assert _token_from_page(client) == app.state.ws_token


def test_ws_with_token_and_own_origin_works(web):
    _, client = web
    token = _token_from_page(client)
    with client.websocket_connect(f"/ws?token={token}", headers=OWN) as ws:
        ws.send_json({"type": "message", "text": "hallo"})
        assert ws.receive_json() == {"type": "done", "text": "echo: hallo"}


def test_ws_without_token_rejected(web):
    _, client = web
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws", headers=OWN):
            pass
    assert exc.value.code == 1008


def test_ws_foreign_origin_rejected(web):
    _, client = web
    token = _token_from_page(client)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws?token={token}", headers={**OWN, "origin": "https://evil.example"}):
            pass
    assert exc.value.code == 1008


def test_foreign_host_header_rejected(config):
    client = TestClient(create_app(config, _FakeBrain, Hub()), base_url="http://evil.example:8765")
    assert client.get("/").status_code == 400
    assert client.get("/api/research").status_code == 400


# ------------------------------------------------------------------ 1.2 Härtung
@pytest.mark.parametrize("answer,expected", [
    ("ja", True), ("Ja, bitte.", True), ("okay mach", True), ("bestätigt", True),
    ("mach das nicht", False), ("nein", False), ("ja nein", False), ("lieber nicht", False),
    ("jahr", False), ("", False), ("ähm", False),
])
def test_voice_confirmation_whole_words(answer, expected):
    assert parse_yes_no(answer) is expected


def test_sensitive_files_are_blocked(registry, tmp_path):
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "id_rsa").write_text("GEHEIM")
    (tmp_path / ".env").write_text("GEMINI_API_KEY=x")
    (tmp_path / "notiz.txt").write_text("ok")
    for path in (".ssh/id_rsa", ".env"):
        out, err = registry.execute("read_text_file", {"path": path})
        assert err and "verweigert" in out, path
    out, err = registry.execute("write_text_file", {"path": ".ssh/authorized_keys", "content": "x"})
    assert err and "verweigert" in out
    out, err = registry.execute("list_directory", {"path": "."})
    listing = json.loads(out)["eintraege"]
    assert "notiz.txt" in listing and ".ssh/" not in listing and ".env" not in listing


def test_blocked_paths_from_config(config, tmp_path):
    config.data["tools"]["blocked_paths"] = ["Steuer", "*.pdf"]
    reg = build_registry(config, Memory(Path(config.memory["path"])), notify=lambda _t: None)
    (tmp_path / "Steuer").mkdir()
    (tmp_path / "Steuer" / "a.txt").write_text("x")
    (tmp_path / "rechnung.pdf").write_text("x")
    assert reg.execute("read_text_file", {"path": "Steuer/a.txt"})[1]
    assert reg.execute("read_text_file", {"path": "rechnung.pdf"})[1]


def test_read_confirmation_optional(config):
    assert build_registry(config, Memory(Path(config.memory["path"]))).get("read_text_file").confirm is False
    config.data["tools"]["confirm_file_read"] = True
    assert build_registry(config, Memory(Path(config.memory["path"]))).get("read_text_file").confirm is True


@pytest.mark.parametrize("name", ["notepad & calc", "spotify | del", "..\\evil.bat", "/bin/sh", "a\nb"])
def test_open_application_rejects_metacharacters(registry, monkeypatch, name):
    import astra.tools.builtin as builtin

    started = []
    monkeypatch.setattr(builtin.platform, "system", lambda: "Windows")
    monkeypatch.setattr(builtin.os, "startfile", lambda n: started.append(n), raising=False)
    monkeypatch.setattr(builtin.subprocess, "Popen", lambda *a, **k: started.append(a))
    out, err = registry.execute("open_application", {"name": name})
    assert not err and "kein gültiger Programmname" in out
    assert started == []


def test_open_application_windows_uses_startfile(registry, monkeypatch):
    import astra.tools.builtin as builtin

    started = []
    monkeypatch.setattr(builtin.platform, "system", lambda: "Windows")
    monkeypatch.setattr(builtin.os, "startfile", lambda n: started.append(n), raising=False)
    monkeypatch.setattr(builtin.subprocess, "Popen", lambda *a, **k: pytest.fail("cmd darf nicht starten"))
    out, err = registry.execute("open_application", {"name": "notepad"})
    assert not err and started == ["notepad"]


def test_open_application_allowlist(config, monkeypatch):
    import astra.tools.builtin as builtin

    config.data["tools"]["app_allowlist"] = ["spotify"]
    reg = build_registry(config, Memory(Path(config.memory["path"])))
    monkeypatch.setattr(builtin.platform, "system", lambda: "Windows")
    monkeypatch.setattr(builtin.os, "startfile", lambda n: None, raising=False)
    assert "nicht auf der Liste" in reg.execute("open_application", {"name": "notepad"})[0]
    assert "gestartet" in reg.execute("open_application", {"name": "Spotify"})[0]


# ------------------------------------------------------------------ 1.5 Wake-Word
def test_wake_word_requires_hey():
    assert _strip_wake_word("Hey Astra, wie spät ist es?", "hey astra") == "wie spät ist es"
    assert _strip_wake_word("Astra, wie spät ist es?", "hey astra") is None
    assert _strip_wake_word("aster, mach Licht an", "hey astra") is None


def test_wake_word_mishearings():
    assert _strip_wake_word("hei aster wie wird das Wetter", "hey astra") == "wie wird das Wetter"
    assert _strip_wake_word("Hey, Astra! Licht an", "hey astra") == "Licht an"
    assert _strip_wake_word("hey astra", "hey astra") == ""


def test_wake_variants_from_config(config):
    # Fest vorgeben – das Aktivierungswort in config.yaml darf jeder selbst ändern
    config.data["voice"]["wake_word"] = "hey astra"
    config.data["voice"]["wake_word_variants"] = ["astrid"]
    pattern = pattern_from_config(config.voice)
    assert strip_wake_word("hey astrid, hallo", pattern) == "hallo"
    assert strip_wake_word("hey aster, hallo", pattern) is None


def test_wake_pattern_is_js_compatible():
    # Nur Bausteine, die auch JavaScript-RegExp versteht (keine benannten Gruppen, kein (?i) usw.)
    pattern = wake_pattern("hey astra")
    assert "(?P" not in pattern and "(?i" not in pattern and "\\A" not in pattern


def test_api_config_sends_wake_pattern(web, config):
    _, client = web
    config.data["voice"]["wake_word"] = "hey astra"
    cfg = client.get("/api/config").json()
    assert cfg["wake_word"] == "hey astra"
    assert re.search(cfg["wake_pattern"], "Hey Astra, Licht an", re.I)


def test_api_config_sends_short_wake_word(web, config):
    # Nur "astra" als Aktivierungswort (ohne "hey")
    _, client = web
    config.data["voice"]["wake_word"] = "astra"
    cfg = client.get("/api/config").json()
    assert cfg["wake_word"] == "astra"
    assert re.search(cfg["wake_pattern"], "Astra, Licht an", re.I)
    assert strip_wake_word("Astra, Licht an", cfg["wake_pattern"]) == "Licht an"


# ------------------------------------------------------------------ 1.3 Audit-Log
def test_mask_secrets():
    masked = astra_log.mask({
        "command": "curl https://calendar.google.com/private-abc/basic.ics",
        "password": "hunter2",
        "text": "GEMINI_API_KEY=AIzaSyA1234567890abcdefghijklmnopqrstu",
    })
    dumped = json.dumps(masked)
    assert "hunter2" not in dumped
    assert "calendar.google.com" not in dumped
    assert "AIzaSy" not in dumped


def test_every_tool_call_is_audited(config, registry, tmp_path):
    from google.genai import types

    from astra.brain_gemini import GeminiBrain

    folder = astra_log.setup_logging(config)
    try:
        brain = GeminiBrain.__new__(GeminiBrain)
        brain.registry = registry
        calls = [
            types.FunctionCall(name="get_datetime", args={}),
            types.FunctionCall(name="write_text_file", args={"path": "a.txt", "content": "x"}),
            types.FunctionCall(name="set_timer", args={"minutes": 1}),
        ]
        brain._run_tools(calls, lambda _s: None, lambda _n, _d: False)
        lines = [json.loads(line) for line in (folder / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
        assert [(e["werkzeug"], e["status"]) for e in lines] == [
            ("get_datetime", "ok"), ("write_text_file", "abgelehnt"), ("set_timer", "ungueltig"),
        ]
        assert lines[1]["bestaetigt"] is False and lines[1]["bestaetigung_noetig"] is True
        assert not (tmp_path / "a.txt").exists()
    finally:
        astra_log.reset_for_tests()


def test_console_output_lands_in_logfile(config):
    import io
    import logging
    folder = astra_log.setup_logging(config)
    try:
        screen = io.StringIO()
        tee = astra_log._ConsoleTee(screen, logging.INFO, "astra.konsole")
        tee.write("[Recherche] gemini-x fehlgeschlagen: kaputt\nhalbe ")
        tee.write("Zeile\n")
        err = astra_log._ConsoleTee(io.StringIO(), logging.WARNING, "astra.konsole")
        err.write("Traceback (most recent call last):\n")
        assert screen.getvalue().startswith("[Recherche]")       # Konsole bleibt unverändert
        astra_log.log_start("web")
        for h in logging.getLogger("astra").handlers:
            h.flush()
        text = astra_log.current_log_file().read_text(encoding="utf-8")
        assert "astra.konsole: [Recherche] gemini-x fehlgeschlagen: kaputt" in text
        assert "astra.konsole: halbe Zeile" in text
        assert "WARNING astra.konsole: Traceback" in text
        assert "ASTRA" in text and "gestartet (web)" in text
    finally:
        astra_log.reset_for_tests()


def test_hud_errors_are_logged(config, tmp_path):
    import logging
    import re as _re

    from fastapi.testclient import TestClient

    from astra.interfaces.web import Hub, create_app
    folder = astra_log.setup_logging(config)
    try:
        app = create_app(config, lambda: None, Hub())
        client = TestClient(app, base_url="http://127.0.0.1:8765")
        token = _re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
        assert client.post("/api/log", json={"level": "error", "text": "x"}).status_code in (401, 403)
        r = client.post("/api/log", headers={"X-Astra-Token": token},
                        json={"level": "error", "text": "JS-Fehler: kaputt"})
        assert r.json() == {"ok": True}
        for h in logging.getLogger("astra").handlers:
            h.flush()
        assert "ERROR   astra.hud: JS-Fehler: kaputt" in astra_log.current_log_file().read_text(encoding="utf-8")
    finally:
        astra_log.reset_for_tests()


def test_one_logfile_per_day_and_old_days_removed(tmp_path):
    import logging
    from datetime import date
    days = [date(2026, 12, 29)]
    old = tmp_path / "astra-2026-10-01.log"
    old.write_text("alt", encoding="utf-8")
    keep = tmp_path / "astra-2026-12-20.log"
    keep.write_text("neu genug", encoding="utf-8")
    other = tmp_path / "notizen.log"
    other.write_text("fremd", encoding="utf-8")
    handler = astra_log.DailyFileHandler(tmp_path, keep_days=30, today=lambda: days[0])
    handler.setFormatter(logging.Formatter("%(message)s"))
    try:
        assert not old.exists() and keep.exists() and other.exists()   # nur alte Tages-Logs weg
        log = logging.getLogger("astra.test.daily")
        log.propagate = False
        log.addHandler(handler)
        log.warning("am 29.")
        days[0] = date(2026, 12, 30)              # Mitternacht
        log.warning("am 30.")
        handler.flush()
        assert (tmp_path / "astra-2026-12-29.log").read_text(encoding="utf-8").strip() == "am 29."
        assert (tmp_path / "astra-2026-12-30.log").read_text(encoding="utf-8").strip() == "am 30."
        assert handler.current_path.name == "astra-2026-12-30.log"
    finally:
        logging.getLogger("astra.test.daily").removeHandler(handler)
        handler.close()


def test_pyav_without_metadata_errors_is_patched(monkeypatch):
    import sys
    import types
    from astra.voice import transcriber
    calls = []

    def strict_open(source, mode="r", **kwargs):       # wie PyAV 19
        if "metadata_errors" in kwargs:
            raise TypeError("open() got an unexpected keyword argument 'metadata_errors'")
        calls.append((source, mode))
        return "container"

    fake = types.SimpleNamespace(open=strict_open)
    monkeypatch.setitem(sys.modules, "av", fake)
    transcriber._patch_pyav()
    transcriber._patch_pyav()                            # zweimal schadet nicht
    assert fake.open("x", mode="r", metadata_errors="ignore") == "container"
    assert calls == [("x", "r")]
