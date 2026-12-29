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


def _patch_pyav() -> None:
    """faster-whisper ruft av.open(..., metadata_errors="ignore") auf. PyAV 19 kennt diesen
    Parameter nicht mehr -> „open() got an unexpected keyword argument 'metadata_errors'“.
    Dann den Parameter einfach weglassen (er betrifft nur kaputte Metadaten-Texte)."""
    try:
        import av
    except ImportError:
        return
    original = av.open
    if getattr(original, "_astra_patched", False):
        return

    def open_compat(*args: Any, **kwargs: Any) -> Any:
        try:
            return original(*args, **kwargs)
        except TypeError as exc:
            if "metadata_errors" not in kwargs or "metadata_errors" not in str(exc):
                raise
            kwargs.pop("metadata_errors")
            return original(*args, **kwargs)

    open_compat._astra_patched = True  # type: ignore[attr-defined]
    av.open = open_compat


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
            _patch_pyav()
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
