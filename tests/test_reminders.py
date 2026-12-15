"""Tests für Scheduler/Erinnerungen (2.2) und Benachrichtigungs-Ausgang (2.3)."""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.interfaces.web import Hub, create_app
from astra.memory import Memory
from astra.notify import Notifier
from astra.scheduler import Scheduler, next_occurrence, parse_when
from astra.storage import Storage
from astra.tools import build_registry


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["notifications"]["desktop"] = False
    return cfg


@pytest.fixture
def storage(tmp_path):
    return Storage(tmp_path / "astra.db")


class Recorder:
    def __init__(self):
        self.items: list[tuple[str, str]] = []

    def __call__(self, text, source=""):
        self.items.append((text, source))


# ------------------------------------------------------------------ 2.2 Scheduler
def test_reminder_survives_restart(storage):
    rec = Recorder()
    due = datetime.now() + timedelta(minutes=10)
    Scheduler(storage, rec).add("Tee", due)
    # "Neustart": neue Scheduler-Instanz auf derselben Datenbank
    restarted = Scheduler(Storage(storage.path), rec)
    assert [r["message"] for r in restarted.pending()] == ["Tee"]
    assert restarted.run_due(now=due - timedelta(seconds=1)) == 0
    assert restarted.run_due(now=due + timedelta(seconds=1)) == 1
    assert rec.items == [("Erinnerung: Tee", "erinnerung")]
    assert restarted.pending() == []


def test_missed_reminder_is_marked(storage):
    rec = Recorder()
    due = datetime.now() - timedelta(hours=3)
    s = Scheduler(storage, rec)
    storage.add_reminder("Müll rausbringen", due)
    s.run_due()
    assert "verpasst" in rec.items[0][0]


def test_reminder_fires_only_once(storage):
    rec = Recorder()
    a, b = Scheduler(storage, rec), Scheduler(Storage(storage.path), rec)
    due = datetime.now() - timedelta(seconds=5)
    a.add("einmal", due)
    a.run_due()
    b.run_due()
    assert len(rec.items) == 1


def test_recurring_reminder_moves_on(storage):
    rec = Recorder()
    s = Scheduler(storage, rec)
    now = datetime(2026, 12, 18, 9, 0, 30)          # Freitag
    storage.add_reminder("Stand-up", datetime(2026, 12, 18, 9, 0), "werktags")
    assert s.run_due(now=now) == 1
    assert s.pending()[0]["due"] == "2026-12-21T09:00:00"  # Montag
    assert s.run_due(now=now) == 0


def test_next_occurrence_and_parse_when():
    assert next_occurrence(datetime(2026, 1, 1, 8), "taeglich", datetime(2026, 1, 3, 9)) == datetime(2026, 1, 4, 8)
    assert next_occurrence(datetime(2026, 1, 1, 8), "", datetime(2026, 1, 3)) is None
    now = datetime(2026, 12, 15, 19, 0)
    assert parse_when("18:00", now) == datetime(2026, 12, 16, 18, 0)
    assert parse_when("20:15", now) == datetime(2026, 12, 15, 20, 15)
    assert parse_when("2026-12-24 18:00") == datetime(2026, 12, 24, 18, 0)
    with pytest.raises(ValueError):
        parse_when("Weihnachten")


def test_scheduler_thread_fires(storage):
    rec = Recorder()
    s = Scheduler(storage, rec, tick=0.05).start()
    try:
        s.add("gleich", datetime.now())
        for _ in range(60):
            if rec.items:
                break
            time.sleep(0.05)
    finally:
        s.stop()
    assert rec.items and rec.items[0][0] == "Erinnerung: gleich"


def test_heartbeat_runs(storage):
    calls = []
    s = Scheduler(storage, Recorder(), tick=0.02, heartbeat_minutes=0.001)  # ~60 ms
    s.add_heartbeat(lambda: calls.append(1))
    s.start()
    time.sleep(0.4)
    s.stop()
    assert calls


