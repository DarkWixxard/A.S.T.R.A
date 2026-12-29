"""Zentrales Logging und Audit-Log.

- ``setup_logging(config)`` schreibt pro Tag eine eigene Logdatei, z. B.
  ``data/logs/astra-2026-12-29.log`` (alte Tage werden nach ``logging.tage`` gelöscht).
- ``capture_console()`` schreibt zusätzlich alles, was im Konsolenfenster erscheint
  (auch Fehlermeldungen mit Traceback), mit Uhrzeit in dieselbe Logdatei.
- ``audit(...)`` hängt pro Werkzeugaufruf eine Zeile an ``data/logs/audit.jsonl`` an:
  Zeit, Werkzeug, gekürzte und maskierte Eingabe, Status, ob bestätigt wurde.

Geheimnisse (Schlüssel, Tokens, Passwörter) und Links werden vor dem Schreiben maskiert,
damit z. B. ein privater Kalender-Link oder ein API-Schlüssel nie im Klartext im Log steht.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime
from datetime import date, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger("astra")

MAX_VALUE_CHARS = 200
MASK = "***"

# Feldnamen, deren Werte immer komplett maskiert werden
_SECRET_KEYS = re.compile(r"pass(wort|word)?|secret|token|api[_-]?key|schl(ü|ue)ssel|credential|auth|cookie",
                          re.IGNORECASE)
# Muster für Geheimnisse und Links im Freitext
_SECRET_PATTERNS = [
    (re.compile(r"\bhttps?://[^\s\"'<>]+", re.IGNORECASE), "<link>"),
    (re.compile(r"\bwebcals?://[^\s\"'<>]+", re.IGNORECASE), "<link>"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), MASK),                     # Google-API-Schlüssel
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), MASK),                      # OpenAI/Anthropic-Stil
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), MASK),                  # GitHub-Token
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.S), MASK),
    (re.compile(r"(?i)\b(pass(wort|word)?|token|secret|api[_-]?key)\s*[=:]\s*\S+"), r"\1=" + MASK),
    (re.compile(r"\b[A-Za-z0-9_\-]{40,}\b"), MASK),                       # lange Zufallsketten
]

_audit_path: Path | None = None
_audit_lock = threading.Lock()


def mask_text(text: str) -> str:
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def mask(value: Any, key: str = "") -> Any:
    """Maskiert Geheimnisse rekursiv und kürzt lange Texte."""
    if key and _SECRET_KEYS.search(key):
        return MASK
    if isinstance(value, dict):
        return {k: mask(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask(v) for v in value[:20]]
    if isinstance(value, str):
        text = mask_text(value)
        if len(text) > MAX_VALUE_CHARS:
            text = text[:MAX_VALUE_CHARS] + f"… [{len(value)} Zeichen]"
        return text
    return value


def setup_logging(config: Any, level: str | None = None) -> Path:
    """Richtet Logdatei und Audit-Log ein. Gibt den Log-Ordner zurück."""
    global _audit_path
    cfg = config.section("logging") if hasattr(config, "section") else {}
    folder = config.resolve_path(cfg.get("path", "data/logs"))
    folder.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger("astra")
    root.setLevel(getattr(logging, str(level or cfg.get("level", "INFO")).upper(), logging.INFO))
    for handler in list(root.handlers):
        if getattr(handler, "_astra", False):
            root.removeHandler(handler)
            handler.close()
    try:
        keep = max(1, int(cfg.get("tage", 30) or 30))
    except (TypeError, ValueError):
        keep = 30
    handler = DailyFileHandler(folder, keep_days=keep)
    handler.setFormatter(_MaskingFormatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    handler._astra = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    # Warnungen und Fehler des Webservers (uvicorn) und der Netzwerk-Bibliothek mit ins Log
    for name in ("uvicorn.error", "httpx", "google_genai"):
        other = logging.getLogger(name)
        for old in list(other.handlers):
            if getattr(old, "_astra", False):
                other.removeHandler(old)
        extra = _Forward(handler)
        extra.setLevel(logging.WARNING)
        extra._astra = True  # type: ignore[attr-defined]
        other.addHandler(extra)

    _audit_path = folder / "audit.jsonl" if cfg.get("audit", True) else None
    return folder


class DailyFileHandler(logging.FileHandler):
    """Eine Logdatei pro Tag: astra-JJJJ-MM-TT.log. Läuft ASTRA über Mitternacht,
    geht es automatisch in der Datei des neuen Tages weiter. Dateien, die älter als
    keep_days Tage sind, werden gelöscht."""

    PREFIX = "astra-"

    def __init__(self, folder: Path, keep_days: int = 30, today: Any = None) -> None:
        self.folder = Path(folder)
        self.keep_days = keep_days
        self._today = today or date.today        # austauschbar für Tests
        self.day = self._today()
        super().__init__(self.path_for(self.day), encoding="utf-8", delay=True)
        self.cleanup()

    def path_for(self, day: date) -> Path:
        return self.folder / f"{self.PREFIX}{day:%Y-%m-%d}.log"

    @property
    def current_path(self) -> Path:
        return Path(self.baseFilename)

    def emit(self, record: logging.LogRecord) -> None:
        today = self._today()
        if today != self.day:                    # neuer Tag -> neue Datei
            self.acquire()
            try:
                if today != self.day:
                    self.day = today
                    if self.stream:
                        self.stream.close()
                        self.stream = None   # type: ignore[assignment]
                    self.baseFilename = str(self.path_for(today))
                    self.cleanup()
            finally:
                self.release()
        super().emit(record)

    def cleanup(self) -> None:
        limit = self.day - timedelta(days=self.keep_days)
        for old in self.folder.glob(f"{self.PREFIX}????-??-??.log"):
            try:
                day = date.fromisoformat(old.stem[len(self.PREFIX):])
            except ValueError:
                continue
            if day < limit:
                try:
                    old.unlink()
                except OSError:
                    pass


class _Forward(logging.Handler):
    """Gibt Einträge anderer Logger (mit eigener Mindeststufe) an die Tages-Logdatei weiter."""

    def __init__(self, target: logging.Handler) -> None:
        super().__init__()
        self.target = target

    def emit(self, record: logging.LogRecord) -> None:
        self.target.handle(record)


def current_log_file() -> Path | None:
    """Pfad der heutigen Logdatei (oder None, wenn Logging nicht eingerichtet ist)."""
    for handler in logging.getLogger("astra").handlers:
        if isinstance(handler, DailyFileHandler):
            return handler.current_path
    return None


class _ConsoleTee:
    """Gibt alles wie gewohnt im Konsolenfenster aus und schreibt jede Zeile zusätzlich
    ins Log (stdout als INFO, stderr – z. B. Tracebacks – als WARNING)."""

    _guard = threading.local()

    def __init__(self, stream: Any, level: int, name: str) -> None:
        self._stream = stream
        self._level = level
        self._log = logging.getLogger(name)
        self._buffer = ""
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        written = self._stream.write(text) if self._stream is not None else len(text)
        if getattr(self._guard, "busy", False):   # Log schreibt selbst in die Konsole -> nicht im Kreis
            return written
        with self._lock:
            self._buffer += text
            lines = self._buffer.split("\n")
            self._buffer = lines.pop()
        for line in lines:
            if line.strip():
                self._guard.busy = True
                try:
                    self._log.log(self._level, line.rstrip())
                except Exception:  # noqa: BLE001 – Logging darf die Ausgabe nie stören
                    pass
                finally:
                    self._guard.busy = False
        return written

    def flush(self) -> None:
        if self._stream is not None:
            self._stream.flush()

    def __getattr__(self, name: str) -> Any:   # isatty, encoding, reconfigure …
        return getattr(self._stream, name)


def capture_console() -> None:
    """Konsolenausgaben zusätzlich in die Logdatei schreiben (nur beim echten Start)."""
    import sys
    if not isinstance(sys.stdout, _ConsoleTee):
        sys.stdout = _ConsoleTee(sys.stdout, logging.INFO, "astra.konsole")
    if not isinstance(sys.stderr, _ConsoleTee):
        sys.stderr = _ConsoleTee(sys.stderr, logging.WARNING, "astra.konsole")


def log_start(mode: str) -> None:
    """Trennlinie im Log, damit man jeden Start schnell findet."""
    import platform
    import sys

    from . import __version__
    log.info("=" * 70)
    log.info("ASTRA %s gestartet (%s) – Python %s, %s", __version__, mode,
             platform.python_version(), platform.platform(terse=True))
    log.info("=" * 70)
    sys.stdout.flush()


class _MaskingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return mask_text(super().format(record))


def audit(tool: str, data: Any, status: str, confirmed: bool | None = None,
          needs_confirm: bool = False, detail: str = "") -> None:
    """Schreibt einen Werkzeugaufruf ins Audit-Log (wenn eingerichtet).

    status: "ok" | "fehler" | "abgelehnt" | "ungueltig"
    confirmed: None = keine Bestätigung nötig, sonst Antwort des Benutzers."""
    entry = {
        "zeit": datetime.now().astimezone().isoformat(timespec="seconds"),
        "werkzeug": tool,
        "eingabe": mask(data if isinstance(data, dict) else {"wert": data}),
        "status": status,
        "bestaetigung_noetig": needs_confirm,
        "bestaetigt": confirmed,
    }
    if detail:
        entry["detail"] = mask(detail)
    log.info("Werkzeug %s -> %s", tool, status)
    if _audit_path is None:
        return
    line = json.dumps(entry, ensure_ascii=False, default=str)
    with _audit_lock:
        try:
            with open(_audit_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            log.exception("Audit-Log konnte nicht geschrieben werden")


def reset_for_tests() -> None:
    """Schließt Logdateien wieder (Windows sperrt sonst den Ordner)."""
    global _audit_path
    _audit_path = None
    for name in ("astra", "uvicorn.error", "httpx", "google_genai"):
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            if getattr(handler, "_astra", False):
                logger.removeHandler(handler)
                handler.close()
