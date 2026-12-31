"""Nach einem Update löst ein neuer Start die alte ASTRA-Instanz ab."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from astra import instance
from astra.config import load_config
from astra.desktop import run_desktop
from astra.interfaces.web import Hub, create_app

URL = "http://127.0.0.1:8765/"


@pytest.fixture
def config(tmp_path, monkeypatch):
    cfg = load_config()
    monkeypatch.setattr(instance, "info_path", lambda _cfg: tmp_path / "astra-instance.json")
    return cfg


class FakeServer:
    """Laufende Instanz: antwortet auf /api/version und /api/shutdown."""

    def __init__(self, stamp, token="", accept=True):
        self.stamp, self.token, self.accept = stamp, token, accept
        self.calls: list[tuple] = []
        self.running = True

    def __call__(self, method, url, headers=None, timeout=2.0):
        self.calls.append((method, url, headers))
        if not self.running:
            return 0, None
        if url.endswith("api/version"):
            return (200, {"stamp": self.stamp}) if self.stamp else (404, None)
        if url.endswith("api/shutdown"):
            if self.accept and headers and headers.get(instance.TOKEN_HEADER) == self.token:
                self.running = False
                return 200, {"ok": True}
            return 403, None
        return 404, None


def test_gleicher_stand_oeffnet_nur_fenster(config):
    server = FakeServer(instance.STAMP)
    assert instance.replace_outdated(config, URL, lambda: False, http=server) == "same"
    assert all(c[0] == "GET" for c in server.calls)


def test_alter_stand_wird_beendet(config):
    instance.info_path(config).write_text(json.dumps({"pid": 1, "stamp": "alt", "token": "t0k"}))
    server = FakeServer("alt", token="t0k")
    result = instance.replace_outdated(config, URL, lambda: not server.running, http=server, wait=1)
    assert result == "replaced"
    assert ("POST", URL + "api/shutdown", {instance.TOKEN_HEADER: "t0k"}) in server.calls


def test_ganz_alte_version_ohne_api_wird_abgeschossen(config):
    server = FakeServer("")
    killed = []

    def kill():
        killed.append(1)
        server.running = False
        return True

    result = instance.replace_outdated(config, URL, lambda: not server.running, http=server, kill_old=kill, wait=1)
    assert result == "replaced" and killed == [1]


def test_haengt_wenn_nicht_beendbar(config):
    server = FakeServer("alt", token="richtig")   # falscher/fehlender Schlüssel in der Datei
    assert instance.replace_outdated(config, URL, lambda: False, http=server, wait=0.3) == "stuck"


def test_windows_kill_nur_python(monkeypatch):
    monkeypatch.setattr(instance.sys, "platform", "win32")
    calls = []

    class R:
        def __init__(self, out=""):
            self.stdout = out

    def run(cmd, **_kw):
        calls.append(cmd[0])
        if cmd[0] == "netstat":
            return R("  TCP    127.0.0.1:8765    0.0.0.0:0    LISTENING    4242\n")
        if cmd[0] == "tasklist":
            return R('"chrome.exe","4242","Console","1","100 K"')
        return R()

    assert instance._kill_old(8765, run) is False
    assert "taskkill" not in calls


def test_web_version_und_shutdown(config):
    stopped = []
    token = instance.register(config, lambda: stopped.append(1))
    client = TestClient(create_app(config, lambda: None, Hub()), base_url=URL.rstrip("/"))
    assert client.get("/api/version").json() == {"stamp": instance.STAMP}
    assert client.post("/api/shutdown").status_code == 403
    assert client.post("/api/shutdown", headers={instance.TOKEN_HEADER: "falsch"}).status_code == 403
    assert client.post("/api/shutdown", headers={instance.TOKEN_HEADER: token}).json() == {"ok": True}
    import time
    time.sleep(0.5)
    assert stopped == [1]
    instance.unregister(config)
    assert not instance.info_path(config).exists()


def test_desktop_startet_neu_nach_update(config, monkeypatch):
    state = {"busy": True}
    monkeypatch.setattr("astra.desktop.port_in_use", lambda *a, **k: state["busy"])

    def replace(*_a, **_k):
        state["busy"] = False
        return "replaced"

    monkeypatch.setattr(instance, "replace_outdated", replace)
    started, opened = [], []
    config.data["desktop"]["open_on_start"] = False

    class Tray:
        def quit(self):
            pass

        def notify(self, _t):
            pass

        def run(self, setup=None):
            started.append(1)

    run_desktop(config, lambda: None, None, tray=Tray(), opener=lambda: opened.append(1))
    assert started == [1] and opened == []


def test_geaenderte_env_startet_neu(config):
    info = {"pid": 1, "stamp": instance.STAMP, "env": "vorher", "token": "t0k"}
    instance.info_path(config).write_text(json.dumps(info))
    server = FakeServer(instance.STAMP, token="t0k")
    result = instance.replace_outdated(config, URL, lambda: not server.running, http=server, wait=1)
    assert result == "replaced"


def test_gleiche_env_oeffnet_nur_fenster(config):
    instance.register(config, lambda: None)
    server = FakeServer(instance.STAMP)
    assert instance.replace_outdated(config, URL, lambda: False, http=server) == "same"


def test_env_stamp_ohne_inhalt(tmp_path):
    env = tmp_path / ".env"
    assert instance.env_stamp(env) == ""
    env.write_text("NEXTCLOUD_APP_PASSWORD=alt")
    before = instance.env_stamp(env)
    env.write_text("NEXTCLOUD_APP_PASSWORD=neues")
    assert instance.env_stamp(env) != before and "neues" not in instance.env_stamp(env)


def test_geaenderte_config_startet_neu(config):
    """Sonst öffnet sich nur das Fenster der alten Instanz, und die neue Einstellung wirkt nicht."""
    info = {"pid": 1, "stamp": instance.STAMP, "env": instance.ENV_STAMP, "config": "vorher", "token": "t0k"}
    instance.info_path(config).write_text(json.dumps(info))
    server = FakeServer(instance.STAMP, token="t0k")
    assert instance.replace_outdated(config, URL, lambda: not server.running, http=server, wait=1) == "replaced"


def test_config_stamp_nur_bei_anderen_werten(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("voice:\n  tts_engine: edge\n")
    before = load_config(path).stamp
    path.write_text("# nur ein Kommentar\nvoice:\n  tts_engine: edge\n")
    assert load_config(path).stamp == before
    path.write_text("voice:\n  tts_engine: piper\n")
    assert load_config(path).stamp != before
