"""Gemini-Gehirn von ASTRA: Gesprächsführung mit Google Gemini inklusive Werkzeugen.

Ablauf pro Benutzeranfrage:
  1. Nachricht an Gemini schicken (gestreamt, damit Text sofort erscheint).
  2. Möchte Gemini ein Werkzeug benutzen (function_call), führen wir es lokal aus –
     bei heiklen Werkzeugen erst nach Rückfrage – und schicken das Ergebnis zurück.
  3. Wiederholen, bis Gemini fertig ist.

API-Schlüssel: Umgebungsvariable GEMINI_API_KEY (z. B. in der Datei .env).
"""

from __future__ import annotations

import logging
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
from . import context as ctx
from .config import Config
from .gemini_models import chain_for, mark_busy, mark_exhausted
from .log import audit
from .memory import Memory
from .tools import ToolRegistry

# Antworten mit diesen Endgründen wurden von Googles Filtern blockiert
BLOCKED_REASONS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION",
                   "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT", "MODEL_ARMOR"}

DEFAULT_MODEL = "gemini-flash-latest"

CANCELLED_NOTE = " [abgebrochen]"
CANCELLED_RESULT = "Vom Benutzer abgebrochen – nicht ausgeführt."

log = logging.getLogger("astra.brain")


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


OVERLOAD_CODES = (500, 502, 503, 504)


def is_deadline(exc: BaseException) -> bool:
    """Zeitlimit abgelaufen (504 DEADLINE_EXCEEDED). Das schickt Google, wenn eine Anfrage
    länger dauert als gemini.timeout_sekunden bzw. research.timeout_sekunden erlauben.
    Ein anderes Modell oder ein neuer Versuch bräuchte genauso lange – also nicht
    wechseln, nicht wiederholen und das Modell auch nicht als „überlastet“ sperren."""
    return isinstance(exc, errors.APIError) and (
        exc.code == 504 or "DEADLINE_EXCEEDED" in str(exc).upper())


NETWORK_TIMEOUTS = ("ReadTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException",
                    "RemoteProtocolError", "ReadError")


def is_network_timeout(exc: BaseException) -> bool:
    """Verbindung zu Gemini hängt (keine Daten bis zum Zeitlimit) oder ist abgerissen.
    Meist ein Hänger auf Googles Seite – ein neuer Versuch mit einem anderen Modell hilft oft."""
    return type(exc).__name__ in NETWORK_TIMEOUTS


def is_overloaded(exc: BaseException) -> bool:
    """Gemini-Server überlastet oder kurz gestört (503 UNAVAILABLE, 500, 502 …)."""
    return isinstance(exc, errors.ServerError) and exc.code in OVERLOAD_CODES and not is_deadline(exc)


def wait_for_retry(exc: BaseException, attempt: int, max_wait: float = 60.0) -> bool:
    """Wartet nach einem 429- oder 503-Fehler, wenn sich ein neuer Versuch lohnt.

    Tageslimits lohnen keinen neuen Versuch (False). Minutenlimits schon:
    gewartet wird so lange, wie Google vorgibt (höchstens max_wait Sekunden).
    Bei Überlastung (503) wird zweimal kurz gewartet (2 s, dann 5 s) – hilft das
    nicht, kommt das nächste Reservemodell dran.
    """
    if is_overloaded(exc):
        if attempt >= 2:
            return False
        time.sleep((2.0, 5.0)[attempt])
        return True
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
    """Lohnt sich bei diesem Fehler ein anderes Modell? (Limit voll, Modell unbekannt
    oder Modell gerade überlastet)"""
    return (isinstance(exc, errors.ClientError) and exc.code in (404, 429)) or is_overloaded(exc)


