"""Startpunkt:  python -m astra  [--voice | --web | --models]  [--config PFAD]"""

from __future__ import annotations

import argparse
import os
import sys

from .brain import AstraBrain, create_brain, provider_of
from .config import load_config
from .log import setup_logging
from .storage import open_storage
from .memory import Memory
from .tools import build_registry


def check_credentials(provider: str) -> None:
    """Bricht mit einem verständlichen Hinweis ab, wenn der API-Schlüssel fehlt."""
    if provider == "gemini" and not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        raise SystemExit(
            "\n  Kein Gemini-API-Schlüssel gefunden.\n"
            "  1. Schlüssel erstellen: https://aistudio.google.com/apikey\n"
            "  2. Datei .env.example nach .env kopieren\n"
            "  3. Dort eintragen:  GEMINI_API_KEY=dein-schlüssel\n"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="astra",
        description="A.S.T.R.A – dein persönlicher KI-Assistent.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--voice", action="store_true", help="Sprachmodus (Mikrofon + Lautsprecher)")
    mode.add_argument("--web", action="store_true", help="Web-HUD im Browser starten")
    mode.add_argument("--models", action="store_true", help="verfügbare Gemini-Modelle anzeigen")
    parser.add_argument("--config", help="Pfad zu einer anderen config.yaml")
    args = parser.parse_args(argv)

    if sys.platform == "win32":  # Umlaute & Rahmen in der Windows-Konsole
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except AttributeError:
            pass

    config = load_config(args.config)
    setup_logging(config)
    provider = provider_of(config)
    check_credentials(provider)
    memory = Memory(config.resolve_path(config.memory.get("path", "data/memory.json")), open_storage(config))

    if args.models:
        from .brain_gemini import list_models

        print("\nVerfügbare Gemini-Modelle (in config.yaml bei gemini.model eintragen):\n")
        for model_id, label in list_models():
            print(f"  {model_id:45s} {label}")
        print("\n  Tipp: 'gemini-flash-latest' zeigt immer auf das aktuelle Flash-Modell.\n")
        return 0

    if args.web:
        from .interfaces.web import Hub, run_web
        from .research import ResearchManager

        hub = Hub()
        # Ein gemeinsamer Recherche-Agent für alle offenen HUD-Fenster
        research = ResearchManager(config, emit=hub.broadcast) if provider == "gemini" else None

        def brain_factory() -> AstraBrain:
            registry = build_registry(config, memory, notify=hub.notify, research=research)
            return create_brain(config, registry, memory, channel="web")

        run_web(config, brain_factory, hub, research)
        return 0

    if args.voice:
        from .interfaces.cli import run_voice_chat
        from .voice.tts import Speaker

        speaker = Speaker(config)

        def notify(text: str) -> None:
            print(f"\n[ASTRA] {text}")
            speaker.say(text)

        brain = create_brain(config, build_registry(config, memory, notify=notify), memory, channel="voice")
        run_voice_chat(brain, config, speaker)
        return 0

    from .interfaces.cli import run_text_chat

    brain = create_brain(config, build_registry(config, memory), memory, channel="cli")
    run_text_chat(brain, config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
