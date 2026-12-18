"""Einfache Modell-Anfragen ohne Werkzeuge – für Agenten im Hintergrund.

Gemini oder lokal (Ollama), je nach ``provider`` bzw. ``privacy.local_only``.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Protocol

from .config import Config
from .privacy import local_only

_THINK = re.compile(r"<think>.*?</think>", re.S)


class LLM(Protocol):
    def complete(self, prompt: str, system: str = "") -> str: ...


class OllamaLLM:
    def __init__(self, config: Config, model: str = "", transport: Callable[..., Any] | None = None) -> None:
        from .brain_local import _post_stream, ollama_url

        self.settings = config.section("ollama")
        self.url = ollama_url(config) + "/api/chat"
        self.model = model or str(self.settings.get("model", "qwen3:8b"))
        self.transport = transport or _post_stream

    def complete(self, prompt: str, system: str = "") -> str:
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        options = {"num_ctx": int(self.settings.get("num_ctx", 16384)), "temperature": 0.3}
        chunks = self.transport(self.url, {"model": self.model, "messages": messages, "stream": True,
                                           "think": False, "options": options},
                                float(self.settings.get("timeout", 300)))
        return _THINK.sub("", "".join((c.get("message") or {}).get("content", "") for c in chunks)).strip()


class GeminiLLM:
    def __init__(self, config: Config, model: str = "", client: Any | None = None) -> None:
        self.config = config
        self.model = model or str(config.section("gemini").get("model", "gemini-flash-latest"))
        self._client = client

    def complete(self, prompt: str, system: str = "") -> str:
        from google.genai import types

        from .brain_gemini import generate_with_fallback
        from .gemini_models import chain_for

        if self._client is None:
            from .brain_gemini import make_client

            self._client = make_client(self.config)
        kwargs: dict[str, Any] = {"contents": prompt}
        if system:
            kwargs["config"] = types.GenerateContentConfig(system_instruction=system)
        # Limit voll oder überlastet -> automatisch das nächste Reservemodell
        models = chain_for(self.config, self.model)
        return (generate_with_fallback(self._client, models, **kwargs).text or "").strip()


def llm_from_config(config: Config, model: str = "") -> LLM:
    provider = str(config.data.get("provider", "gemini")).lower()
    if provider == "ollama" or local_only(config):
        return OllamaLLM(config, model)
    return GeminiLLM(config, model)


def parse_json(text: str) -> Any:
    """JSON aus Modelltext holen (auch mit ```json-Zäunen oder Text drumherum)."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        for open_, close in (("[", "]"), ("{", "}")):
            start, end = text.find(open_), text.rfind(close)
            if start != -1 and end > start:
                try:
                    return json.loads(text[start:end + 1])
                except json.JSONDecodeError:
                    continue
        raise ValueError("Keine gültige JSON-Antwort vom Modell.") from None
