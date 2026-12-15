"""Phase 4: Spotify-Steuerung (4.2) und Desktop-App mit Tray-Icon (4.8) – alles mit Attrappen."""

from __future__ import annotations

import json
import sys
import time
import urllib.parse
from pathlib import Path

import pytest

from astra import policy
from astra.config import load_config
from astra.desktop import Autostart, TrayApp, hud_url, icon_path, open_hud, run_desktop
from astra.integrations.spotify import (MediaKeys, Music, SpotifyClient, SpotifyError, client_from_config,
                                        register_spotify_tools)
from astra.notify import Notifier
from astra.tools.registry import ToolRegistry

TOKEN = "geheimes-zugangstoken-123"


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["memory"]["path"] = str(tmp_path / "m.json")
    cfg.data["storage"] = {**cfg.data.get("storage", {}), "path": str(tmp_path / "astra.db")}
    cfg.data["spotify"]["client_id"] = "abc123"
    cfg.data["spotify"]["token_path"] = str(tmp_path / "spotify_token.json")
    cfg.data.setdefault("privacy", {})["local_only"] = False
    cfg.data["provider"] = "gemini"
    return cfg


# ================================================================ Spotify
class FakeSpotify:
    """Spielt die Spotify Web API nach."""

    def __init__(self, active_device=True, status_play=204):
        self.calls: list[tuple] = []
        self.active_device = active_device
        self.status_play = status_play
        self.volume = 40

    def __call__(self, method, url, token="", body=None, form=None):
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        path = parts.path.replace("/v1", "", 1)
        self.calls.append((method, path, query, body, form, token))
        if url.endswith("/api/token"):
            if form.get("grant_type") == "refresh_token":
                return 200, {"access_token": "neu-" + TOKEN, "expires_in": 3600}
            return 200, {"access_token": TOKEN, "refresh_token": "r1", "expires_in": 3600}
        if path == "/search":
            kind = query["type"]
            items = {"track": [{"type": "track", "name": "Lofi Song", "uri": "spotify:track:1",
                                "artists": [{"name": "Chill Cat"}]}],
                     "playlist": [None, {"type": "playlist", "name": "Lo-Fi Beats", "uri": "spotify:playlist:9"}]}
            return 200, {kind + "s": {"items": items.get(kind, [])}}
        if path == "/me/player/devices":
            return 200, {"devices": [{"id": "pc", "is_active": False}]}
        if path.startswith("/me/player/") and method in ("PUT", "POST"):
            if not self.active_device and "device_id" not in query:
                return 404, {"error": {"status": 404, "message": "No active device found"}}
            if path == "/me/player/volume":
                self.volume = int(query["volume_percent"])
            return self.status_play, None
        if path == "/me/player/currently-playing":
            return 200, {"is_playing": True, "item": {"name": "Lofi Song", "artists": [{"name": "Chill Cat"}],
                                                       "album": {"name": "Beats"}}}
        if path == "/me/player":
            return 200, {"device": {"volume_percent": self.volume}}
        return 404, None


def logged_in_client(tmp_path, fake, expires_in=3600):
    client = SpotifyClient("abc123", tmp_path / "spotify_token.json", http=fake)
    client._save({"access_token": TOKEN, "refresh_token": "r1", "expires_in": expires_in})
    return client


def test_spotify_search_and_play_track(tmp_path):
    fake = FakeSpotify()
    music = Music(logged_in_client(tmp_path, fake), None)
    assert music.play("lofi") == "Spiele „Lofi Song“ von Chill Cat."
    put = [c for c in fake.calls if c[0] == "PUT"][-1]
    assert put[1] == "/me/player/play" and put[3] == {"uris": ["spotify:track:1"]}
    assert put[5] == TOKEN


def test_spotify_playlist_uses_context_and_skips_null_items(tmp_path):
    fake = FakeSpotify()
    music = Music(logged_in_client(tmp_path, fake), None)
    assert "Playlist „Lo-Fi Beats“" in music.play("lofi", "playlist")
    assert [c for c in fake.calls if c[0] == "PUT"][-1][3] == {"context_uri": "spotify:playlist:9"}


def test_spotify_falls_back_to_first_device(tmp_path):
    fake = FakeSpotify(active_device=False)
    music = Music(logged_in_client(tmp_path, fake), None)
    assert music.pause() == "Pausiert."
    assert fake.calls[-1][2] == {"device_id": "pc"}


def test_spotify_premium_error_is_friendly(tmp_path):
    fake = FakeSpotify(status_play=403)
    music = Music(logged_in_client(tmp_path, fake), None)
    with pytest.raises(SpotifyError, match="Premium"):
        music.skip()


def test_spotify_volume_relative_and_now_playing(tmp_path):
    fake = FakeSpotify()
    music = Music(logged_in_client(tmp_path, fake), None)
    assert music.volume(change=15) == "Lautstärke 55 %."
    assert music.volume(level=150) == "Lautstärke 100 %."
    assert music.now_playing() == {"laeuft": True, "titel": "Lofi Song", "kuenstler": "Chill Cat", "album": "Beats"}


