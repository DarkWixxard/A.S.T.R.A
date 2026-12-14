"""Gemini-Gehirn von ASTRA: Gesprächsführung mit Google Gemini inklusive Werkzeugen.

Ablauf pro Benutzeranfrage:
  1. Nachricht an Gemini schicken (gestreamt, damit Text sofort erscheint).
  2. Möchte Gemini ein Werkzeug benutzen (function_call), führen wir es lokal aus –
     bei heiklen Werkzeugen erst nach Rückfrage – und schicken das Ergebnis zurück.
  3. Wiederholen, bis Gemini fertig ist.

API-Schlüssel: Umgebungsvariable GEMINI_API_KEY (z. B. in der Datei .env).
"""

from __future__ import annotations

import threading
import time
from typing import Any

from google import genai
from google.genai import errors, types

from .brain_common import (
    MAX_TOOL_ROUNDS,
    REFUSAL_REPLY,
    ConfirmCallback,
    StatusCallback,
    TextCallback,
    build_system_prompt,
)
from .config import Config
from .gemini_models import mark_exhausted, model_chain
from .memory import Memory
from .tools import ToolRegistry

# Antworten mit diesen Endgründen wurden von Googles Filtern blockiert
BLOCKED_REASONS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION",
                   "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT", "MODEL_ARMOR"}

DEFAULT_MODEL = "gemini-flash-latest"


def _reason(value: Any) -> str:
    """Enum oder Text -> Name ('STOP', 'SAFETY', …)."""
    if value is None:
        return ""
    return getattr(value, "name", None) or str(value).split(".")[-1]


# ------------------------------------------------------------------ Limits (429)
def quota_info(exc: BaseException) -> dict[str, Any]:
    """Liest aus einem 429-Fehler, welches Limit greift und wann es weitergeht.

    Ergebnis: {"daily": bool, "model": str, "limit": str, "retry": float | None}
    """
    info: dict[str, Any] = {"daily": False, "model": "", "limit": "", "retry": None}
    details = getattr(exc, "details", None)
    err = details.get("error", details) if isinstance(details, dict) else {}
    for d in (err.get("details") or []) if isinstance(err, dict) else []:
        if not isinstance(d, dict):
            continue
        for v in d.get("violations") or []:
            qid = str(v.get("quotaId", "")) + str(v.get("quotaMetric", ""))
            if "PerDay" in qid or "per_day" in qid.lower():
                info["daily"] = True
            info["model"] = info["model"] or (v.get("quotaDimensions") or {}).get("model", "")
            info["limit"] = info["limit"] or str(v.get("quotaValue", ""))
        delay = d.get("retryDelay")
        if isinstance(delay, str) and delay.endswith("s"):
            try:
                info["retry"] = float(delay[:-1])
            except ValueError:
                pass
    return info


def is_rate_limit(exc: BaseException) -> bool:
    return isinstance(exc, errors.ClientError) and exc.code == 429


def wait_for_retry(exc: BaseException, attempt: int, max_wait: float = 60.0) -> bool:
    """Wartet nach einem 429-Fehler, wenn sich ein neuer Versuch lohnt.

    Tageslimits lohnen keinen neuen Versuch (False). Minutenlimits schon:
    gewartet wird so lange, wie Google vorgibt (höchstens max_wait Sekunden).
    """
    if not is_rate_limit(exc) or attempt >= 3:
        return False
    info = quota_info(exc)
    if info["daily"]:
        return False
    delay = info["retry"] if info["retry"] is not None else 10.0 * (attempt + 1)
    if delay > max_wait:
        return False
    time.sleep(delay + 1)
    return True


def should_switch_model(exc: BaseException) -> bool:
    """Lohnt sich bei diesem Fehler ein anderes Modell? (Limit voll oder Modell unbekannt)"""
    return isinstance(exc, errors.ClientError) and exc.code in (404, 429)


def generate_with_retry(client: Any, **kwargs: Any) -> Any:
    """client.models.generate_content mit automatischem Warten bei Minutenlimits."""
    attempt = 0
    while True:
        try:
            return client.models.generate_content(**kwargs)
        except errors.ClientError as exc:
            if not wait_for_retry(exc, attempt):
                raise
            attempt += 1


def generate_with_fallback(
    client: Any,
    models: list[str],
    on_switch: Any | None = None,
    **kwargs: Any,
) -> Any:
    """Wie generate_with_retry, probiert aber bei vollem Limit die Reservemodelle durch."""
    last: BaseException | None = None
    for i, model in enumerate(models):
        try:
            return generate_with_retry(client, model=model, **kwargs)
        except errors.ClientError as exc:
            if not should_switch_model(exc):
                raise
            mark_exhausted(model)
            last = exc
            if i + 1 < len(models) and on_switch:
                on_switch(models[i + 1])
    assert last is not None
    raise last


