"""Startpunkt:  python -m astra  [--voice | --web]  [--config PFAD]"""

from __future__ import annotations

import argparse
import sys

from .brain import AstraBrain
from .config import load_config
from .memory import Memory
from .tools import build_registry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="astra",
        description="A.S.T.R.A – dein persönlicher KI-Assistent mit Claude.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--voice", action="store_true", help="Sprachmodus (Mikrofon + Lautsprecher)")
    mode.add_argument("--web", action="store_true", help="Web-HUD im Browser starten")
    parser.add_argument("--config", help="Pfad zu einer anderen config.yaml")
    args = parser.parse_args(argv)

    if sys.platform == "win32":  # Umlaute & Rahmen in der Windows-Konsole
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except AttributeError:
            pass

    config = load_config(args.config)
    memory = Memory(config.resolve_path(config.memory.get("path", "data/memory.json")))

    if args.web:
        from .interfaces.web import Hub, run_web

        hub = Hub()

        def brain_factory() -> AstraBrain:
            return AstraBrain(config, build_registry(config, memory, notify=hub.notify), memory)

        run_web(config, brain_factory, hub)
        return 0

    if args.voice:
        from .interfaces.cli import run_voice_chat
        from .voice.tts import Speaker

        speaker = Speaker(config)

        def notify(text: str) -> None:
            print(f"\n[ASTRA] {text}")
            speaker.say(text)

        brain = AstraBrain(config, build_registry(config, memory, notify=notify), memory)
        run_voice_chat(brain, config, speaker)
        return 0

    from .interfaces.cli import run_text_chat

    brain = AstraBrain(config, build_registry(config, memory), memory)
    run_text_chat(brain, config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
