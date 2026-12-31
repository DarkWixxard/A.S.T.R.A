"""Sprachausgabe (Text-to-Speech).

Engines:
  * "edge"    – natürliche Microsoft-Neural-Stimmen über edge-tts (Internet nötig,
                der Text geht an Microsoft)
  * "piper"   – natürliche Stimme komplett offline (pip install piper-tts, Stimmen-Datei
                *.onnx + *.onnx.json, z. B. de_DE-thorsten-medium, siehe docs/LOKAL.md).
                Auch für das HUD (voice.web_tts: "server", siehe PiperVoices.wav)
  * "pyttsx3" – Stimme des Betriebssystems, komplett offline
Fällt "edge" oder "piper" aus, wird automatisch pyttsx3 verwendet.
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import logging
import os
import re
import tempfile
import threading
import time
import wave
from typing import Any

from ..config import Config
from ..translate import by_code

log = logging.getLogger("astra.tts")

_MARKDOWN = re.compile(r"[*_#`>\[\]]")
_URL = re.compile(r"https?://\S+")


def clean_for_speech(text: str) -> str:
    """Entfernt Markdown und Links, damit das Vorlesen natürlich klingt."""
    text = _URL.sub("(Link)", text)
    text = _MARKDOWN.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def voice_matches(voice: object, lang: str) -> bool:
    """Spricht diese System-Stimme die Sprache? (Windows: TTS_MS_ES-ES_…, macOS/Linux: es_ES, es)"""
    langs = [x.decode("ascii", "ignore") if isinstance(x, bytes) else str(x)
             for x in (getattr(voice, "languages", None) or [])]
    # Nur der letzte Teil der Kennung: Windows-Kennungen sind ganze Registry-Pfade
    ident = re.split(r"[\\/]", str(getattr(voice, "id", "") or ""))[-1]
    pattern = re.compile(rf"(?<![a-z]){re.escape(lang[:2].lower())}(?:[-_][a-z]{{2}})?(?![a-z])")
    return any(pattern.search(x.lower()) for x in [ident, *langs])


class PiperUnavailable(RuntimeError):
    """Piper kann nicht sprechen: Paket oder Stimmen-Datei fehlt."""


def _piper_module() -> Any:
    """Das Piper-Paket: seit 1.9 heißt es piper_tts, davor piper (der alte Name fällt mit 2.0 weg)."""
    try:
        import piper_tts
    except ModuleNotFoundError as exc:
        if exc.name != "piper_tts":
            raise
        import piper

        return piper
    return piper_tts


def _piper_installed() -> bool:
    return any(importlib.util.find_spec(name) is not None for name in ("piper_tts", "piper"))


class PiperVoices:
    """Lädt Piper-Stimmen beim ersten Gebrauch und erzeugt WAV (Sprachmodus und HUD)."""

    def __init__(self, config: Config) -> None:
        voice = config.voice
        self._config = config
        self.model = str(voice.get("piper_model") or "")
        self.speed = float(voice.get("piper_speed", 1.0))
        # weitere Sprachen: {"es": Datei}
        self.others = {str(k).lower()[:2]: str(v) for k, v in (voice.get("piper_stimmen") or {}).items()}
        self.home_lang = str(config.assistant.get("language", "de"))[:2]
        self._loaded: dict[str, Any] = {}
        self._lock = threading.Lock()                # ein Satz zur Zeit

    def ready(self) -> bool:
        """Paket installiert und Hauptstimme vorhanden? (lädt nichts)"""
        return bool(self.model) and self._config.resolve_path(self.model).exists() and _piper_installed()

    def _load(self, lang: str | None) -> Any:
        file = self.others.get(lang[:2].lower(), "") if lang else self.model
        if file not in self._loaded:
            path = self._config.resolve_path(file) if file else None
            if path is None or not path.exists():
                setting = f"voice.piper_stimmen, {lang[:2]}" if lang else "voice.piper_model"
                raise FileNotFoundError(f"Piper-Stimme nicht gefunden: {path or '(keine eingetragen)'} ({setting})")
            started = time.monotonic()
            self._loaded[file] = _piper_module().PiperVoice.load(str(path))
            log.info("Piper-Stimme %s geladen (%.1f s)", path.name, time.monotonic() - started)
        return self._loaded[file]

    def write(self, text: str, target: Any, lang: str | None = None, tempo: float = 1.0) -> None:
        """Schreibt WAV nach target (Pfad oder Datei-Objekt). tempo: Faktor zu piper_speed."""
        with self._lock:
            voice = self._load(lang)
            speed = max(self.speed * tempo, 0.1)
            syn_config = _piper_module().SynthesisConfig(length_scale=1.0 / speed) if speed != 1.0 else None
            with wave.open(target, "wb") as wav:
                voice.synthesize_wav(text, wav, syn_config=syn_config)

    def wav(self, text: str, lang: str | None = None, tempo: float = 1.0) -> bytes:
        """Für das HUD: WAV-Daten, leer wenn es nichts zu sprechen gibt."""
        text = clean_for_speech(text)
        if not re.search(r"\w", text):
            return b""
        if lang and lang[:2].lower() == self.home_lang:
            lang = None
        buffer = io.BytesIO()
        try:
            self.write(text, buffer, lang, tempo)
        except ImportError as exc:
            raise PiperUnavailable("Für die Piper-Stimme fehlt ein Paket:  pip install piper-tts") from exc
        except FileNotFoundError as exc:
            raise PiperUnavailable(str(exc)) from exc
        return buffer.getvalue()

    def preload(self) -> None:
        """Stimme schon beim Start laden, damit die erste Antwort nicht darauf warten muss."""
        try:
            self.wav("Bereit.")
        except Exception as exc:  # noqa: BLE001 – Vorladen ist nur ein Bonus
            log.warning("Piper-Stimme konnte nicht vorgeladen werden: %s", exc)


class Speaker:
    def __init__(self, config: Config) -> None:
        voice = config.voice
        self.engine = voice.get("tts_engine", "edge")
        self.edge_voice = voice.get("edge_voice", "de-DE-SeraphinaMultilingualNeural")
        self.edge_rate = voice.get("edge_rate", "+0%")
        self.piper = PiperVoices(config)
        self.home_lang = str(config.assistant.get("language", "de"))[:2]
        self._pyttsx = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ Public
    def say(self, text: str, lang: str | None = None) -> bool:
        """Liest vor. lang (z. B. "es-ES"): mit einer Stimme dieser Sprache statt der eigenen.
        False = dafür gibt es keine Stimme, es wurde nichts gesprochen."""
        text = clean_for_speech(text)
        if not text:
            return True
        if lang and lang[:2] == self.home_lang:
            lang = None
        with self._lock:
            if self.engine == "edge":
                try:
                    self._say_edge(text, lang)
                    return True
                except Exception as exc:  # Netzwerkfehler etc.
                    print(f"[TTS] edge-tts fehlgeschlagen ({exc}) – nutze Offline-Stimme.")
            elif self.engine == "piper" and (not lang or lang[:2] in self.piper.others):
                try:
                    self._say_piper(text, lang)
                    return True
                except Exception as exc:  # Paket oder Stimmen-Datei fehlt
                    print(f"[TTS] Piper fehlgeschlagen ({exc}) – nutze Offline-Stimme.")
            return self._say_pyttsx(text, lang)

    # ------------------------------------------------------------------ Engines
    def _say_edge(self, text: str, lang: str | None = None) -> None:
        import edge_tts
        import pygame

        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            language = by_code(lang) if lang else None
            voice = language.edge_voice if language else self.edge_voice
            communicate = edge_tts.Communicate(text, voice, rate=self.edge_rate)
            asyncio.run(communicate.save(path))
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            clock = pygame.time.Clock()
            while pygame.mixer.music.get_busy():
                clock.tick(20)
            pygame.mixer.music.unload()
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def synthesize_piper(self, text: str, path: str, lang: str | None = None) -> None:
        """Schreibt die Piper-Ausgabe als WAV-Datei (auch für Tests ohne Lautsprecher)."""
        self.piper.write(text, path, lang)

    def _say_piper(self, text: str, lang: str | None = None) -> None:
        import pygame

        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            self.synthesize_piper(text, path, lang)
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            sound = pygame.mixer.Sound(path)
            channel = sound.play()
            clock = pygame.time.Clock()
            while channel is not None and channel.get_busy():
                clock.tick(20)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def _say_pyttsx(self, text: str, lang: str | None = None) -> bool:
        if self._pyttsx is None:
            import pyttsx3

            self._pyttsx = pyttsx3.init()
            # Deutsche Stimme suchen, falls vorhanden
            for v in self._pyttsx.getProperty("voices"):
                langs = " ".join(str(x) for x in (getattr(v, "languages", []) or []))
                if "de" in (v.id or "").lower() or "german" in (v.name or "").lower() or "de" in langs:
                    self._pyttsx.setProperty("voice", v.id)
                    break
            self._pyttsx.setProperty("rate", 175)
        home = self._pyttsx.getProperty("voice")
        if lang:
            voice = next((v for v in self._pyttsx.getProperty("voices") if voice_matches(v, lang)), None)
            if voice is None:
                return False
            self._pyttsx.setProperty("voice", voice.id)
        self._pyttsx.say(text)
        self._pyttsx.runAndWait()
        if lang:
            self._pyttsx.setProperty("voice", home)
        return True