def strip_thought_signatures(messages: list[types.Content]) -> None:
    """Gedanken-Signaturen gelten nur für das Modell, das sie erzeugt hat.

    Beim Wechsel auf ein Reservemodell werden sie entfernt. Bei Werkzeugaufrufen
    verlangen neuere Modelle eine Signatur; dafür gibt es von Google einen
    dokumentierten Platzhalter, der die Prüfung überspringt.
    """
    for content in messages:
        for part in content.parts or []:
            if getattr(part, "thought_signature", None):
                part.thought_signature = (
                    b"skip_thought_signature_validator" if part.function_call else None
                )


class GeminiBrain:
    provider_name = "Gemini"

    def __init__(
        self,
        config: Config,
        registry: ToolRegistry,
        memory: Memory,
        client: Any | None = None,
    ) -> None:
        self.config = config
        self.registry = registry
        self.memory = memory
        self.client = client or genai.Client()  # liest GEMINI_API_KEY
        self.messages: list[types.Content] = []
        self.system_prompt = build_system_prompt(config, memory)
        self._lock = threading.Lock()
        if self.settings.get("web_search", True) and registry.get("web_search") is None:
            self._register_web_search()

    @property
    def settings(self) -> dict[str, Any]:
        return self.config.section("gemini")

    @property
    def models(self) -> list[str]:
        """Hauptmodell + noch nicht erschöpfte Reservemodelle (config: reserve_modelle)."""
        return model_chain(self.settings.get("model") or DEFAULT_MODEL,
                           self.settings.get("reserve_modelle") or [])

    @property
    def model(self) -> str:
        return self.models[0]

    # ------------------------------------------------------------------ Helfer
    def reset(self) -> None:
        """Startet ein neues Gespräch (Gedächtnis bleibt erhalten)."""
        with self._lock:
            self.messages = []
            self.system_prompt = build_system_prompt(self.config, self.memory)

    def _register_web_search(self) -> None:
        """Websuche als eigenes Werkzeug: eine separate Gemini-Anfrage mit
        Google-Suche. So funktioniert sie mit jedem Gemini-Modell."""

        @self.registry.tool(
            "web_search",
            "Sucht im Internet (Google) nach aktuellen Informationen: Nachrichten, Preise, "
            "Öffnungszeiten, Ereignisse, alles nach deinem Wissensstand.",
            properties={"query": {"type": "string", "description": "Suchanfrage"}},
            required=["query"],
            status="sucht im Web",
        )
        def web_search(query: str) -> dict:
            response = generate_with_fallback(
                self.client,
                self.models,
                contents=query,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                ),
            )
            sources = []
            for cand in response.candidates or []:
                meta = getattr(cand, "grounding_metadata", None)
                for chunk in (getattr(meta, "grounding_chunks", None) or []):
                    web = getattr(chunk, "web", None)
                    if web and web.uri:
                        sources.append({"titel": web.title, "url": web.uri})
            return {"ergebnis": response.text or "", "quellen": sources[:5]}

    def _config(self) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=self.system_prompt,
            tools=[types.Tool(function_declarations=self.registry.gemini_declarations())],
            # Werkzeuge führen WIR aus (wegen der Rückfragen) – nicht das SDK
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=int(self.settings.get("max_output_tokens", 8192)),
        )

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
            self.messages.append(types.Content(role="user", parts=[types.Part(text=text)]))
            answer_parts: list[str] = []

            try:
                for _round in range(MAX_TOOL_ROUNDS):
                    on_status("denkt nach")
                    attempt = 0
                    while True:
                        streamed_before = len(answer_parts)
                        model = self.model
                        try:
                            parts, finish, blocked = self._stream_turn(on_text, on_status, answer_parts)
                            break
                        except errors.ClientError as exc:
                            # Nur neu versuchen, solange noch kein Text dieser Runde
                            # ausgegeben wurde – sonst stünde er doppelt da.
                            if len(answer_parts) != streamed_before or not should_switch_model(exc):
                                raise
                            if is_rate_limit(exc):
                                on_status("wartet auf Gemini-Limit")
                                if wait_for_retry(exc, attempt):
                                    attempt += 1
                                    continue
                            # Limit voll (oder Modell unbekannt) -> Reservemodell
                            mark_exhausted(model)
                            if self.model == model:
                                raise
                            on_status(f"wechselt zu {self.model}")
                            strip_thought_signatures(self.messages)
                            attempt = 0
                    if blocked:
                        # Gespräch auf den Stand vor der Anfrage zurücksetzen
                        del self.messages[checkpoint:]
                        on_text(REFUSAL_REPLY)
                        return REFUSAL_REPLY

                    if not parts:
                        if not answer_parts:
                            on_text("(keine Antwort erhalten)")
                        break

                    # Antwort UNVERÄNDERT anhängen (enthält ggf. "thought signatures",
                    # die Gemini für Werkzeug-Runden zurückbekommen muss)
                    self.messages.append(types.Content(role="model", parts=parts))

                    calls = [p.function_call for p in parts if p.function_call]
                    if calls:
                        results = self._run_tools(calls, on_status, confirm)
                        self.messages.append(types.Content(role="user", parts=results))
                        continue

                    if finish == "MAX_TOKENS":
                        on_text("\n[Antwort wurde wegen Längenlimit abgeschnitten]")
                    break
                else:
                    on_text("\n[Zu viele Werkzeug-Runden – abgebrochen]")
            except BaseException:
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
    ) -> tuple[list[types.Part], str, bool]:
        parts: list[types.Part] = []
        streamed: list[str] = []
        finish = ""
        blocked = False
        stream = self.client.models.generate_content_stream(
            model=self.model, contents=self.messages, config=self._config(),
        )
        for chunk in stream:
            feedback = getattr(chunk, "prompt_feedback", None)
            if feedback is not None and getattr(feedback, "block_reason", None):
                blocked = True
            for cand in (chunk.candidates or [])[:1]:
                if cand.finish_reason:
                    finish = _reason(cand.finish_reason)
                content = cand.content
                for part in (content.parts if content and content.parts else []):
                    parts.append(part)
                    if part.text and not part.thought:
                        if not streamed:
                            on_status("antwortet")
                        streamed.append(part.text)
                        on_text(part.text)
                    elif part.function_call:
                        tool = self.registry.get(part.function_call.name)
                        on_status(tool.status if tool and tool.status else "nutzt Werkzeug")
        if finish in BLOCKED_REASONS:
            blocked = True
        if not blocked:
            answer_parts.extend(streamed)
        return parts, finish, blocked

    def _run_tools(
        self,
        calls: list[types.FunctionCall],
        on_status: StatusCallback,
        confirm: ConfirmCallback,
    ) -> list[types.Part]:
        results: list[types.Part] = []
        for call in calls:
            name = call.name or ""
            data = self.registry.coerce(name, dict(call.args or {}))
            tool = self.registry.get(name)

            error = self.registry.validate(name, data)
            if error:
                output, is_error = f"INVALID_INPUT: {error}", True
            elif tool and tool.confirm and not confirm(name, data):
                output, is_error = "Der Benutzer hat diese Aktion abgelehnt.", True
            else:
                on_status(tool.status if tool and tool.status else f"nutzt {name}")
                output, is_error = self.registry.execute(name, data)

            response = {"error": output} if is_error else {"result": output}
            kwargs: dict[str, Any] = {"name": name, "response": response}
            if call.id:
                kwargs["id"] = call.id
            results.append(types.Part.from_function_response(**kwargs))
        return results


