"""Sprachausgabe (Text-to-Speech).

Engines:
  * "edge"    – natürliche Microsoft-Neural-Stimmen über edge-tts (Internet nötig,
                der Text geht an Microsoft)
  * "piper"   – natürliche Stimme komplett offline (pip install piper-tts, Stimmen-Datei
                *.onnx + *.onnx.json, z. B. de_DE-thorsten-medium, siehe docs/LOKAL.md)
  * "pyttsx3" – Stimme des Betriebssystems, komplett offline
Fällt "edge" oder "piper" aus, wird automatisch pyttsx3 verwendet.
"""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import threading
import wave

from ..config import Config

_MARKDOWN = re.compile(r"[*_#`>\[\]]")
_URL = re.compile(r"https?://\S+")


def clean_for_speech(text: str) -> str:
    """Entfernt Markdown und Links, damit das Vorlesen natürlich klingt."""
    text = _URL.sub("(Link)", text)
    text = _MARKDOWN.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


class Speaker:
    def __init__(self, config: Config) -> None:
        voice = config.voice
        self.engine = voice.get("tts_engine", "edge")
        self.edge_voice = voice.get("edge_voice", "de-DE-SeraphinaMultilingualNeural")
        self.edge_rate = voice.get("edge_rate", "+0%")
        self.piper_model = voice.get("piper_model", "")
        self.piper_speed = float(voice.get("piper_speed", 1.0))
        self._config = config
        self._piper = None
        self._pyttsx = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ Public
    def say(self, text: str) -> None:
        text = clean_for_speech(text)
        if not text:
            return
        with self._lock:
            if self.engine == "edge":
                try:
                    self._say_edge(text)
                    return
                except Exception as exc:  # Netzwerkfehler etc.
                    print(f"[TTS] edge-tts fehlgeschlagen ({exc}) – nutze Offline-Stimme.")
            elif self.engine == "piper":
                try:
                    self._say_piper(text)
                    return
                except Exception as exc:  # Paket oder Stimmen-Datei fehlt
                    print(f"[TTS] Piper fehlgeschlagen ({exc}) – nutze Offline-Stimme.")
            self._say_pyttsx(text)

    # ------------------------------------------------------------------ Engines
    def _say_edge(self, text: str) -> None:
        import edge_tts
        import pygame

        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            communicate = edge_tts.Communicate(text, self.edge_voice, rate=self.edge_rate)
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

    def synthesize_piper(self, text: str, path: str) -> None:
        """Schreibt die Piper-Ausgabe als WAV-Datei (auch für Tests ohne Lautsprecher)."""
        if self._piper is None:
            from piper import PiperVoice

            model = self._config.resolve_path(self.piper_model) if self.piper_model else None
            if model is None or not model.exists():
                raise FileNotFoundError(f"Piper-Stimme nicht gefunden: {model} (voice.piper_model)")
            self._piper = PiperVoice.load(str(model))
        syn_config = None
        if self.piper_speed != 1.0:
            from piper import SynthesisConfig

            syn_config = SynthesisConfig(length_scale=1.0 / max(self.piper_speed, 0.1))
        with wave.open(path, "wb") as wav:
            self._piper.synthesize_wav(text, wav, syn_config=syn_config)

    def _say_piper(self, text: str) -> None:
        import pygame

        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            self.synthesize_piper(text, path)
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

    def _say_pyttsx(self, text: str) -> None:
        import pyttsx3

        if self._pyttsx is None:
            self._pyttsx = pyttsx3.init()
            # Deutsche Stimme suchen, falls vorhanden
            for v in self._pyttsx.getProperty("voices"):
                langs = " ".join(str(x) for x in (getattr(v, "languages", []) or []))
                if "de" in (v.id or "").lower() or "german" in (v.name or "").lower() or "de" in langs:
                    self._pyttsx.setProperty("voice", v.id)
                    break
            self._pyttsx.setProperty("rate", 175)
        self._pyttsx.say(text)
        self._pyttsx.runAndWait()