def mark_unusable(model: str, exc: BaseException) -> None:
    """Nur volle TAGESlimits und unbekannte Modelle bis morgen überspringen.

    Minutenlimits (z. B. bei Recherchen mit mehreren parallelen Anfragen) und Überlastung
    sperren das Modell nur kurz – früher wurde es dann fälschlich für den ganzen Tag
    gesperrt, und nach ein paar Recherchen war scheinbar jedes Reservemodell „leer“.
    """
    if is_overloaded(exc):
        reason = f"überlastet (Fehler {getattr(exc, 'code', '')})"
        mark_busy(model, 300, reason)
    elif isinstance(exc, errors.ClientError) and exc.code == 404:
        reason = "unbekannt – Name prüfen (python -m astra --models)"
        mark_exhausted(model, reason)
    elif is_rate_limit(exc):
        info = quota_info(exc)
        if info["daily"]:
            limit = f" ({info['limit']} Anfragen)" if info["limit"] else ""
            reason = f"Tageslimit aufgebraucht{limit}"
            mark_exhausted(model, reason)
        else:
            wait = max(10.0, min(120.0, info["retry"] or 60.0))
            reason = "Minutenlimit – gleich wieder frei"
            mark_busy(model, wait, reason)
    else:
        reason = "nicht nutzbar"
        mark_exhausted(model, reason)
    log.warning("Gemini-Modell %s wird vorerst übersprungen: %s", model, reason)


# Höchstens so lange auf ein Minutenlimit warten, wenn kein Reservemodell mehr frei ist.
# (Früher bis zu 3 × 60 s auf DASSELBE Modell – das machte Antworten minutenlang.)
MAX_LIMIT_WAIT = 30.0
MAX_LIMIT_TRIES = 2


def generate_with_retry(client: Any, wait: bool = True, **kwargs: Any) -> Any:
    """client.models.generate_content; wait=True wartet kurz bei Minutenlimit/Überlastung."""
    attempt = 0
    while True:
        try:
            return client.models.generate_content(**kwargs)
        except errors.APIError as exc:
            if not wait or attempt >= MAX_LIMIT_TRIES or not wait_for_retry(exc, attempt, MAX_LIMIT_WAIT):
                raise
            attempt += 1


def make_client(config: Any = None, seconds: float | None = None) -> Any:
    """genai.Client mit Zeitlimit: Kommt so lange nichts von Gemini, bricht ASTRA ab,
    statt endlos zu hängen (gemini.timeout_sekunden, Standard 180). `seconds` setzt
    ein eigenes Limit (z. B. für Recherchen, die deutlich länger brauchen dürfen)."""
    if seconds is None:
        seconds = 180.0
        if config is not None:
            try:
                seconds = float(config.section("gemini").get("timeout_sekunden", 180) or 180)
            except (TypeError, ValueError):
                pass
    return genai.Client(http_options=types.HttpOptions(timeout=int(max(30.0, seconds) * 1000)))


def _error_rank(exc: BaseException) -> int:
    """Welcher Fehler erklärt dem Benutzer am meisten? Ein Limit schlägt „Modell unbekannt“:
    Ist das letzte Reservemodell nur falsch benannt, soll die Meldung trotzdem vom Limit sprechen."""
    if is_rate_limit(exc):
        return 3 if quota_info(exc)["daily"] else 2
    if is_overloaded(exc):
        return 1
    return 0


