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
from ..translate import by_code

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


class Speaker:
    def __init__(self, config: Config) -> None:
        voice = config.voice
        self.engine = voice.get("tts_engine", "edge")
        self.edge_voice = voice.get("edge_voice", "de-DE-SeraphinaMultilingualNeural")
        self.edge_rate = voice.get("edge_rate", "+0%")
        self.piper_model = voice.get("piper_model", "")
        self.piper_speed = float(voice.get("piper_speed", 1.0))
        self._config = config
        self.piper_voices = {str(k).lower()[:2]: str(v) for k, v in (voice.get("piper_stimmen") or {}).items()}
        self.home_lang = str(config.assistant.get("language", "de"))[:2]
        self._piper: dict[str, object] = {}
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
            elif self.engine == "piper" and (not lang or lang[:2] in self.piper_voices):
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
        file = self.piper_voices[lang[:2]] if lang else self.piper_model
        if file not in self._piper:
            from piper import PiperVoice

            model = self._config.resolve_path(file) if file else None
            if model is None or not model.exists():
                raise FileNotFoundError(f"Piper-Stimme nicht gefunden: {model} (voice.piper_model)")
            self._piper[file] = PiperVoice.load(str(model))
        syn_config = None
        if self.piper_speed != 1.0:
            from piper import SynthesisConfig

            syn_config = SynthesisConfig(length_scale=1.0 / max(self.piper_speed, 0.1))
        with wave.open(path, "wb") as wav:
            self._piper[file].synthesize_wav(text, wav, syn_config=syn_config)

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