def test_tools(config, storage):
    rec = Recorder()
    memory = Memory(Path(config.memory["path"]), storage)
    sched = Scheduler(storage, rec)
    reg = build_registry(config, memory, notify=rec, scheduler=sched)
    future = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    out, err = reg.execute("remind_at", {"when": future, "message": "Zahnarzt", "repeat": "einmalig"})
    assert not err and "Zahnarzt" in out
    out, err = reg.execute("remind_at", {"when": "2020-01-01T10:00", "message": "alt"})
    assert "Vergangenheit" in out
    out, err = reg.execute("set_timer", {"minutes": 5, "message": "Nudeln"})
    timer_id = int(re.search(r'"timer_id": (\d+)', out).group(1))
    listing, _ = reg.execute("list_reminders", {})
    assert "Zahnarzt" in listing and "Nudeln" in listing
    assert "abgebrochen" in reg.execute("cancel_timer", {"timer_id": timer_id})[0]
    rid = sched.pending()[0]["id"]
    assert "gelöscht" in reg.execute("cancel_reminder", {"reminder_id": rid})[0]
    assert sched.pending() == []
    assert reg.validate("remind_at", {"when": "x", "message": "y", "repeat": "jährlich"})


def test_gemini_declaration_has_enum(config, storage):
    reg = build_registry(config, Memory(Path(config.memory["path"]), storage),
                         notify=Recorder(), scheduler=Scheduler(storage, Recorder()))
    decl = next(d for d in reg.gemini_declarations() if d["name"] == "remind_at")
    assert "" not in decl["parameters_json_schema"]["properties"]["repeat"]["enum"]


# ------------------------------------------------------------------ 2.3 Ausgang
def test_notification_without_hud_is_kept_and_delivered_later(config, storage):
    hub = Hub()
    notifier = Notifier(storage, config)
    notifier.add_channel(hub.deliver)
    # HUD zu -> Erinnerung feuert -> bleibt im Ausgang
    Scheduler(storage, notifier).add("Pause machen", datetime.now() - timedelta(seconds=1))
    Scheduler(storage, notifier).run_due()
    assert [n["text"] for n in notifier.pending()] == ["Erinnerung: Pause machen"]

    class Brain:
        def ask(self, *a, **k):
            return ""

        def reset(self):
            pass

    app = create_app(config, Brain, hub, notifier=notifier)
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    headers = {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}
    with client.websocket_connect(f"/ws?token={token}", headers=headers) as ws:
        msg = ws.receive_json()
    assert msg["type"] == "notify_backlog"
    assert msg["items"][0]["text"] == "Erinnerung: Pause machen"
    assert notifier.pending() == []
    # beim nächsten Öffnen nicht noch einmal
    with client.websocket_connect(f"/ws?token={token}", headers=headers) as ws:
        ws.send_json({"type": "reset"})
        assert ws.receive_json()["type"] == "status"


def test_desktop_only_when_not_delivered(config, storage, monkeypatch):
    config.data["notifications"]["desktop"] = True
    shown = []
    notifier = Notifier(storage, config)
    monkeypatch.setattr(notifier, "_desktop", lambda text: shown.append(text))
    notifier.notify("ohne HUD")
    notifier.add_channel(lambda text, source: True)
    notifier.notify("mit HUD")
    assert shown == ["ohne HUD"]


def test_failing_channel_does_not_lose_notification(config, storage):
    notifier = Notifier(storage, config)

    def broken(text, source):
        raise RuntimeError("weg")

    notifier.add_channel(broken)
    notifier.notify("wichtig")
    assert [n["text"] for n in notifier.pending()] == ["wichtig"]


def test_ntfy_is_off_by_default(config, storage, monkeypatch):
    import urllib.request

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("darf nichts senden"))
    Notifier(storage, config).notify("privat")
