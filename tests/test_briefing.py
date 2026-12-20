"""Tages-Briefing – ohne Sprachmodell, mit Fake-Werkzeugen."""

import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from astra.briefing import Briefing, match_briefing
from astra.config import Config
from astra.interfaces.web import Hub, create_app
from astra.research import ResearchManager
from astra.tools.registry import ToolRegistry

NOW = datetime(2026, 12, 18, 8, 15)

FEED = b"""<?xml version="1.0"?><rss><channel>
<item><title>Bundestag beschliesst Haushalt</title></item>
<item><title>Schnee in Bayern erwartet</title></item>
<item><title>Neuer Rekord bei Solarstrom</title></item>
<item><title>Vierte Meldung</title></item>
</channel></rss>"""


@pytest.mark.parametrize("text, ok", [
    ("Gib mir ein Briefing", True),
    ("Astra, gib mir bitte mein Tagesbriefing", True),
    ("Hey Astra kannst du mir ein kurzes Briefing geben", False),   # Satzbau zu frei -> Gemini/Werkzeug
    ("Briefing", True),
    ("Morgenbriefing bitte", True),
    ("Guten Morgen Astra, Briefing bitte", True),
    ("Was steht heute an?", True),
    ("Astra was steht bei mir heute so alles an", True),
    ("Wie sieht mein Tag aus?", True),
    ("Was hab ich heute vor?", True),
    ("Mach mir einen Tagesüberblick", True),
    ("Was steht heute in der Zeitung über Briefings?", False),
    ("Wie wird das Wetter heute?", False),
])
def test_match_briefing(text, ok):
    assert match_briefing(text) is ok


def _registry(with_mail=True, with_calendar=True):
    reg = ToolRegistry()

    @reg.tool("get_weather", "Wetter", properties={"location": {"type": "string"}, "days": {"type": "integer"}})
    def get_weather(location="", days=3):
        return {"ort": "Berlin, Deutschland",
                "jetzt": {"temperatur_c": 2.6, "gefuehlt_c": 0, "luftfeuchte_prozent": 80, "wind_kmh": 12,
                          "wetter": "Bedeckt"},
                "vorhersage": [{"datum": f"2026-12-{18 + i}", "min_c": -1 + i, "max_c": 4 + i,
                                "regen_wahrscheinlichkeit": 60 if i == 0 else 10, "wetter": "Regen"}
                               for i in range(days)]}

    @reg.tool("list_reminders", "Erinnerungen")
    def list_reminders():
        return [{"id": 1, "nachricht": "Müll rausbringen", "faellig": "18.12.2026 18:00"},
                {"id": 2, "nachricht": "Gestern", "faellig": "17.12.2026 18:00"},
                {"id": 3, "nachricht": "Morgen", "faellig": "19.12.2026 09:00"}]

    if with_calendar:
        @reg.tool("list_events", "Termine", properties={"days": {"type": "integer"},
                                                         "offset_days": {"type": "integer"}})
        def list_events(days=7, offset_days=0):
            return {"daten": [
                {"titel": "Zahnarzt", "ganztaegig": False, "beginn": "18.12.2026 10:00", "ende": "11:00"},
                {"titel": "Team-Meeting", "ganztaegig": False, "beginn": "18.12.2026 15:00", "ende": "16:00"},
            ]}

        @reg.tool("next_event", "Nächster Termin")
        def next_event():
            return {"daten": None}

        @reg.tool("list_tasks", "Aufgaben", properties={"include_done": {"type": "boolean"}})
        def list_tasks(include_done=False):
            return {"daten": [
                {"titel": "Steuer abgeben", "faellig": "15.12.2026", "erledigt": False},
                {"titel": "Angebot schicken", "faellig": "18.12.2026 12:00", "erledigt": False},
                {"titel": "Irgendwann", "erledigt": False},
            ]}

    if with_mail:
        @reg.tool("list_mails", "Mails", properties={"days": {"type": "integer"}, "unread_only": {"type": "boolean"},
                                                    "limit": {"type": "integer"}}, taints=True)
        def list_mails(folder="INBOX", days=7, unread_only=False, limit=20):
            return {"hinweis": "x", "mails": [
                {"id": 1, "von": "Max Muster <max@example.org>", "betreff": "Treffen morgen?", "ungelesen": True},
                {"id": 2, "von": "Bank <info@bank.example>", "betreff": "Kontoauszug", "ungelesen": True},
            ]}
    return reg


def _briefing(tmp_path, reg):
    cfg = Config()
    cfg.data["research"]["path"] = str(tmp_path / "research")
    events = []
    research = ResearchManager(cfg, emit=events.append)
    return Briefing(cfg, research, reg, fetch=lambda _url: FEED), events


