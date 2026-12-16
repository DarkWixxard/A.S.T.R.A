"""Lokales Gehirn: ein Sprachmodell auf dem eigenen Rechner über Ollama.

Damit verlassen Gespräche, Gedächtnis und gelesene Dateien den Rechner nicht.

    provider: "ollama"
    ollama:
      url: "http://127.0.0.1:11434"
      model: "qwen3:8b"

Benutzt wird Ollamas eigene Schnittstelle ``/api/chat`` (nicht die OpenAI-kompatible):
dort funktionieren Streaming und Werkzeug-Aufrufe zuverlässig zusammen, Denkschritte
kommen in einem eigenen Feld, und die Kontextlänge (``num_ctx``) lässt sich setzen.

Die Werkzeug-Schleife ist dieselbe wie beim Gemini-Gehirn: Rückfragen für heikle
Werkzeuge, Audit-Log, Abbruch, Kontext-Zusammenfassung und gespeicherter Verlauf.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import urllib.error
import urllib.request
from typing import Any, Iterator

from . import context as ctx
from .brain_common import (
    MAX_TOOL_ROUNDS,
    ConfirmCallback,
    StatusCallback,
    TextCallback,
    build_system_prompt,
)
from .config import Config
from .log import audit
from .memory import Memory
from .tools import ToolRegistry

log = logging.getLogger("astra.brain.local")

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3:8b"
CANCELLED_NOTE = " [abgebrochen]"
CANCELLED_RESULT = "Vom Benutzer abgebrochen – nicht ausgeführt."
_THINK = re.compile(r"<think>.*?</think>", re.S)


class LocalBrainError(RuntimeError):
    """Verständlicher Fehler des lokalen Gehirns (Ollama nicht erreichbar, Modell fehlt …)."""


# --------------------------------------------------------- Nachrichten-Helfer
class _Msg:
    """Dünne Hülle, damit astra/context.py mit Ollama-Nachrichten (dicts) arbeiten kann."""

    __slots__ = ("role", "parts", "raw")

    def __init__(self, raw: dict[str, Any]):
        self.raw = raw
        self.role = "user" if raw.get("role") in ("user", "tool") else "model"
        parts: list[Any] = []
        if raw.get("role") == "tool":
            parts.append(_Part(function_response=_Resp(raw.get("tool_name", ""), raw.get("content", ""))))
        elif raw.get("content"):
            parts.append(_Part(text=raw["content"]))
        for call in raw.get("tool_calls") or []:
            fn = call.get("function", {})
            parts.append(_Part(function_call=_Call(fn.get("name", ""), fn.get("arguments") or {})))
        self.parts = parts


class _Part:
    def __init__(self, text=None, function_call=None, function_response=None):
        self.text, self.function_call, self.function_response, self.thought = text, function_call, function_response, None


class _Call:
    def __init__(self, name, args):
        self.name, self.args = name, args


class _Resp:
    def __init__(self, name, response):
        self.name, self.response = name, response


def _wrap(messages: list[dict]) -> list[_Msg]:
    return [_Msg(m) for m in messages]


# -------------------------------------------------------------- Ollama-Zugriff
def ollama_url(config: Config) -> str:
    return str(config.section("ollama").get("url") or DEFAULT_URL).rstrip("/")


def _post_stream(url: str, payload: dict, timeout: float) -> Iterator[dict]:
    """POST an Ollama, liefert die NDJSON-Zeilen der Antwort als dicts."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(body).get("error", body)
        except json.JSONDecodeError:
            detail = body
        if exc.code == 404 and "not found" in str(detail).lower():
            raise LocalBrainError(f"Das Modell ist in Ollama nicht installiert ({detail}). "
                                  f"Installieren mit:  ollama pull {payload.get('model')}") from exc
        if "does not support tools" in str(detail).lower():
            raise LocalBrainError(f"Das Modell '{payload.get('model')}' kann keine Werkzeuge benutzen. "
                                  "Nimm ein Modell mit Tool-Unterstützung, z. B. qwen3, llama3.1 oder mistral-nemo.") from exc
        raise LocalBrainError(f"Ollama meldet Fehler {exc.code}: {detail}") from exc
    except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
        raise LocalBrainError(
            f"Ollama ist unter {url.rsplit('/api', 1)[0]} nicht erreichbar. Läuft Ollama? "
            "(Download: ollama.com – danach einmal:  ollama pull " + str(payload.get("model")) + ")") from exc
    with resp:
        for line in resp:
            line = line.strip()
            if not line:
                continue
            chunk = json.loads(line)
            if chunk.get("error"):
                raise LocalBrainError(f"Ollama: {chunk['error']}")
            yield chunk


def list_local_models(config: Config) -> list[tuple[str, str]]:
    req = urllib.request.Request(ollama_url(config) + "/api/tags")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, OSError) as exc:
        raise LocalBrainError(f"Ollama nicht erreichbar: {exc}") from exc
    out = []
    for m in data.get("models", []):
        size = m.get("size", 0) / 1e9
        details = m.get("details", {})
        out.append((m.get("name", ""), f"{details.get('parameter_size', '')} · {size:.1f} GB"))
    return out


