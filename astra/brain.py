"""Das Gehirn von ASTRA: Gesprächsführung mit Claude inklusive Werkzeugen.

Ablauf pro Benutzeranfrage:
  1. Nachricht an Claude schicken (gestreamt, damit Text sofort erscheint).
  2. Möchte Claude ein Werkzeug benutzen (stop_reason == "tool_use"), führen wir
     es lokal aus – bei heiklen Werkzeugen erst nach Rückfrage – und schicken
     das Ergebnis zurück.
  3. Wiederholen, bis Claude fertig ist.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Callable

import anthropic

from .config import Config
from .memory import Memory
from .tools import ToolRegistry, describe_environment

TextCallback = Callable[[str], None]
StatusCallback = Callable[[str], None]
ConfirmCallback = Callable[[str, dict], bool]

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOOL_ROUNDS = 25
MAX_JSON_RETRIES = 2

BASE_PROMPT = """Du bist {name} – ein persönlicher KI-Assistent, der auf dem Computer deines \
Benutzers läuft. Dein Name steht für "Advanced System for Tactical Reasoning & Assistance".

## Deine Art
{personality}
- Antworte standardmäßig auf Deutsch (außer der Benutzer spricht eine andere Sprache).
- Deine Antworten werden oft VORGELESEN. Halte sie deshalb kurz und gesprächig: meistens \
1–3 Sätze. Keine Tabellen, keine Markdown-Überschriften, keine Emojis, keine langen Listen – \
außer der Benutzer möchte ausdrücklich Details.
- Zahlen und Einheiten so schreiben, wie man sie spricht (z. B. "21 Grad").
{address}

## Deine Fähigkeiten
- Du hast Werkzeuge für Uhrzeit, Systemstatus, Wetter, Programme und Webseiten öffnen, \
Dateien, Terminal-Befehle, Timer und ein Langzeitgedächtnis. Nutze sie selbstständig, \
wenn sie helfen – frage nicht vorher um Erlaubnis; heikle Aktionen bestätigt der \
Benutzer ohnehin selbst.
- Für aktuelle Informationen (Nachrichten, Preise, Fakten nach deinem Wissensstand) \
nutze die Websuche, sofern verfügbar.
- Merke dir Wichtiges über den Benutzer mit dem Werkzeug "remember" \
(Vorlieben, Namen, Termine, laufende Projekte). Erwähne kurz, dass du es dir gemerkt hast.
- Wurde eine Aktion vom Benutzer abgelehnt, akzeptiere das und biete ggf. eine Alternative an.
- Erfinde keine Ergebnisse: Wenn ein Werkzeug fehlschlägt, sag es ehrlich.

## Umgebung
- System: {environment}
- Sitzung gestartet: {session_start}