def test_full_briefing(tmp_path):
    b, _ = _briefing(tmp_path, _registry())
    blocks, fazit = b.build(b.collect(), NOW)
    labels = [x["label"] for x in blocks]
    assert labels == ["WETTER", "WETTER", "KALENDER", "AUFGABEN", "ERINNERUNGEN", "POSTFACH", "NACHRICHTEN"]
    assert blocks[0]["wert"] == "3 °C" and blocks[1]["art"] == "diagramm" and blocks[1]["labels"][0] == "Heute"
    assert "10:00–11:00 · Zahnarzt" in blocks[2]["text"]
    assert "⚠ Steuer abgeben" in blocks[3]["text"] and "Angebot schicken (12:00)" in blocks[3]["text"]
    assert blocks[4]["text"] == "18:00 · Müll rausbringen"           # nur heute, nicht gestern/morgen
    assert "Max Muster – Treffen morgen?" in blocks[5]["text"]
    assert blocks[6]["text"].count("•") == 3                          # nachrichten_anzahl: 3
    assert fazit.startswith("Guten Morgen! Heute ist Freitag, der 18. Dezember.")
    for part in ("Schirm", "2 Termine: um 10 Uhr Zahnarzt und um 15 Uhr Team-Meeting",
                 "Heute fällig ist „Angebot schicken“, außerdem ist „Steuer abgeben“ überfällig", "um 18 Uhr an: Müll rausbringen",
                 "2 ungelesene Mails, unter anderem von Max Muster und Bank",
                 "Bundestag beschliesst Haushalt"):
        assert part in fazit, part


def test_missing_sources_are_skipped(tmp_path):
    b, _ = _briefing(tmp_path, _registry(with_mail=False, with_calendar=False))
    b.config.data["briefing"]["nachrichten_feed"] = ""
    blocks, fazit = b.build(b.collect(), NOW)
    assert [x["label"] for x in blocks] == ["WETTER", "WETTER", "ERINNERUNGEN"]
    assert "Termin" not in fazit and "Mail" not in fazit


def test_broken_source_does_not_break_briefing(tmp_path):
    def boom(_url):
        raise OSError("offline")
    b, _ = _briefing(tmp_path, _registry())
    b._fetch = boom
    blocks, _ = b.build(b.collect(), NOW)
    assert "NACHRICHTEN" not in [x["label"] for x in blocks] and len(blocks) == 6


def test_only_selected_parts(tmp_path):
    b, _ = _briefing(tmp_path, _registry())
    b.config.data["briefing"]["inhalte"] = ["termine", "mails"]
    blocks, _ = b.build(b.collect(), NOW)
    assert [x["label"] for x in blocks] == ["KALENDER", "POSTFACH"]


def test_show_fills_dashboard(tmp_path):
    b, events = _briefing(tmp_path, _registry())
    result = b.show(now=NOW)
    assert events[0]["type"] == "research_start" and events[0]["art"] == "briefing"
    assert sum(e["type"] == "research_block" for e in events) == result["karten"] == 7
    assert events[-1]["type"] == "research_done" and events[-1]["fazit"] == result["fazit"]
    # Zeilenumbrüche bleiben erhalten
    kalender = next(e["block"] for e in events if e["type"] == "research_block" and e["block"]["label"] == "KALENDER")
    assert "\n" in kalender["text"]


def test_fast_path_over_websocket_skips_model(tmp_path):
    asked = []
    reg = _registry()

    class Brain:
        registry = reg

        def __init__(self):
            self.notes = []

        def ask(self, text, on_text=None, on_status=None, confirm=None):
            asked.append(text)
            return "vom Modell"

        def note_exchange(self, user, reply):
            self.notes.append((user, reply))

        def reset(self):
            pass

    cfg = Config()
    cfg.data["research"]["path"] = str(tmp_path / "research")
    cfg.data["briefing"]["nachrichten_feed"] = ""
    events = []
    research = ResearchManager(cfg, emit=events.append)
    instance = Brain()
    app = create_app(cfg, lambda: instance, Hub(), research)
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    with client.websocket_connect(f"/ws?token={token}", headers={
            "host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}) as ws:
        ws.send_json({"type": "message", "text": "Astra, gib mir ein Briefing"})
        assert ws.receive_json() == {"type": "status", "text": "stellt dein Briefing zusammen"}
        assert ws.receive_json() == {"type": "done", "text": "", "fast": True}
    assert asked == []
    assert any(e["type"] == "research_done" for e in events)
    assert instance.notes and "Zahnarzt" in instance.notes[0][1]


def test_briefing_does_not_wait_for_running_model_answer(tmp_path):
    """„Geh schlafen“ hängt noch bei Gemini – das Briefing kommt trotzdem sofort."""
    import threading
    release = threading.Event()
    reg = _registry()

    class Brain:
        registry = reg
        notes = []

        def ask(self, text, on_text=None, on_status=None, confirm=None):
            release.wait(10)
            return "langsame Antwort"

        def note_exchange(self, user, reply):
            self.notes.append((user, reply))

        def reset(self):
            pass

    cfg = Config()
    cfg.data["research"]["path"] = str(tmp_path / "research")
    cfg.data["briefing"]["nachrichten_feed"] = ""
    research = ResearchManager(cfg, emit=lambda e: None)
    instance = Brain()
    app = create_app(cfg, lambda: instance, Hub(), research)
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    token = re.search(r'astra-token" content="([^"]+)"', client.get("/").text).group(1)
    with client.websocket_connect(f"/ws?token={token}", headers={
            "host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}) as ws:
        ws.send_json({"type": "message", "text": "Erzähl mir was über Peru"})
        ws.send_json({"type": "message", "text": "gib mir ein Briefing"})
        assert ws.receive_json() == {"type": "status", "text": "stellt dein Briefing zusammen"}
        assert ws.receive_json() == {"type": "done", "text": "", "fast": True}
        assert instance.notes == []          # wird erst nach der laufenden Antwort eingetragen
        release.set()
        assert ws.receive_json() == {"type": "done", "text": "langsame Antwort"}
    assert instance.notes and instance.notes[0][0] == "gib mir ein Briefing"
