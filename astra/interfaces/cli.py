"""Terminal-Oberfläche: Text-Chat und Sprachmodus."""

from __future__ import annotations

import re
import time

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm

from ..brain import AstraBrain, friendly_error
from ..config import Config
from ..wake import strip_wake_word, wake_pattern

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
    if getattr(brain, "history", None) and brain.history():
        console.print("[dim]Letztes Gespräch wird fortgesetzt – /neu startet ein neues.[/dim]\n")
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
def _strip_wake_word(text: str, wake_word: str, variants: list[str] | None = None) -> str | None:
    """Gibt den Befehl ohne Aktivierungswort zurück, oder None wenn es fehlt."""
    return strip_wake_word(text, wake_pattern(wake_word, variants))


YES_WORDS = {"ja", "jawohl", "jo", "jep", "yes", "ok", "okay", "klar", "genau", "gerne",
             "mach", "machs", "bestätigt", "bestätige", "erlaubt", "los"}
NO_WORDS = {"nein", "nee", "nö", "ne", "nicht", "no", "nope", "stopp", "stop", "abbrechen",
            "abbruch", "lass", "lieber", "keinesfalls", "niemals", "warte"}


def parse_yes_no(answer: str) -> bool:
    """Sprach-Bestätigung: nur ganze Wörter zählen, ein Nein hat immer Vorrang.

    "mach das nicht" -> False, "ja bitte" -> True, "jahr" -> False."""
    words = set(re.findall(r"[a-zäöüß]+", (answer or "").lower()))
    if words & NO_WORDS:
        return False
    return bool(words & YES_WORDS)


def run_voice_chat(brain: AstraBrain, config: Config, speaker=None) -> None:
    from ..voice.stt import Listener
    from ..voice.tts import Speaker

    name = config.assistant.get("name", "ASTRA")
    wake_word = config.voice.get("wake_word", "hey astra").lower()
    wake_variants = config.voice.get("wake_word_variants")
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
        return parse_yes_no(answer)

    greeting = "Systeme online. Wie kann ich helfen?"
    console.print(f"[bold cyan]{name} ›[/bold cyan] {greeting}")
    speaker.say(greeting)
    console.print(f"[dim]Sag „{wake_word.title()}, …“ um mich zu aktivieren. Strg+C beendet.[/dim]\n")

    def say_translation(outcome) -> None:
        if outcome.kind != "translation":
            console.print(outcome.text + "\n")
            speaker.say(outcome.text)
            return
        console.print(f"[dim]{outcome.language.name}:[/dim] ", end="")
        console.print(outcome.text + "\n", markup=False, highlight=False)
        if not speaker.say(outcome.text, lang=outcome.language.code):
            speaker.say(f"Für {outcome.language.name} fehlt mir eine Stimme. Die Übersetzung steht auf dem Bildschirm.")

    translator = getattr(brain, "translator", None)
    awake_until = 0.0
    try:
        while True:
            # Läuft der Dolmetscher, braucht kein Satz das Aktivierungswort
            interpreting = translator is not None and translator.active
            awake = interpreting or time.time() < awake_until
            console.print("[dim]🎙 hört zu …[/dim]" if awake else "[dim]… wartet auf Aktivierungswort[/dim]")
            heard = listener.listen(timeout=None if not awake else follow_up)
            if not heard:
                continue

            command = heard if awake else _strip_wake_word(heard, wake_word, wake_variants)
            if command is None:
                continue
            # Konsolenausgaben landen in der Logdatei – WhatsApp-Texte sollen dort nicht stehen
            is_private = getattr(brain, "is_private", None)
            shown = "(WhatsApp)" if is_private and is_private(command) else heard
            console.print(f"[bold green]Du ›[/bold green] {shown}")

            if not command:
                speaker.say("Ja?")
                awake_until = time.time() + follow_up
                continue
            if not interpreting and command.lower().strip(" .!") in ("stopp", "stop", "danke das wars", "ende", "beenden"):
                speaker.say("Alles klar.")
                awake_until = 0
                continue

            console.print(f"[bold cyan]{name} ›[/bold cyan] ", end="")
            try:
                outcome = brain.translate(command) if translator is not None else None
                if outcome is not None:
                    say_translation(outcome)
                    awake_until = time.time() + follow_up
                    continue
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
