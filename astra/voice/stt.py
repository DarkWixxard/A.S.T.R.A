"""Spracherkennung (Speech-to-Text) über das Mikrofon.

Engines:
  * "google"  – kostenlose Google-Web-Spracherkennung (Internet nötig, sehr einfach)
  * "whisper" – lokal mit faster-whisper (offline, braucht mehr Rechenleistung)
"""

from __future__ import annotations

import io

from ..config import Config


class Listener:
    def __init__(self, config: Config) -> None:
        import speech_recognition as sr

        voice = config.voice
        self.sr = sr
        self.engine = voice.get("stt_engine", "google")
        self.language = {"de": "de-DE", "en": "en-US"}.get(
            config.assistant.get("language", "de"), "de-DE"
        )
        self.recognizer = sr.Recognizer()
        self.recognizer.dynamic_energy_threshold = True
        # Wie lange Stille, bis ein Satz als fertig gilt (config.yaml: voice.pause_seconds)
        self.recognizer.pause_threshold = float(voice.get("pause_seconds", 1.5))
        self.recognizer.non_speaking_duration = min(0.5, self.recognizer.pause_threshold)
        self.microphone = sr.Microphone()
        self._whisper = None
        if self.engine == "whisper":
            from faster_whisper import WhisperModel

            self._whisper = WhisperModel(
                voice.get("whisper_model", "small"), device="auto", compute_type="int8"
            )

    def calibrate(self, seconds: float = 1.0) -> None:
        """Misst die Umgebungslautstärke, damit Stille besser erkannt wird."""
        with self.microphone as source:
            self.recognizer.adjust_for_ambient_noise(source, duration=seconds)

    def listen(self, timeout: float | None = None, phrase_limit: float = 20) -> str | None:
        """Wartet auf einen gesprochenen Satz und gibt den Text zurück (oder None)."""
        sr = self.sr
        with self.microphone as source:
            try:
                audio = self.recognizer.listen(
                    source, timeout=timeout, phrase_time_limit=phrase_limit
                )
            except sr.WaitTimeoutError:
                return None
        return self.transcribe(audio)

    def transcribe(self, audio) -> str | None:
        sr = self.sr
        if self._whisper is not None:
            wav = io.BytesIO(audio.get_wav_data())
            segments, _info = self._whisper.transcribe(wav, language=self.language[:2])
            text = " ".join(s.text for s in segments).strip()
            return text or None
        try:
            return self.recognizer.recognize_google(audio, language=self.language)
        except sr.UnknownValueError:
            return None
        except sr.RequestError as exc:
            print(f"[STT] Spracherkennung nicht erreichbar: {exc}")
            return None
