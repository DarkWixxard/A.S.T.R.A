"""Sprachausgabe (Text-to-Speech).

Engines:
  * "edge"    – natürliche Microsoft-Neural-Stimmen über edge-tts (Internet nötig)
  * "pyttsx3" – Stimme des Betriebssystems, komplett offline
Fällt "edge" aus, wird automatisch pyttsx3 verwendet.
"""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import threading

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