def most_telling(current: BaseException, best: BaseException | None) -> BaseException:
    return current if best is None or _error_rank(current) > _error_rank(best) else best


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
            # Ist noch ein Reservemodell da, wird nicht gewartet, sondern gleich gewechselt
            return generate_with_retry(client, wait=i + 1 >= len(models), model=model, **kwargs)
        except errors.APIError as exc:
            if not should_switch_model(exc):
                raise
            mark_unusable(model, exc)
            last = most_telling(exc, last)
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
        channel: str | None = None,
    ) -> None:
        """channel: "web" | "cli" | "voice" – mit Kanal wird der Verlauf in der Datenbank
        gespeichert und nach einem Neustart fortgesetzt (siehe context.resume_hours)."""
        self.config = config
        self.registry = registry
        self.memory = memory
        self.client = client or make_client(config)  # liest GEMINI_API_KEY
        self.messages: list[types.Content] = []
        self.summary = ""
        self.channel = channel
        self.storage = getattr(memory, "storage", None) if channel else None
        self.session_id: int | None = None
        self.system_prompt = build_system_prompt(config, memory)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        if self.settings.get("web_search", True) and registry.get("web_search") is None:
            self._register_web_search()
        self._resume()
        threading.Thread(target=check_model_names, args=(self.client, self.config),
                         name="astra-modellcheck", daemon=True).start()

    @property
    def settings(self) -> dict[str, Any]:
        return self.config.section("gemini")

    @property
    def models(self) -> list[str]:
        """Hauptmodell + noch nicht erschöpfte Reservemodelle (config: reserve_modelle)."""
        return chain_for(self.config)

    @property
    def model(self) -> str:
        return self.models[0]

    # ------------------------------------------------------------------ Helfer
    @property
    def context_settings(self) -> dict[str, Any]:
        return self.config.section("context")

    def reset(self) -> None:
        """Startet ein neues Gespräch (Gedächtnis bleibt erhalten)."""
        with self._lock:
            self._extract_facts(self.messages)
            self.messages = []
            self.registry.clear_taint()
            self.summary = ""
            self.session_id = None
            self.system_prompt = build_system_prompt(self.config, self.memory)

    def history(self) -> list[dict[str, str]]:
        """Sichtbare Nachrichten des laufenden Gesprächs (für das HUD)."""
        with self._lock:
            return ctx.visible_history(self.messages)

    def note_exchange(self, user_text: str, reply: str) -> None:
        """Eine Frage samt Antwort, die ohne Modell beantwortet wurde (z. B. Brain-Ansicht),
        ins Gespräch übernehmen – damit Rückfragen wie „Erzähl mehr zum zweiten“ den
        Zusammenhang kennen. Brain-Inhalte gelten wie beim Werkzeug als fremde Inhalte."""
        if not reply:
            return
        with self._lock:
            self.messages.append(types.Content(role="user", parts=[types.Part(text=user_text)]))
            self.messages.append(types.Content(role="model", parts=[types.Part(text=reply)]))
            self.registry.tainted = True
            self._persist()

    def cancel(self) -> None:
        """Bricht die laufende Antwort ab (thread-sicher). Wirkt spätestens nach der
        laufenden Runde; ein Werkzeug, das schon läuft, wird noch zu Ende ausgeführt."""
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        event = getattr(self, "_cancel", None)
        return event is not None and event.is_set()

    # ------------------------------------------------------------ Speichern
    def _resume(self) -> None:
        """Setzt das letzte Gespräch dieses Kanals fort, wenn es jung genug ist."""
        if self.storage is None:
            return
        hours = float(self.context_settings.get("resume_hours", 12))
        if hours <= 0:
            return
        session = self.storage.latest_session(self.channel, max_age_hours=hours)
        if session is None:
            return
        stored = self.storage.load_messages(session["id"])
        if any("parts" not in m for m in stored):
            return  # Verlauf eines anderen Anbieters (z. B. lokal) – neu beginnen
        try:
            messages = [types.Content.model_validate(m) for m in stored]
        except Exception:
            log.exception("Gespeichertes Gespräch %s konnte nicht geladen werden", session["id"])
            return
        # Nur mit einer Benutzernachricht beginnen (sonst lehnt Gemini den Verlauf ab)
        while messages and not ctx.is_user_turn(messages[0]):
            messages.pop(0)
        self.session_id = session["id"]
        self.messages = messages
        self.summary = session.get("summary", "")
        log.info("Gespräch %s fortgesetzt (%d Nachrichten)", self.session_id, len(messages))

    def _persist(self) -> None:
        if self.storage is None:
            return
        try:
            if self.session_id is None:
                self.session_id = self.storage.new_session(self.channel or "cli")
            self.storage.save_messages(
                self.session_id,
                [c.model_dump(mode="json", exclude_none=True) for c in self.messages],
                self.summary,
            )
        except Exception:
            log.exception("Gespräch konnte nicht gespeichert werden")

    def _complete(self, prompt: str) -> str:
        """Einfache Anfrage ohne Werkzeuge (Zusammenfassungen, Fakten-Übernahme)."""
        response = generate_with_fallback(
            self.client, chain_for(self.config, self.context_settings.get("summary_model") or ""),
            contents=prompt)
        return response.text or ""

    def _extract_facts(self, messages: list[types.Content]) -> None:
        if messages and self.config.section("memory").get("auto_extract", True):
            from .memory_extract import extract_in_background

            extract_in_background(self._complete, self.memory, ctx.transcript(list(messages)))

    # ------------------------------------------------------ Kontextmanagement
    def _maybe_compact(self, on_status: StatusCallback) -> None:
        """Fasst die ältesten Runden zusammen, wenn der Verlauf zu lang wird."""
        settings = self.context_settings
        limit = int(settings.get("max_chars", 60_000))
        size = ctx.estimate_chars(self.messages)
        if limit <= 0 or size <= limit:
            return
        cut = ctx.find_cut(self.messages, max(1, int(settings.get("keep_turns", 4))))
        if cut <= 0:
            return
        old = self.messages[:cut]
        on_status("fasst Gespräch zusammen")
        try:
            response = generate_with_fallback(
                self.client,
                chain_for(self.config, settings.get("summary_model") or ""),
                contents=ctx.summary_prompt(self.summary, old),
            )
            summary = (response.text or "").strip()
            if not summary:
                raise ValueError("leere Zusammenfassung")
        except Exception as exc:
            log.warning("Zusammenfassung fehlgeschlagen: %s", exc)
            if size <= 2 * limit:
                return  # beim nächsten Mal erneut versuchen
            summary = (self.summary + "\n(Ältere Runden wurden ohne Zusammenfassung entfernt.)").strip()
        self.summary = summary
        self._extract_facts(old)
        del self.messages[:cut]
        log.info("Verlauf gekürzt: %d Nachrichten zusammengefasst, %d Zeichen -> %d",
                 len(old), size, ctx.estimate_chars(self.messages))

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
            system_instruction=self.system_prompt + ctx.summary_section(self.summary),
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
            self._cancel.clear()
            # Gedächtnis passend zur Frage (bei vielen Fakten nur ein Auszug)
            self.system_prompt = build_system_prompt(self.config, self.memory, query=text)
            checkpoint = len(self.messages)
            self.messages.append(types.Content(role="user", parts=[types.Part(text=text)]))
            answer_parts: list[str] = []
            started, requests, used_models = time.monotonic(), 0, []
            hangs = 0                                  # Netzwerk-Hänger in dieser Antwort

            try:
                for _round in range(MAX_TOOL_ROUNDS):
                    on_status("denkt nach")
                    attempt = 0
                    worst: BaseException | None = None
                    while True:
                        streamed_before = len(answer_parts)
                        model = self.model
                        requests += 1
                        if model not in used_models:
                            used_models.append(model)
                        try:
                            parts, finish, blocked = self._stream_turn(on_text, on_status, answer_parts)
                            break
                        except errors.APIError as exc:
                            # Nur neu versuchen, solange noch kein Text dieser Runde
                            # ausgegeben wurde – sonst stünde er doppelt da.
                            if len(answer_parts) != streamed_before or not should_switch_model(exc):
                                raise
                            # Ist ein Reservemodell frei, sofort wechseln (jedes Modell hat
                            # sein eigenes Limit). Nur ohne Reserve kurz warten.
                            no_reserve = len(self.models) <= 1
                            if no_reserve and (is_rate_limit(exc) or is_overloaded(exc)) \
                                    and attempt < MAX_LIMIT_TRIES:
                                on_status("Gemini überlastet – neuer Versuch" if is_overloaded(exc)
                                          else "wartet auf Gemini-Limit")
                                if wait_for_retry(exc, attempt, MAX_LIMIT_WAIT):
                                    attempt += 1
                                    continue
                            # Limit voll, Modell unbekannt oder weiter überlastet -> Reservemodell
                            mark_unusable(model, exc)
                            worst = most_telling(exc, worst)
                            if self.model == model:
                                raise worst from None
                            on_status(f"wechselt zu {self.model}")
                            strip_thought_signatures(self.messages)
                            attempt = 0
                        except Exception as exc:  # noqa: BLE001 – Netzwerk-Hänger, siehe unten
                            if not is_network_timeout(exc):
                                raise
                            # Gemini hat bis zum Zeitlimit nichts geschickt: einmal mit dem
                            # nächsten Modell neu fragen (das hängende kurz zurückstellen)
                            if len(answer_parts) != streamed_before or hangs >= 1 or len(self.models) <= 1:
                                raise
                            hangs += 1
                            log.warning("Gemini (%s) hat nicht geantwortet (%s) – neuer Versuch mit Reservemodell",
                                        model, type(exc).__name__)
                            mark_busy(model, 300, "hat zuletzt nicht geantwortet")
                            on_status(f"Gemini hängt – versucht {self.model}")
                            strip_thought_signatures(self.messages)
                            attempt = 0
                            continue

                    if self.cancelled:
                        self._finish_cancelled(parts)
                        on_text(CANCELLED_NOTE)
                        break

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
                        if self.cancelled:
                            self._finish_cancelled([])
                            on_text(CANCELLED_NOTE)
                            break
                        continue

                    if finish == "MAX_TOKENS":
                        on_text("\n[Antwort wurde wegen Längenlimit abgeschnitten]")
                    break
                else:
                    on_text("\n[Zu viele Werkzeug-Runden – abgebrochen]")
            except BaseException:
                del self.messages[checkpoint:]
                raise
            else:
                self._maybe_compact(on_status)
                self._persist()
            finally:
                on_status("bereit")
                took = time.monotonic() - started
                log.info("Antwort in %.1f s – %d Gemini-Anfrage(n), Modell: %s", took, requests, ", ".join(used_models))
                if took > 20:   # im Konsolenfenster sichtbar, damit man Ausreißer erkennt
                    print(f"[Gemini] Antwort dauerte {took:.0f} s – {requests} Anfrage(n), "
                          f"Modell: {', '.join(used_models)}", flush=True)

            return "".join(answer_parts).strip()

    def _finish_cancelled(self, parts: list[types.Part]) -> None:
        """Hält den Verlauf nach einem Abbruch gültig: bereits gestreamter Text bleibt
        stehen, angefangene Werkzeug-Aufrufe bekommen ein Ergebnis „abgebrochen“."""
        if parts:
            self.messages.append(types.Content(role="model", parts=parts))
            calls = [p.function_call for p in parts if p.function_call]
            if calls:
                self.messages.append(types.Content(role="user", parts=[
                    _function_response(c, {"error": CANCELLED_RESULT}) for c in calls]))
        # Das Modell soll beim nächsten Mal wieder auf eine eigene Antwort folgen
        if self.messages and self.messages[-1].role == "user":
            self.messages.append(types.Content(role="model", parts=[types.Part(text="[abgebrochen]")]))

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
            if self.cancelled:
                close = getattr(stream, "close", None)
                if callable(close):
                    close()
                break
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

            needs_confirm = self.registry.needs_confirm(name)
            confirmed: bool | None = None
            error = self.registry.validate(name, data)
            if self.cancelled:
                output, is_error = CANCELLED_RESULT, True
                audit(name, data, "abgebrochen", needs_confirm=needs_confirm)
            elif error:
                output, is_error = f"INVALID_INPUT: {error}", True
                audit(name, data, "ungueltig", detail=error)
            elif needs_confirm and not (confirmed := bool(confirm(name, self.registry.preview(name, data)))):
                output, is_error = "Der Benutzer hat diese Aktion abgelehnt.", True
                audit(name, data, "abgelehnt", confirmed=False, needs_confirm=True)
            else:
                on_status(tool.status if tool and tool.status else f"nutzt {name}")
                output, is_error = self.registry.execute(name, data)
                audit(name, data, "fehler" if is_error else "ok", confirmed=confirmed,
                      needs_confirm=needs_confirm, detail=output if is_error else "")

            response = {"error": output} if is_error else {"result": output}
            results.append(_function_response(call, response))
        return results