class LocalBrain:
    provider_name = "Lokal"

    def __init__(
        self,
        config: Config,
        registry: ToolRegistry,
        memory: Memory,
        channel: str | None = None,
        transport: Any | None = None,
    ) -> None:
        """transport(url, payload, timeout) -> Iterator[dict]: austauschbar für Tests."""
        self.config = config
        self.registry = registry
        self.memory = memory
        self.transport = transport or _post_stream
        self.messages: list[dict[str, Any]] = []
        self.summary = ""
        self.channel = channel
        self.storage = getattr(memory, "storage", None) if channel else None
        self.session_id: int | None = None
        self.system_prompt = build_system_prompt(config, memory)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        if self.settings.get("web_search", True) and registry.get("web_search") is None:
            from .tools.local_search import register_local_search

            register_local_search(registry, config)
        self._resume()

    # ------------------------------------------------------------- Einstellungen
    @property
    def settings(self) -> dict[str, Any]:
        return self.config.section("ollama")

    @property
    def model(self) -> str:
        return self.settings.get("model") or DEFAULT_MODEL

    @property
    def context_settings(self) -> dict[str, Any]:
        return self.config.section("context")

    def _options(self) -> dict[str, Any]:
        opts: dict[str, Any] = {}
        if self.settings.get("num_ctx"):
            opts["num_ctx"] = int(self.settings["num_ctx"])
        if self.settings.get("temperature") is not None:
            opts["temperature"] = float(self.settings["temperature"])
        return opts

    def _tools(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {"name": d["name"], "description": d["description"],
                                                  "parameters": d["input_schema"]}}
                for d in self.registry.definitions()]

    def _system(self) -> dict[str, str]:
        return {"role": "system", "content": self.system_prompt + ctx.summary_section(self.summary)}

    # ------------------------------------------------------------------ Öffentlich
    def reset(self) -> None:
        with self._lock:
            self._extract_facts(self.messages)
            self.messages = []
            self.registry.clear_taint()
            self.summary = ""
            self.session_id = None
            self.system_prompt = build_system_prompt(self.config, self.memory)

    def history(self) -> list[dict[str, str]]:
        with self._lock:
            return ctx.visible_history(_wrap(self.messages))

    def note_exchange(self, user_text: str, reply: str) -> None:
        """Ohne Modell beantwortete Frage (z. B. Brain-Ansicht) ins Gespräch übernehmen."""
        if not reply:
            return
        with self._lock:
            self.messages.append({"role": "user", "content": user_text})
            self.messages.append({"role": "assistant", "content": reply})
            self.registry.tainted = True
            self._persist()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def ask(
        self,
        text: str,
        on_text: TextCallback | None = None,
        on_status: StatusCallback | None = None,
        confirm: ConfirmCallback | None = None,
    ) -> str:
        on_text = on_text or (lambda _t: None)
        on_status = on_status or (lambda _s: None)
        confirm = confirm or (lambda _n, _d: False)

        with self._lock:
            self._cancel.clear()
            # Gedächtnis passend zur Frage (bei vielen Fakten nur ein Auszug)
            self.system_prompt = build_system_prompt(self.config, self.memory, query=text)
            checkpoint = len(self.messages)
            self.messages.append({"role": "user", "content": text})
            answer: list[str] = []
            try:
                for _round in range(MAX_TOOL_ROUNDS):
                    on_status("denkt nach")
                    content, calls, finish = self._stream_turn(on_text, on_status, answer)
                    if self.cancelled:
                        self._finish_cancelled(content, calls)
                        on_text(CANCELLED_NOTE)
                        break
                    msg: dict[str, Any] = {"role": "assistant", "content": content}
                    if calls:
                        msg["tool_calls"] = calls
                    if not content and not calls:
                        if not answer:
                            on_text("(keine Antwort erhalten)")
                        break
                    self.messages.append(msg)
                    if calls:
                        self.messages.extend(self._run_tools(calls, on_status, confirm))
                        if self.cancelled:
                            self.messages.append({"role": "assistant", "content": "[abgebrochen]"})
                            on_text(CANCELLED_NOTE)
                            break
                        continue
                    if finish == "length":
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
            return "".join(answer).strip()

    # ------------------------------------------------------------------ Intern
    def _stream_turn(self, on_text: TextCallback, on_status: StatusCallback,
                     answer: list[str]) -> tuple[str, list[dict], str]:
        payload = {
            "model": self.model,
            "messages": [self._system(), *self.messages],
            "tools": self._tools(),
            "stream": True,
            "think": bool(self.settings.get("think", False)),
        }
        options = self._options()
        if options:
            payload["options"] = options
        if self.settings.get("keep_alive"):
            payload["keep_alive"] = self.settings["keep_alive"]

        text_parts: list[str] = []
        calls: list[dict] = []
        finish = ""
        in_think = False
        stream = self.transport(ollama_url(self.config) + "/api/chat", payload,
                                float(self.settings.get("timeout", 300)))
        for chunk in stream:
            if self.cancelled:
                close = getattr(stream, "close", None)
                if callable(close):
                    close()
                break
            message = chunk.get("message") or {}
            piece = message.get("content") or ""
            # Manche Modelle schreiben Denkschritte als <think>…</think> in den Text
            if "<think>" in piece:
                in_think = True
                piece = piece.split("<think>", 1)[0]
            if in_think:
                if "</think>" in (message.get("content") or ""):
                    in_think = False
                    piece = message["content"].split("</think>", 1)[1].lstrip()
                else:
                    piece = ""
            if piece:
                if not text_parts:
                    on_status("antwortet")
                    piece = piece.lstrip()
                if piece:
                    text_parts.append(piece)
                    answer.append(piece)
                    on_text(piece)
            for call in message.get("tool_calls") or []:
                fn = call.get("function") or {}
                args = fn.get("arguments") or {}
                if isinstance(args, str):  # manche Modelle liefern JSON-Text
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                calls.append({"function": {"name": fn.get("name", ""), "arguments": args}})
                tool = self.registry.get(fn.get("name", ""))
                on_status(tool.status if tool and tool.status else "nutzt Werkzeug")
            if chunk.get("done"):
                finish = chunk.get("done_reason", "")
                break
        return _THINK.sub("", "".join(text_parts)).strip(), calls, finish

    def _run_tools(self, calls: list[dict], on_status: StatusCallback, confirm: ConfirmCallback) -> list[dict]:
        results = []
        for call in calls:
            name = call["function"]["name"]
            data = self.registry.coerce(name, dict(call["function"].get("arguments") or {}))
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
            results.append({"role": "tool", "tool_name": name,
                            "content": ("FEHLER: " + output) if is_error else output})
        return results

    def _finish_cancelled(self, content: str, calls: list[dict]) -> None:
        if content or calls:
            msg: dict[str, Any] = {"role": "assistant", "content": content}
            if calls:
                msg["tool_calls"] = calls
            self.messages.append(msg)
            for call in calls:
                self.messages.append({"role": "tool", "tool_name": call["function"]["name"],
                                      "content": "FEHLER: " + CANCELLED_RESULT})
        if self.messages and self.messages[-1]["role"] in ("user", "tool"):
            self.messages.append({"role": "assistant", "content": "[abgebrochen]"})

    def _complete(self, prompt: str) -> str:
        """Einfache Anfrage ohne Werkzeuge (Zusammenfassungen, Fakten-Übernahme)."""
        chunks = self.transport(ollama_url(self.config) + "/api/chat", {
            "model": self.context_settings.get("summary_model") or self.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": True, "think": False, **({"options": self._options()} if self._options() else {}),
        }, float(self.settings.get("timeout", 300)))
        return _THINK.sub("", "".join((c.get("message") or {}).get("content", "") for c in chunks)).strip()

    def _extract_facts(self, messages: list[dict]) -> None:
        if messages and self.config.section("memory").get("auto_extract", True):
            from .memory_extract import extract_in_background

            extract_in_background(self._complete, self.memory, ctx.transcript(_wrap(list(messages))))

    # ------------------------------------------------------ Kontext & Speichern
    def _maybe_compact(self, on_status: StatusCallback) -> None:
        settings = self.context_settings
        limit = int(settings.get("max_chars", 60_000))
        wrapped = _wrap(self.messages)
        size = ctx.estimate_chars(wrapped)
        if limit <= 0 or size <= limit:
            return
        cut = ctx.find_cut(wrapped, max(1, int(settings.get("keep_turns", 4))))
        if cut <= 0:
            return
        on_status("fasst Gespräch zusammen")
        try:
            summary = self._complete(ctx.summary_prompt(self.summary, wrapped[:cut]))
            if not summary:
                raise ValueError("leere Zusammenfassung")
        except Exception as exc:
            log.warning("Zusammenfassung fehlgeschlagen: %s", exc)
            if size <= 2 * limit:
                return
            summary = (self.summary + "\n(Ältere Runden wurden ohne Zusammenfassung entfernt.)").strip()
        self.summary = summary
        self._extract_facts(self.messages[:cut])
        del self.messages[:cut]

    def _resume(self) -> None:
        if self.storage is None:
            return
        hours = float(self.context_settings.get("resume_hours", 12))
        if hours <= 0:
            return
        session = self.storage.latest_session(self.channel, max_age_hours=hours)
        if session is None:
            return
        messages = self.storage.load_messages(session["id"])
        # Verlauf eines anderen Anbieters (Gemini-Format) nicht übernehmen
        if any("parts" in m for m in messages):
            return
        while messages and messages[0].get("role") != "user":
            messages.pop(0)
        self.session_id, self.messages, self.summary = session["id"], messages, session.get("summary", "")

    def _persist(self) -> None:
        if self.storage is None:
            return
        try:
            if self.session_id is None:
                self.session_id = self.storage.new_session(self.channel or "cli")
            self.storage.save_messages(self.session_id, self.messages, self.summary)
        except Exception:
            log.exception("Gespräch konnte nicht gespeichert werden")


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, LocalBrainError):
        return str(exc)
    return f"Unerwarteter Fehler im lokalen Gehirn: {exc}"
