"""Tests für die ToDo-Liste (astra/todo.py)."""

from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient

from astra.brain_common import build_system_prompt
from astra.config import load_config
from astra.interfaces.web import Hub, create_app
from astra.memory import Memory
from astra.storage import Storage
from astra.todo import TodoError, TodoList
from astra.tools import build_registry


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    return cfg


@pytest.fixture
def events():
    return []


@pytest.fixture
def todos(tmp_path, events):
    return TodoList(Storage(tmp_path / "astra.db"), emit=events.append)


@pytest.fixture
def call(config, tmp_path, todos):
    registry = build_registry(config, Memory(tmp_path / "memory.json"), notify=lambda _t: None, todos=todos)

    def run(name, **data):
        out, is_error = registry.execute(name, data)
        return out if is_error else json.loads(out)
    run.registry = registry
    return run


def test_create_list_sorted_and_shown(call, events):
    res = call("todo_add", items=[
        {"text": "Gitarre lernen", "art": "moechte"},
        {"text": "Zahnarzt  anrufen", "art": "soll"},
        {"text": "Steuer machen", "art": "soll", "faellig": "2027-01-15"},
        {"text": "zahnarzt anrufen!", "art": "soll"},
    ])
    assert len(res["neu"]) == 3 and res["schon_vorhanden"] == ["zahnarzt anrufen!"] and res["offen_gesamt"] == 3
    assert [t["text"] for t in call("todo_list")["offen"]] == ["Steuer machen", "Zahnarzt anrufen", "Gitarre lernen"]
    assert events[0]["type"] == "todos" and events[0]["show"] and len(events[0]["items"]) == 3


def test_bad_item_saves_nothing(call, todos):
    for bad in ({"text": "b", "art": "soll", "faellig": "morgen"}, {"text": " ", "art": "soll"},
                {"text": "b", "art": "egal"}, {"text": "x" * 301, "art": "soll"}, 5):
        assert "Fehler" in call("todo_add", items=[{"text": "a", "art": "soll"}, bad])
    assert todos.items() == []


def test_done_reopen_delete_update(call, todos):
    a, b = (t["id"] for t in todos.add(["A", "B"])["neu"])
    assert call("todo_done", ids=[float(a), 99]) == {"geaendert": ["A"], "nicht_gefunden": [99]}   # Gemini: 1.0
    assert [t["text"] for t in todos.open()] == ["B"]
    call("todo_done", ids=[a], erledigt=False)
    call("todo_update", id=b, art="moechte", faellig="2027-02-01")
    assert todos.storage.todo(b) == {"id": b, "text": "B", "art": "moechte", "faellig": "2027-02-01", "status": "offen"}
    call("todo_update", id=b, faellig="")
    assert todos.storage.todo(b)["faellig"] == ""
    call("todo_delete", ids=[a])
    assert [t["text"] for t in todos.items()] == ["B"]
    assert "Kein Punkt" in call("todo_update", id=99, text="x")
    todos.add(["A"])                                     # gestrichen -> darf neu drauf


def test_survives_restart(todos):
    todos.add(["Bleibt"])
    assert [t["text"] for t in TodoList(Storage(todos.storage.path)).open()] == ["Bleibt"]


def test_tainted_conversation_asks_first(call, todos):
    call.registry.tainted = True
    todo_id = todos.add(["Müll"])["neu"][0]["id"]
    assert call.registry.needs_confirm("todo_add") and not call.registry.needs_confirm("todo_list")
    assert "„Milch“" in call.registry.preview("todo_add", {"items": [{"text": "Milch", "art": "soll"}]})["vorschau"]
    assert "„Müll“" in call.registry.preview("todo_delete", {"ids": [todo_id]})["vorschau"]


def test_prompt_mentions_list(config, tmp_path):
    assert '"todo_add"' in build_system_prompt(config, Memory(tmp_path / "memory.json"))


def test_api(config, todos, events):
    client = TestClient(create_app(config, lambda: None, Hub(), todos=todos), base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    head = {"X-Astra-Token": token}
    assert client.get("/api/todos").status_code == 403
    assert client.post("/api/todos", json={"text": "x"}).status_code == 403
    assert client.post("/api/todos", json={"text": "Milch", "art": "soll"}, headers=head).status_code == 200
    item = client.get("/api/todos", headers=head).json()[0]
    assert client.post(f"/api/todos/{item['id']}", json={"status": "erledigt"}, headers=head).json()["status"] == "erledigt"
    assert client.post("/api/todos/aufraeumen", json={}, headers=head).json() == {"entfernt": 1}
    assert client.get("/api/todos", headers=head).json() == [] and events[-1]["items"] == []
    for path, body in (("", {"text": ""}), ("", ["x"]), ("/99", {"status": "erledigt"}), (f"/{item['id']}", {"status": "x"})):
        assert client.post("/api/todos" + path, json=body, headers=head).status_code == 400
    assert client.post("/api/todos", content=b"kaputt", headers=head).status_code == 400


def test_limits(todos):
    with pytest.raises(TodoError):
        todos.add([])
    with pytest.raises(TodoError):
        todos.add([f"Punkt {i}" for i in range(51)])
