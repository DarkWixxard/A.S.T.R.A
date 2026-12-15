"""Schnellbefehle: Musik steuern ohne KI-Modell (auch bei aufgebrauchtem Gemini-Limit)."""

from __future__ import annotations

import pytest

from astra.config import load_config
from astra.quick import QuickBrain, match
from astra.tools.registry import ToolRegistry


@pytest.mark.parametrize("text, tool, args", [
    ("Hey Astra, Spiel nächstes Lied.", "music_skip", {"direction": "next"}),
    ("nächstes Lied bitte", "music_skip", {"direction": "next"}),
    ("Überspring das Lied", "music_skip", {"direction": "next"}),
    ("vorheriges Lied", "music_skip", {"direction": "previous"}),
    ("Pause", "music_pause", {}),
    ("Stopp die Musik", "music_pause", {}),
    ("Spiel weiter", "music_play", {}),
    ("Spiel Lo-Fi Beats auf Spotify", "music_play", {"query": "lo-fi beats"}),
    ("etwas lauter", "music_volume", {"change": 15}),
    ("mach die Musik leiser", "music_volume", {"change": -15}),
    ("Lautstärke auf 40 %", "music_volume", {"level": 40}),
    ("Was läuft gerade?", "music_now_playing", {}),
])
def test_match_erkennt_befehle(text, tool, args):
    assert match(text) == (tool, args)


@pytest.mark.parametrize("text", [
    "Spiel Lo-Fi Beats",                         # ohne "Spotify" entscheidet das Modell
    "Was läuft heute im Kino?",
    "Erzähl mir was über das nächste Lied von Taylor Swift",
    "Pause bis morgen in den Kalender",
    "Lautstärke 150",
    "spiel ein Spiel mit mir",
    "",
])
def test_match_laesst_anderes_durch(text):
    assert match(text) is None


class FakeBrain:
    def __init__(self):
        self.asked: list[str] = []
        self.history = ["alt"]

    def ask(self, text, on_text=None, on_status=None, confirm=None):
        self.asked.append(text)
        raise RuntimeError("Gemini-Tageslimit aufgebraucht")


@pytest.fixture
def setup():
    registry = ToolRegistry()
    calls: list[tuple] = []

    @registry.tool("music_skip", "Nächstes oder vorheriges Lied.",
                   properties={"direction": {"type": "string", "enum": ["next", "previous"]}},
                   status="wechselt das Lied")
    def music_skip(direction: str = "next"):
        calls.append(("skip", direction))
        return "Nächstes Lied." if direction == "next" else "Vorheriges Lied."

    @registry.tool("music_now_playing", "Was läuft?")
    def music_now_playing():
        return {"laeuft": True, "titel": "Lofi Song", "kuenstler": "Chill Cat", "album": ""}

    @registry.tool("music_pause", "Pause")
    def music_pause():
        return {"fehler": "Spotify ist nicht verbunden."}

    cfg = load_config()
    inner = FakeBrain()
    return QuickBrain(inner, registry, cfg), inner, calls, cfg


def test_schnellbefehl_ohne_modell(setup):
    brain, inner, calls, _cfg = setup
    texts, status = [], []
    reply = brain.ask("Hey Astra, spiel nächstes Lied.", texts.append, status.append)
    assert reply == "Nächstes Lied."
    assert texts == ["Nächstes Lied."]
    assert status == ["wechselt das Lied"]
    assert calls == [("skip", "next")]
    assert inner.asked == []          # Gemini wurde gar nicht gefragt


def test_antworten_sind_saetze(setup):
    brain, *_ = setup
    assert brain.ask("was läuft gerade") == "Gerade läuft „Lofi Song“ von Chill Cat."
    assert brain.ask("Pause") == "Spotify ist nicht verbunden."


def test_rest_geht_ans_modell(setup):
    brain, inner, _calls, _cfg = setup
    with pytest.raises(RuntimeError):
        brain.ask("Wie wird das Wetter morgen?")
    assert inner.asked == ["Wie wird das Wetter morgen?"]
    assert brain.history == ["alt"]   # andere Attribute werden durchgereicht


def test_ohne_werkzeug_geht_es_ans_modell(setup):
    brain, inner, _calls, _cfg = setup
    with pytest.raises(RuntimeError):
        brain.ask("lauter")           # music_volume gibt es hier nicht
    assert inner.asked == ["lauter"]


def test_abschaltbar(setup):
    brain, inner, calls, cfg = setup
    cfg.data["quick_commands"] = False
    with pytest.raises(RuntimeError):
        brain.ask("nächstes Lied")
    assert calls == [] and inner.asked == ["nächstes Lied"]