def test_spotify_refreshes_expired_token(tmp_path):
    fake = FakeSpotify()
    client = logged_in_client(tmp_path, fake, expires_in=0)
    client.now_playing()
    assert fake.calls[0][4]["grant_type"] == "refresh_token"
    assert fake.calls[-1][5] == "neu-" + TOKEN
    saved = json.loads((tmp_path / "spotify_token.json").read_text())
    assert saved["refresh_token"] == "r1"  # bleibt erhalten


def test_spotify_login_pkce_flow(tmp_path):
    fake = FakeSpotify()
    client = SpotifyClient("abc123", tmp_path / "tok.json", redirect_uri="http://127.0.0.1:0/callback", http=fake)
    # Port 0 geht für die Weiterleitung nicht – stattdessen URL und Austausch einzeln prüfen
    url = client.login_url("CHALLENGE", "STATE")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert q["code_challenge_method"] == "S256" and q["client_id"] == "abc123"
    assert q["redirect_uri"].startswith("http://127.0.0.1") and "client_secret" not in q
    client.exchange("CODE", "VERIFIER")
    assert fake.calls[-1][4]["code_verifier"] == "VERIFIER"
    assert client.logged_in()


def test_spotify_login_end_to_end_with_local_callback(tmp_path):
    import socket
    import threading
    import urllib.request

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    fake = FakeSpotify()
    client = SpotifyClient("abc123", tmp_path / "tok.json", redirect_uri=f"http://127.0.0.1:{port}/callback",
                           http=fake)

    def browser(url):
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]

        def visit():
            time.sleep(0.2)
            urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=XYZ&state={state}", timeout=5).read()

        threading.Thread(target=visit, daemon=True).start()

    client.login(open_browser=browser, timeout=10)
    assert fake.calls[-1][4]["code"] == "XYZ"
    assert client.logged_in()


def test_media_keys_without_account():
    pressed = []
    music = Music(None, MediaKeys(press=pressed.append))
    assert music.play() == "Play/Pause gedrückt."
    music.skip(forward=False)
    music.volume(change=-15)
    assert pressed == ["play", "previous", "volume_down", "volume_down", "volume_down"]
    with pytest.raises(SpotifyError, match="verbunden"):
        music.play("lofi")
    with pytest.raises(SpotifyError):
        music.now_playing()


def test_spotify_tools_registered_and_errors_as_result(config, tmp_path):
    reg = ToolRegistry()
    pressed = []
    assert register_spotify_tools(reg, config, Music(None, MediaKeys(press=pressed.append)))
    assert {"music_play", "music_pause", "music_skip", "music_volume", "music_now_playing"} <= set(reg.names())
    out, err = reg.execute("music_skip", {"direction": "next"})
    assert not err and pressed == ["next"]
    out, err = reg.execute("music_now_playing", {})
    assert "fehler" in out
    # music_play schickt einen Suchbegriff nach außen -> nach gelesenen Mails nachfragen
    assert policy.risk_of("music_play") == policy.OUTBOUND
    assert policy.decide("music_play", reg.get("music_play"), tainted=True) == policy.CONFIRM
    assert policy.decide("music_pause", reg.get("music_pause"), tainted=True) == policy.ALLOW


def test_spotify_local_only_and_token_never_logged(config, tmp_path, caplog):
    assert client_from_config(config) is not None
    config.data["privacy"]["local_only"] = True
    assert client_from_config(config) is None
    config.data["privacy"]["local_only"] = False
    fake = FakeSpotify()
    with caplog.at_level("DEBUG"):
        Music(logged_in_client(tmp_path, fake), None).play("lofi")
    assert TOKEN not in caplog.text


# ================================================================ Desktop
class FakeReg:
    HKEY_CURRENT_USER, KEY_READ, KEY_SET_VALUE, REG_SZ = 1, 2, 3, 4

    def __init__(self):
        self.values = {}

    class _Key:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def OpenKey(self, *a):
        return self._Key()

    CreateKeyEx = OpenKey

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def SetValueEx(self, _key, name, _r, _kind, value):
        self.values[name] = value

    def DeleteValue(self, _key, name):
        del self.values[name]


def test_autostart_toggle():
    reg = FakeReg()
    auto = Autostart(winreg=reg, command='"pythonw.exe" "ASTRA.pyw"')
    assert not auto.enabled()
    assert auto.toggle() is True and reg.values["ASTRA"] == '"pythonw.exe" "ASTRA.pyw"'
    assert auto.toggle() is False and "ASTRA" not in reg.values


def test_icon_follows_theme(config):
    assert icon_path("gold").name == "astra-icon-gold-512.png" and icon_path("gold").exists()
    assert icon_path("unbekannt").name == "astra-icon-violett-512.png"
    assert hud_url(config) == "http://127.0.0.1:8765/"


