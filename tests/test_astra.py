"""Tests ohne echte API-Aufrufe:  python -m pytest -q"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from google.genai import types

from astra.brain import create_brain
from astra.brain_gemini import GeminiBrain
from astra.config import Config, load_config
from astra.memory import Memory
from astra.tools import build_registry


# ------------------------------------------------------------------ Fixtures
@pytest.fixture
def config(tmp_path) -> Config:
    cfg = load_config()
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["memory"]["auto_extract"] = False  # keine Hintergrund-Anfragen in Tests
    return cfg


@pytest.fixture
def memory(config) -> Memory:
    return Memory(config.resolve_path(config.memory["path"]))


@pytest.fixture
def registry(config, memory):
    return build_registry(config, memory, notify=lambda _t: None)


# ------------------------------------------------------------------ Konfiguration
def test_config_defaults(config):
    assert config.data["provider"] == "gemini"
    assert config.section("gemini")["model"]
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


# ------------------------------------------------------------------ Gemini-Hilfen
def test_integer_coercion(registry):
    # Gemini liefert 3 als 3.0
    assert registry.coerce("cancel_timer", {"timer_id": 3.0}) == {"timer_id": 3}
    assert registry.validate("cancel_timer", registry.coerce("cancel_timer", {"timer_id": 3.0})) is None


def test_gemini_declarations(registry):
    decls = {d["name"]: d for d in registry.gemini_declarations()}
    assert "parameters_json_schema" not in decls["get_datetime"]       # ohne Parameter
    assert decls["set_timer"]["parameters_json_schema"]["required"] == ["minutes", "message"]
    types.FunctionDeclaration(**decls["set_timer"])                     # vom SDK akzeptiert


def test_provider_switch(config, registry, memory):
    config.data["provider"] = "claude"
    with pytest.raises(SystemExit, match="auskommentiert"):
        create_brain(config, registry, memory)


# ------------------------------------------------------------------ Gemini mit Fake-Client
def _chunk(*parts, finish=None, block=None):
    return SimpleNamespace(
        prompt_feedback=SimpleNamespace(block_reason=block) if block else None,
        candidates=[SimpleNamespace(content=types.Content(role="model", parts=list(parts)),
                                    finish_reason=finish)],
    )


class FakeModels:
    def __init__(self, turns):
        self.turns = list(turns)          # pro Anfrage: Liste von Chunks
        self.calls = []

    def generate_content_stream(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": list(contents), "config": config})
        return iter(self.turns.pop(0))


def fake_client(turns):
    return SimpleNamespace(models=FakeModels(turns))


@pytest.fixture
def gemini_config(config):
    config.data["gemini"]["web_search"] = False
    return config


def test_gemini_runs_tool_loop(gemini_config, registry, memory):
    client = fake_client([
        [_chunk(types.Part(text="Ich merke es mir. ")),
         _chunk(types.Part(function_call=types.FunctionCall(
             name="remember", args={"fact": "Mag Tee", "category": "vorliebe"})),
             finish="STOP")],
        [_chunk(types.Part(text="Erle")), _chunk(types.Part(text="digt."), finish="STOP")],
    ])
    brain = GeminiBrain(gemini_config, registry, memory, client=client)
    chunks: list[str] = []
    reply = brain.ask("Merk dir, dass ich Tee mag", on_text=chunks.append)

    assert reply == "Ich merke es mir. Erledigt."
    assert chunks == ["Ich merke es mir. ", "Erle", "digt."]
    assert memory.search("tee")
    roles = [c.role for c in brain.messages]
    assert roles == ["user", "model", "user", "model"]
    fr = brain.messages[2].parts[0].function_response
    assert fr.name == "remember" and "result" in fr.response
    cfg = client.models.calls[0]["config"]
    assert cfg.automatic_function_calling.disable is True
    assert "Langzeitgedächtnis" in cfg.system_instruction


def test_gemini_declined_confirmation(gemini_config, registry, memory):
    client = fake_client([
        [_chunk(types.Part(function_call=types.FunctionCall(
            name="run_shell_command", args={"command": "rm -rf /", "reason": "test"})), finish="STOP")],
        [_chunk(types.Part(text="Verstanden, abgebrochen."), finish="STOP")],
    ])
    brain = GeminiBrain(gemini_config, registry, memory, client=client)
    asked = []
    brain.ask("Lösch alles", confirm=lambda name, data: asked.append(name) or False)
    assert asked == ["run_shell_command"]
    assert "abgelehnt" in brain.messages[2].parts[0].function_response.response["error"]


def test_gemini_block_rolls_back(gemini_config, registry, memory):
    client = fake_client([[_chunk(finish="SAFETY")]])
    brain = GeminiBrain(gemini_config, registry, memory, client=client)
    assert "nicht helfen" in brain.ask("...")
    assert brain.messages == []


def test_gemini_web_search_tool_registered(config, registry, memory):
    GeminiBrain(config, registry, memory, client=fake_client([]))
    assert registry.get("web_search") is not None


# =============================================================================
#  CLAUDE-TESTS (auskommentiert – zusammen mit astra/brain_claude.py einkommentieren)
# =============================================================================
# from astra.brain_claude import ClaudeBrain as AstraBrain, _sanitize_after_fallback
#
# # ------------------------------------------------------------------ Fallback-Bereinigung
# def test_sanitize_after_fallback():
#     blocks = [
#         SimpleNamespace(type="thinking"),
#         SimpleNamespace(type="text", text="Teil 1"),
#         SimpleNamespace(type="tool_use", id="t1"),
#         SimpleNamespace(type="fallback"),
#         SimpleNamespace(type="thinking"),
#         SimpleNamespace(type="text", text="Teil 2"),
#     ]
#     cleaned = [b.type for b in _sanitize_after_fallback(blocks)]
#     assert cleaned == ["text", "fallback", "thinking", "text"]
#
#
# # ------------------------------------------------------------------ Gehirn mit Fake-Client
# class FakeStream:
#     def __init__(self, message):
#         self.message = message
#
#     def __enter__(self):
#         return self
#
#     def __exit__(self, *exc):
#         return False
#
#     def __iter__(self):
#         for block in self.message.content:
#             if block.type == "text":
#                 yield SimpleNamespace(type="text", text=block.text)
#
#     def get_final_message(self):
#         return self.message
#
#
# class FakeMessages:
#     def __init__(self, replies):
#         self.replies = list(replies)
#         self.calls = []
#
#     def stream(self, **kwargs):
#         self.calls.append(kwargs)
#         return FakeStream(self.replies.pop(0))
#
#
# class FakeClient:
#     def __init__(self, replies):
#         self.messages = FakeMessages(replies)
#         self.beta = SimpleNamespace(messages=self.messages)
#
#
# def _msg(stop_reason, *blocks):
#     return SimpleNamespace(stop_reason=stop_reason, content=list(blocks))
#
#
# def test_brain_runs_tool_loop(config, registry, memory):
#     client = FakeClient([
#         _msg("tool_use",
#              SimpleNamespace(type="text", text="Ich merke es mir. "),
#              SimpleNamespace(type="tool_use", id="tu_1", name="remember",
#                              input={"fact": "Mag Tee", "category": "vorliebe"})),
#         _msg("end_turn", SimpleNamespace(type="text", text="Erledigt.")),
#     ])
#     brain = AstraBrain(config, registry, memory, client=client)
#     chunks: list[str] = []
#     reply = brain.ask("Merk dir, dass ich Tee mag", on_text=chunks.append)
#
#     assert reply == "Ich merke es mir. Erledigt."
#     assert memory.search("tee")
#     # Anfrage enthält Fallbacks, Websuche und adaptives Denken
#     first = client.messages.calls[0]
#     assert first["fallbacks"] == "default"
#     assert first["thinking"] == {"type": "adaptive"}
#     assert any(t.get("type") == "web_search_20260318" for t in first["tools"])
#     # Verlauf: user, assistant(tool_use), user(tool_result), assistant
#     roles = [m["role"] for m in brain.messages]
#     assert roles == ["user", "assistant", "user", "assistant"]
#     assert brain.messages[2]["content"][0]["tool_use_id"] == "tu_1"
#
#
# def test_brain_respects_declined_confirmation(config, registry, memory):
#     client = FakeClient([
#         _msg("tool_use", SimpleNamespace(type="tool_use", id="tu_9", name="run_shell_command",
#                                          input={"command": "rm -rf /", "reason": "test"})),
#         _msg("end_turn", SimpleNamespace(type="text", text="Verstanden, abgebrochen.")),
#     ])
#     brain = AstraBrain(config, registry, memory, client=client)
#     asked = []
#     brain.ask("Lösch alles", confirm=lambda name, data: asked.append(name) or False)
#     assert asked == ["run_shell_command"]
#     result = brain.messages[2]["content"][0]
#     assert result["is_error"] and "abgelehnt" in result["content"]
#
#
# def test_brain_refusal_rolls_back(config, registry, memory):
#     client = FakeClient([_msg("refusal")])
#     brain = AstraBrain(config, registry, memory, client=client)
#     reply = brain.ask("...")
#     assert "nicht helfen" in reply
#     assert brain.messages == []


# ------------------------------------------------------------------ Recherche-Agent
from astra.research import ResearchManager, normalize_block, parse_json_text  # noqa: E402


class FakeResearchModels:
    """Simuliert Gemini: Plan (JSON), Suche (JSON-Text + Quellen), Fazit (Text)."""

    def __init__(self):
        self.calls = []

    def generate_content(self, model, contents, config=None):
        self.calls.append(contents)
        if config is not None and getattr(config, "response_mime_type", None) == "application/json":
            return SimpleNamespace(text='{"titel": "state of vr", "unterthemen": ["Marktzahlen", "Wichtigste Geräte"], '
                                        '"bildsuche": ["vr headset"], "videosuche": ["vr review"]}', candidates=[])
        if config is not None and config.tools:
            web = SimpleNamespace(uri=f"https://example.org/{len(self.calls)}", title="example.org")
            meta = SimpleNamespace(grounding_chunks=[SimpleNamespace(web=web)])
            text = ('```json\n{"bloecke": ['
                    '{"art": "zahl", "label": "markt", "titel": "Verkaufte Headsets", "wert": "≈20 Mio.", "text": "Laut Quelle."},'
                    '{"art": "diagramm", "titel": "Marktanteile", "labels": ["A", "B", "C"], "werte": ["50", 30, 20], "einheit": "%"},'
                    '{"art": "diagramm", "titel": "Kaputt", "labels": ["A"], "werte": [1]}'
                    ']}\n```')
            return SimpleNamespace(text=text, candidates=[SimpleNamespace(grounding_metadata=meta)])
        return SimpleNamespace(text="Kurzes Fazit.", candidates=[])


def test_parse_json_text_with_fences():
    assert parse_json_text('Hier:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_text('bla {"a": [1, 2]} bla') == {"a": [1, 2]}


def test_normalize_block():
    assert normalize_block({"art": "diagramm", "titel": "x", "labels": ["a", "b"], "werte": ["1,5", 2]})["werte"] == [1.5, 2.0]
    assert normalize_block({"art": "diagramm", "titel": "x", "labels": ["a"], "werte": [1]})["art"] == "text"
    assert normalize_block({"art": "zahl", "titel": "x"})["art"] == "text"
    assert normalize_block({"art": "unsinn", "titel": "", "text": ""}) is None
    assert normalize_block("kein dict") is None


def test_research_pipeline(config, tmp_path, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    config.data["research"]["path"] = str(tmp_path / "research")
    config.data["research"]["modus"] = "gruendlich"
    events = []
    images = lambda term, n: [{"art": "bild", "titel": term, "url": "https://upload.wikimedia.org/x.jpg", "text": "CC"}]
    manager = ResearchManager(config, emit=events.append,
                              client=SimpleNamespace(models=FakeResearchModels()), image_search=images)
    manager.start("Stand von VR", wait=True)

    kinds = [e["type"] for e in events]
    assert kinds[0] == "research_start" and kinds[-1] == "research_done"
    blocks = [e["block"] for e in events if e["type"] == "research_block"]
    arts = sorted(b["art"] for b in blocks)
    # 2 Unterthemen x (zahl + diagramm + kaputtes Diagramm -> text) + 1 Bild, kein Video ohne Schlüssel
    assert arts == ["bild", "diagramm", "diagramm", "text", "text", "zahl", "zahl"]
    assert events[-1]["fazit"] == "Kurzes Fazit." and events[-1]["quellen"] == 2
    assert any(e["type"] == "research_start" and e["titel"] == "STATE OF VR" for e in events)

    history = manager.history()
    assert len(history) == 1 and history[0]["bloecke"] == 7
    saved = manager.load(history[0]["id"])
    assert saved["fazit"] == "Kurzes Fazit."
    assert manager.load("../../etc/passwd") is None


def test_research_tools_registered(config, memory):
    registry = build_registry(config, memory, notify=lambda _t: None)
    assert registry.get("start_research") is not None
    assert registry.get("stop_research") is not None
    out, is_error = registry.execute("stop_research", {})
    assert not is_error and "keine Recherche" in out


# ------------------------------------------------------------------ Schreibtischsensor
import json as _json  # noqa: E402
import threading as _threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, HTTPServer  # noqa: E402

from astra.tools.desk_sensor import comfort_notes  # noqa: E402


class FakeEsp32(BaseHTTPRequestHandler):
    """Antwortet wie firmware/schreibtisch_sensor."""
    state = {"aktiv": False}

    def do_GET(self):  # noqa: N802
        if self.headers.get("X-Token") != "geheim":
            return self._send(401, {"ok": False, "fehler": "Falsches oder fehlendes Token"})
        messung = {"temperatur_c": 22.4, "luftfeuchte_prozent": 28.0, "luftdruck_hpa": 1013.2, "alter_sekunden": 0}
        if self.path == "/messen":
            return self._send(200, {"ok": True, "messung": messung})
        if self.path == "/start":
            self.state["aktiv"] = True
            return self._send(200, {"ok": True, "aktiv": True, "messung": messung})
        if self.path == "/stop":
            self.state["aktiv"] = False
            return self._send(200, {"ok": True, "aktiv": False})
        if self.path == "/status":
            return self._send(200, {"ok": True, "aktiv": self.state["aktiv"], "letzte_messung": messung})
        return self._send(404, {"ok": False, "fehler": "Unbekannte Adresse"})

    def _send(self, code, data):
        body = _json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def esp32():
    server = HTTPServer(("127.0.0.1", 0), FakeEsp32)
    _threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def _sensor_registry(config, memory, url, monkeypatch, token="geheim"):
    monkeypatch.setenv("ESP32_TOKEN", token)
    config.data["schreibtisch"]["url"] = url
    return build_registry(config, memory, notify=lambda _t: None)


def test_desk_sensor_actions(config, memory, esp32, monkeypatch):
    registry = _sensor_registry(config, memory, esp32, monkeypatch)
    out, is_error = registry.execute("desk_sensor", {"action": "messen"})
    data = _json.loads(out)
    assert not is_error and data["messung"]["temperatur_c"] == 22.4
    assert any("trocken" in n for n in data["einordnung"])

    out, _ = registry.execute("desk_sensor", {"action": "start"})
    assert _json.loads(out)["aktiv"] is True
    out, _ = registry.execute("desk_sensor", {"action": "status"})
    assert _json.loads(out)["aktiv"] is True and _json.loads(out)["einordnung"]
    out, _ = registry.execute("desk_sensor", {"action": "stop"})
    assert _json.loads(out)["aktiv"] is False

    assert registry.validate("desk_sensor", {"action": "explodieren"})


def test_desk_sensor_wrong_token(config, memory, esp32, monkeypatch):
    registry = _sensor_registry(config, memory, esp32, monkeypatch, token="falsch")
    out, is_error = registry.execute("desk_sensor", {"action": "messen"})
    assert is_error and "ESP32_TOKEN" in out


def test_desk_sensor_offline(config, memory, monkeypatch):
    registry = _sensor_registry(config, memory, "http://127.0.0.1:9", monkeypatch)
    out, is_error = registry.execute("desk_sensor", {"action": "messen"})
    assert is_error and "antwortet nicht" in out


def test_desk_sensor_can_be_disabled(config, memory):
    config.data["schreibtisch"]["aktiv"] = False
    assert build_registry(config, memory, notify=lambda _t: None).get("desk_sensor") is None


def test_comfort_notes():
    assert any("ideal" in n for n in comfort_notes({"temperatur_c": 21, "luftfeuchte_prozent": 50}))
    assert any("warm" in n for n in comfort_notes({"temperatur_c": 27, "luftfeuchte_prozent": 70}))
    assert comfort_notes(None) == []


# ------------------------------------------------------------------ Gemini-Limits
def _quota_error(quota_id: str, delay: str = "2s"):
    from google.genai import errors
    return errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": quota_id, "quotaValue": "20", "quotaDimensions": {"model": "gemini-x-flash"}}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay},
    ]}})


def test_quota_info_and_messages():
    from astra.brain_gemini import friendly_error, quota_info
    daily = _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    minute = _quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
    assert quota_info(daily)["daily"] and quota_info(daily)["model"] == "gemini-x-flash"
    assert not quota_info(minute)["daily"] and quota_info(minute)["retry"] == 2.0
    assert "Tageslimit" in friendly_error(daily)
    assert "Minutenlimit" in friendly_error(minute)


def test_generate_with_retry(monkeypatch):
    from astra import brain_gemini
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    calls = []

    def fake(**_kw):
        calls.append(1)
        if len(calls) < 3:
            raise _quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
        return "ok"

    client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
    assert brain_gemini.generate_with_retry(client, model="m") == "ok"
    assert len(calls) == 3

    calls.clear()
    def daily(**_kw):
        calls.append(1)
        raise _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    client = SimpleNamespace(models=SimpleNamespace(generate_content=daily))
    with pytest.raises(Exception):
        brain_gemini.generate_with_retry(client, model="m")
    assert len(calls) == 1   # Tageslimit: kein sinnloses Warten


def test_research_spar_mode_single_request(config, tmp_path, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    config.data["research"]["path"] = str(tmp_path / "research")
    config.data["research"]["modus"] = "spar"

    class SparModels:
        def __init__(self):
            self.calls = 0

        def generate_content(self, model, contents, config=None):
            self.calls += 1
            web = SimpleNamespace(uri="https://example.org/a", title="example.org")
            meta = SimpleNamespace(grounding_chunks=[SimpleNamespace(web=web)])
            text = ('{"titel": "vr heute", "bloecke": ['
                    '{"art": "text", "titel": "Stand", "text": "Viel los."},'
                    '{"art": "zahl", "titel": "Verkäufe", "wert": "≈20 Mio.", "text": "Laut Quelle."}],'
                    '"bildsuche": ["vr headset"], "videosuche": [], "fazit": "Alles klar."}')
            return SimpleNamespace(text=text, candidates=[SimpleNamespace(grounding_metadata=meta)])

    models = SparModels()
    events = []
    images = lambda term, n: [{"art": "bild", "titel": term, "url": "https://upload.wikimedia.org/x.jpg", "text": "CC"}]
    manager = ResearchManager(config, emit=events.append, client=SimpleNamespace(models=models), image_search=images)
    manager.start("VR", wait=True)
    assert models.calls == 1
    assert events[-1]["type"] == "research_done" and events[-1]["fazit"] == "Alles klar."
    arts = sorted(e["block"]["art"] for e in events if e["type"] == "research_block")
    assert arts == ["bild", "text", "zahl"]
    assert any(e["type"] == "research_start" and e["titel"] == "VR HEUTE" for e in events)


def test_model_fallback_on_daily_limit(monkeypatch):
    from astra import brain_gemini, gemini_models
    gemini_models.reset()
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    used = []

    def fake(model, **_kw):
        used.append(model)
        if model == "a":
            raise _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
        return "ok"

    client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
    chain = gemini_models.model_chain("a", ["a", "b", "c"])
    assert chain == ["a", "b", "c"]
    assert brain_gemini.generate_with_fallback(client, chain, contents="x") == "ok"
    assert used == ["a", "b"]
    # "a" ist für heute erschöpft und wird beim nächsten Mal übersprungen
    assert gemini_models.model_chain("a", ["b", "c"]) == ["b", "c"]
    gemini_models.reset()


def test_gemini_chat_switches_to_reserve_model(gemini_config, registry, memory):
    from astra import gemini_models
    gemini_models.reset()
    gemini_config.data["gemini"]["model"] = "haupt"
    gemini_config.data["gemini"]["reserve_modelle"] = ["reserve"]

    class LimitModels(FakeModels):
        def generate_content_stream(self, *, model, contents, config):
            self.calls.append({"model": model})
            if model == "haupt":
                def boom():
                    raise _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
                    yield  # pragma: no cover
                return boom()
            return iter(self.turns.pop(0))

    models = LimitModels([[_chunk(types.Part(text="Hallo."), finish="STOP")]])
    brain = GeminiBrain(gemini_config, registry, memory, client=SimpleNamespace(models=models))
    status: list[str] = []
    assert brain.ask("Hi", on_status=status.append) == "Hallo."
    assert [c["model"] for c in models.calls] == ["haupt", "reserve"]
    assert "wechselt zu reserve" in status
    assert brain.model == "reserve"
    gemini_models.reset()


# ------------------------------------------------------------------ Gemini überlastet (503)
def _overloaded():
    from google.genai import errors
    return errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE",
                                              "message": "The model is overloaded. Please try again later."}})


def test_overload_switches_to_reserve_without_waiting(monkeypatch):
    from astra import brain_gemini, gemini_models
    gemini_models.reset()
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    used = []

    def fake(model, **_kw):
        used.append(model)
        if model == "a":
            raise _overloaded()
        return "ok"

    client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
    sleeps = []
    monkeypatch.setattr(brain_gemini.time, "sleep", sleeps.append)
    assert brain_gemini.generate_with_fallback(client, ["a", "b"], contents="x") == "ok"
    assert used == ["a", "b"] and sleeps == []   # Reserve frei -> sofort wechseln, nicht warten
    assert gemini_models.model_chain("a", ["b"]) == ["b"]
    # nur vorübergehend gesperrt, nicht bis morgen
    assert "a" not in gemini_models._exhausted
    gemini_models.reset()


def test_overload_retry_when_no_reserve_left(monkeypatch):
    from astra import brain_gemini, gemini_models
    gemini_models.reset()
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    calls = []

    def fake(model, **_kw):
        calls.append(model)
        if len(calls) == 1:
            raise _overloaded()
        return "ok"

    client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
    assert brain_gemini.generate_with_fallback(client, ["a"], contents="x") == "ok"
    assert calls == ["a", "a"]                   # ohne Reserve: kurz warten, neu versuchen
    gemini_models.reset()


def test_minute_limit_switches_immediately_and_waits_little(monkeypatch):
    from astra import brain_gemini, gemini_models
    gemini_models.reset()
    sleeps = []
    monkeypatch.setattr(brain_gemini.time, "sleep", sleeps.append)
    minute = _quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "55s")
    used = []

    def fake(model, **_kw):
        used.append(model)
        if model == "a":
            raise minute
        return "ok"

    client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
    assert brain_gemini.generate_with_fallback(client, ["a", "b"], contents="x") == "ok"
    assert used == ["a", "b"] and sleeps == []
    gemini_models.reset()

    # ohne Reserve: Google will 55 s – das ist mehr als MAX_LIMIT_WAIT -> gar nicht warten
    used.clear()
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda model, **_kw: (_ for _ in ()).throw(minute)))
    with pytest.raises(Exception):
        brain_gemini.generate_with_fallback(client, ["a"], contents="x")
    assert sleeps == []
    gemini_models.reset()


def test_timeout_message_and_client_timeout(gemini_config, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    from astra.brain_gemini import TIMEOUT_TEXT, friendly_error, make_client

    class ReadTimeout(Exception):
        pass

    assert friendly_error(ReadTimeout("x")) == TIMEOUT_TEXT
    gemini_config.data["gemini"]["timeout_sekunden"] = 90
    client = make_client(gemini_config)
    assert client._api_client._http_options.timeout == 90_000


def test_gemini_chat_survives_overload(gemini_config, registry, memory, monkeypatch):
    from astra import brain_gemini, gemini_models
    gemini_models.reset()
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    gemini_config.data["gemini"]["model"] = "haupt"
    gemini_config.data["gemini"]["reserve_modelle"] = ["reserve"]

    class BusyModels(FakeModels):
        def generate_content_stream(self, *, model, contents, config):
            self.calls.append({"model": model})
            if model == "haupt":
                def boom():
                    raise _overloaded()
                    yield  # pragma: no cover
                return boom()
            return iter(self.turns.pop(0))

    models = BusyModels([[_chunk(types.Part(text="Da bin ich."), finish="STOP")]])
    brain = GeminiBrain(gemini_config, registry, memory, client=SimpleNamespace(models=models))
    status: list[str] = []
    assert brain.ask("Hi", on_status=status.append) == "Da bin ich."
    assert [c["model"] for c in models.calls] == ["haupt", "reserve"]   # kein Warten
    assert "wechselt zu reserve" in status and "Gemini überlastet – neuer Versuch" not in status
    gemini_models.reset()


def test_overload_message_when_all_models_busy():
    from astra.brain_gemini import friendly_error
    assert "überlastet" in friendly_error(_overloaded())


# ------------------------------------------------------------------ Reserve überall
def test_default_reserves_when_not_configured(config):
    from astra import gemini_models
    gemini_models.reset()
    config.data["gemini"]["model"] = "gemini-3.8-flash"
    config.data["gemini"].pop("reserve_modelle", None)
    chain = gemini_models.chain_for(config)
    assert chain[0] == "gemini-3.8-flash" and len(chain) > 3
    config.data["gemini"]["reserve_modelle"] = []          # ausdrücklich keine Reserve
    assert gemini_models.chain_for(config) == ["gemini-3.8-flash"]


def test_background_llm_switches_on_daily_limit(config, monkeypatch):
    from astra import brain_gemini, gemini_models
    from astra.llm import GeminiLLM
    gemini_models.reset()
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    config.data["gemini"]["model"] = "haupt"
    config.data["gemini"]["reserve_modelle"] = ["reserve"]
    used = []

    def fake(model, **_kw):
        used.append(model)
        if model == "haupt":
            raise _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
        return SimpleNamespace(text="fertig")

    llm = GeminiLLM(config, client=SimpleNamespace(models=SimpleNamespace(generate_content=fake)))
    assert llm.complete("Fasse zusammen") == "fertig"
    assert used == ["haupt", "reserve"]
    gemini_models.reset()


def test_brain_summary_switches_on_daily_limit(gemini_config, registry, memory):
    from astra import gemini_models
    gemini_models.reset()
    gemini_config.data["gemini"]["model"] = "haupt"
    gemini_config.data["gemini"]["reserve_modelle"] = ["reserve"]
    used = []

    class Models(FakeModels):
        def generate_content(self, *, model, contents, config=None):
            used.append(model)
            if model == "haupt":
                raise _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
            return SimpleNamespace(text="Zusammenfassung")

    brain = GeminiBrain(gemini_config, registry, memory, client=SimpleNamespace(models=Models([])))
    assert brain._complete("x") == "Zusammenfassung"
    assert used == ["haupt", "reserve"]
    gemini_models.reset()


def test_minutenlimit_sperrt_modell_nicht_den_ganzen_tag(monkeypatch):
    """Früher: Minutenlimit (z. B. bei parallelen Recherchen) -> Modell bis morgen gesperrt.
    Dann waren nach kurzer Zeit scheinbar alle Reservemodelle „leer“."""
    from google.genai import errors

    from astra import brain_gemini, gemini_models
    gemini_models.reset()
    now = [1000.0]
    monkeypatch.setattr(gemini_models.time, "monotonic", lambda: now[0])

    brain_gemini.mark_unusable("a", _quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "30s"))
    brain_gemini.mark_unusable("b", _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier"))
    brain_gemini.mark_unusable("c", errors.ClientError(404, {"error": {"code": 404, "message": "not found"}}))
    assert gemini_models.model_chain("a", ["b", "c", "d"]) == ["d"]

    overview = gemini_models.blocked_summary()
    assert "a: Minutenlimit" in overview and "b: Tageslimit aufgebraucht (20 Anfragen)" in overview
    assert "c: unbekannt" in overview
    assert "Stand der Modelle" in brain_gemini.friendly_error(
        _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier"))

    now[0] += 31          # Minutenlimit vorbei -> "a" ist wieder dabei, "b" und "c" nicht
    assert gemini_models.model_chain("a", ["b", "c", "d"]) == ["a", "d"]
    gemini_models.reset()


def test_unbekanntes_letztes_reservemodell_verdeckt_das_limit_nicht(monkeypatch):
    """Recherche: erst Tageslimit, dann nur noch ein falsch benanntes Modell –
    die Meldung soll vom Limit sprechen, nicht „Modell nicht gefunden“."""
    from google.genai import errors

    from astra import brain_gemini, gemini_models
    gemini_models.reset()
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)

    def fake(model, **_kw):
        if model == "a":
            raise _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
        raise errors.ClientError(404, {"error": {"code": 404, "message": "not found"}})

    client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
    with pytest.raises(errors.ClientError) as info:
        brain_gemini.generate_with_fallback(client, ["a", "alt-und-weg"], contents="x")
    assert info.value.code == 429
    text = brain_gemini.friendly_error(info.value)
    assert "Tageslimit" in text and "alt-und-weg: unbekannt" in text
    gemini_models.reset()


def test_modellnamen_werden_beim_start_geprueft(monkeypatch):
    from astra import brain_gemini, gemini_models
    from astra.config import load_config
    gemini_models.reset()
    monkeypatch.setattr(brain_gemini, "_checked", False)
    cfg = load_config()
    cfg.data["gemini"]["model"] = "gut"
    cfg.data["gemini"]["reserve_modelle"] = ["gut", "auch-gut", "weg"]
    models = [SimpleNamespace(name="models/gut", display_name="", supported_actions=["generateContent"]),
              SimpleNamespace(name="models/auch-gut", display_name="", supported_actions=["generateContent"])]
    client = SimpleNamespace(models=SimpleNamespace(list=lambda: models))
    assert brain_gemini.check_model_names(client, cfg) == ["weg"]
    assert gemini_models.chain_for(cfg) == ["gut", "auch-gut"]
    assert brain_gemini.check_model_names(client, cfg) == []   # nur einmal pro Start
    gemini_models.reset()


def test_research_max_bloecke():
    from astra.config import Config
    from astra.research import ResearchManager
    cfg = Config()
    rm = ResearchManager(cfg, emit=lambda _e: None)
    assert rm._max_blocks(4) == 16                     # Standard aus der Config
    cfg.data["research"]["max_bloecke"] = 2
    assert rm._max_blocks(4) == 4                      # nie weniger als unterthemen
    cfg.data["research"]["max_bloecke"] = 999
    assert rm._max_blocks(4) == 40                     # Obergrenze
    cfg.data["research"]["max_bloecke"] = 0
    assert rm._max_blocks(4) == 8                      # 0 = wie früher: unterthemen + 4


def test_env_overrides_personal_values():
    from astra.config import DEFAULTS, _deep_merge, apply_env_overrides
    data = _deep_merge(DEFAULTS, {"tools": {"default_location": "Aus der YAML"}, "mail": {"user": ""}})
    used = apply_env_overrides(data, {
        "ASTRA_LOCATION": "Musterstadt",
        "MAIL_USER": "astra@example.de",
        "NEXTCLOUD_FOLDERS": "/Projekte, /Dokumente,",
        "NEXTCLOUD_URL": "   ",          # leer -> YAML-Wert bleibt
    })
    assert data["tools"]["default_location"] == "Musterstadt"        # .env gewinnt
    assert data["mail"]["user"] == "astra@example.de"
    assert data["nextcloud"]["folders"] == ["/Projekte", "/Dokumente"]
    assert data["nextcloud"]["url"] == DEFAULTS["nextcloud"]["url"]
    assert sorted(used) == ["ASTRA_LOCATION", "MAIL_USER", "NEXTCLOUD_FOLDERS"]



def test_hint_when_address_missing_but_password_set():
    from astra.config import missing_personal_values
    data = {"nextcloud": {"url": "", "user": "astra"}, "mail": {"user": "a@b.de"}}
    hints = missing_personal_values(data, {"NEXTCLOUD_APP_PASSWORD": "x", "MAIL_PASSWORD": "y"})
    assert len(hints) == 1 and "NEXTCLOUD_URL" in hints[0]
    assert missing_personal_values(data, {}) == []          # ohne Passwort kein Hinweis


# ------------------------------------------------------------------ Recherche-Zeitlimit
def _deadline():
    from google.genai import errors
    return errors.ServerError(504, {"error": {"code": 504, "status": "DEADLINE_EXCEEDED",
                                              "message": "Deadline expired before operation could complete."}})


def test_deadline_neither_switches_nor_retries_nor_blocks_model(monkeypatch):
    """Zeitlimit abgelaufen: ein anderes Modell bräuchte genauso lange – sofort aufhören,
    statt mehrmals minutenlang zu warten und das Chat-Modell als „überlastet“ zu sperren."""
    from astra import brain_gemini, gemini_models
    gemini_models.reset()
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    used = []

    def fake(model, **_kw):
        used.append(model)
        raise _deadline()

    client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
    with pytest.raises(Exception):
        brain_gemini.generate_with_fallback(client, ["a", "b"], contents="x")
    assert used == ["a"]
    assert not gemini_models.is_exhausted("a")
    with pytest.raises(Exception):
        brain_gemini.generate_with_fallback(client, ["c"], contents="x")
    assert used == ["a", "c"]          # auch ohne Reserve kein neuer Versuch
    assert brain_gemini.friendly_error(_deadline()) == brain_gemini.TIMEOUT_TEXT
    assert brain_gemini.is_overloaded(_overloaded())
    gemini_models.reset()


def test_research_has_its_own_longer_timeout(gemini_config, monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    from astra.research import ResearchManager, _friendly
    gemini_config.data["research"]["path"] = str(tmp_path)
    research = ResearchManager(gemini_config)
    assert research.timeout == 600
    assert research.client._api_client._http_options.timeout == 600_000
    gemini_config.data["gemini"]["timeout_sekunden"] = 120    # unabhängig von der eigenen config.yaml
    gemini_config.data["research"]["timeout_sekunden"] = 60   # nie kürzer als das Chat-Limit
    assert ResearchManager(gemini_config).timeout == 120
    text = _friendly(_deadline(), 600)
    assert text.startswith("Recherche fehlgeschlagen: Gemini hat zu lange gebraucht (über 10 Minuten)")


# ------------------------------------------------------------------ Recherche: mehrere Modelle
def _spar_reply(text="ok"):
    web = SimpleNamespace(uri="https://example.org/a", title="example.org")
    meta = SimpleNamespace(grounding_chunks=[SimpleNamespace(web=web)])
    body = ('{"titel": "mosfets", "bloecke": [{"art": "text", "titel": "Was ist ein MOSFET", "text": "%s"}],'
            '"bildsuche": [], "videosuche": [], "fazit": "Fertig."}' % text)
    return SimpleNamespace(text=body, candidates=[SimpleNamespace(grounding_metadata=meta)])


def _research(config, tmp_path, fake, models=("a", "b", "c")):
    from astra import gemini_models
    gemini_models.reset()
    config.data["research"]["path"] = str(tmp_path / "research")
    config.data["research"]["modus"] = "spar"
    config.data["research"]["bilder"] = False
    config.data["research"]["model"] = ""          # unabhängig von der echten config.yaml
    config.data["gemini"]["model"] = models[0]
    config.data["gemini"]["reserve_modelle"] = list(models[1:])
    events = []
    manager = ResearchManager(config, emit=events.append,
                              client=SimpleNamespace(models=SimpleNamespace(generate_content=fake)))
    return manager, events


def test_research_tries_next_model_on_any_error(config, tmp_path, monkeypatch):
    """Ungültige Anfrage, Zeitlimit, leere Antwort – jedes Mal kommt das nächste Modell dran."""
    from google.genai import errors
    from astra import brain_gemini, gemini_models
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    used = []

    def fake(model, contents, config=None):
        used.append(model)
        if model == "a":
            raise errors.ClientError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                                      "message": "Search grounding is not supported."}})
        if model == "b":
            return SimpleNamespace(text="", candidates=[])          # leere Antwort
        return _spar_reply("Ein Transistor.")

    manager, events = _research(config, tmp_path, fake)
    manager.start("MOSFETs", wait=True)
    assert used == ["a", "b", "c"]
    assert events[-1]["type"] == "research_done" and events[-1]["fazit"] == "Fertig."
    assert [e["block"]["text"] for e in events if e["type"] == "research_block"] == ["Ein Transistor."]
    statuses = [e.get("text", "") for e in events if e["type"] == "research_status"]
    assert any("versuche b" in t for t in statuses)
    assert not gemini_models.is_exhausted("a")     # 400 sperrt das Modell nicht für den Chat
    gemini_models.reset()


def test_research_falls_back_to_no_web_search(config, tmp_path, monkeypatch):
    from google.genai import errors
    from astra import brain_gemini, gemini_models
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    calls = []

    def fake(model, contents, config=None):
        calls.append((model, bool(config and config.tools)))
        if config is not None and config.tools:
            raise errors.ClientError(400, {"error": {"code": 400, "status": "FAILED_PRECONDITION",
                                                      "message": "Grounding not available."}})
        return _spar_reply("Aus dem Wissen.")

    manager, events = _research(config, tmp_path, fake, models=("a", "b"))
    manager.start("MOSFETs", wait=True)
    assert calls == [("a", True), ("b", True), ("a", False)]
    assert events[-1]["type"] == "research_done"
    assert "ohne aktuelle Websuche" in events[-1]["fazit"]
    gemini_models.reset()


def test_research_error_lists_all_models(config, tmp_path, monkeypatch):
    from google.genai import errors
    from astra import brain_gemini, gemini_models
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)

    def fake(model, contents, config=None):
        raise errors.ServerError(500, {"error": {"code": 500, "status": "INTERNAL", "message": "kaputt"}})

    manager, events = _research(config, tmp_path, fake, models=("a", "b"))
    manager.start("MOSFETs", wait=True)
    assert events[-1]["type"] == "research_error"
    text = events[-1]["text"]
    assert text.startswith("Recherche fehlgeschlagen: Keines der 2 Modelle hat geklappt.")
    assert "a:" in text and "b:" in text
    gemini_models.reset()


def test_research_own_model_list(config):
    from astra import gemini_models
    gemini_models.reset()
    config.data["gemini"]["model"] = "chat"
    config.data["gemini"]["reserve_modelle"] = ["r1"]
    config.data["research"]["model"] = ""
    config.data["research"]["modelle"] = ["x", "y", "chat"]
    assert ResearchManager(config).models == ["x", "y", "chat", "r1"]
    config.data["research"]["model"] = "erst"
    assert ResearchManager(config).models == ["erst", "x", "y", "chat", "r1"]


def test_start_research_while_running_is_no_error(config, memory, tmp_path):
    import threading as th
    from astra.research import ResearchManager as RM
    release = th.Event()
    config.data["research"]["path"] = str(tmp_path / "r")

    def slow(model, contents, config=None):
        release.wait(5)
        return _spar_reply()

    research = RM(config, client=SimpleNamespace(models=SimpleNamespace(generate_content=slow)))
    registry = build_registry(config, memory, notify=lambda _t: None, research=research)
    out, is_error = registry.execute("start_research", {"topic": "MOSFETs"})
    assert not is_error and "gestartet" in out
    out, is_error = registry.execute("start_research", {"topic": "Dioden"})
    assert not is_error and "läuft bereits" in out and "MOSFETs" in out
    release.set()
    research._thread.join(5)


# ------------------------------------------------------------------ Recherche: erst Brain, dann Web
class _FakeBrain:
    def __init__(self, cards=None):
        self.asked = []
        self.cards = cards if cards is not None else [
            {"art": "text", "label": "BRAIN · Wissen", "titel": "MOSFET", "text": "Feldeffekttransistor."}]

    def lookup(self, query, limit=6):
        self.asked.append((query, limit))
        return {"cards": self.cards, "context": "- MOSFET: Feldeffekttransistor.", "count": len(self.cards)}


def test_research_searches_brain_first(config, tmp_path, monkeypatch):
    from astra import brain_gemini, gemini_models
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)
    prompts = []

    def fake(model, contents, config=None):
        prompts.append(contents)
        return _spar_reply("Neu aus dem Web.")

    manager, events = _research(config, tmp_path, fake, models=("a",))
    manager._brain = brain = _FakeBrain()
    manager._brain_checked = True
    manager.start("MOSFETs", wait=True)
    assert brain.asked == [("MOSFETs", 6)]
    blocks = [e["block"] for e in events if e["type"] == "research_block"]
    assert [b["titel"] for b in blocks] == ["MOSFET", "Was ist ein MOSFET"]     # Brain zuerst
    assert blocks[0]["label"].startswith("BRAIN")
    assert "ASTRA BRAIN" in prompts[0] and "Feldeffekttransistor" in prompts[0]
    assert events[-1]["type"] == "research_done"
    gemini_models.reset()


def test_research_keeps_brain_cards_when_web_fails(config, tmp_path, monkeypatch):
    from google.genai import errors
    from astra import brain_gemini, gemini_models
    monkeypatch.setattr(brain_gemini.time, "sleep", lambda _s: None)

    def fake(model, contents, config=None):
        raise errors.ServerError(500, {"error": {"code": 500, "status": "INTERNAL", "message": "kaputt"}})

    manager, events = _research(config, tmp_path, fake, models=("a",))
    manager._brain = _FakeBrain()
    manager._brain_checked = True
    manager.start("MOSFETs", wait=True)
    assert events[-1]["type"] == "research_done"
    assert events[-1]["fazit"].startswith("Im Brain habe ich einen Eintrag zu MOSFETs gefunden")
    assert "Websuche hat gerade nicht geklappt" in events[-1]["fazit"]
    gemini_models.reset()


def test_research_brain_can_be_switched_off(config, tmp_path):
    manager, _ = _research(config, tmp_path, lambda **kw: None)
    manager._brain = _FakeBrain()
    manager._brain_checked = True
    config.data["research"]["brain_zuerst"] = False
    assert manager.brain is None


def test_block_keeps_full_text_for_zoom():
    long = "Absatz eins. " * 80 + "\nZweiter Absatz."
    block = normalize_block({"art": "text", "titel": "x", "text": long})
    assert len(block["text"]) <= 700
    assert block["volltext"].endswith("Zweiter Absatz.") and "\n" in block["volltext"]
    assert "volltext" not in normalize_block({"art": "text", "titel": "x", "text": "kurz"})


def test_gemini_chat_retries_once_after_network_hang(gemini_config, registry, memory):
    from astra import gemini_models
    gemini_models.reset()
    gemini_config.data["gemini"]["model"] = "haupt"
    gemini_config.data["gemini"]["reserve_modelle"] = ["reserve", "dritte"]

    class ReadTimeout(Exception):
        pass

    class HangModels(FakeModels):
        def generate_content_stream(self, *, model, contents, config):
            self.calls.append({"model": model})
            if model in self.hanging:
                def boom():
                    raise ReadTimeout("The read operation timed out")
                    yield  # pragma: no cover
                return boom()
            return iter(self.turns.pop(0))

    models = HangModels([[_chunk(types.Part(text="Málaga ist auf der Karte."), finish="STOP")]])
    models.hanging = {"haupt"}
    brain = GeminiBrain(gemini_config, registry, memory, client=SimpleNamespace(models=models))
    status: list[str] = []
    assert brain.ask("zeig mir Malaga", on_status=status.append) == "Málaga ist auf der Karte."
    assert [c["model"] for c in models.calls] == ["haupt", "reserve"]
    assert "Gemini hängt – versucht reserve" in status
    gemini_models.reset()

    # Hängt auch das zweite Modell: nur EIN neuer Versuch, dann verständliche Meldung
    models = HangModels([])
    models.hanging = {"haupt", "reserve", "dritte"}
    brain = GeminiBrain(gemini_config, registry, memory, client=SimpleNamespace(models=models))
    with pytest.raises(ReadTimeout):
        brain.ask("zeig mir Malaga")
    assert len(models.calls) == 2
    gemini_models.reset()


def test_skipped_model_and_reason_are_logged(caplog):
    from google.genai import errors
    from astra import gemini_models
    from astra.brain_gemini import mark_unusable
    gemini_models.reset()
    with caplog.at_level("WARNING", logger="astra.brain"):
        mark_unusable("modell-a", errors.ClientError(404, {"error": {"code": 404, "message": "not found"}}))
        mark_unusable("modell-b", errors.ServerError(503, {"error": {"code": 503, "message": "overloaded"}}))
    lines = [r.getMessage() for r in caplog.records]
    assert "modell-a" in lines[0] and "unbekannt" in lines[0]
    assert "modell-b" in lines[1] and "503" in lines[1]
    gemini_models.reset()
