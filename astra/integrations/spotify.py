"""Spotify-Steuerung (Plan 4.2).

Zwei Wege, ASTRA wählt automatisch:

1. **Spotify Web API** (mit Konto): suchen und abspielen („Spiel Lo-Fi“), Pause, Weiter, Zurück,
   Lautstärke, „Was läuft gerade?“. Einmalig eine kostenlose App unter
   https://developer.spotify.com/dashboard anlegen (Redirect-URI ``http://127.0.0.1:8888/callback``),
   die Client-ID in ``spotify.client_id`` eintragen und ``python -m astra --spotify-login`` ausführen.
   Anmeldung per PKCE – es gibt kein Client-Secret. Die Steuerung verlangt Spotify Premium.
2. **Medientasten** (ohne Konto, Windows; unter Linux über ``playerctl``): Play/Pause, Weiter,
   Zurück, Lauter/Leiser – funktioniert mit jedem Player, aber ohne Suche.

Im Nur-lokal-Modus (``privacy.local_only``) gibt es nur die Medientasten.
Der Anmelde-Token liegt in ``data/spotify_token.json`` und taucht in keinem Log auf.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable

from ..config import Config
from ..privacy import local_only
from ..tools.registry import ToolRegistry

log = logging.getLogger("astra.spotify")

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = "user-read-playback-state user-modify-playback-state user-read-currently-playing"
KINDS = {"lied": "track", "track": "track", "playlist": "playlist", "album": "album", "kuenstler": "artist",
         "artist": "artist"}


class SpotifyError(RuntimeError):
    pass


# ============================================================== Medientasten
VK = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}
PLAYERCTL = {"play_pause": ["play-pause"], "next": ["next"], "previous": ["previous"], "pause": ["pause"],
             "play": ["play"], "volume_up": ["volume", "0.1+"], "volume_down": ["volume", "0.1-"]}


class MediaKeys:
    """Steuert den gerade aktiven Player über die System-Medientasten."""

    def __init__(self, press: Callable[[str], None] | None = None) -> None:
        self._press = press or self._system_press

    @staticmethod
    def available() -> bool:
        return sys.platform == "win32" or bool(shutil.which("playerctl"))

    def _system_press(self, key: str) -> None:
        if sys.platform == "win32":
            import ctypes

            code = VK["play_pause" if key in ("play", "pause") else key]
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            user32.keybd_event(code, 0, 0, 0)
            user32.keybd_event(code, 0, 2, 0)  # KEYEVENTF_KEYUP
            return
        if shutil.which("playerctl") and key in PLAYERCTL:
            subprocess.run(["playerctl", *PLAYERCTL[key]], check=False, timeout=5)
            return
        raise SpotifyError("Medientasten werden auf diesem System nicht unterstützt.")

    def press(self, key: str, times: int = 1) -> None:
        for _ in range(max(1, times)):
            self._press(key)


# =============================================================== Web API
def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class SpotifyClient:
    def __init__(self, client_id: str, token_path: Path, redirect_uri: str = "http://127.0.0.1:8888/callback",
                 http: Callable[..., tuple[int, Any]] | None = None) -> None:
        self.client_id = client_id
        self.token_path = token_path
        self.redirect_uri = redirect_uri
        self._http = http or _http
        self._lock = threading.Lock()

    # ------------------------------------------------------------ Token
    def logged_in(self) -> bool:
        return self.token_path.exists()

    def _load(self) -> dict:
        try:
            return json.loads(self.token_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise SpotifyError("Nicht bei Spotify angemeldet – einmal  python -m astra --spotify-login  "
                               "ausführen.") from None

    def _save(self, data: dict) -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        data["expires_at"] = time.time() + float(data.get("expires_in", 3600)) - 60
        self.token_path.write_text(json.dumps(data), encoding="utf-8")
        try:
            os.chmod(self.token_path, 0o600)
        except OSError:
            pass

    def _token(self) -> str:
        with self._lock:
            tok = self._load()
            if time.time() < float(tok.get("expires_at", 0)):
                return tok["access_token"]
            status, data = self._http("POST", TOKEN_URL, form={
                "grant_type": "refresh_token", "refresh_token": tok.get("refresh_token", ""),
                "client_id": self.client_id})
            if status != 200 or not isinstance(data, dict) or "access_token" not in data:
                raise SpotifyError("Spotify-Anmeldung abgelaufen – bitte  python -m astra --spotify-login  "
                                   "erneut ausführen.")
            data.setdefault("refresh_token", tok.get("refresh_token"))
            self._save(data)
            return data["access_token"]

    def login_url(self, challenge: str, state: str) -> str:
        return AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code", "redirect_uri": self.redirect_uri,
            "code_challenge_method": "S256", "code_challenge": challenge, "scope": SCOPES, "state": state})

    def exchange(self, code: str, verifier: str) -> None:
        status, data = self._http("POST", TOKEN_URL, form={
            "grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri,
            "client_id": self.client_id, "code_verifier": verifier})
        if status != 200 or not isinstance(data, dict) or "access_token" not in data:
            raise SpotifyError("Spotify hat die Anmeldung abgelehnt.")
        self._save(data)

    def login(self, open_browser: Callable[[str], Any] = webbrowser.open, timeout: float = 300) -> None:
        """Einmalige Anmeldung im Browser; wartet auf die Weiterleitung an 127.0.0.1."""
        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(16)
        parts = urllib.parse.urlsplit(self.redirect_uri)
        result: dict[str, str] = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802
                query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                ok = query.get("state") == state and "code" in query
                if ok:
                    result["code"] = query["code"]
                else:
                    result["error"] = query.get("error", "ungültige Antwort")
                body = ("<h2>ASTRA ist jetzt mit Spotify verbunden.</h2>Du kannst dieses Fenster schließen."
                        if ok else "<h2>Anmeldung fehlgeschlagen.</h2>").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)

        server = HTTPServer((parts.hostname or "127.0.0.1", parts.port or 8888), Handler)
        server.timeout = 1
        open_browser(self.login_url(challenge, state))
        deadline = time.time() + timeout
        try:
            while not result and time.time() < deadline:
                server.handle_request()
        finally:
            server.server_close()
        if "code" not in result:
            raise SpotifyError(f"Spotify-Anmeldung abgebrochen ({result.get('error', 'Zeit abgelaufen')}).")
        self.exchange(result["code"], verifier)

    # -------------------------------------------------------------- API
    def api(self, method: str, path: str, params: dict | None = None, body: Any = None) -> tuple[int, Any]:
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        status, data = self._http(method, url, token=self._token(), body=body)
        if status == 401:
            raise SpotifyError("Spotify-Anmeldung ungültig – bitte neu anmelden (--spotify-login).")
        if status == 403:
            raise SpotifyError("Spotify erlaubt das nicht (für die Steuerung ist Spotify Premium nötig).")
        if status == 429:
            raise SpotifyError("Spotify bremst gerade (zu viele Anfragen) – gleich nochmal versuchen.")
        return status, data

    def _device(self) -> str | None:
        _s, data = self.api("GET", "/me/player/devices")
        devices = (data or {}).get("devices") or []
        active = [d for d in devices if d.get("is_active")]
        chosen = (active or devices or [None])[0]
        return chosen.get("id") if chosen else None

    def _player(self, method: str, path: str, params: dict | None = None, body: Any = None) -> None:
        status, data = self.api(method, path, params, body)
        if status == 404:  # kein aktives Gerät -> erstes verfügbares nehmen
            device = self._device()
            if not device:
                raise SpotifyError("Kein Spotify-Gerät gefunden – öffne Spotify auf dem PC oder Handy.")
            status, data = self.api(method, path, {**(params or {}), "device_id": device}, body)
        if status >= 400:
            message = ((data or {}).get("error") or {}).get("message", "") if isinstance(data, dict) else ""
            raise SpotifyError(f"Spotify meldet Fehler {status}{': ' + message if message else ''}.")

    def search(self, query: str, kind: str = "track") -> dict | None:
        kind = KINDS.get(kind, "track")
        _s, data = self.api("GET", "/search", {"q": query, "type": kind, "limit": 1, "market": "from_token"})
        items = ((data or {}).get(kind + "s") or {}).get("items") or []
        return next((i for i in items if i), None)

    def play(self, query: str = "", kind: str = "track") -> str:
        if not query:
            self._player("PUT", "/me/player/play")
            return "Weiter geht's."
        item = self.search(query, kind)
        if not item:
            raise SpotifyError(f"Nichts zu „{query}“ gefunden.")
        uri = item["uri"]
        body = {"uris": [uri]} if uri.startswith("spotify:track:") else {"context_uri": uri}
        self._player("PUT", "/me/player/play", body=body)
        return f"Spiele {describe_item(item)}."

    def now_playing(self) -> dict:
        status, data = self.api("GET", "/me/player/currently-playing")
        if status == 204 or not data or not data.get("item"):
            return {"laeuft": False, "info": "Gerade läuft nichts."}
        item = data["item"]
        return {"laeuft": bool(data.get("is_playing")), "titel": item.get("name"),
                "kuenstler": ", ".join(a.get("name", "") for a in item.get("artists") or []),
                "album": (item.get("album") or {}).get("name", "")}

    def volume(self, level: int) -> None:
        self._player("PUT", "/me/player/volume", {"volume_percent": max(0, min(100, int(level)))})

    def current_volume(self) -> int:
        _s, data = self.api("GET", "/me/player")
        return int(((data or {}).get("device") or {}).get("volume_percent") or 50)


def describe_item(item: dict) -> str:
    artists = ", ".join(a.get("name", "") for a in item.get("artists") or [])
    kind = {"track": "", "album": "das Album ", "playlist": "die Playlist ", "artist": ""}.get(item.get("type", ""), "")
    return f"{kind}„{item.get('name')}“" + (f" von {artists}" if artists else "")


def _json_or_none(raw: bytes) -> Any:
    """Spotify antwortet bei Steuerbefehlen (Pause, Weiter …) teils mit leerem oder
    nicht-JSON-Text (z. B. einer Kennung). Das ist trotzdem ein Erfolg."""
    if not raw or not raw.strip():
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _http(method: str, url: str, token: str = "", body: Any = None, form: dict | None = None) -> tuple[int, Any]:
    headers: dict[str, str] = {}
    data: bytes | None = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    elif method in ("PUT", "POST"):
        data = b""
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, _json_or_none(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _json_or_none(exc.read())
    except (urllib.error.URLError, OSError) as exc:
        raise SpotifyError(f"Spotify nicht erreichbar ({getattr(exc, 'reason', exc)}).") from None


# ================================================================= Aufbau
def client_from_config(config: Config) -> SpotifyClient | None:
    cfg = config.section("spotify")
    client_id = str(cfg.get("client_id") or os.environ.get("SPOTIFY_CLIENT_ID") or "").strip()
    if not client_id or local_only(config):
        return None
    port = int(cfg.get("redirect_port", 8888))
    return SpotifyClient(client_id, config.resolve_path(str(cfg.get("token_path") or "data/spotify_token.json")),
                         f"http://127.0.0.1:{port}/callback")


class Music:
    """Wählt Web API (wenn angemeldet) oder Medientasten."""

    def __init__(self, client: SpotifyClient | None, keys: MediaKeys | None) -> None:
        self.client = client if client is not None and client.logged_in() else None
        self.keys = keys

    def _keys(self) -> MediaKeys:
        if self.keys is None:
            raise SpotifyError("Spotify ist nicht verbunden und Medientasten gibt es hier nicht.")
        return self.keys

    def play(self, query: str = "", kind: str = "track") -> str:
        if self.client:
            return self.client.play(query, kind)
        if query:
            raise SpotifyError("Zum Suchen und Abspielen bestimmter Musik muss Spotify verbunden sein "
                               "(spotify.client_id + python -m astra --spotify-login). Play/Pause geht auch so.")
        self._keys().press("play")
        return "Play/Pause gedrückt."

    def pause(self) -> str:
        if self.client:
            self.client._player("PUT", "/me/player/pause")
            return "Pausiert."
        self._keys().press("pause")
        return "Play/Pause gedrückt."

    def skip(self, forward: bool = True) -> str:
        if self.client:
            self.client._player("POST", "/me/player/next" if forward else "/me/player/previous")
        else:
            self._keys().press("next" if forward else "previous")
        return "Nächstes Lied." if forward else "Vorheriges Lied."

    def volume(self, level: int = -1, change: int = 0) -> str:
        if self.client:
            target = level if level >= 0 else self.client.current_volume() + change
            target = max(0, min(100, target))
            self.client.volume(target)
            return f"Lautstärke {target} %."
        if level >= 0:
            raise SpotifyError("Eine genaue Lautstärke geht nur mit verbundenem Spotify; lauter/leiser geht auch so.")
        steps = max(1, abs(change) // 5)
        self._keys().press("volume_up" if change > 0 else "volume_down", steps)
        return "Lauter." if change > 0 else "Leiser."

    def now_playing(self) -> dict:
        if self.client:
            return self.client.now_playing()
        raise SpotifyError("„Was läuft gerade?“ geht nur mit verbundenem Spotify (--spotify-login).")


def register_spotify_tools(registry: ToolRegistry, config: Config, music: Music | None = None) -> bool:
    if not config.section("spotify").get("enabled", True):
        return False
    if music is None:
        keys = MediaKeys() if MediaKeys.available() else None
        music = Music(client_from_config(config), keys)
        if music.client is None and keys is None:
            return False

    def safe(func: Callable[[], Any]) -> Any:
        try:
            return func()
        except SpotifyError as exc:
            return {"fehler": str(exc)}

    @registry.tool(
        "music_play",
        "Spielt Musik bei Spotify. Mit query wird gesucht und abgespielt (Lied, Album, Playlist oder "
        "Künstler), ohne query geht die Wiedergabe weiter.",
        properties={
            "query": {"type": "string", "description": "Suchbegriff, z. B. 'Lo-Fi Beats' (leer = fortsetzen)"},
            "kind": {"type": "string", "enum": ["track", "playlist", "album", "artist"],
                     "description": "Was gesucht wird (Standard track)"},
        },
        status="startet Musik",
    )
    def music_play(query: str = "", kind: str = "track") -> Any:
        return safe(lambda: music.play(query.strip(), kind))

    @registry.tool("music_pause", "Pausiert die Musik.", status="pausiert Musik")
    def music_pause() -> Any:
        return safe(music.pause)

    @registry.tool(
        "music_skip", "Nächstes oder vorheriges Lied.",
        properties={"direction": {"type": "string", "enum": ["next", "previous"]}},
        status="wechselt das Lied",
    )
    def music_skip(direction: str = "next") -> Any:
        return safe(lambda: music.skip(direction != "previous"))

    @registry.tool(
        "music_volume",
        "Ändert die Lautstärke: level = genauer Wert 0–100, oder change = relativ (+15 lauter, -15 leiser).",
        properties={"level": {"type": "integer", "description": "0–100"},
                    "change": {"type": "integer", "description": "z. B. 15 oder -15"}},
        status="ändert Lautstärke",
    )
    def music_volume(level: int = -1, change: int = 0) -> Any:
        return safe(lambda: music.volume(level, change or (0 if level >= 0 else 15)))

    @registry.tool("music_now_playing", "Welches Lied läuft gerade bei Spotify?", status="schaut bei Spotify")
    def music_now_playing() -> Any:
        return safe(music.now_playing)

    return True