def test_open_hud_app_window_and_fallback(config, tmp_path):
    config.data["storage"]["path"] = str(tmp_path / "a.db")
    launched, opened = [], []
    config.resolve_path = lambda v: tmp_path / v  # Profil in tmp
    assert open_hud(config, launch=launched.append, browser="/x/msedge", fallback=opened.append) == "app"
    assert launched[0][1] == "--app=http://127.0.0.1:8765/"
    assert any(a.startswith("--user-data-dir=") for a in launched[0])
    assert open_hud(config, launch=launched.append, browser=None, fallback=opened.append) == "browser"
    config.data["desktop"]["app_window"] = False
    assert open_hud(config, launch=launched.append, browser="/x/msedge", fallback=opened.append) == "browser"
    assert opened == ["http://127.0.0.1:8765/"] * 2


class FakeIcon:
    def __init__(self, name, image, title, menu=None):
        self.menu, self.title, self.notes, self.stopped = menu, title, [], False

    def notify(self, text, title=""):
        self.notes.append(text)

    def run(self, setup=None):
        setup(self)  # Tray "läuft" – Test steuert danach über das Menü

    def stop(self):
        self.stopped = True


class FakeMenuItem:
    def __init__(self, text, action, default=False, checked=None):
        self.text, self.action, self.default, self.checked = text, action, default, checked


class FakeMenu:
    SEPARATOR = object()

    def __init__(self, *items):
        self.items = items


class FakePystray:
    Icon, MenuItem, Menu = FakeIcon, FakeMenuItem, FakeMenu


def test_tray_menu_and_quit(config):
    stopped, opened = [], []
    auto = Autostart(winreg=FakeReg(), command="x")
    app = TrayApp(config, stop=lambda: stopped.append(1), pystray=FakePystray, autostart=auto,
                  opener=lambda: opened.append(1))
    icon = app.build()
    items = [i for i in icon.menu.items if isinstance(i, FakeMenuItem)]
    assert items[0].text == "HUD öffnen" and items[0].default
    assert items[-1].text == "Beenden"
    auto_item = next(i for i in items if i.text.startswith("Autostart"))
    assert auto_item.checked(auto_item) is False
    auto_item.action()
    assert auto_item.checked(auto_item) is True and icon.notes[-1] == "Autostart ist jetzt an."
    items[0].action()
    assert opened == [1]
    items[-1].action()
    assert stopped == [1] and icon.stopped


def test_run_desktop_wires_server_tray_and_notifications(config, tmp_path, monkeypatch):
    from astra.storage import open_storage

    monkeypatch.setattr("astra.desktop.port_in_use", lambda *a, **k: False)
    config.data["desktop"]["open_on_start"] = False
    storage = open_storage(config)
    notifier = Notifier(storage, config)

    class Server:
        should_exit = False

    server = Server()
    app = TrayApp(config, stop=lambda: None, pystray=FakePystray, autostart=None, opener=lambda: None)
    assert run_desktop(config, lambda: server, notifier, tray=app) == 0
    assert server.should_exit  # nach Ende des Tray wird der Server gestoppt
    notifier.notify("Timer abgelaufen", "timer")  # kein HUD offen -> Tray-Benachrichtigung
    assert app.icon.notes == ["Timer abgelaufen"]


def test_second_start_only_opens_window(config, monkeypatch):
    monkeypatch.setattr("astra.desktop.port_in_use", lambda *a, **k: True)
    monkeypatch.setattr("astra.instance.replace_outdated", lambda *a, **k: "same")
    opened, started = [], []
    assert run_desktop(config, lambda: started.append(1), None, opener=lambda: opened.append(1)) == 0
    assert opened == [1] and started == []


def test_cli_has_tray_and_spotify_login(monkeypatch):
    import astra.__main__ as cli

    seen = {}
    monkeypatch.setattr(cli, "spotify_login", lambda cfg: seen.setdefault("login", True) and 0)
    assert cli.main(["--spotify-login"]) == 0 and seen["login"]


def test_launcher_file_exists():
    root = Path(__file__).resolve().parent.parent
    text = (root / "ASTRA.pyw").read_text(encoding="utf-8")
    assert '"--tray"' in text and sys.executable  # Startdatei für Autostart/Verknüpfung


def test_http_nicht_json_antwort_ist_erfolg(monkeypatch):
    """Spotify liefert bei Pause/Weiter teils Text statt JSON – das darf kein Fehler sein."""
    import io
    import urllib.request

    from astra.integrations import spotify

    class Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    for body in (b"", b"  ", b"oZ3kF1x2snapshot", b"\xff\xfe"):
        monkeypatch.setattr(urllib.request, "urlopen", lambda *a, _b=body, **k: Resp(_b))
        assert spotify._http("PUT", "https://api.spotify.com/v1/me/player/pause", token="t") == (200, None)