def _function_response(call: types.FunctionCall, response: dict[str, Any]) -> types.Part:
    kwargs: dict[str, Any] = {"name": call.name or "", "response": response}
    if call.id:
        kwargs["id"] = call.id
    return types.Part.from_function_response(**kwargs)


TIMEOUT_TEXT = ("Gemini hat zu lange nicht geantwortet – auch ein zweiter Versuch mit einem anderen "
                "Modell nicht. Das liegt meist an Google; frag bitte gleich noch einmal.")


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
            from .gemini_models import blocked_summary

            overview = blocked_summary()
            return ("Gemini-Modell nicht gefunden – prüfe 'gemini.model' und 'gemini.reserve_modelle' in "
                    "config.yaml (python -m astra --models)." + (f" Stand der Modelle: {overview}." if overview else ""))
        if exc.code == 429:
            from .gemini_models import blocked_summary

            info = quota_info(exc)
            overview = blocked_summary()
            detail = f" Stand der Modelle: {overview}." if overview else ""
            modell = f" für {info['model']}" if info["model"] else ""
            grenze = f" ({info['limit']} Anfragen)" if info["limit"] else ""
            if info["daily"]:
                return (f"Gemini-Tageslimit{modell} aufgebraucht{grenze} – auch die Reservemodelle "
                        "(gemini.reserve_modelle in config.yaml) sind für heute leer oder nicht "
                        "verfügbar. Die Limits setzen sich um 9 Uhr morgens (deutsche Zeit) zurück. "
                        "Mehr Modelle in die Reserveliste eintragen (python -m astra --models) oder "
                        "Abrechnung im Google AI Studio aktivieren." + detail)
            return (f"Gemini-Minutenlimit{modell} erreicht{grenze}. Kurz warten und erneut "
                    "versuchen. Bei Recherchen hilft research.parallel: 1 in config.yaml." + detail)
        return f"Ungültige Anfrage an Gemini: {exc.message}"
    if isinstance(exc, errors.ServerError):
        if exc.code == 504 or "DEADLINE_EXCEEDED" in str(exc).upper():
            return TIMEOUT_TEXT
        if exc.code == 503:
            return ("Gemini ist gerade überlastet (Fehler 503 bei Google) – auch die Reservemodelle. "
                    "Das liegt nicht an dir; meist geht es nach ein paar Minuten wieder.")
        return f"Gemini-Server meldet Fehler {exc.code}. Bitte später erneut versuchen."
    if type(exc).__name__ in ("ReadTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException") or \
            "DEADLINE_EXCEEDED" in str(exc).upper() or getattr(exc, "code", None) == 504:
        return TIMEOUT_TEXT
    if type(exc).__name__ in ("ConnectError", "ConnectTimeout", "RemoteProtocolError"):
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


_checked = False


def check_model_names(client: Any, config: Config) -> list[str]:
    """Einmal pro Start: Modellnamen aus config.yaml mit der Liste von Google abgleichen.

    Kostet keine Anfrage vom Limit. Unbekannte Namen (z. B. abgeschaltete Modelle) werden
    gleich übersprungen und im Log genannt, statt erst beim Wechsel aufzufallen."""
    global _checked
    if _checked:
        return []
    _checked = True
    from .gemini_models import configured_chain

    try:
        known = {name for name, _ in list_models(client)}
    except Exception as exc:  # offline o. Ä. – dann eben später beim ersten Versuch
        log.info("Modellliste nicht abrufbar: %s", exc)
        return []
    if not known:
        return []
    unknown = [m for m in configured_chain(config) if m not in known]
    for m in unknown:
        mark_exhausted(m, "unbekannt – Name prüfen (python -m astra --models)")
    if unknown:
        log.warning("Diese Gemini-Modelle gibt es für deinen Schlüssel nicht: %s", ", ".join(unknown))
    return unknown
