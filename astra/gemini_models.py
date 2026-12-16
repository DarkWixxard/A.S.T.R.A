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
_reasons: dict[str, str] = {}       # Modell -> letzter Grund (für die Fehlermeldung)


def _quota_day() -> str:
    """Der aktuelle 'Limit-Tag' von Google (wechselt gegen 9 Uhr deutscher Zeit)."""
    return (datetime.now(timezone.utc) - timedelta(hours=8)).strftime("%Y-%m-%d")


def mark_exhausted(model: str, reason: str = "Tageslimit aufgebraucht") -> None:
    """Bis zum nächsten Limit-Tag (9 Uhr deutscher Zeit) überspringen."""
    with _lock:
        _exhausted[model] = _quota_day()
        _reasons[model] = reason


def mark_busy(model: str, seconds: float = 300, reason: str = "überlastet") -> None:
    """Nur kurz überspringen (Minutenlimit oder Überlastung bei Google)."""
    with _lock:
        _busy_until[model] = time.monotonic() + seconds
        _reasons[model] = reason


def status(models: list[str]) -> list[tuple[str, str]]:
    """(Modell, Grund) für alle Modelle, die gerade übersprungen werden."""
    with _lock:
        day, now = _quota_day(), time.monotonic()
        return [(m, _reasons.get(m, "nicht verfügbar")) for m in models
                if _exhausted.get(m) == day or _busy_until.get(m, 0) > now]


def blocked_summary() -> str:
    """Kurzer Überblick für Fehlermeldungen: welches Modell warum gerade gesperrt ist."""
    with _lock:
        known = list(_reasons)
    items = status(known)
    return "; ".join(f"{m}: {r}" for m, r in items)


def only_busy(models: list[str]) -> bool:
    """True, wenn mindestens ein Modell nur kurz gesperrt ist (also bald wieder geht)."""
    with _lock:
        day, now = _quota_day(), time.monotonic()
        return any(_busy_until.get(m, 0) > now and _exhausted.get(m) != day for m in models)


def is_exhausted(model: str) -> bool:
    with _lock:
        return _exhausted.get(model) == _quota_day() or _busy_until.get(model, 0) > time.monotonic()


def reset() -> None:
    with _lock:
        _exhausted.clear()
        _busy_until.clear()
        _reasons.clear()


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


def configured_chain(config) -> list[str]:
    """Alle Modelle aus der Konfiguration, auch die gerade gesperrten."""
    gemini = config.section("gemini")
    main = str(gemini.get("model") or "gemini-flash-latest")
    reserves = gemini.get("reserve_modelle")
    if reserves is None:
        reserves = DEFAULT_RESERVES
    out: list[str] = []
    for m in [main, *reserves]:
        m = str(m or "").strip()
        if m and m not in out:
            out.append(m)
    return out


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
