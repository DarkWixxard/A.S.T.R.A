"""Laufende ASTRA-Instanz erkennen und bei neuem Code ablösen.

Problem: Die Desktop-App (ASTRA.pyw) läuft nach dem Schließen des Fensters im
Hintergrund weiter. Ein neuer Doppelklick hat bisher nur das Fenster der ALTEN
Instanz geöffnet – nach einem ``git pull`` lief also weiter der alte Code.

Jetzt gilt:
- Jede Instanz kennt ihren Code-Stand (``STAMP``, Prüfsumme über astra/*.py) und
  meldet ihn unter ``/api/version``.
- Auch eine geänderte ``.env`` (z. B. neues Passwort) löst die alte Instanz ab, denn die
  wird nur beim Start gelesen (``ENV_STAMP``). Dasselbe gilt für ``config.yaml``
  (``Config.stamp``): Sonst öffnete sich nur das Fenster der alten Instanz, und neue
  Einstellungen blieben ohne Hinweis wirkungslos.
- Sie legt ``data/astra-instance.json`` mit Prozess-ID und einem Zufallsschlüssel an.
  Nur wer diese Datei lesen kann (also du auf deinem Rechner), darf sie über
  ``/api/shutdown`` beenden.
- Ein neuer Start mit anderem Code-Stand beendet die alte Instanz und startet neu.
  Instanzen von vor dieser Änderung kennen ``/api/version`` noch nicht: die werden
  (nur unter Windows und nur, wenn es ein Python-Prozess ist) einmalig hart beendet.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .config import PROJECT_ROOT, Config

log = logging.getLogger("astra.instance")

PACKAGE = Path(__file__).resolve().parent
TOKEN_HEADER = "X-Astra-Instance"


def code_stamp(root: Path = PACKAGE) -> str:
    """Kurze Prüfsumme über den Programmcode – ändert sich mit jedem Update."""
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def env_stamp(path: Path = PROJECT_ROOT / ".env") -> str:
    """Änderungszeit und Größe der .env – bewusst nichts aus dem Inhalt (dort stehen Passwörter)."""
    try:
        stat = path.stat()
    except OSError:
        return ""
    return f"{stat.st_mtime_ns}-{stat.st_size}"


STAMP = code_stamp()
ENV_STAMP = env_stamp()

_token = ""
_shutdown: Callable[[], None] | None = None


def info_path(config: Config) -> Path:
    return config.resolve_path("data/astra-instance.json")


def register(config: Config, shutdown: Callable[[], None]) -> str:
    """Meldet diese Instanz an. shutdown wird bei /api/shutdown aufgerufen."""
    global _token, _shutdown
    _token = secrets.token_urlsafe(24)
    _shutdown = shutdown
    path = info_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": os.getpid(), "stamp": STAMP, "env": ENV_STAMP, "config": config.stamp,
                                "token": _token}), encoding="utf-8")
    return _token


def unregister(config: Config) -> None:
    path = info_path(config)
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("pid") == os.getpid():
            path.unlink()
    except (OSError, ValueError):
        pass


def check_token(value: str | None) -> bool:
    return bool(_token) and bool(value) and secrets.compare_digest(str(value), _token)


def trigger_shutdown() -> bool:
    """Von /api/shutdown aufgerufen: beendet diese Instanz kurz nach der Antwort."""
    if _shutdown is None:
        return False
    threading.Timer(0.3, _shutdown).start()
    return True


# ------------------------------------------------------------------ neue Instanz
def _http(method: str, url: str, headers: dict[str, str] | None = None, timeout: float = 2.0) -> tuple[int, Any]:
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=b"" if method == "POST" else None)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost nie über Proxy
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (OSError, ValueError):
        return 0, None


def running_stamp(base_url: str, http: Callable[..., tuple[int, Any]] = _http) -> str | None:
    """Code-Stand der laufenden Instanz; "" = alte Version ohne /api/version, None = nicht erreichbar."""
    status, data = http("GET", base_url + "api/version")
    if status == 200 and isinstance(data, dict):
        return str(data.get("stamp", ""))
    return "" if status else None


def _windows_pid_on_port(port: int, run: Callable[..., Any] = subprocess.run) -> int | None:
    out = run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=10).stdout
    for line in out.splitlines():
        parts = line.split()
        # Lauschender Port: Gegenstelle 0.0.0.0:0 (Statuswort ist je nach Windows-Sprache anders)
        listening = len(parts) >= 5 and (parts[2] in ("0.0.0.0:0", "[::]:0") or parts[3].upper() == "LISTENING")
        if listening and parts[1].endswith(f":{port}"):
            try:
                return int(parts[4])
            except ValueError:
                return None
    return None


def _windows_is_python(pid: int, run: Callable[..., Any] = subprocess.run) -> bool:
    out = run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
              timeout=10).stdout
    return out.strip().strip('"').lower().startswith("python")


def _kill_old(port: int, run: Callable[..., Any] = subprocess.run) -> bool:
    """Beendet eine ASTRA-Instanz von vor dieser Änderung (nur Windows, nur Python-Prozesse)."""
    if sys.platform != "win32":
        return False
    try:
        pid = _windows_pid_on_port(port, run)
        if not pid or pid == os.getpid() or not _windows_is_python(pid, run):
            return False
        log.warning("Beende ältere ASTRA-Instanz (PID %s)", pid)
        run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def replace_outdated(
    config: Config,
    base_url: str,
    port_free: Callable[[], bool],
    *,
    http: Callable[..., tuple[int, Any]] = _http,
    kill_old: Callable[[], bool] | None = None,
    wait: float = 10.0,
) -> str:
    """Prüft die laufende Instanz. Ergebnis:
    "same"     – gleicher Code mit gleicher .env und config.yaml läuft schon (nur Fenster öffnen)
    "replaced" – alte Instanz wurde beendet, jetzt neu starten
    "stuck"    – alte Instanz ließ sich nicht beenden
    """
    stamp = running_stamp(base_url, http)
    try:
        info = json.loads(info_path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    if (stamp == STAMP and info.get("env", ENV_STAMP) == ENV_STAMP
            and info.get("config", config.stamp) == config.stamp):
        log.info("ASTRA läuft schon mit gleichem Stand – es wird nichts neu gestartet")
        return "same"
    log.info("Laufende ASTRA hat einen anderen Stand (Code, .env oder config.yaml) – sie wird abgelöst")
    stopped = False
    if stamp:
        token = info.get("token", "")
        status, _ = http("POST", base_url + "api/shutdown", {TOKEN_HEADER: token})
        stopped = status == 200
    elif stamp == "":
        port = int(config.web.get("port", 8765))
        stopped = (kill_old or (lambda: _kill_old(port)))()
    if stamp is None:  # nicht mehr erreichbar – vielleicht schon beendet
        stopped = True
    if stopped:
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if port_free():
                return "replaced"
            time.sleep(0.2)
    return "stuck"
