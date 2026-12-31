"""Lokale Spracherkennung mit Whisper (faster-whisper) – für das HUD und den Sprachmodus.

Das Modell wird beim ersten Gebrauch geladen und danach wiederverwendet. faster-whisper
liest WebM/Opus, WAV, MP3 … direkt (über PyAV), der Browser kann also einfach seine
MediaRecorder-Aufnahme schicken.
"""

from __future__ import annotations

import io
import logging
import os
import re
import threading
import time
from typing import Any

from ..config import Config

log = logging.getLogger("astra.stt")

MAX_AUDIO_BYTES = 10_000_000


# Sätze, die Whisper bei Rauschen oder Stille gern „erfindet“ (aus Untertiteln gelernt)
PHANTOM_PHRASES = {
    "sorry for that", "so basically", "thank you", "thanks for watching", "thank you for watching",
    "untertitel im auftrag des zdf", "untertitel der amara.org-community", "untertitelung des zdf",
    "vielen dank fürs zuschauen", "vielen dank für ihre aufmerksamkeit", "bis zum nächsten mal",
    "tschüss", "danke", "copyright wdr", "swr 2020", "musik",
}


def _norm(text: str) -> str:
    return re.sub(r"[^\wäöüß ]+", "", text.lower()).strip()


def clean_segments(segments: Any) -> str:
    """Nur Abschnitte behalten, die wirklich nach Sprache klingen: Whisper liefert bei
    Rauschen, Musik oder Fernsehen im Hintergrund sonst erfundene oder endlos wiederholte Sätze."""
    parts: list[str] = []
    for seg in segments:
        text = str(getattr(seg, "text", "")).strip()
        if not text:
            continue
        no_speech = float(getattr(seg, "no_speech_prob", 0) or 0)
        logprob = float(getattr(seg, "avg_logprob", 0) or 0)
        ratio = float(getattr(seg, "compression_ratio", 0) or 0)
        if no_speech > 0.6 and logprob < -0.8:        # vermutlich gar keine Sprache
            continue
        if ratio > 2.4 or logprob < -1.2:              # Wiederholungsschleife / sehr unsicher
            continue
        parts.append(text)
    # Wiederholte Sätze („Es ist cool. Es ist cool. …“) nur einmal
    sentences: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(parts)):
        if sentence and (not sentences or _norm(sentence) not in {_norm(x) for x in sentences[-3:]}):
            sentences.append(sentence)
    text = " ".join(sentences).strip()
    return "" if _norm(text) in PHANTOM_PHRASES else text


# Wörter, die Whisper ohne Hilfe gern verhört („recherchiere“ -> „wäsche Chemie“). Nur eine Liste,
# keine ganzen Sätze: Beispielsätze als Vorgabe erfindet Whisper bei Rauschen sonst selbst
# („Astra, spiel Musik auf Spotify“) – das würde Befehle auslösen.
DEFAULT_WORDS = ["recherchiere", "Kernel", "Betriebssystem", "Software", "Nextcloud", "Kalender",
                 "Dashboard", "Spotify"]


def vocabulary(voice: dict[str, Any]) -> list[str]:
    """Aktivierungswort, Standardwörter und eigene Wörter (voice.whisper_woerter), ohne Doppelte."""
    name = str(voice.get("wake_word") or "astra").split()[-1].capitalize()
    own = voice.get("whisper_woerter") or []
    if isinstance(own, str):
        own = own.split(",")
    words = [name, *DEFAULT_WORDS, *(str(w).strip() for w in own)]
    unique: dict[str, str] = {}
    for word in filter(None, words):
        unique.setdefault(word.lower(), word)
    return list(unique.values())


def is_parroted(text: str, words: list[str]) -> bool:
    """Hat Whisper nur die Wortliste nachgeplappert („Astra, recherchiere, Kernel, …“)?"""
    known = {_norm(w) for w in words}
    run = 0
    for part in re.split(r"[,.]", text):
        run = run + 1 if _norm(part) in known else 0
        if run >= 3:
            return True
    return False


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
        self.words = vocabulary(voice)
        self.beam_size = max(1, int(voice.get("whisper_genauigkeit", 5)))
        self._model = model
        self._lock = threading.Lock()
        self._warmed = False                 # Aufwärmen nur einmal pro Start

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
                model = self._load()
        except Exception as exc:  # noqa: BLE001 – Vorladen ist nur ein Bonus
            log.warning("Whisper-Modell konnte nicht vorgeladen werden: %s", exc)
            return
        self.warm_up(model)

    def warm_up(self, model: Any) -> None:
        """Einmal eine stille Probe erkennen: Beim allerersten Durchlauf richtet Whisper
        Rechenspeicher und die Stille-Erkennung (VAD) ein – das soll nicht deine erste
        Frage ausbremsen."""
        if self._warmed:
            return
        self._warmed = True
        try:
            import numpy as np
        except ImportError:
            return
        started = time.monotonic()
        try:
            silence = np.zeros(16000, dtype=np.float32)            # 1 s Stille, 16 kHz
            with self._lock:
                for vad in (False, True):                         # Modell und VAD je einmal
                    segments, _info = model.transcribe(silence, language=self.language, vad_filter=vad,
                                                       beam_size=1, condition_on_previous_text=False)
                    list(segments)                                # erst das Abholen rechnet wirklich
        except Exception as exc:  # noqa: BLE001
            log.info("Whisper-Aufwärmen übersprungen: %s", exc)
            return
        log.info("Spracherkennung startklar (aufgewärmt in %.1f s)", time.monotonic() - started)

    def transcribe(self, audio: bytes) -> str:
        if not audio:
            return ""
        if len(audio) > MAX_AUDIO_BYTES:
            raise ValueError("Aufnahme zu lang.")
        with self._lock:  # ein Modell, eine Erkennung zur Zeit
            model = self._load()
            started = time.monotonic()
            # Ohne Rückbezug auf vorherigen Text: schneller und weniger Wiederholungen
            options = dict(language=self.language, vad_filter=True, beam_size=self.beam_size,
                           condition_on_previous_text=False)
            segments, info = model.transcribe(io.BytesIO(audio), hotwords=", ".join(self.words), **options)
            text = clean_segments(segments)
            if is_parroted(text, self.words):
                log.info("Nur die Wortliste erkannt (%s) – noch einmal ohne sie", text)
                segments, info = model.transcribe(io.BytesIO(audio), **options)
                text = clean_segments(segments)
            log.info("Sprache erkannt in %.1f s (%.1f s Aufnahme, %d KB): %s",
                     time.monotonic() - started, float(getattr(info, "duration", 0) or 0),
                     len(audio) // 1024, text or "(nichts verstanden)")
            return text
