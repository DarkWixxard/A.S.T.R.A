"""Mehrere Gemini-Modelle als Reserve: Ist das Limit eines Modells aufgebraucht,
nimmt ASTRA automatisch das nächste aus der Liste.

Hintergrund: Beim kostenlosen Gemini-Zugang hat JEDES Modell ein eigenes Tageslimit.
Mit einer Reserveliste (config.yaml: gemini.reserve_modelle) stehen pro Tag also
deutlich mehr Anfragen zur Verfügung.

Die Tageslimits von Google setzen sich um Mitternacht (Pazifikzeit) zurück, also um
9 Uhr deutscher Zeit. Bis dahin merkt sich ASTRA hier, welche Modelle erschöpft sind.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

_lock = threading.Lock()
_exhausted: dict[str, str] = {}   # Modell -> Limit-Tag, an dem es erschöpft ist
_busy_until: dict[str, float] = {}  # Modell -> Zeitpunkt, bis zu dem es überlastet ist


def _quota_day() -> str:
    """Der aktuelle 'Limit-Tag' von Google (wechselt gegen 9 Uhr deutscher Zeit)."""
    return (datetime.now(timezone.utc) - timedelta(hours=8)).strftime("%Y-%m-%d")


def mark_exhausted(model: str) -> None:
    with _lock:
        _exhausted[model] = _quota_day()


def mark_busy(model: str, seconds: float = 300) -> None:
    """Google meldet das Modell als überlastet (503): für ein paar Minuten überspringen."""
    with _lock:
        _busy_until[model] = time.monotonic() + seconds


def is_exhausted(model: str) -> bool:
    with _lock:
        return _exhausted.get(model) == _quota_day() or _busy_until.get(model, 0) > time.monotonic()


def reset() -> None:
    with _lock:
        _exhausted.clear()
        _busy_until.clear()


# Reserve, wenn in config.yaml nichts anderes steht (gemini.reserve_modelle).
# Ein Modell, das dein Schlüssel nicht kennt, wird einfach übersprungen.
DEFAULT_RESERVES = ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-2.5-flash",
                    "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"]


def chain_for(config, first: str = "") -> list[str]:
    """Modellkette aus der Konfiguration: zuerst `first` (z. B. ein eigenes Modell für
    Zusammenfassungen oder Bilder), dann das Chat-Modell, dann die Reservemodelle."""
    gemini = config.section("gemini")
    main = str(gemini.get("model") or "gemini-flash-latest")
    reserves = gemini.get("reserve_modelle")
    if reserves is None:
        reserves = DEFAULT_RESERVES
    return model_chain(first or main, [main, *reserves])


def model_chain(primary: str, reserves: list[str] | None) -> list[str]:
    """Hauptmodell + Reservemodelle, ohne Doppelte und ohne erschöpfte Modelle.

    Sind alle erschöpft, kommt trotzdem das Hauptmodell zurück, damit ASTRA es
    erneut versucht (und Google die passende Fehlermeldung liefert).
    """
    chain: list[str] = []
    for m in [primary, *(reserves or [])]:
        m = (m or "").strip()
        if m and m not in chain:
            chain.append(m)
    available = [m for m in chain if not is_exhausted(m)]
    return available or chain[:1]