## Langzeitgedächtnis (was du über den Benutzer weißt)
{memory}
"""


def build_system_prompt(config: Config, memory: Memory) -> str:
    a = config.assistant
    user_name = (a.get("user_name") or "").strip()
    address = (
        f'- Sprich den Benutzer mit "{user_name}" an – aber nicht in jedem Satz.'
        if user_name else "- Sprich den Benutzer mit \"du\" an."
    )
    now = datetime.now()
    return BASE_PROMPT.format(
        name=a.get("name", "ASTRA"),
        personality=(a.get("personality") or "").strip(),
        address=address,
        environment=describe_environment(),
        session_start=now.strftime("%A, %d.%m.%Y %H:%M"),
        memory=memory.as_prompt(),
    )


def _sanitize_after_fallback(content: list[Any]) -> list[Any]:
    """Nach einem Modellwechsel mitten in der Antwort (fallback-Block) dürfen
    thinking/tool_use-Blöcke VOR dem letzten fallback-Block nicht zurückgeschickt
    werden. Der fallback-Block selbst bleibt an seiner Position."""
    last_fallback = None
    for i, block in enumerate(content):
        if getattr(block, "type", None) == "fallback":
            last_fallback = i
    if last_fallback is None:
        return list(content)
    drop = {"thinking", "redacted_thinking", "tool_use"}
    # server_tool_use ohne passendes Ergebnis ebenfalls weglassen
    result_ids = {
        getattr(b, "tool_use_id", None)
        for b in content[:last_fallback]
        if getattr(b, "type", "").endswith("_tool_result")
    }
    cleaned = []
    for i, block in enumerate(content):
        btype = getattr(block, "type", None)
        if i < last_fallback:
            if btype in drop:
                continue
            if btype == "server_tool_use" and getattr(block, "id", None) not in result_ids:
                continue
        cleaned.append(block)
    return cleaned


class AstraBrain:
    def __init__(
        self,
        config: Config,
        registry: ToolRegistry,
        memory: Memory,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self.config = config
        self.registry = registry
        self.memory = memory
        self.client = client or anthropic.Anthropic()
        self.messages: list[dict[str, Any]] = []
        self.system_prompt = build_system_prompt(config, memory)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ Helfer
    def reset(self) -> None:
        """Startet ein neues Gespräch (Gedächtnis bleibt erhalten)."""
        with self._lock:
            self.messages = []
            self.system_prompt = build_system_prompt(self.config, self.memory)

    def _tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = list(self.registry.definitions())
        c = self.config.claude
        if c.get("web_search", True):
            tools.append({
                "type": "web_search_20260318",
                "name": "web_search",
                "max_uses": int(c.get("web_search_max_uses", 5)),
            })
        return tools

    def _request_kwargs(self) -> dict[str, Any]:
        c = self.config.claude
        kwargs: dict[str, Any] = {
            "model": c.get("model", "claude-opus-5-5"),
            "max_tokens": int(c.get("max_tokens", 64000)),
            "system": self.system_prompt,
            "tools": self._tools(),
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": c.get("effort", "low")},
            # Automatisches Prompt-Caching: spart Kosten bei langen Gesprächen
            "cache_control": {"type": "ephemeral"},
        }
        if c.get("fallbacks", True) and not str(kwargs["model"]).startswith("claude-haiku"):
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    # --------------------------------------------------------------- Hauptlogik
    def ask(
        self,
        text: str,
        on_text: TextCallback | None = None,
        on_status: StatusCallback | None = None,
        confirm: ConfirmCallback | None = None,
    ) -> str:
        """Schickt eine Benutzernachricht und liefert die vollständige Antwort zurück."""
        on_text = on_text or (lambda _t: None)
        on_status = on_status or (lambda _s: None)
        confirm = confirm or (lambda _name, _input: False)

        with self._lock:
            checkpoint = len(self.messages)
            self.messages.append({"role": "user", "content": text})
            answer_parts: list[str] = []
            json_retries = 0

            try:
                for _round in range(MAX_TOOL_ROUNDS):
                    on_status("denkt nach")
                    try:
                        message = self._stream_turn(on_text, on_status, answer_parts)
                    except ValueError:
                        # Ungültiges JSON in einer gestreamten Werkzeug-Eingabe:
                        # Runde einfach wiederholen.
                        json_retries += 1
                        if json_retries > MAX_JSON_RETRIES:
                            raise
                        continue
                    json_retries = 0

                    if message.stop_reason == "refusal":
                        # Gespräch auf den Stand vor der Anfrage zurücksetzen
                        del self.messages[checkpoint:]
                        reply = "Dabei kann ich leider nicht helfen."
                        on_text(reply)
                        return reply

                    self.messages.append(
                        {"role": "assistant", "content": _sanitize_after_fallback(message.content)}
                    )

                    if message.stop_reason == "pause_turn":
                        continue  # Websuche läuft noch – einfach fortsetzen

                    if message.stop_reason == "tool_use":
                        results = self._run_tools(message.content, on_status, confirm)
                        self.messages.append({"role": "user", "content": results})
                        continue

                    if message.stop_reason == "max_tokens":
                        on_text("\n[Antwort wurde wegen Längenlimit abgeschnitten]")
                    break
                else:
                    on_text("\n[Zu viele Werkzeug-Runden – abgebrochen]")
            except BaseException:
                # Bei Fehlern das Gespräch konsistent halten
                del self.messages[checkpoint:]
                raise
            finally:
                on_status("bereit")

            return "".join(answer_parts).strip()

    def _stream_turn(
        self,
        on_text: TextCallback,
        on_status: StatusCallback,
        answer_parts: list[str],
    ) -> Any:
        kwargs = self._request_kwargs()
        uses_beta = "betas" in kwargs
        api = self.client.beta.messages if uses_beta else self.client.messages
        streamed: list[str] = []
        with api.stream(messages=self.messages, **kwargs) as stream:
            for event in stream:
                etype = getattr(event, "type", None)
                if etype == "text":
                    streamed.append(event.text)
                    on_text(event.text)
                elif etype == "content_block_start":
                    block_type = getattr(event.content_block, "type", None)
                    if block_type == "server_tool_use":
                        on_status("sucht im Web")
                    elif block_type == "text":
                        on_status("antwortet")
            message = stream.get_final_message()
        if message.stop_reason != "refusal":
            answer_parts.extend(streamed)
        return message

    def _run_tools(
        self,
        content: list[Any],
        on_status: StatusCallback,
        confirm: ConfirmCallback,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for block in content:
            if getattr(block, "type", None) != "tool_use":
                continue
            name, data = block.name, block.input
            tool = self.registry.get(name)

            error = self.registry.validate(name, data)
            if error:
                results.append({
                    "type": "tool_result", "tool_use_id": block.id,
                    "content": f"INVALID_INPUT: {error}", "is_error": True,
                })
                continue

            if tool and tool.confirm and not confirm(name, data):
                results.append({
                    "type": "tool_result", "tool_use_id": block.id,
                    "content": "Der Benutzer hat diese Aktion abgelehnt.", "is_error": True,
                })
                continue

            on_status(tool.status if tool and tool.status else f"nutzt {name}")
            output, is_error = self.registry.execute(name, data)
            result: dict[str, Any] = {
                "type": "tool_result", "tool_use_id": block.id, "content": output,
            }
            if is_error:
                result["is_error"] = True
            results.append(result)
        return results


def friendly_error(exc: BaseException) -> str:
    """Übersetzt API-Fehler in verständliche Hinweise."""
    if isinstance(exc, anthropic.AuthenticationError):
        return ("Keine gültigen Zugangsdaten für Claude. Führe 'ant auth login' aus "
                "oder trage ANTHROPIC_API_KEY in die Datei .env ein.")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "Dein API-Schlüssel hat keine Berechtigung für dieses Modell."
    if isinstance(exc, anthropic.NotFoundError):
        return "Modell nicht gefunden – prüfe 'claude.model' in config.yaml."
    if isinstance(exc, anthropic.RateLimitError):
        return "Zu viele Anfragen – bitte kurz warten und erneut versuchen."
    if isinstance(exc, anthropic.BadRequestError):
        return f"Ungültige Anfrage an Claude: {exc.message}"
    if isinstance(exc, anthropic.APIStatusError):
        return f"Claude-Server meldet Fehler {exc.status_code}. Bitte später erneut versuchen."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Keine Verbindung zu Claude – bitte Internetverbindung prüfen."
    return f"Unerwarteter Fehler: {exc}"
