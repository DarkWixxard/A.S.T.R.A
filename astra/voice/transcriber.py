"""Lokale Spracherkennung mit Whisper (faster-whisper) – für das HUD und den Sprachmodus.

Das Modell wird beim ersten Gebrauch geladen und danach wiederverwendet. faster-whisper
liest WebM/Opus, WAV, MP3 … direkt (über PyAV), der Browser kann also einfach seine
MediaRecorder-Aufnahme schicken.
"""

from __future__ import annotations

import io
import logging
import threading
from typing import Any

from ..config import Config

log = logging.getLogger("astra.stt")

MAX_AUDIO_BYTES = 10_000_000


class TranscriberUnavailable(RuntimeError):
    pass


class Transcriber:
    def __init__(self, config: Config, model: Any | None = None) -> None:
        voice = config.voice
        self.model_name = voice.get("whisper_model", "small")
        self.language = str(config.assistant.get("language", "de"))[:2]
        self._model = model
        self._lock = threading.Lock()

    def _load(self) -> Any:
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise TranscriberUnavailable(
                    "Für die lokale Spracherkennung fehlt faster-whisper:  pip install faster-whisper") from exc
            log.info("Lade Whisper-Modell '%s' …", self.model_name)
            self._model = WhisperModel(self.model_name, device="auto", compute_type="int8")
        return self._model

    def transcribe(self, audio: bytes) -> str:
        if not audio:
            return ""
        if len(audio) > MAX_AUDIO_BYTES:
            raise ValueError("Aufnahme zu lang.")
        with self._lock:  # ein Modell, eine Erkennung zur Zeit
            model = self._load()
            segments, _info = model.transcribe(io.BytesIO(audio), language=self.language, vad_filter=True)
            return " ".join(s.text.strip() for s in segments).strip()
