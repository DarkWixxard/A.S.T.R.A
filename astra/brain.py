"""Das Gehirn von ASTRA – hier wird das KI-Modell ausgewählt.

In config.yaml:   provider: "gemini"   (Google, Cloud)
                  provider: "ollama"   (lokal auf deinem Rechner, siehe astra/brain_local.py)
                  provider: "claude"   (auskommentiert, siehe astra/brain_claude.py)

Alle Gehirne haben dieselbe Schnittstelle:
    brain.ask(text, on_text, on_status, confirm) -> str
    brain.reset()
"""

from __future__ import annotations

from typing import Any

from .brain_common import build_system_prompt  # noqa: F401  (für Erweiterungen)
from .brain_gemini import GeminiBrain
from .brain_gemini import friendly_error as _gemini_error
from .config import Config
from .memory import Memory
from .tools import ToolRegistry

# --- CLAUDE (auskommentiert) -------------------------------------------------
# from .brain_claude import ClaudeBrain
# from .brain_claude import friendly_error as _claude_error
# ----------------------------------------------------------------------------

# Typ für Annotationen in den Oberflächen
AstraBrain = Any

SUPPORTED = ("gemini", "ollama", "claude")


def provider_of(config: Config) -> str:
    return str(config.data.get("provider", "gemini")).strip().lower()


def create_brain(config: Config, registry: ToolRegistry, memory: Memory, channel: str | None = None,
                 quick: bool = False) -> Any:
    """Erzeugt das Gehirn passend zu config.yaml -> provider.

    channel ("web", "cli", "voice"): Verlauf wird gespeichert und nach einem Neustart fortgesetzt.
    quick: einfache Befehle ("nächstes Lied", "Pause") ohne KI-Modell ausführen (astra/quick.py)."""
    brain = _create(config, registry, memory, channel)
    if quick:
        from .quick import QuickBrain

        return QuickBrain(brain, registry, config)
    return brain


def _create(config: Config, registry: ToolRegistry, memory: Memory, channel: str | None) -> Any:
    provider = provider_of(config)
    if provider == "gemini":
        return GeminiBrain(config, registry, memory, channel=channel)
    if provider == "ollama":
        from .brain_local import LocalBrain

        return LocalBrain(config, registry, memory, channel=channel)
    if provider == "claude":
        # --- CLAUDE (auskommentiert) -----------------------------------------
        # return ClaudeBrain(config, registry, memory)
        # ---------------------------------------------------------------------
        raise SystemExit(
            "Claude ist im Moment auskommentiert. Anleitung zum Einschalten: "
            "astra/brain_claude.py (oben) oder docs/ANBIETER.md"
        )
    raise SystemExit(f"Unbekannter provider '{provider}' in config.yaml – erlaubt: {', '.join(SUPPORTED)}")


def friendly_error(exc: BaseException) -> str:
    """Übersetzt Fehler des jeweiligen Anbieters in verständliche Hinweise."""
    module = type(exc).__module__ or ""
    if module.endswith("brain_local"):
        from .brain_local import friendly_error as _local_error

        return _local_error(exc)
    # --- CLAUDE (auskommentiert) -----------------------------------------
    # if module.startswith("anthropic"):
    #     return _claude_error(exc)
    # ---------------------------------------------------------------------
    return _gemini_error(exc)
