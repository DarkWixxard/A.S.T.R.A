"""Startpunkt:  python -m astra  [--voice | --web | --tray | --models | --spotify-login]  [--config PFAD]"""

from __future__ import annotations

import argparse
import os
import sys

from .brain import AstraBrain, create_brain, provider_of
from .config import DEFAULT_CONFIG_PATH, load_config
from .log import capture_console, current_log_file, log_start, setup_logging
from .storage import open_storage
from .memory import Memory
from .notify import Notifier, console_channel
from .privacy import enforce_local_only
from .scheduler import Scheduler
from .tasks import create_task_manager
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


def spotify_login(config) -> int:
    from .integrations.spotify import SpotifyError, client_from_config

    client = client_from_config(config)
    if client is None:
        raise SystemExit(
            "\n  Spotify ist nicht eingerichtet (oder der Nur-lokal-Modus ist an).\n"
            "  1. https://developer.spotify.com/dashboard -> App anlegen\n"
            f"  2. Redirect-URI eintragen:  "
            f"http://127.0.0.1:{int(config.section('spotify').get('redirect_port', 8888))}/callback\n"
            "  3. Client-ID in config.yaml bei spotify.client_id eintragen (oder .env: SPOTIFY_CLIENT_ID)\n"
        )
    print("\n  Der Browser öffnet sich – bitte bei Spotify anmelden und zustimmen …")
    try:
        client.login()
    except SpotifyError as exc:
        raise SystemExit(f"\n  {exc}\n") from exc
    print("  Fertig: ASTRA ist mit Spotify verbunden.\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="astra",
        description="A.S.T.R.A – dein persönlicher KI-Assistent.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--voice", action="store_true", help="Sprachmodus (Mikrofon + Lautsprecher)")
    mode.add_argument("--web", action="store_true", help="Web-HUD im Browser starten")
    mode.add_argument("--tray", action="store_true",
                      help="Desktop-App: HUD als App-Fenster + Tray-Icon, läuft im Hintergrund weiter")
    mode.add_argument("--models", action="store_true", help="verfügbare Gemini-Modelle anzeigen")
    mode.add_argument("--spotify-login", action="store_true", help="ASTRA einmalig mit Spotify verbinden")
    parser.add_argument("--config", help="Pfad zu einer anderen config.yaml")
    args = parser.parse_args(argv)

    if sys.platform == "win32":  # Umlaute & Rahmen in der Windows-Konsole
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except AttributeError:
            pass

    config = load_config(args.config)
    log_folder = setup_logging(config)
    if config.section("logging").get("konsole", True):
        capture_console()   # alles aus dem Konsolenfenster landet auch in der Logdatei
    mode_name = next((m for m in ("voice", "web", "tray", "models", "spotify_login") if getattr(args, m)), "konsole")
    log_start(mode_name)
    if mode_name in ("web", "tray", "voice"):
        # Steht im Log, damit man sieht, worauf ASTRA gerade hört (und aus welcher Datei)
        import logging as _logging

        voice = config.voice
        _logging.getLogger("astra").info(
            "Aktivierungswort: „%s“ (Verhörer: %s) – Einstellungen aus %s", voice.get("wake_word", "astra"),
            ", ".join(voice.get("wake_word_variants") or []) or "keine", args.config or DEFAULT_CONFIG_PATH)
    if mode_name in ("web", "tray", "voice", "konsole"):
        print(f"  Logdatei von heute: {current_log_file() or log_folder}")
    for note in enforce_local_only(config):
        print(f"  [nur lokal] {note}")
    if args.spotify_login:
        return spotify_login(config)
    provider = provider_of(config)
    check_credentials(provider)
    storage = open_storage(config)
    memory = Memory.from_config(config, storage)

    if args.models:
        if provider == "ollama":
            from .brain_local import LocalBrainError, list_local_models

            try:
                models = list_local_models(config)
            except LocalBrainError as exc:
                raise SystemExit(f"\n  {exc}\n  Läuft Ollama? Download: https://ollama.com/download\n") from exc
            print("\nInstallierte Ollama-Modelle (in config.yaml bei ollama.model eintragen):\n")
            for model_id, label in models:
                print(f"  {model_id:45s} {label}")
            print("\n  Neues Modell laden:  ollama pull qwen3:8b\n")
            return 0
        from .brain_gemini import list_models

        print("\nVerfügbare Gemini-Modelle (in config.yaml bei gemini.model eintragen):\n")
        for model_id, label in list_models():
            print(f"  {model_id:45s} {label}")
        print("\n  Tipp: 'gemini-flash-latest' zeigt immer auf das aktuelle Flash-Modell.\n")
        return 0

    # Ein Benachrichtigungs-Ausgang und ein Scheduler für den ganzen Prozess
    notifier = Notifier(storage, config, app_name=config.assistant.get("name", "ASTRA"))
    scheduler = Scheduler(storage, notifier,
                          heartbeat_minutes=config.section("scheduler").get("heartbeat_minutes", 5))
    # Hintergrund-Aufgaben (Recherche-Agent usw.), setzt Unterbrochenes nach einem Neustart fort
    tasks = create_task_manager(config, storage, notifier)

    if args.web or args.tray:
        from .interfaces.web import Hub, run_web
        from .research import ResearchManager

        hub = Hub()
        notifier.add_channel(hub.deliver)
        tasks.emit = hub.broadcast
        scheduler.start()
        tasks.start()
        # Ein gemeinsamer Recherche-Agent für alle offenen HUD-Fenster
        # (auch im lokalen Modus: das Dashboard zeigt dann z. B. Treffer aus ASTRA BRAIN)
        research = ResearchManager(config, emit=hub.broadcast)
        # Eine gemeinsame Orte-Suche (Karte im HUD) – „Nummer 3“ gilt in allen Fenstern
        from .places import PlacesManager

        places = PlacesManager(config, emit=hub.broadcast)
        places.restore()
        # 3D-Hologramme („Zeig mir das Sonnensystem“)
        from .hologram import HologramManager

        holograms = HologramManager(emit=hub.broadcast)

        # Eine gemeinsame ToDo-Liste: Änderungen erscheinen in allen Fenstern
        from .todo import TodoList

        todos = TodoList(storage, emit=hub.broadcast)

        def brain_factory() -> AstraBrain:
            registry = build_registry(config, memory, notify=notifier, research=research, scheduler=scheduler,
                                      tasks=tasks, places=places, holograms=holograms, todos=todos)
            return create_brain(config, registry, memory, channel="web", quick=True)

        if args.tray:
            from .desktop import run_desktop

            return run_desktop(config, lambda: run_web(config, brain_factory, hub, research, notifier,
                                                       tasks=tasks, background=True, places=places,
                                                       holograms=holograms, todos=todos), notifier)
        run_web(config, brain_factory, hub, research, notifier, tasks=tasks, places=places, holograms=holograms,
                todos=todos)
        return 0

    if args.voice:
        from .interfaces.cli import run_voice_chat
        from .voice.tts import Speaker

        speaker = Speaker(config)

        notifier.add_channel(console_channel(speaker.say))
        notifier.deliver_pending(lambda items: all(console_channel(speaker.say)(i["text"], "") for i in items))
        scheduler.start()
        tasks.start()
        registry = build_registry(config, memory, notify=notifier, scheduler=scheduler, tasks=tasks)
        brain = create_brain(config, registry, memory, channel="voice", quick=True)
        run_voice_chat(brain, config, speaker)
        return 0

    from .interfaces.cli import run_text_chat

    notifier.add_channel(console_channel())
    notifier.deliver_pending(lambda items: all(console_channel()(i["text"], "") for i in items))
    scheduler.start()
    tasks.start()
    registry = build_registry(config, memory, notify=notifier, scheduler=scheduler, tasks=tasks)
    brain = create_brain(config, registry, memory, channel="cli", quick=True)
    run_text_chat(brain, config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