def friendly_error(exc: BaseException) -> str:
    """Übersetzt Gemini-Fehler in verständliche Hinweise."""
    if isinstance(exc, errors.ClientError):
        text = str(exc).upper()
        if "API_KEY" in text or "API KEY" in text or exc.code == 401:
            return ("Der Gemini-API-Schlüssel fehlt oder ist ungültig. Trage GEMINI_API_KEY "
                    "in die Datei .env ein (Schlüssel gibt es unter aistudio.google.com/apikey).")
        if exc.code == 403:
            return "Dein Gemini-Schlüssel hat keine Berechtigung (z. B. in deiner Region nicht freigeschaltet)."
        if exc.code == 404:
            return "Gemini-Modell nicht gefunden – prüfe 'gemini.model' in config.yaml (python -m astra --models)."
        if exc.code == 429:
            info = quota_info(exc)
            modell = f" für {info['model']}" if info["model"] else ""
            grenze = f" ({info['limit']} Anfragen)" if info["limit"] else ""
            if info["daily"]:
                return (f"Gemini-Tageslimit{modell} aufgebraucht{grenze}. Es setzt sich um 9 Uhr "
                        "morgens (deutsche Zeit) zurück. Bis dahin hilft ein anderes Modell in "
                        "config.yaml (jedes Modell hat ein eigenes Limit) oder Abrechnung im "
                        "Google AI Studio aktivieren.")
            return (f"Gemini-Minutenlimit{modell} erreicht{grenze}. Kurz warten und erneut "
                    "versuchen. Bei Recherchen hilft research.parallel: 1 in config.yaml.")
        return f"Ungültige Anfrage an Gemini: {exc.message}"
    if isinstance(exc, errors.ServerError):
        return f"Gemini-Server meldet Fehler {exc.code}. Bitte später erneut versuchen."
    if type(exc).__name__ in ("ConnectError", "ConnectTimeout", "ReadTimeout", "RemoteProtocolError"):
        return "Keine Verbindung zu Gemini – bitte Internetverbindung prüfen."
    return f"Unerwarteter Fehler: {exc}"


def list_models(client: Any | None = None) -> list[tuple[str, str]]:
    """Alle Gemini-Modelle, die Text erzeugen können: (ID, Anzeigename)."""
    client = client or genai.Client()
    out = []
    for m in client.models.list():
        actions = m.supported_actions or []
        if "generateContent" in actions:
            out.append(((m.name or "").removeprefix("models/"), m.display_name or ""))
    return sorted(out)
