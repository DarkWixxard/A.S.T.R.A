"""Datenschutz-Modus „nur lokal“ (``privacy.local_only: true``).

Ist er an, verlässt nichts Privates den Rechner:
  - Gehirn: nur ``provider: "ollama"`` (Ollama im Heimnetz oder auf diesem Rechner),
  - Spracherkennung im Sprachmodus: Whisper statt Google,
  - Sprachausgabe im Sprachmodus: Piper (oder pyttsx3) statt edge-tts,
  - HUD: keine Spracherkennung des Browsers (Chrome/Edge schicken Audio an Google),
    nur Stimmen, die der Browser lokal erzeugt,
  - Handy-Benachrichtigungen nur an einen ntfy-Server im Heimnetz.

Erlaubt bleibt nur die ausdrücklich gewünschte Websuche – mit nichts als den Suchbegriffen.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
import urllib.parse

from .config import Config

log = logging.getLogger("astra.privacy")


def local_only(config: Config) -> bool:
    return bool(config.section("privacy").get("local_only", False))


def is_private_url(url: str) -> bool:
    """True, wenn die Adresse auf diesen Rechner oder ins Heimnetz zeigt."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if not host:
        return False
    if host == "localhost" or host.endswith((".local", ".lan", ".home", ".internal")):
        return True
    try:
        addrs = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return bool(addrs) and all(not ipaddress.ip_address(a.split("%", 1)[0]).is_global for a in addrs)


def enforce_local_only(config: Config) -> list[str]:
    """Stellt die Konfiguration auf „nur lokal“ um. Gibt Hinweise zurück; bei einem
    Widerspruch, der sich nicht automatisch lösen lässt, wird abgebrochen."""
    if not local_only(config):
        return []
    notes: list[str] = []
    provider = str(config.data.get("provider", "")).lower()
    if provider != "ollama":
        raise SystemExit(
            "\n  privacy.local_only ist an, aber provider ist „" + provider + "“.\n"
            "  Für den lokalen Modus in config.yaml  provider: \"ollama\"  eintragen\n"
            "  (oder local_only ausschalten, wenn die Cloud gewünscht ist).\n")
    url = str(config.section("ollama").get("url") or "http://127.0.0.1:11434")
    if not is_private_url(url):
        raise SystemExit(f"\n  privacy.local_only: Ollama-Adresse {url} liegt nicht im Heimnetz.\n")

    voice = config.data.setdefault("voice", {})
    if voice.get("stt_engine", "google") != "whisper":
        voice["stt_engine"] = "whisper"
        notes.append("Spracherkennung: Whisper (lokal) statt Google")
    if voice.get("tts_engine", "edge") == "edge":
        voice["tts_engine"] = "piper" if voice.get("piper_model") else "pyttsx3"
        notes.append(f"Sprachausgabe: {voice['tts_engine']} (lokal) statt edge-tts")

    notif = config.data.setdefault("notifications", {})
    if notif.get("ntfy_url") and not is_private_url(str(notif["ntfy_url"])):
        notif["ntfy_url"] = ""
        notes.append("Handy-Benachrichtigungen aus: ntfy-Server liegt nicht im Heimnetz")
    for note in notes:
        log.info("Nur-lokal-Modus: %s", note)
    return notes
