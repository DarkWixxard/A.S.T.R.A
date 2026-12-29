"""Lokale Spracherkennung mit Whisper (faster-whisper) – für das HUD und den Sprachmodus.

Das Modell wird beim ersten Gebrauch geladen und danach wiederverwendet. faster-whisper
liest WebM/Opus, WAV, MP3 … direkt (über PyAV), der Browser kann also einfach seine
MediaRecorder-Aufnahme schicken.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import time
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
            started = time.monotonic()
            self._model = WhisperModel(self.model_name, device="auto", compute_type="int8",
                                       cpu_threads=max(1, (os.cpu_count() or 4) - 1))
            log.info("Whisper-Modell '%s' geladen (%.1f s)", self.model_name, time.monotonic() - started)
        return self._model

    def preload(self) -> None:
        """Modell schon beim Start laden, damit die erste Frage nicht darauf warten muss."""
        try:
            with self._lock:
                self._load()
        except Exception as exc:  # noqa: BLE001 – Vorladen ist nur ein Bonus
            log.warning("Whisper-Modell konnte nicht vorgeladen werden: %s", exc)

    def transcribe(self, audio: bytes) -> str:
        if not audio:
            return ""
        if len(audio) > MAX_AUDIO_BYTES:
            raise ValueError("Aufnahme zu lang.")
        with self._lock:  # ein Modell, eine Erkennung zur Zeit
            model = self._load()
            started = time.monotonic()
            # beam_size=1 + ohne Rückbezug auf vorherigen Text: deutlich schneller auf der CPU,
            # für kurze Sprachbefehle praktisch gleich gut
            segments, info = model.transcribe(io.BytesIO(audio), language=self.language, vad_filter=True,
                                              beam_size=1, condition_on_previous_text=False)
            text = " ".join(s.text.strip() for s in segments).strip()
            log.info("Sprache erkannt in %.1f s (%.1f s Aufnahme, %d KB): %s",
                     time.monotonic() - started, float(getattr(info, "duration", 0) or 0),
                     len(audio) // 1024, text or "(nichts verstanden)")
            return text
