"""Terminal-Oberfläche: Text-Chat und Sprachmodus."""

from __future__ import annotations

import re
import time

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm

from ..brain import AstraBrain, friendly_error
from ..config import Config

console = Console()

BANNER = r"""
     █████╗ ███████╗████████╗██████╗  █████╗
    ██╔══██╗██╔════╝╚══██╔══╝██╔══██╗██╔══██╗
    ███████║███████╗   ██║   ██████╔╝███████║
    ██╔══██║╚════██║   ██║   ██╔══██╗██╔══██║
    ██║  ██║███████║   ██║   ██║  ██║██║  ██║
    ╚═╝  ╚═╝╚══════╝   ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝
  Advanced System for Tactical Reasoning & Assistance
"""

HELP = (
    "[bold]Befehle:[/bold]  /neu – neues Gespräch   /gedaechtnis – gespeicherte Fakten   "
    "/hilfe – diese Hilfe   /ende – beenden"
)


def show_banner() -> None:
    console.print(f"[bold cyan]{BANNER}[/bold cyan]")


def confirm_in_terminal(name: str, data: dict) -> bool:
    details = "\n".join(f"[bold]{k}[/bold]: {v}" for k, v in data.items())
    console.print(Panel(details, title=f"⚠ ASTRA möchte '{name}' ausführen", border_style="yellow"))
    return Confirm.ask("Erlauben?", default=False)


def _handle_command(cmd: str, brain: AstraBrain) -> bool:
    """Verarbeitet /befehle. Gibt False zurück, wenn beendet werden soll."""
    cmd = cmd.lower().strip()
    if cmd in ("/ende", "/exit", "/quit"):
        return False
    if cmd in ("/neu", "/reset"):
        brain.reset()
        console.print("[dim]Neues Gespräch gestartet.[/dim]")
    elif cmd in ("/gedaechtnis", "/memory"):
        console.print(Panel(brain.memory.as_prompt(), title="Langzeitgedächtnis"))
    else:
        console.print(HELP)
    return True


def run_text_chat(brain: AstraBrain, config: Config) -> None:
    name = config.assistant.get("name", "ASTRA")
    show_banner()
    console.print(HELP + "\n")
    while True:
        try:
            user = console.input("[bold green]Du ›[/bold green] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print()
            break
        if not user:
            continue
        if user.startswith("/"):
            if not _handle_command(user, brain):
                break
            continue

        console.print(f"[bold cyan]{name} ›[/bold cyan] ", end="")
        try:
            brain.ask(
                user,
                on_text=lambda t: console.print(t, end="", markup=False, highlight=False),
                confirm=confirm_in_terminal,
            )
        except KeyboardInterrupt:
            console.print("\n[dim](abgebrochen)[/dim]")
        except Exception as exc:
            console.print(f"\n[red]{friendly_error(exc)}[/red]")
        console.print("\n")
    console.print(f"[cyan]{name}: Bis bald.[/cyan]")


# ------------------------------------------------------------------ Sprachmodus
def _strip_wake_word(text: str, wake_word: str) -> str | None:
    """Gibt den Befehl ohne Aktivierungswort zurück, oder None wenn es fehlt."""
    variants = {wake_word, wake_word + "h", "aster", "astro", "estra"}
    pattern = r"\b(" + "|".join(re.escape(v) for v in variants) + r")\b[,.!?]?"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return None
    rest = (text[: match.start()] + text[match.end():]).strip(" ,.!?")
    return rest


def run_voice_chat(brain: AstraBrain, config: Config, speaker=None) -> None:
    from ..voice.stt import Listener
    from ..voice.tts import Speaker

    name = config.assistant.get("name", "ASTRA")
    wake_word = config.voice.get("wake_word", "astra").lower()
    follow_up = float(config.voice.get("follow_up_seconds", 8))

    show_banner()
    speaker = speaker or Speaker(config)
    listener = Listener(config)
    console.print("[dim]Kalibriere Mikrofon … bitte kurz still sein.[/dim]")
    listener.calibrate()

    def voice_confirm(tool: str, data: dict) -> bool:
        speaker.say("Dafür brauche ich deine Bestätigung. Ja oder nein?")
        console.print(Panel(str(data), title=f"⚠ {tool}", border_style="yellow"))
        answer = (listener.listen(timeout=8, phrase_limit=4) or "").lower()
        console.print(f"[dim]Antwort: {answer or '(nichts)'}[/dim]")
        return any(w in answer for w in ("ja", "okay", "ok", "mach", "bestätig", "yes"))

    greeting = "Systeme online. Wie kann ich helfen?"
    console.print(f"[bold cyan]{name} ›[/bold cyan] {greeting}")
    speaker.say(greeting)
    console.print(f"[dim]Sag „{wake_word.capitalize()}, …“ um mich zu aktivieren. Strg+C beendet.[/dim]\n")

    awake_until = 0.0
    try:
        while True:
            awake = time.time() < awake_until
            console.print("[dim]🎙 hört zu …[/dim]" if awake else "[dim]… wartet auf Aktivierungswort[/dim]")
            heard = listener.listen(timeout=None if not awake else follow_up)
            if not heard:
                continue

            command = heard if awake else _strip_wake_word(heard, wake_word)
            if command is None:
                continue
            console.print(f"[bold green]Du ›[/bold green] {heard}")

            if not command:
                speaker.say("Ja?")
                awake_until = time.time() + follow_up
                continue
            if command.lower().strip(" .!") in ("stopp", "stop", "danke das wars", "ende", "beenden"):
                speaker.say("Alles klar.")
                awake_until = 0
                continue

            console.print(f"[bold cyan]{name} ›[/bold cyan] ", end="")
            try:
                reply = brain.ask(
                    command,
                    on_text=lambda t: console.print(t, end="", markup=False, highlight=False),
                    confirm=voice_confirm,
                )
            except Exception as exc:
                reply = friendly_error(exc)
                console.print(f"[red]{reply}[/red]", end="")
            console.print("\n")
            speaker.say(reply)
            awake_until = time.time() + follow_up
    except KeyboardInterrupt:
        speaker.say("Bis bald.")
