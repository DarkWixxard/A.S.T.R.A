"""Anbindung an ASTRA BRAIN – gegen einen kleinen Fake-Server auf 127.0.0.1."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from astra.config import Config
from astra.integrations.brain import BrainClient, BrainError, client_from_config, register_brain_tools
from astra.policy import ALLOW, CONFIRM, DENY, decide
from astra.tools.registry import ToolRegistry

KEY = "ab_geheim_123"


class FakeBrain(BaseHTTPRequestHandler):
    calls: list = []
    duplicate = False

    def log_message(self, *args):  # still
        pass

    def _send(self, code, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        FakeBrain.calls.append((method, self.path, body))
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self._send(401, {"detail": "bad key", "code": "unauthorized"})
        path = self.path.split("?")[0]
        if path == "/api/v1/search/hybrid":
            return self._send(200, {"items": [{"node": {"id": "n1", "name": "Projekt Fabrik", "type": "project",
                                                        "tags": ["arbeit"], "description": "Planung"},
                                               "graph_reason": "verbunden mit „Kosten“"}]})
        if path == "/api/v1/nodes/n1" and method == "GET":
            return self._send(200, {"id": "n1", "name": "Projekt Fabrik", "type": "project", "content": "x" * 3000,
                                    "tags": ["arbeit"], "epistemic_status": "personal_note"})
        if path == "/api/v1/graph/n1":
            return self._send(200, {"nodes": [{"id": "n1", "name": "Projekt Fabrik"}, {"id": "n2", "name": "Kosten"}],
                                    "edges": [{"id": "e1", "source": "n1", "target": "n2", "type": "part_of"}]})
        if path == "/api/v1/nodes/n1" and method == "PATCH":
            return self._send(200, {"id": "n1", "name": "Projekt Fabrik", "type": "project"})
        if path == "/api/v1/nodes" and method == "POST":
            if FakeBrain.duplicate:
                return self._send(409, {"detail": "possible duplicate", "code": "possible_duplicate",
                                        "candidates": [{"node": {"id": "n1", "name": "Projekt Fabrik"},
                                                        "score": 0.93}]})
            return self._send(201, {"id": "n9", **body})
        if path == "/api/v1/relationships":
            return self._send(201, {"id": "r1", **body})
        if path == "/api/v1/functions/f1/execute":
            return self._send(202, {"id": "x1", "status": "pending_confirmation"})
        if path == "/api/v1/limit":
            return self._send(429, {"detail": "slow down", "code": "rate_limited", "retry_after": 7})
        return self._send(404, {"detail": "not found", "code": "not_found"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PATCH(self):
        self._handle("PATCH")


@pytest.fixture()
def brain():
    FakeBrain.calls = []
    FakeBrain.duplicate = False
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeBrain)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _registry(url, functions=False):
    cfg = Config()
    cfg.data["brain"].update({"enabled": True, "url": url, "functions": functions})
    reg = ToolRegistry()
    assert register_brain_tools(reg, cfg, BrainClient(url, KEY))
    return reg


def _run(reg, tool, **data):
    out, is_error = reg.execute(tool, data)
    assert not is_error, out
    return json.loads(out)


def test_disabled_by_default_and_needs_key(monkeypatch):
    monkeypatch.delenv("ASTRA_BRAIN_KEY", raising=False)
    cfg = Config()
    assert client_from_config(cfg) is None
    cfg.data["brain"]["enabled"] = True
    assert client_from_config(cfg) is None  # ohne Schlüssel
    monkeypatch.setenv("ASTRA_BRAIN_KEY", KEY)
    assert client_from_config(cfg) is not None
    reg = ToolRegistry()
    assert register_brain_tools(reg, Config()) is False
    assert not [n for n in reg.names() if n.startswith("brain_")]


def test_http_only_in_home_network():
    with pytest.raises(BrainError, match="HTTPS"):
        BrainClient("http://brain.example.com", KEY)
    BrainClient("https://brain.example.com", KEY)
    BrainClient("http://127.0.0.1:8000/api/v1", KEY)


def test_search_and_read(brain):
    reg = _registry(brain)
    hits = _run(reg, "brain_search", query="Fabrik")
    assert hits[0]["id"] == "n1" and hits[0]["warum"]
    assert reg.tainted  # Brain-Inhalte gelten als fremder Text
    node = _run(reg, "brain_read", node_id="n1")
    assert node["name"] == "Projekt Fabrik"
    assert len(node["content"]) < 1600  # gekürzt
    assert node["verknuepfungen"] == [{"typ": "part_of", "mit": "Kosten", "id": "n2"}]


def test_remember_sets_safe_status_and_links(brain):
    reg = _registry(brain)
    res = _run(reg, "brain_remember", name="Idee Solar", content="Solar aufs Dach.", type="idea",
               related_ids=["n1"])
    assert res["gespeichert"]["id"] == "n9" and res["verknuepft"] == ["n1"]
    post = [c for c in FakeBrain.calls if c[1].startswith("/api/v1/nodes?")][0]
    assert "duplicates=reject" in post[1]
    assert post[2]["epistemic_status"] == "hypothesis" and post[2]["type"] == "idea"
    assert post[2]["source"].startswith("ASTRA-Gespräch")
    rel = [c for c in FakeBrain.calls if c[1] == "/api/v1/relationships"][0][2]
    assert rel["origin"] == "astra" and rel["target_id"] == "n1"


def test_remember_duplicate_returns_candidates(brain):
    FakeBrain.duplicate = True
    reg = _registry(brain)
    res = _run(reg, "brain_remember", name="Projekt Fabrik", content="neu")
    assert res["kandidaten"][0]["id"] == "n1"
    res = _run(reg, "brain_remember", name="Projekt Fabrik", content="neu", update_id="n1")
    patch = [c for c in FakeBrain.calls if c[0] == "PATCH"][0][2]
    assert patch["content"].endswith("neu")


def test_errors_are_friendly_and_never_leak_key(brain):
    client = BrainClient(brain, "ab_falsch")
    with pytest.raises(BrainError) as exc:
        client.me()
    assert "ASTRA_BRAIN_KEY" in str(exc.value) and "ab_falsch" not in str(exc.value)
    with pytest.raises(BrainError, match="7 s"):
        BrainClient(brain, KEY).get("/limit")
    with pytest.raises(BrainError, match="nicht erreichbar"):
        BrainClient("http://127.0.0.1:9", KEY).me()
    with pytest.raises(BrainError, match="ID"):
        BrainClient(brain, KEY).node("../auth/me")


def test_policy_and_functions(brain):
    reg = _registry(brain)
    assert "brain_run_function" not in reg.names()
    assert decide("brain_remember", reg.get("brain_remember"), background=True) == DENY
    assert decide("brain_search", reg.get("brain_search"), background=True) == ALLOW
    reg = _registry(brain, functions=True)
    assert decide("brain_run_function", reg.get("brain_run_function")) == CONFIRM
    res = _run(reg, "brain_run_function", function_id="f1", input={"a": 1})
    assert res["ausfuehrung"] == "x1" and "Freigabe" in res["hinweis"]
